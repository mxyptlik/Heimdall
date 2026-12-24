"""HTTP surface. No call is sent until its worst-case cost is held in the ledger."""

import asyncio
import hashlib
import json
import logging
import re
import uuid
from collections.abc import AsyncIterator, Coroutine, Mapping, Sequence
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass, replace
from functools import partial
from typing import Annotated, Any, Literal

import httpx
from fastapi import Depends, FastAPI, Header, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict

from . import caller, db
from .access import Access, Key, Limits
from .books import DB_ERRORS, book, keep_books, key_limit_reached, ledger_down, ledger_errors
from .calls import Call, Calls, Plan
from .config import ConfigError, Settings
from .effort import that_fits
from .errors import ApiError, invalid
from .formats import FORMATS, Format, Json, Media
from .gates import customer_refuses
from .guard import Guard, read_body, refuse_too_many_parts
from .keys import key_usage
from .ledger import Balance, Hold, Ledger, Replay, Session, Work
from .live import AUTO_NAMES, DEFAULT_OUTPUT_TOKENS, LiveRouter
from .logs import key_log_route
from .mail import Mailer
from .money import nanos_to_usd
from .people import Wishes, operator_routes, sign_in_routes
from .pool import Choice, Model
from .preferences import Preferences, PreferenceStore, narrowed
from .provider import OpenRouter, data_rule, host_rules
from .reader import TaskReader
from .receipts import show_receipt, show_tasks
from .routing import AUTO, EXPECTED_OUTPUT_TOKENS, Ask, Pin, Router, session_keys
from .signin import SignIn
from .signs import COMPLAINT, signs

log = logging.getLogger("heimdall")

# Room for the template and tool instructions a provider wraps around the request.
OVERHEAD_TOKENS = 2048
_KEY = re.compile(r"[\x21-\x7e]{1,200}")
_TASK = re.compile(r"[a-z0-9-]{1,40}")
MOST_IGNORED = 100
"""How many left-out fields a receipt names."""


def _no_constants(name: str) -> None:
    raise ValueError(f"{name} is not valid JSON")


def parse(raw: bytes, fmt: Format) -> tuple[Json, list[str]]:
    """The request, and the names of any fields left out of it."""
    refuse_too_many_parts(raw)
    try:
        body = json.loads(raw, parse_constant=_no_constants)
    except (ValueError, RecursionError) as exc:
        raise invalid("The body is not valid JSON.") from exc
    if not isinstance(body, dict):
        raise invalid("The body must be a JSON object.")
    return body, fmt.check(body)


