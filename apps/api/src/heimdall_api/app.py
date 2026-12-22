"""HTTP surface. No call is sent until its worst-case cost is held in the ledger."""

import asyncio
import hashlib
import hmac
import json
import logging
import re
from collections.abc import AsyncIterator, Coroutine
from contextlib import asynccontextmanager, suppress
from typing import Annotated, Any

import httpx
from fastapi import Depends, FastAPI, Header, Request, Response
from fastapi.responses import JSONResponse

from . import db
from .books import DB_ERRORS, keep_books, ledger_down, reserve
from .calls import Call, Calls
from .config import Model, Settings
from .errors import ApiError, invalid
from .formats import FORMATS, Format, Json
from .ledger import Ledger, Replay
from .money import nanos_to_usd, token_cost_ceiling
from .provider import OpenRouter, price_limits

log = logging.getLogger("heimdall")

MAX_BODY_BYTES = 8 * 1024 * 1024
DEFAULT_OUTPUT_TOKENS = 32_000
# Room for the template and tool instructions a provider wraps around the request.
OVERHEAD_TOKENS = 2048
_KEY = re.compile(r"[\x21-\x7e]{1,200}")


async def read_body(request: Request) -> bytes:
    chunks = bytearray()
    async for chunk in request.stream():
        chunks += chunk
        if len(chunks) > MAX_BODY_BYTES:
            raise ApiError(413, "REQUEST_TOO_LARGE", "The request is larger than 8 MB.")
    return bytes(chunks)


def _no_constants(name: str) -> None:
    raise ValueError(f"{name} is not valid JSON")


def parse(raw: bytes, fmt: Format) -> Json:
    try:
        body = json.loads(raw, parse_constant=_no_constants)
    except (ValueError, RecursionError) as exc:
        raise invalid("The body is not valid JSON.") from exc
    if not isinstance(body, dict):
        raise invalid("The body must be a JSON object.")
    fmt.check(body)
    return body


def serialise(body: Json) -> bytes:
    try:
        return json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode()
    except (UnicodeEncodeError, RecursionError) as exc:
        raise invalid("The body contains text that is not valid Unicode.") from exc


def worst_case_nanos(payload: bytes, model: Model, max_output: int) -> int:
    """An upper bound: a token is at least one byte, so bytes bound the token count."""
    tokens = min(len(payload) + OVERHEAD_TOKENS, model.context_tokens)
    rate = max(model.input_nanos_per_million, model.cache_write_nanos_per_million)
    if b'"1h"' in payload:  # hour-long cache writes cost up to twice the input price
        rate = max(rate, 2 * model.input_nanos_per_million)
    return token_cost_ceiling(tokens, rate) + token_cost_ceiling(
        max_output, model.output_nanos_per_million
    )


def create_app(settings: Settings) -> FastAPI:
    lease = settings.provider_timeout_s + 60
    background: set[asyncio.Task[Any]] = set()

    def spawn[T](work: Coroutine[Any, Any, T]) -> asyncio.Task[T]:
        """Run work that must finish even if its request goes away."""
        task = asyncio.create_task(work)
        background.add(task)
        task.add_done_callback(background.discard)
        return task

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        pool = await db.connect(settings.database_url)
        client = httpx.AsyncClient(
            limits=httpx.Limits(max_connections=500, max_keepalive_connections=20)
        )
        try:
            await db.migrate(pool)
            ledger = Ledger(pool, lease)
            await ledger.set_cap(settings.workspace_id, settings.cap_nanos)
            provider = OpenRouter(
                client, settings.provider_url, settings.provider_key, settings.provider_idle_s
            )
            app.state.ledger = ledger
            app.state.calls = Calls(ledger, provider, settings.provider_timeout_s, spawn)
            keeper = asyncio.create_task(keep_books(ledger, provider))
            try:
                yield
            finally:
                keeper.cancel()
                with suppress(asyncio.CancelledError):
                    await keeper
                if background:
                    await asyncio.wait(background, timeout=10)
        finally:
            await client.aclose()
            with suppress(TimeoutError):
                await asyncio.wait_for(pool.close(), 5)

    app = FastAPI(title="Heimdall", lifespan=lifespan, docs_url=None, redoc_url=None)

    def error(request: Request, exc: ApiError) -> JSONResponse:
        fmt = next((f for f in FORMATS if request.url.path == f"/v1{f.path}"), FORMATS[0])
        body = fmt.error_body(exc.code, exc.message, exc.billed, exc.status)
        # Official clients retry server errors by themselves, which could pay twice.
        headers = {"x-should-retry": "false"} if exc.billed == "maybe" else {}
        return JSONResponse(body, status_code=exc.status, headers=headers)

    @app.exception_handler(ApiError)
    async def on_api_error(request: Request, exc: ApiError) -> JSONResponse:
        return error(request, exc)

    @app.exception_handler(Exception)
    async def on_unexpected(request: Request, _: Exception) -> JSONResponse:
        return error(request, ApiError(500, "INTERNAL", "Something went wrong.", billed="maybe"))

    async def workspace(
        authorization: Annotated[str, Header()] = "", x_api_key: Annotated[str, Header()] = ""
    ) -> str:
        given = x_api_key or authorization.removeprefix("Bearer ")
        if not hmac.compare_digest(given.encode(), settings.api_key.encode()):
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
        except DB_ERRORS as exc:
            raise ledger_down() from exc
        left = balance.cap_nanos - balance.held_nanos - balance.spent_nanos
        return {
            "currency": "USD",
            "cap": nanos_to_usd(balance.cap_nanos),
            "held": nanos_to_usd(balance.held_nanos),
            "spent": nanos_to_usd(balance.spent_nanos),
            "remaining": nanos_to_usd(max(0, left)),
        }

    async def generate(
        fmt: Format, request: Request, workspace_id: str, key: str | None
    ) -> Response:
        if key is not None and not _KEY.fullmatch(key):
            raise invalid("Idempotency-Key must be 1-200 characters.")
        raw = await read_body(request)
        body = parse(raw, fmt)
        model = settings.models.get(body["model"])
        if model is None:
            raise ApiError(404, "MODEL_NOT_FOUND", "That model is not available.")
        asked = fmt.take_limit(body)
        limit = min(asked or DEFAULT_OUTPUT_TOKENS, model.max_output_tokens)
        stream = body.get("stream", False)
        payload = serialise(
            {**body, fmt.limit_field: limit, "model": model.id, "provider": price_limits(model)}
        )
        held = worst_case_nanos(payload, model, limit)
        digest = hashlib.sha256(fmt.name.encode() + b"\n" + raw).digest()
        claim = await reserve(app.state.ledger, workspace_id, model, held, digest, key, fmt.name)
        if isinstance(claim, Replay):
            return Response(
                claim.response,
                media_type="text/event-stream" if stream else "application/json",
                headers={
                    "Heimdall-Request-Id": str(claim.request_id),
                    "Idempotency-Replayed": "true",
                },
            )
        call = Call(fmt, claim, payload, held, keep_reply=key is not None)
        calls: Calls = app.state.calls
        return await (calls.stream(call, request) if stream else calls.whole(call))

    def mount(fmt: Format) -> None:
        @app.post(f"/v1{fmt.path}", name=fmt.name)
        async def endpoint(
            request: Request,
            workspace_id: Workspace,
            idempotency_key: Annotated[str | None, Header()] = None,
        ) -> Response:
            return await generate(fmt, request, workspace_id, idempotency_key)

    for each in FORMATS:
        mount(each)
    return app
