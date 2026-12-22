"""HTTP surface. No call is sent until its worst-case cost is held in the ledger."""

import asyncio
import hashlib
import hmac
import logging
import re
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager, suppress
from typing import Annotated, Any, Literal

import asyncpg
import httpx
from fastapi import Depends, FastAPI, Header, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from . import db
from .config import Model, Settings
from .ledger import (
    Hold,
    KeyReused,
    Ledger,
    OutcomeUnknown,
    OverCap,
    Replay,
    ResponseExpired,
    StillRunning,
)
from .money import nanos_to_usd, token_cost_ceiling
from .provider import OpenRouter, ProviderRefused, ProviderUncertain

log = logging.getLogger("heimdall")

MAX_BODY_BYTES = 4 * 1024 * 1024
DEFAULT_OUTPUT_TOKENS = 4096
# Room for the chat template a provider wraps around the text.
TOKENS_PER_MESSAGE = 64
TOKENS_PER_REQUEST = 512
SWEEP_SECONDS = 30
_KEY = re.compile(r"[\x21-\x7e]{1,200}")
_DB_ERRORS = (OSError, TimeoutError, asyncpg.PostgresError, asyncpg.InterfaceError)


class ApiError(Exception):
    def __init__(
        self, status: int, code: str, message: str, *, billed: Literal["no", "maybe"] = "no"
    ) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.billed = billed


