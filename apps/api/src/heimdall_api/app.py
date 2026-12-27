"""HTTP surface. No call is sent until its worst-case cost is held in the ledger."""

import asyncio
import logging
import socket
import uuid
from collections.abc import AsyncIterator, Coroutine, Mapping
from contextlib import asynccontextmanager, suppress
from datetime import timedelta
from typing import Annotated, Any, Literal

import httpx
from fastapi import Depends, FastAPI, Header, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict

from . import caller, db
from .access import Access, Key, Limits
from .books import (
    keep_books,
    keep_offers,
    ledger_down,
    ledger_errors,
)
from .calls import Calls, Plan
from .catalog import SCORECARD, read_cards
from .choosing import costs_nothing
from .config import ConfigError, Settings, load_settings
from .connection_service import ConnectionService
from .connections import ConnectionStore
from .db import ANY_DB_ERRORS, DB_ERRORS, NOT_AN_OUTAGE, busy_reply
from .discovery import Discovered
from .errors import ApiError, invalid
from .formats import FORMATS, Format
from .generate import Answers
from .guard import Guard
from .judge import Judge
from .keys import key_usage
from .ledger import Ledger
from .live import AUTO_NAMES, LiveRouter
from .log_setup import configure_logging
from .logs import key_log_route
from .mail import Mailer
from .model_list import model_list_route
from .model_listing import servable
from .money import nanos_to_usd
from .offer import Offer
from .offer_store import OfferStore
from .people import Wishes, operator_routes, show_own_key, sign_in_routes
from .plan_routes import (
    PlanUsageRefresher,
    keep_plan_usage,
    record_call_refusal,
    record_call_success,
    record_serving_usage,
)
from .plan_usage import PlanUsageStore, proves_used_up, refusal_proves_used_up
from .preferences import PreferenceStore, connection_policy_for
from .provider import OpenRouter, ProviderRefused
from .reader import make_readers
from .receipts import show_receipt, show_tasks
from .rediscovery import Priced, Rediscovery
from .refresh import DEFAULT_INTERVAL, Refresher
from .routing import AUTO, Router
from .score_fetch import ScoreFetch
from .score_file import ScoreFile
from .signin import SignIn
from .sources import SOURCES
from .usage import key_usage_route
from .workspace_lists import WorkspaceListRefresher, WorkspaceLists, keep_workspace_lists
from .wrong_keys import WrongKeys

log = logging.getLogger("heimdall")
READY_S = 3


def from_environment() -> FastAPI:
    """Build a worker's app, reading the settings again from the environment."""
    configure_logging()
    try:
        settings = load_settings()
    except ConfigError as exc:
        raise SystemExit(f"configuration error: {exc}") from exc
    return create_app(settings)