def serialise(body: Json) -> bytes:
    try:
        # Numbers such as 1e999 are read as infinity, which JSON cannot hold.
        text = json.dumps(body, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
        return text.encode()
    except (ValueError, RecursionError) as exc:
        raise invalid("The body has text or numbers that cannot be sent on.") from exc


@dataclass(frozen=True)
class PlanRules:
    models: Mapping[str, Model]
    no_training: bool
    """The customer's choice about hosts that store prompts or train on them."""
    record: dict[str, Any]
    session_key: bytes | None
    before: Pin | None
    """What is saved under that key now."""
    task: str | None
    quick_answers: bool
    """Whether to think less when the answer must be short."""
    media: Media
    input_tokens: int
    """A rough guess."""
    work: Work | None


def make_plan(fmt: Format, body: Json, choice: Choice, asked: int | None, rules: PlanRules) -> Plan:
    """The exact call to send for one choice of model, and the most it could cost."""
    model = rules.models[choice.model]
    limit = min(asked or DEFAULT_OUTPUT_TOKENS, model.max_output_tokens)
    # The prompt and the answer share one window. The size is a guess, so never squeeze to nothing.
    room = model.context_tokens - int(rules.input_tokens * 1.1)
    limit = max(min(limit, room), min(limit, EXPECTED_OUTPUT_TOKENS))
    sent = {
        **body,
        fmt.limit_field: limit,
        "model": model.id,
        "provider": host_rules(model, no_training=rules.no_training),
    }
    callers_effort = fmt.has_effort(body)
    effort = fmt.effort(body) if callers_effort else choice.effort
    if not callers_effort:
        if rules.quick_answers:
            effort = that_fits(effort, limit, model.efforts)
        if effort is not None:
            fmt.set_effort(sent, effort)
    fmt.fit_thinking(sent, limit)
    media = rules.media
    fmt.prepare(sent, media)
    payload = serialise(sent)
    most = model.most_tokens(
        len(payload) - media.sent_bytes + OVERHEAD_TOKENS,
        media.images,
        files=bool(media.needs - {"image"}),
    )
    held = model.worst_case(most, limit, hour_cache=b'"1h"' in payload)
    decision = {
        **rules.record,
        "model": model.id,
        "effort": effort,
        "effort_set_by": "caller" if callers_effort else "heimdall" if effort else "provider",
        "data_collection": data_rule(rules.no_training),
        "held": nanos_to_usd(held),
    }
    session = None
    if rules.session_key is not None:
        was = rules.before
        # The effort as chosen, so that one short answer does not lower the ones after it.
        session = Session(
            rules.session_key,
            model.id,
            choice.effort,
            rules.task,
            None if was is None else (was.model, was.effort, was.task),
            rules.work,
        )
    return Plan(model.id, effort, payload, held, decision, session)


def work_of(ask: Ask, pin: Pin | None, reading: Json) -> Work:
    """What this request adds to the log of tasks."""
    known = pin.task if pin else None
    current = pin.task_id if pin else None
    new = reading.get("new_task")
    changed = known is not None and ask.task is not None and ask.task != known
    starts = current is None or new is True or (new is None and changed)
    started_as = None
    if current is None:
        started_as = "first"
    elif starts and (uses := reading.get("uses_earlier_work")) is not None:
        started_as = "next" if uses else "unrelated"
    # Work goes on under its first kind. If that was not recognised, it may be later.
    kind = ask.task if starts or known is None else None
    by_reader = kind is not None and reading.get("task_from") == "reader"
    return Work(
        current=current,
        starts=starts,
        kind=kind,
        started_as=started_as,
        sure=reading["reader"]["share"] if by_reader else None,
        said=not ask.turns.tool_result_last,
        signs=_signs(ask, reading),
        turns=ask.turns.assistant_turns,
    )


def _signs(ask: Ask, reading: Json) -> tuple[str, ...] | None:
    """What this request shows about the answer before it."""
    if not ask.turns.assistant_turns:
        return None
    # A fault reported as new work, such as "now fix the login page", is not about that answer.
    complains = reading.get("complaint") and reading.get("new_task") is not True
    return (*signs(ask.turns.steps), *([COMPLAINT] if complains else []))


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
    # Waiting for a stream to start and relaying it may each take the whole time allowed.
    lease = 2 * settings.provider_timeout_s + 60
    background: set[asyncio.Task[Any]] = set()
    # One of these: a table written by hand, or the choice from published evidence.
    table = None if settings.pool is None else Router(settings.pool)
    live = None if settings.catalog is None else LiveRouter(settings.catalog)
    models = settings.models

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
            app.state.preferences = PreferenceStore(pool)
            if live is None and await app.state.preferences.anyone_limits():
                raise ConfigError(
                    "a workspace has its own model list, which HEIMDALL_POOL_FILE would ignore"
                )
            if settings.sign_in is not None:
                app.state.sign_in = SignIn(client, settings.sign_in)
            app.state.reader = None
            if settings.reader is not None and settings.catalog is not None:
                app.state.reader = TaskReader(
                    client,
                    settings.provider_url,
                    settings.provider_key,
                    settings.reader.model,
                    settings.reader.input_usd_per_million,
                    ledger,
                    settings.catalog.tasks,
                    spawn,
                )
            rests = live or table
            assert rests is not None  # noqa: S101 - load_settings makes one of them
            app.state.calls = Calls(ledger, provider, rests, settings.provider_timeout_s, spawn)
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

    app = FastAPI(
        title="Heimdall", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None
    )
    app.add_middleware(Guard, large=[f"/v1{fmt.path}" for fmt in FORMATS])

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

    async def key_used(
        authorization: Annotated[str, Header()] = "", x_api_key: Annotated[str, Header()] = ""
    ) -> Key:
        async with ledger_errors():
            found: Key = await app.state.access.key_for(x_api_key or caller.bearer(authorization))
        return found

    KeyUsed = Annotated[Key, Depends(key_used)]

    async def calling_key(key: KeyUsed) -> Key:
        if key.access == "read":
            raise ApiError(403, "KEY_ONLY_READS", "This key can only read the log of requests.")
        return key

    CallingKey = Annotated[Key, Depends(calling_key)]

    async def preferences(key: Key) -> Preferences:
        """What the workspace chose, kept to what this key may use."""
        async with ledger_errors():
            store: PreferenceStore = app.state.preferences
            chosen = await store.get(key.workspace)
        return narrowed(chosen, key)

    async def preferences_and_balance(key: Key) -> tuple[Preferences, Balance]:
        async with ledger_errors():
            store: PreferenceStore = app.state.preferences
            chosen, balance = await store.with_balance(key)
        return narrowed(chosen, key), balance

    @app.get("/healthz")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/v1/usage")
    async def usage(key: KeyUsed) -> dict[str, Any]:
        try:
            balance = await app.state.ledger.balance(key.workspace)
            own = await key_usage(app.state.ledger.pool, key.id)
        except DB_ERRORS as exc:
            raise ledger_down() from exc
        return {
            "currency": "USD",
            "cap": nanos_to_usd(balance.cap_nanos),
            "held": nanos_to_usd(balance.held_nanos),
            "spent": nanos_to_usd(balance.spent_nanos),
            "remaining": nanos_to_usd(max(0, balance.left_nanos)),
            "key": own,
        }

    @app.get("/v1/models")
    async def list_models(key: KeyUsed) -> dict[str, Any]:
        """What this key may ask for."""
        names = [AUTO, *models]
        if live is not None:
            chosen = await preferences(key)
            names = [*AUTO_NAMES, *live.allowed(chosen.rules)]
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
    async def receipt(request_id: uuid.UUID, key: KeyUsed) -> dict[str, Any]:
        async with ledger_errors():
            found = await app.state.ledger.receipt(key.workspace, request_id, key.sees)
        if found is None:
            raise ApiError(404, "NOT_FOUND", "There is no such request.")
        return show_receipt(found)

    @app.get("/v1/requests/{request_id}/tasks")
    async def task_log(request_id: uuid.UUID, key: KeyUsed) -> dict[str, Any]:
        """Every piece of work in this request's conversation, and which models did it."""
        async with ledger_errors():
            found = await app.state.ledger.tasks(key.workspace, request_id, key.sees)
        if found is None:
            raise ApiError(404, "NOT_FOUND", "There is no such request.")
        return show_tasks(found)

    @app.post("/v1/requests/{request_id}/outcome", status_code=204)
    async def outcome(request_id: uuid.UUID, body: OutcomeReport, key: CallingKey) -> None:
        """Record how a request turned out, for later comparison and learning."""
        async with ledger_errors():
            known = await app.state.ledger.record_outcome(
                key.workspace, request_id, body.source, body.result, key.sees
            )
        if not known:
            raise ApiError(404, "NOT_FOUND", "There is no such request.")

    async def read_task(
        live: LiveRouter, key: Key, ask: Ask, wishes: Preferences, before: str | None
    ) -> tuple[Ask, Json]:
        """The task as the caller named it, or else as the reader sees it, if there is one.

        `before` is the task until now. It stays unless the reader says that new work starts:
        that is asked separately, because small follow-ups can look like another kind of work.
        """
        first = not ask.turns.assistant_turns
        if ask.task is not None:
            # Unknown when the conversation went on but its earlier work was never read.
            new = None if before is None and not first else ask.task != before
            return ask, {"task_from": "caller", "new_task": new, "task_before": before}
        reader: TaskReader | None = app.state.reader
        # A tool result continues the same work, so there is nothing new to read.
        if reader is None or ask.model != AUTO or ask.turns.tool_result_last:
            return ask, {}
        live.decide(ask, None, wishes)  # Raises before the reading is paid for if nothing fits.
        found = await reader.read(
            key.workspace,
            ask.turns.last_user_text,
            ask.turns.earlier,
            task=before,
            by=key.id,
        )
        if found is None:
            return ask, {"reader": "failed"}
        cost = None if found.cost_nanos is None else nanos_to_usd(found.cost_nanos)
        said = {"model": found.model, "task": found.task, "share": found.share, "cost": cost}
        new = True if first else found.new
        shown = {
            "reader": said,
            "new_task": new,
            "task_before": before,
            "uses_earlier_work": None if first else found.uses_earlier,
            "complaint": None if first else found.complaint,
        }
        task = before if before is not None and new is False else found.task
        if task is None:
            return ask, shown
        return replace(ask, task=task), {**shown, "task_from": "reader"}

    def shorter(names: Sequence[str]) -> list[str]:
        more = len(names) - MOST_IGNORED
        return [*names[:MOST_IGNORED], *([f"and {more} more"] if more > 0 else [])]

    async def still_there(request: Request) -> None:
        if await request.is_disconnected():
            raise ApiError(499, "CANCELLED", "The caller left before anything was sent.")

    async def generate(fmt: Format, request: Request, api_key: Key, key: str | None) -> Response:
        workspace_id = api_key.workspace
        if key is not None and not _KEY.fullmatch(key):
            raise invalid("Idempotency-Key must be 1-200 characters.")
        async with ledger_errors():
            await app.state.access.admit(api_key)
        task = request.headers.get("heimdall-task")
        if task is not None and not _TASK.fullmatch(task):
            raise invalid("Heimdall-Task must be lower-case letters, digits and hyphens.")
        risk = request.headers.get("heimdall-risk", "normal")
        if risk not in ("normal", "high"):
            raise invalid("Heimdall-Risk must be 'normal' or 'high'.")
        raw = await read_body(request)
        body, ignored = parse(raw, fmt)
        if fmt.name == "messages" and "anthropic-beta" in request.headers:
            ignored = [*ignored, "anthropic-beta"]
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
        wanted, setting = body["model"], None
        if live is not None and wanted in AUTO_NAMES:
            wanted, setting = AUTO, AUTO_NAMES[wanted]
        # The same text can be written as is or escaped, which makes it up to six times longer.
        size = (len(serialise(body)) if b"\\u" in raw else len(raw)) - turns.media_bytes
        hour_cache = b'"1h"' in raw
        ask = Ask(wanted, task, risk == "high", size, asked, turns, hour_cache, fmt.effort(body))
        named = fmt.session_id(body) or caller.conversation(request.headers) or fmt.user_id(body)
        own = caller.own_name(request.headers)
        keys = session_keys(own, named, turns) if ask.model == AUTO else []
        pin = before = None
        # An answer before the first message is a greeting, not a conversation to go on with.
        if turns.first_reply or (own is not None and turns.assistant_turns):
            async with ledger_errors():
                row = await ledger.session(workspace_id, *keys) if keys else None
            if row is not None:
                saved = dict(row)
                under = saved.pop("key")
                pin = Pin(**saved)
                before = pin if under == keys[0] else None
        reading: Json = {}
        wishes, balance = await preferences_and_balance(api_key)
        if live is not None:
            before_task = pin.task if pin else None
            ask, reading = await read_task(live, api_key, ask, wishes, before_task)
            if reading.get("reader"):  # Reading took a while, and the rules may have changed.
                wishes, balance = await preferences_and_balance(api_key)
            left, held = balance.left_nanos, balance.held_nanos
            try:
                chosen = live.decide(ask, pin, wishes, setting, left, held)
            except ApiError as exc:
                if balance.of_key and exc.code == "BUDGET_EXCEEDED":
                    raise key_limit_reached() from exc
                raise
        else:
            assert table is not None  # noqa: S101 - load_settings makes one of them
            if wishes.limited:  # Saved by another server since this one started.
                message = "This server cannot keep to this workspace's list of models."
                raise ApiError(503, "LIST_NOT_SUPPORTED", message)
            chosen = table.decide(ask, pin)
        record = {
            **chosen.record,
            **reading,
            "caller": caller.describe(request.headers),
            "ignored_fields": shorter(ignored),
        }
        rules = PlanRules(
            models,
            wishes.no_training,
            record,
            keys[0] if keys else None,
            before,
            # Nothing new was said, so it is still the work it was, also under a newer key.
            ask.task or (pin.task if pin else None),
            live is not None,
            fmt.media(body),
            ask.input_tokens,
            work_of(ask, pin, reading) if keys else None,
        )
        plan = make_plan(fmt, body, chosen.choice, asked, rules)

        def backup(choice: Choice) -> Plan:
            session = "switched" if chosen.session in ("stayed", "locked") else chosen.session
            instead = {**record, "reason": "backup", "session": session}
            if live is not None:
                instead["expected_cost"] = live.expected_cost(choice, ask)
            return make_plan(fmt, body, choice, asked, replace(rules, record=instead))

        # Made only when needed, because each holds a full copy of the request.
        backups = tuple(partial(backup, choice) for choice in chosen.backups)

        async def allowed(model: str) -> bool:
            """Asked again just before a backup is used: a refusal can take minutes to come."""
            try:
                now = await preferences(api_key)
            except ApiError:
                return False
            if now.no_training and not wishes.no_training:
                return False  # The backup would be sent under the old rule.
            return customer_refuses(model, now.rules) is None

        await still_there(request)
        hold = Hold(uuid.uuid4(), uuid.uuid4(), api_key.id)
        async with ledger_errors():
            try:
                claim = await ledger.reserve(
                    workspace_id,
                    plan.model,
                    plan.held_nanos,
                    digest,
                    key,
                    fmt.name,
                    body["model"],
                    plan.decision,
                    plan.session,
                    hold=hold,
                )
            except DB_ERRORS:
                # It may have been saved all the same, and nothing will be sent for it.
                spawn(book(lambda: ledger.undo(hold, plan.session)))
                raise
        if isinstance(claim, Replay):
            return replayed(claim, stream)
        call = Call(fmt, claim, plan, backups, key is not None, tuple(ignored), allowed)
        calls: Calls = app.state.calls
        return await (calls.stream(call, request) if stream else calls.whole(call))

    def mount(fmt: Format) -> None:
        @app.post(f"/v1{fmt.path}", name=fmt.name)
        async def endpoint(
            request: Request,
            api_key: CallingKey,
            idempotency_key: Annotated[str | None, Header()] = None,
        ) -> Response:
            return await generate(fmt, request, api_key, idempotency_key)

    for each in FORMATS:
        mount(each)
    app.include_router(key_log_route(key_used, lambda: app.state.ledger))
    wishes = None
    if settings.catalog is not None:
        known = settings.catalog.known
        wishes = Wishes(lambda: app.state.preferences, settings.catalog.cards, known)
    mailer = None
    if settings.sign_in is not None:
        if settings.mail is not None:
            mailer = Mailer(settings.mail, settings.sign_in.public_url)
        app.include_router(
            sign_in_routes(
                settings.sign_in,
                lambda: app.state.access,
                lambda: app.state.sign_in,
                lambda: app.state.ledger,
                mailer,
                wishes,
            )
        )
    if settings.operator_key:
        app.include_router(operator_routes(settings, lambda: app.state.access, mailer, wishes))
    return app