class Message(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: Literal["system", "user", "assistant"]
    content: str


class ChatRequest(BaseModel):
    """Unknown fields are refused rather than silently dropped."""

    model_config = ConfigDict(extra="forbid")
    model: str
    messages: list[Message] = Field(min_length=1)
    max_tokens: int | None = Field(default=None, ge=1)
    max_completion_tokens: int | None = Field(default=None, ge=1)
    temperature: float | None = Field(default=None, ge=0, le=2)
    top_p: float | None = Field(default=None, gt=0, le=1)
    stop: str | list[str] | None = None
    stream: Literal[False] = False


def output_limit(body: ChatRequest, model: Model) -> int:
    asked = body.max_completion_tokens or body.max_tokens or DEFAULT_OUTPUT_TOKENS
    return min(asked, model.max_output_tokens)


def worst_case_nanos(body: ChatRequest, model: Model, max_output: int) -> int:
    """An upper bound: a token is at least one byte, so bytes bound the token count."""
    text_bytes = sum(len(m.content.encode()) for m in body.messages)
    tokens = text_bytes + TOKENS_PER_MESSAGE * len(body.messages) + TOKENS_PER_REQUEST
    tokens = min(tokens, model.context_tokens)
    return token_cost_ceiling(tokens, model.input_nanos_per_million) + token_cost_ceiling(
        max_output, model.output_nanos_per_million
    )


async def read_body(request: Request) -> bytes:
    chunks = bytearray()
    async for chunk in request.stream():
        chunks += chunk
        if len(chunks) > MAX_BODY_BYTES:
            raise ApiError(413, "REQUEST_TOO_LARGE", "The request is larger than 4 MB.")
    return bytes(chunks)


def parse(raw: bytes) -> ChatRequest:
    try:
        body = ChatRequest.model_validate_json(raw)
        for message in body.messages:
            message.content.encode()
        return body
    except ValidationError as exc:
        first = exc.errors(include_url=False, include_input=False, include_context=False)[0]
        where = ".".join(str(part) for part in first["loc"]) or "body"
        raise ApiError(400, "INVALID_REQUEST", f"{where}: {first['msg']}") from exc
    except UnicodeEncodeError as exc:
        raise ApiError(400, "INVALID_REQUEST", "messages: text is not valid Unicode") from exc


async def book(action: Callable[[], Awaitable[None]]) -> None:
    """Record the outcome of a finished call. If this fails, the hold stays counted."""
    for delay in (0.0, 0.2, 1.0):
        await asyncio.sleep(delay)
        try:
            await action()
            return
        except _DB_ERRORS as exc:
            log.warning("ledger write failed: %s", type(exc).__name__)
    log.error("outcome not recorded; the full hold stays counted against the cap")


def create_app(settings: Settings) -> FastAPI:
    lease = settings.provider_timeout_s + 60

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        pool = await db.connect(settings.database_url)
        client = httpx.AsyncClient(
            timeout=httpx.Timeout(settings.provider_timeout_s, connect=10, pool=30),
            limits=httpx.Limits(max_connections=200, max_keepalive_connections=20),
        )
        try:
            await db.migrate(pool)
            ledger = Ledger(pool, lease)
            await ledger.set_cap(settings.workspace_id, settings.cap_nanos)
            app.state.ledger = ledger
            app.state.provider = OpenRouter(client, settings.provider_url, settings.provider_key)
            sweeper = asyncio.create_task(sweep_forever(ledger))
            try:
                yield
            finally:
                sweeper.cancel()
                with suppress(asyncio.CancelledError):
                    await sweeper
        finally:
            await client.aclose()
            with suppress(TimeoutError):
                await asyncio.wait_for(pool.close(), 5)

    app = FastAPI(title="Heimdall", lifespan=lifespan, docs_url=None, redoc_url=None)

    @app.exception_handler(ApiError)
    async def on_api_error(_: Request, exc: ApiError) -> JSONResponse:
        error = {"code": exc.code, "message": exc.message, "billed": exc.billed}
        return JSONResponse({"error": error}, status_code=exc.status)

    @app.exception_handler(Exception)
    async def on_unexpected(_: Request, exc: Exception) -> JSONResponse:
        error = {"code": "INTERNAL", "message": "Something went wrong.", "billed": "maybe"}
        return JSONResponse({"error": error}, status_code=500)

    async def workspace(authorization: Annotated[str, Header()] = "") -> str:
        expected = f"Bearer {settings.api_key}".encode()
        if not hmac.compare_digest(authorization.encode(), expected):
            raise ApiError(401, "UNAUTHENTICATED", "A valid API key is required.")
        return settings.workspace_id

    Workspace = Annotated[str, Depends(workspace)]

    @app.get("/healthz")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/v1/usage")
    async def usage(workspace_id: Workspace) -> dict[str, str]:
        try:
            balance = await app.state.ledger.balance(workspace_id)
        except _DB_ERRORS as exc:
            raise ledger_down() from exc
        left = balance.cap_nanos - balance.held_nanos - balance.spent_nanos
        return {
            "currency": "USD",
            "cap": nanos_to_usd(balance.cap_nanos),
            "held": nanos_to_usd(balance.held_nanos),
            "spent": nanos_to_usd(balance.spent_nanos),
            "remaining": nanos_to_usd(max(0, left)),
        }

    @app.post("/v1/chat/completions")
    async def chat(
        request: Request,
        workspace_id: Workspace,
        idempotency_key: Annotated[str | None, Header()] = None,
    ) -> Response:
        if idempotency_key is not None and not _KEY.fullmatch(idempotency_key):
            raise ApiError(400, "INVALID_REQUEST", "Idempotency-Key must be 1-200 characters.")
        raw = await read_body(request)
        body = parse(raw)
        model = settings.models.get(body.model)
        if model is None:
            raise ApiError(404, "MODEL_NOT_FOUND", "That model is not available.")
        max_output = output_limit(body, model)
        hold_nanos = worst_case_nanos(body, model, max_output)
        ledger: Ledger = app.state.ledger
        claim = await reserve(ledger, workspace_id, model, hold_nanos, raw, idempotency_key)
        if isinstance(claim, Replay):
            return reply(claim.response, str(claim.request_id), replayed=True)
        payload: dict[str, Any] = body.model_dump(
            exclude_none=True, exclude={"model", "stream", "max_completion_tokens"}
        )
        payload["max_tokens"] = max_output
        # Shielded: once a call is paid for, a dropped client must not lose its record.
        return await asyncio.shield(asyncio.create_task(run(claim, model, payload, hold_nanos)))

    async def run(hold: Hold, model: Model, payload: dict[str, Any], held: int) -> Response:
        ledger: Ledger = app.state.ledger
        try:
            async with asyncio.timeout(settings.provider_timeout_s):
                done = await app.state.provider.complete(model, payload)
        except ProviderRefused as exc:
            log.warning("provider refused a call: status %s", exc.status)
            await book(lambda: ledger.release(hold, "PROVIDER_REFUSED"))
            busy = exc.status == 429
            raise ApiError(
                429 if busy else 502,
                "PROVIDER_BUSY" if busy else "PROVIDER_REFUSED",
                "The provider did not accept the request.",
            ) from exc
        except (ProviderUncertain, TimeoutError) as exc:
            await book(lambda: ledger.settle_unknown(hold, "PROVIDER_FAILED"))
            raise ApiError(
                502, "PROVIDER_FAILED", "The provider failed part-way.", billed="maybe"
            ) from exc
        usage = done.usage
        if usage is None:
            await book(lambda: ledger.settle_unknown(hold, "COST_UNKNOWN", done.body))
        else:
            if usage.cost_nanos > held:
                log.error("provider billed more than the hold for attempt %s", hold.attempt_id)
            await book(lambda: ledger.settle(hold, usage, done.body))
        return reply(done.body, str(hold.request_id), replayed=False)

    return app


async def reserve(
    ledger: Ledger, workspace: str, model: Model, hold_nanos: int, raw: bytes, key: str | None
) -> Hold | Replay:
    started = time.monotonic()
    try:
        return await ledger.reserve(
            workspace, model.id, hold_nanos, hashlib.sha256(raw).digest(), key
        )
    except OverCap as exc:
        raise ApiError(402, "BUDGET_EXCEEDED", "This request could pass the spending cap.") from exc
    except KeyReused as exc:
        raise ApiError(
            422, "IDEMPOTENCY_KEY_REUSED", "That key was used for a different request."
        ) from exc
    except StillRunning as exc:
        raise ApiError(
            409, "REQUEST_IN_PROGRESS", "The first request with that key is still running."
        ) from exc
    except OutcomeUnknown as exc:
        raise ApiError(
            409,
            "OUTCOME_UNKNOWN",
            "The first request may have been billed but has no answer. Use a new key to retry.",
            billed="maybe",
        ) from exc
    except ResponseExpired as exc:
        raise ApiError(
            409, "RESPONSE_EXPIRED", "That request succeeded; its answer is no longer kept."
        ) from exc
    except _DB_ERRORS as exc:
        log.error("ledger down after %.1fs: %s", time.monotonic() - started, type(exc).__name__)
        raise ledger_down() from exc


def ledger_down() -> ApiError:
    return ApiError(503, "LEDGER_UNAVAILABLE", "Spending cannot be checked, so nothing was sent.")


def reply(body: bytes, request_id: str, *, replayed: bool) -> Response:
    headers = {
        "Heimdall-Request-Id": request_id,
        "Idempotency-Replayed": "true" if replayed else "false",
    }
    return Response(body, media_type="application/json", headers=headers)


async def sweep_forever(ledger: Ledger) -> None:
    while True:
        try:
            swept = await ledger.sweep()
            if swept:
                log.warning("counted %d abandoned calls as spent", swept)
        except _DB_ERRORS as exc:
            log.warning("sweep failed: %s", type(exc).__name__)
        await asyncio.sleep(SWEEP_SECONDS)
