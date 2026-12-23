"""HTTP surface. No call is sent until its worst-case cost is held in the ledger."""

import asyncio
import hashlib
import json
import logging
import re
import uuid
from collections.abc import AsyncIterator, Coroutine
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass, replace
from typing import Annotated, Any, Literal

import httpx
from fastapi import Depends, FastAPI, Header, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict

from . import caller, db
from .access import Access, Limits
from .books import DB_ERRORS, keep_books, ledger_down, ledger_errors
from .calls import Call, Calls, Plan
from .config import Settings
from .errors import ApiError, invalid
from .formats import FORMATS, Format, Json, Media
from .ledger import Ledger, Replay, Session
from .mail import Mailer
from .money import nanos_to_usd
from .people import operator_routes, sign_in_routes
from .pool import Choice, Pool
from .provider import OpenRouter, host_rules
from .receipts import show_receipt
from .routing import AUTO, Ask, Pin, Router, session_key
from .signin import SignIn

log = logging.getLogger("heimdall")

# Room for several images. The largest official limit for one request in this form is similar.
MAX_BODY_BYTES = 32 * 1024 * 1024
DEFAULT_OUTPUT_TOKENS = 32_000
# Room for the template and tool instructions a provider wraps around the request.
OVERHEAD_TOKENS = 2048
_KEY = re.compile(r"[\x21-\x7e]{1,200}")
_TASK = re.compile(r"[a-z0-9-]{1,40}")


async def read_body(request: Request) -> bytes:
    chunks = bytearray()
    async for chunk in request.stream():
        chunks += chunk
        if len(chunks) > MAX_BODY_BYTES:
            raise ApiError(413, "REQUEST_TOO_LARGE", "The request is larger than 32 MB.")
    return bytes(chunks)


def _no_constants(name: str) -> None:
    raise ValueError(f"{name} is not valid JSON")


def parse(raw: bytes, fmt: Format) -> tuple[Json, list[str]]:
    """The request, and the names of any fields left out of it."""
    try:
        body = json.loads(raw, parse_constant=_no_constants)
    except (ValueError, RecursionError) as exc:
        raise invalid("The body is not valid JSON.") from exc
    if not isinstance(body, dict):
        raise invalid("The body must be a JSON object.")
    return body, fmt.check(body)


def serialise(body: Json) -> bytes:
    try:
        return json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode()
    except (UnicodeEncodeError, RecursionError) as exc:
        raise invalid("The body contains text that is not valid Unicode.") from exc


@dataclass(frozen=True)
class PlanRules:
    pool: Pool
    allow_data_collection: bool
    record: dict[str, Any]
    session_key: bytes | None
    task: str | None
    media: Media


def make_plan(fmt: Format, body: Json, choice: Choice, asked: int | None, rules: PlanRules) -> Plan:
    """The exact call to send for one choice of model, and the most it could cost."""
    model = rules.pool.models[choice.model]
    limit = min(asked or DEFAULT_OUTPUT_TOKENS, model.max_output_tokens)
    sent = {
        **body,
        fmt.limit_field: limit,
        "model": model.id,
        "provider": host_rules(model, allow_data_collection=rules.allow_data_collection),
    }
    callers_effort = fmt.has_effort(body)
    if choice.effort is not None and not callers_effort:
        fmt.set_effort(sent, choice.effort)
    media = rules.media
    fmt.prepare(sent, media)
    payload = serialise(sent)
    most = model.most_tokens(
        len(payload) - media.sent_bytes + OVERHEAD_TOKENS,
        media.images,
        files=bool(media.needs - {"image"}),
    )
    held = model.worst_case(most, limit, hour_cache=b'"1h"' in payload)
    effort = None if callers_effort else choice.effort
    decision = {
        **rules.record,
        "model": model.id,
        "effort": effort,
        "effort_set_by": "caller" if callers_effort else "heimdall" if effort else "provider",
        "data_collection": "allow" if rules.allow_data_collection else "deny",
        "held": nanos_to_usd(held),
    }
    session = None
    if rules.session_key is not None:
        session = Session(rules.session_key, model.id, choice.effort, rules.task)
    return Plan(model.id, effort, payload, held, decision, session)


def replayed(earlier: Replay, stream: bool) -> Response:
    return Response(
        earlier.response,
        media_type="text/event-stream" if stream else "application/json",
        headers={
            "Heimdall-Request-Id": str(earlier.request_id),
            "Idempotency-Replayed": "true",
        },
    )