class OutcomeReport(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source: Literal["tests", "user", "judge"]
    result: Literal["success", "failure"]


# A plain OSError may be anything, so only its database forms are taken here; `db.connect`
# turns the rest into ConnectionError.
_BUSY = (ConnectionError, socket.gaierror, *(e for e in DB_ERRORS if e is not OSError))


def create_app(settings: Settings) -> FastAPI:
    # Waiting for a stream to start and relaying it may each take the whole time allowed.
    lease = 2 * settings.provider_timeout_s + 60
    background: set[asyncio.Task[Any]] = set()
    # One of these: a table written by hand, or the choice from published evidence.
    table = None if settings.pool is None else Router(settings.pool)
    live = None if settings.catalog is None else LiveRouter(settings.catalog)
    models = settings.models
    # For pricing a call. Found models are added and none is taken out, as a request may be midway.
    priced = Priced(models)
    wishes: Wishes | None = None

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
            ledger = Ledger(pool, lease, settings.own_key_spend)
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
            app.state.preferences = PreferenceStore(pool, settings.own_key_spend)
            app.state.connections = ConnectionStore(pool, settings.connection_secret)
            backoff = settings.plan_backoff
            plan_usage = PlanUsageStore(pool, backoff=backoff)
            app.state.plan_usage = plan_usage
            app.state.plan_backoff = backoff
            app.state.offers = OfferStore(pool)
            # Off with offer refresh, and then stored lists are not used either.
            lists_on = (
                settings.workspace_lists
                and settings.offer_interval_s > 0
                and app.state.connections.available
            )
            connection_service = ConnectionService(
                app.state.connections,
                app.state.offers,
                app.state.plan_usage,
                cards=settings.catalog.cards if settings.catalog is not None else (),
                backoff=backoff,
                lists=WorkspaceLists(pool) if lists_on else None,
                base=settings.catalog,
            )
            app.state.connection_service = connection_service
            if live is None and await app.state.preferences.anyone_limits():
                raise ConfigError(
                    "a workspace has its own model list, which HEIMDALL_POOL_FILE would ignore"
                )
            if settings.sign_in is not None:
                app.state.sign_in = SignIn(client, settings.sign_in)
            reader = None
            if settings.catalog is not None:
                reader = make_readers(
                    client,
                    settings.provider_url,
                    settings.provider_key,
                    settings.reader,
                    settings.reader_choices,
                    ledger,
                    settings.catalog.tasks,
                    spawn,
                )
            judge = None
            if settings.judge is not None and settings.catalog is not None:
                judge = Judge(
                    client,
                    settings.provider_url,
                    settings.provider_key,
                    settings.judge,
                    pool,
                    app.state.preferences,
                    settings.catalog.tasks,
                    spawn,
                )
            app.state.judge = judge
            rests = live or table
            assert rests is not None  # noqa: S101 - load_settings makes one of them

            async def says_nothing_of_the_balance(plan: Plan) -> bool:
                """A free call through a connection with no money left, answered or refused."""
                return (
                    plan.connection_paid_by == "use"
                    and plan.connection_id is not None
                    and isinstance(plan.pricing, Offer)
                    and costs_nothing(plan.pricing)
                    and proves_used_up(await plan_usage.get(plan.connection_id))
                )

            async def observe_refusal(plan: Plan, exc: ProviderRefused) -> bool:
                if await says_nothing_of_the_balance(plan):
                    return False
                await record_call_refusal(
                    plan_usage,
                    connection_id=plan.connection_id,
                    provider=plan.connection_provider,
                    status=exc.status,
                    reason=exc.reason,
                    headers=exc.headers,
                    body=exc.body,
                    backoff=backoff,
                )
                return refusal_proves_used_up(
                    plan.connection_provider, exc.status, exc.reason, exc.body
                )

            async def observe_success(
                plan: Plan, usage: Mapping[str, Any], workspace: str | None
            ) -> None:
                if not await says_nothing_of_the_balance(plan):
                    await record_call_success(
                        plan_usage,
                        connection_id=plan.connection_id,
                        provider=plan.connection_provider,
                    )
                await record_serving_usage(
                    plan_usage,
                    connection_id=plan.connection_id,
                    provider=plan.connection_provider,
                    workspace=workspace,
                    usage=usage,
                )

            calls = Calls(
                ledger,
                provider,
                rests,
                settings.provider_timeout_s,
                spawn,
                observe_refusal=observe_refusal,
                observe_success=observe_success,
                client=client,
                idle_timeout_s=settings.provider_idle_s,
                connections=connection_service,
            )
            app.state.answers = Answers(
                ledger,
                access,
                app.state.preferences,
                calls,
                reader,
                live,
                table,
                priced,
                spawn,
                connections=connection_service,
                judge=judge,
            )
            interval_s = settings.offer_interval_s or DEFAULT_INTERVAL.total_seconds()
            keys = {
                name: key
                for name, key in (
                    ("openai", settings.openai_api_key),
                    ("anthropic", settings.anthropic_api_key),
                    ("google-ai-studio", settings.google_api_key),
                )
                if key is not None
            }
            sources = [
                source for source in SOURCES if not source.needs_key or source.connection in keys
            ]
            refresher = Refresher(
                pool,
                sources,
                client,
                interval=timedelta(seconds=interval_s),
                keys=keys,
                references=lists_on,
            )
            app.state.refresher = refresher
            plan_refresher = PlanUsageRefresher(
                app.state.connections,
                plan_usage,
                client,
                interval=timedelta(seconds=interval_s),
                backoff=backoff,
            )
            app.state.plan_refresher = plan_refresher
            finder = None
            score_keeper = None
            if live is not None and settings.catalog is not None:
                router, choosing = live, wishes
                assert choosing is not None  # noqa: S101 - made with the catalog

                def take(found: Discovered) -> None:
                    priced.update(found.routing.models)
                    router.reload(found.routing)
                    choosing.reload(found.choosable, found.routing.known, found.public)
                    connection_service.set_cards(found.matching)

                scored = settings.scores_url is not None and settings.scores_file is not None
                rediscovery = Rediscovery(
                    settings.catalog,
                    app.state.offers,
                    take,
                    cards=read_cards(SCORECARD) if scored else (),
                )

                def take_scores(file: ScoreFile) -> None:
                    rediscovery.set_scores(file)
                    connection_service.set_scores(file)

                if settings.scores_url is not None and settings.scores_file is not None:
                    scores = ScoreFetch(
                        settings.scores_url, settings.scores_file, client, take_scores
                    )
                await rediscovery.first_check()  # So that a restart loses no model.
                if scored:  # It loads the kept file, without holding up the start.
                    score_keeper = asyncio.create_task(scores.keep())
                finder = asyncio.create_task(rediscovery.keep())
            keeper = asyncio.create_task(
                keep_books(
                    ledger,
                    access,
                    provider,
                    connections=connection_service,
                    client=client,
                    idle_timeout_s=settings.provider_idle_s,
                )
            )
            offer_keeper = (
                asyncio.create_task(keep_offers(refresher))
                if settings.offer_interval_s > 0
                else None
            )
            plan_keeper = (
                asyncio.create_task(keep_plan_usage(plan_refresher))
                if settings.offer_interval_s > 0
                else None
            )
            list_keeper = (
                asyncio.create_task(
                    keep_workspace_lists(
                        WorkspaceListRefresher(
                            pool,
                            app.state.connections,
                            offers=app.state.offers,
                            base=settings.catalog,
                        )
                    )
                )
                if lists_on
                else None
            )
            try:
                yield
            finally:
                keeper.cancel()
                if score_keeper is not None:
                    score_keeper.cancel()
                    with suppress(asyncio.CancelledError):
                        await score_keeper
                if list_keeper is not None:
                    list_keeper.cancel()
                    with suppress(asyncio.CancelledError):
                        await list_keeper
                if finder is not None:
                    finder.cancel()
                    with suppress(asyncio.CancelledError):
                        await finder
                if offer_keeper is not None:
                    offer_keeper.cancel()
                if plan_keeper is not None:
                    plan_keeper.cancel()
                with suppress(asyncio.CancelledError):
                    await keeper
                if offer_keeper is not None:
                    with suppress(asyncio.CancelledError):
                        await offer_keeper
                if plan_keeper is not None:
                    with suppress(asyncio.CancelledError):
                        await plan_keeper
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

    wrong_keys = WrongKeys()

    @app.exception_handler(ApiError)
    async def on_api_error(request: Request, exc: ApiError) -> JSONResponse:
        sent = request.headers.get("authorization") or request.headers.get("x-api-key")
        if exc.code == "UNAUTHENTICATED" and sent:  # A wrong key, not a lapsed sign-in.
            wait = wrong_keys.wrong(request.client.host if request.client else "")
            if wait is not None:
                await wrong_keys.hold_back()
                message = "Too many wrong keys from this address. Try again later."
                exc = ApiError(429, "TOO_MANY_WRONG_KEYS", message, retry_after=wait)
        return error(request, exc)

    @app.exception_handler(RequestValidationError)
    async def on_bad_input(request: Request, _: RequestValidationError) -> JSONResponse:
        return error(request, invalid("The request is not in the expected form."))

    async def on_busy(request: Request, exc: Exception) -> JSONResponse:
        """The database had no free connection, or did not answer in time. Model requests
        handle this themselves once anything has been sent, so nothing here was billed."""
        log.warning("database busy or unreachable: %s", type(exc).__name__)
        return error(request, busy_reply())

    for busy in _BUSY:
        app.add_exception_handler(busy, on_busy)

    @app.exception_handler(Exception)
    async def on_unexpected(request: Request, _: Exception) -> JSONResponse:
        return error(request, ApiError(500, "INTERNAL", "Something went wrong.", billed="maybe"))

    for bug in NOT_AN_OUTAGE:
        app.add_exception_handler(bug, on_unexpected)

    async def key_used(
        authorization: Annotated[str, Header()] = "", x_api_key: Annotated[str, Header()] = ""
    ) -> Key:
        async with ledger_errors():
            found: Key = await app.state.access.key_for(x_api_key or caller.bearer(authorization))
        return found

    KeyUsed = Annotated[Key, Depends(key_used)]

    async def key_secret(
        authorization: Annotated[str, Header()] = "", x_api_key: Annotated[str, Header()] = ""
    ) -> str:
        """The key itself, for model requests, which check and count it after the header check."""
        return x_api_key or caller.bearer(authorization)

    KeySecret = Annotated[str, Depends(key_secret)]

    async def calling_key(key: KeyUsed) -> Key:
        if key.access == "read":
            raise ApiError(403, "KEY_ONLY_READS", "This key can only read the log of requests.")
        return key

    CallingKey = Annotated[Key, Depends(calling_key)]

    checked: tuple[float, bool] = (float("-inf"), False)
    checking = asyncio.Lock()

    @app.get("/healthz")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/readyz")
    async def ready() -> JSONResponse:
        """Whether the database answers. Callers share one check a second, as anyone may ask."""
        nonlocal checked
        async with checking:
            clock = asyncio.get_running_loop().time
            if clock() - checked[0] >= 1:
                try:
                    async with asyncio.timeout(READY_S):
                        await app.state.ledger.pool.fetchval("SELECT 1")
                    checked = (clock(), True)
                except (*ANY_DB_ERRORS, TimeoutError):
                    checked = (clock(), False)
        status = "ok" if checked[1] else "unavailable"
        return JSONResponse({"status": status}, status_code=200 if checked[1] else 503)

    @app.get("/v1/usage")
    async def usage(key: KeyUsed) -> dict[str, Any]:
        try:
            balance = await app.state.ledger.balance(key.workspace)
            own = await key_usage(app.state.ledger.pool, key.id)
            of_keys = (
                await app.state.ledger.own_balance(key.workspace)
                if settings.own_key_spend
                else None
            )
        except DB_ERRORS as exc:
            raise ledger_down() from exc
        return {
            "currency": "USD",
            "cap": nanos_to_usd(balance.cap_nanos),
            "held": nanos_to_usd(balance.held_nanos),
            "spent": nanos_to_usd(balance.spent_nanos),
            "remaining": nanos_to_usd(max(0, balance.left_nanos)),
            "key": own,
            **(
                {}
                if of_keys is None
                else {
                    "own_key": show_own_key(
                        of_keys.limit_nanos, of_keys.held_nanos, of_keys.spent_nanos
                    )
                }
            ),
        }

    @app.get("/v1/models")
    async def list_models(key: KeyUsed) -> dict[str, Any]:
        """What this key may ask for."""
        names = [AUTO, *models]
        if live is not None:
            chosen = await app.state.answers.preferences(key)
            service = app.state.connection_service
            try:
                policy = connection_policy_for(chosen, key)
            except ApiError as exc:
                if exc.code != "KEY_HAS_NO_CONNECTION":
                    raise
                reachable: set[str] | None = set()  # No request with this key is served.
            else:
                reachable = await servable(service, key.workspace, chosen.rules, policy)
            if reachable is None:
                names = [*AUTO_NAMES, *live.allowed(chosen.rules)]
            else:
                # The catalog's order, then what it does not route.
                shared = [name for name in live.allowed(chosen.rules) if name in reachable]
                names = [*AUTO_NAMES, *shared, *sorted(reachable - set(shared))]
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

    def mount(fmt: Format) -> None:
        @app.post(f"/v1{fmt.path}", name=fmt.name)
        async def endpoint(
            request: Request,
            api_key: KeySecret,
            idempotency_key: Annotated[str | None, Header()] = None,
        ) -> Response:
            answers: Answers = app.state.answers
            return await answers.answer(fmt, request, api_key, idempotency_key)

    for each in FORMATS:
        mount(each)
    app.include_router(key_log_route(key_used, lambda: app.state.ledger))
    app.include_router(key_usage_route(key_used, lambda: app.state.ledger))
    if settings.catalog is not None:
        known = settings.catalog.known
        listed = Wishes(lambda: app.state.preferences, settings.catalog.cards, known)
        wishes = listed
        app.include_router(model_list_route(listed.shown))
    mailer = None
    sign_up = None
    if settings.sign_up_cap_nanos is not None:
        sign_up = Limits(
            settings.sign_up_cap_nanos, settings.requests_per_minute, settings.concurrent_requests
        )

    @app.get("/auth/options")
    async def sign_in_options() -> dict[str, bool]:
        """What the sign-in page can offer."""
        return {"google": settings.sign_in is not None, "sign_up": sign_up is not None}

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
                sign_up,
                lambda: app.state.connections,
                lambda: app.state.plan_usage,
                settings.own_key_spend,
            )
        )
    if settings.operator_key:
        app.include_router(operator_routes(settings, lambda: app.state.access, mailer, wishes))
    return app