class OutcomeReport(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source: Literal["tests", "user", "judge"]
    result: Literal["success", "failure"]


def create_app(settings: Settings) -> FastAPI:
    lease = settings.provider_timeout_s + 60
    background: set[asyncio.Task[Any]] = set()
    router = Router(settings.pool)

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
            access = Access(pool)
            limits = Limits(
                settings.cap_nanos, settings.requests_per_minute, settings.concurrent_requests
            )
            await access.set_environment(settings.workspace_id, limits, settings.api_key)
            provider = OpenRouter(
                client, settings.provider_url, settings.provider_key, settings.provider_idle_s
            )
            app.state.ledger = ledger
            app.state.access = access
            if settings.sign_in is not None:
                app.state.sign_in = SignIn(client, settings.sign_in)
            app.state.calls = Calls(ledger, provider, router, settings.provider_timeout_s, spawn)
            keeper = asyncio.create_task(keep_books(ledger, access, provider))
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
        if exc.retry_after is not None:
            headers["Retry-After"] = str(exc.retry_after)
        return JSONResponse(body, status_code=exc.status, headers=headers)

    @app.exception_handler(ApiError)
    async def on_api_error(request: Request, exc: ApiError) -> JSONResponse:
        return error(request, exc)

    @app.exception_handler(RequestValidationError)
    async def on_bad_input(request: Request, _: RequestValidationError) -> JSONResponse:
        return error(request, invalid("The request is not in the expected form."))

    @app.exception_handler(Exception)
    async def on_unexpected(request: Request, _: Exception) -> JSONResponse:
        return error(request, ApiError(500, "INTERNAL", "Something went wrong.", billed="maybe"))

    async def workspace(
        authorization: Annotated[str, Header()] = "", x_api_key: Annotated[str, Header()] = ""
    ) -> str:
        given = x_api_key or authorization.removeprefix("Bearer ")
        async with ledger_errors():
            found: str = await app.state.access.workspace_for(given)
        return found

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

    @app.get("/v1/models")
    async def models(_: Workspace) -> dict[str, Any]:
        names = ["auto", *settings.pool.models]
        # One shape that both the OpenAI and the Anthropic clients can read.
        shown = [
            {
                "id": n,
                "object": "model",
                "created": 0,
                "owned_by": "heimdall",
                "type": "model",
                "display_name": n,
                "created_at": "1970-01-01T00:00:00Z",
            }
            for n in names
        ]
        return {
            "object": "list",
            "data": shown,
            "has_more": False,
            "first_id": names[0],
            "last_id": names[-1],
        }

    @app.get("/v1/requests/{request_id}")
    async def receipt(request_id: uuid.UUID, workspace_id: Workspace) -> dict[str, Any]:
        async with ledger_errors():
            found = await app.state.ledger.receipt(workspace_id, request_id)
        if found is None:
            raise ApiError(404, "NOT_FOUND", "There is no such request.")
        return show_receipt(found)

    @app.post("/v1/requests/{request_id}/outcome", status_code=204)
    async def outcome(request_id: uuid.UUID, body: OutcomeReport, workspace_id: Workspace) -> None:
        """Record how a request turned out, for later comparison and learning."""
        async with ledger_errors():
            known = await app.state.ledger.record_outcome(
                workspace_id, request_id, body.source, body.result
            )
        if not known:
            raise ApiError(404, "NOT_FOUND", "There is no such request.")

    async def generate(
        fmt: Format, request: Request, workspace_id: str, key: str | None
    ) -> Response:
        if key is not None and not _KEY.fullmatch(key):
            raise invalid("Idempotency-Key must be 1-200 characters.")
        async with ledger_errors():
            await app.state.access.admit(workspace_id)
        task = request.headers.get("heimdall-task")
        if task is not None and not _TASK.fullmatch(task):
            raise invalid("Heimdall-Task must be lower-case letters, digits and hyphens.")
        risk = request.headers.get("heimdall-risk", "normal")
        if risk not in ("normal", "high"):
            raise invalid("Heimdall-Risk must be 'normal' or 'high'.")
        raw = await read_body(request)
        body, ignored = parse(raw, fmt)
        about = json.dumps([fmt.name, task, risk]).encode()
        digest = hashlib.sha256(about + b"\n" + raw).digest()
        ledger: Ledger = app.state.ledger
        stream = body.get("stream", False)
        if key is not None:
            async with ledger_errors():
                earlier = await ledger.replay(workspace_id, key, digest)
            if earlier is not None:
                return replayed(earlier, stream)

        asked = fmt.take_limit(body)
        turns = fmt.turns(body)
        ask = Ask(body["model"], task, risk == "high", len(raw) - turns.media_bytes, asked, turns)
        named = fmt.session_id(body) or caller.conversation(request.headers) or fmt.user_id(body)
        session = session_key(named, turns) if ask.model == AUTO else None
        pin = None
        if session is not None and turns.assistant_turns:
            async with ledger_errors():
                row = await ledger.session(workspace_id, session)
            pin = None if row is None else Pin(**row)
        chosen = router.decide(ask, pin)
        record = {
            **chosen.record,
            "caller": caller.describe(request.headers),
            "ignored_fields": ignored,
        }
        rules = PlanRules(
            settings.pool, settings.allow_data_collection, record, session, task, fmt.media(body)
        )
        plan = make_plan(fmt, body, chosen.choice, asked, rules)
        backup = None
        if chosen.backups:
            record = {**record, "reason": "backup", "session": chosen.session}
            if chosen.session == "stayed":
                record["session"] = "switched"
            backup = make_plan(fmt, body, chosen.backups[0], asked, replace(rules, record=record))
        async with ledger_errors():
            claim = await ledger.reserve(
                workspace_id,
                plan.model,
                plan.held_nanos,
                digest,
                key,
                fmt.name,
                ask.model,
                plan.decision,
                plan.session,
            )
        if isinstance(claim, Replay):
            return replayed(claim, stream)
        call = Call(fmt, claim, plan, backup, keep_reply=key is not None, ignored=tuple(ignored))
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
    mailer = None
    if settings.sign_in is not None:
        if settings.mail is not None:
            mailer = Mailer(settings.mail, settings.sign_in.public_url)
        app.include_router(
            sign_in_routes(
                settings.sign_in, lambda: app.state.access, lambda: app.state.sign_in, mailer
            )
        )
    if settings.operator_key:
        app.include_router(operator_routes(settings, lambda: app.state.access, mailer))
    return app
