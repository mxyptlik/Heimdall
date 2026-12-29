"""Cross-cutting security checks for connected provider accounts and routing."""

import asyncio
import json
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, cast

import httpx
import pytest
from starlette.requests import Request
from starlette.types import Message

from heimdall_api import db
from heimdall_api.access import Access, Limits, Person
from heimdall_api.adapters import Route, adapter_for, route_for
from heimdall_api.calls import Call, Calls, Plan
from heimdall_api.catalog import REMOVED_OUTPUTS, read_cards
from heimdall_api.config import ConfigError, load_settings
from heimdall_api.connection_service import ConnectionService
from heimdall_api.connections import BY_ID, ConnectionStore, provider_of
from heimdall_api.errors import ApiError
from heimdall_api.formats.chat import Chat
from heimdall_api.formats.messages import Messages
from heimdall_api.gates import Rules
from heimdall_api.ledger import Balance, Hold, Ledger
from heimdall_api.live import LiveRouter
from heimdall_api.plan_routes import record_call_refusal
from heimdall_api.plan_usage import PlanUsageStore
from heimdall_api.provider import OpenRouter, ProviderRefused
from heimdall_api.refresh import FetchError, download

from .conftest import OPERATOR_KEY, new_database
from .test_connection_serving import (
    MODEL,
    FakeConnectionStore,
    FakeOfferStore,
    FakePlanStore,
    NoRest,
    asking,
    connection,
    make_service,
    offer,
    plan_for,
    price_lines,
    spawn,
)
from .test_connections import make_app
from .test_step4 import (
    SignIn,
    address,
    browser,  # noqa: F401 - pytest fixture
    gateway,  # noqa: F401 - pytest fixture
    new_key,
    new_workspace,
    signed_in,  # noqa: F401 - pytest fixture
)

SECRET = "sk-provider-secret-do-not-leak-123456"
OTHER_SECRET = "sk-other-provider-secret-do-not-leak-9"
SEED = "connection-secret-for-tests-only-0001"
NOW = datetime(2026, 12, 25, 12, 0, tzinfo=UTC)
CAP = 1_000_000_000

__all__ = ["browser", "gateway", "signed_in"]


@pytest.fixture(scope="module")
async def pool() -> AsyncIterator[db.Database]:
    async with new_database() as found:
        database = await db.connect(found.url)
        await db.migrate(database)
        yield database
        await database.close()


async def make_workspace(database: db.Database) -> str:
    workspace = f"ws-{uuid.uuid4().hex[:10]}"
    await database.execute(
        "INSERT INTO core.workspaces (id, name, cap_nanos) VALUES ($1, $2, $3)",
        workspace,
        "Acme",
        CAP,
    )
    return workspace


class RouteWorld:
    def __init__(
        self,
        pool: db.Database,
        access: Access,
        store: ConnectionStore,
        client: httpx.AsyncClient,
        people: dict[str, Person],
    ) -> None:
        self.pool = pool
        self.access = access
        self.store = store
        self.client = client
        self.people = people

    async def workspace(self) -> str:
        made = await self.access.create_workspace(
            "Acme", f"owner-{uuid.uuid4().hex[:8]}@a.example", Limits(1, 1, 1)
        )
        for role in ("owner", "admin", "developer", "viewer"):
            subject = f"{role}-{made}"
            account = await self.pool.fetchval(
                "INSERT INTO core.accounts (issuer, subject, email)"
                " VALUES ('test', $1, 'x') RETURNING id",
                subject,
            )
            await self.pool.execute(
                "INSERT INTO core.members (workspace_id, account_id, role) VALUES ($1, $2, $3)",
                made,
                account,
                role,
            )
            self.people[subject] = Person(account, "x")
        return made

    def headers(self, workspace: str, who: str = "owner") -> dict[str, str]:
        return {"who": f"{who}-{workspace}"}

    def path(self, workspace: str, suffix: str = "") -> str:
        return f"/v1/workspaces/{workspace}/connections{suffix}"

    async def post(
        self,
        workspace: str,
        body: dict[str, Any],
        who: str = "owner",
    ) -> httpx.Response:
        return await self.client.post(
            self.path(workspace), json=body, headers=self.headers(workspace, who)
        )

    async def patch(
        self, workspace: str, connection: str, body: dict[str, Any], who: str = "owner"
    ) -> httpx.Response:
        return await self.client.patch(
            self.path(workspace, f"/{connection}"),
            json=body,
            headers=self.headers(workspace, who),
        )

    async def delete(self, workspace: str, connection: str, who: str = "owner") -> httpx.Response:
        return await self.client.delete(
            self.path(workspace, f"/{connection}"), headers=self.headers(workspace, who)
        )

    async def get(self, workspace: str, suffix: str = "", who: str = "owner") -> httpx.Response:
        return await self.client.get(
            self.path(workspace, suffix), headers=self.headers(workspace, who)
        )


@pytest.fixture(scope="module")
async def world(pool: db.Database) -> AsyncIterator[RouteWorld]:
    access = Access(pool)
    store = ConnectionStore(pool, SEED)
    people: dict[str, Person] = {}
    app = make_app(access, store, people)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        yield RouteWorld(pool, access, store, client, people)


# --- Keys, secrets and representations ------------------------------------------------------


@pytest.mark.parametrize(
    "bad",
    [
        "short",
        "sk bad key with spaces",
        "sk-\x00abcdefgh",
        "sk-abcdefgh\x7f",
        "sk-\u00e9\u00e9\u00e9\u00e9\u00e9\u00e9",
        "sk-abc\ndefgh",
        "x" * 1001,
    ],
)
def test_provider_keys_must_be_visible_ascii_and_are_never_echoed(bad: str) -> None:
    with pytest.raises(ApiError) as caught:
        ConnectionStore._clean_api_key(bad)
    assert (caught.value.status, caught.value.code) == (400, "INVALID_REQUEST")
    assert bad not in str(caught.value)
    assert bad not in repr(caught.value)


def test_valid_provider_keys_are_trimmed_and_kept() -> None:
    assert ConnectionStore._clean_api_key(f"  {SECRET}  ") == SECRET
    longest = "k" * 1000
    assert ConnectionStore._clean_api_key(longest) == longest


@pytest.mark.parametrize("secret", [None, "", "   "])
async def test_empty_connection_secret_is_unavailable(
    pool: db.Database, secret: str | None
) -> None:
    store = ConnectionStore(pool, secret)
    assert store.available is False
    with pytest.raises(ApiError) as caught:
        store._cipher()
    assert (caught.value.status, caught.value.code) == (503, "CONNECTIONS_UNAVAILABLE")
    assert SECRET not in str(caught.value)


def test_secret_validation_is_enforced_by_settings() -> None:
    env = {
        "HEIMDALL_DATABASE_URL": "postgresql://u:pass@db.example/x",
        "HEIMDALL_API_KEY": "k" * 32,
        "OPENROUTER_API_KEY": "provider-secret",
        "HEIMDALL_WORKSPACE_ID": "ws",
        "HEIMDALL_CAP_USD": "1",
    }
    settings = load_settings({**env, "HEIMDALL_CONNECTION_SECRET": "s" * 32})
    assert settings.connection_secret == "s" * 32
    assert "s" * 32 not in repr(settings)
    with pytest.raises(ConfigError) as caught:
        load_settings({**env, "HEIMDALL_CONNECTION_SECRET": "s" * 31})
    assert "s" * 31 not in str(caught.value)


def test_route_and_plan_repr_never_show_the_provider_key() -> None:
    route = Route(
        connection_id=uuid.uuid4(),
        provider="openai",
        base_url=BY_ID["openai"].base_url,
        api_key=SECRET,
    )
    plan = Plan(
        model=MODEL,
        effort=None,
        payload=b"{}",
        held_nanos=1,
        decision={"reason": "test"},
        session=None,
        route=route,
    )
    for text in (repr(route), str(route), repr(plan), str(plan)):
        assert SECRET not in text
        assert "api_key" not in text


# --- Connection routes and plan usage -------------------------------------------------------


async def test_suspended_workspace_cannot_change_connections_but_can_read(
    world: RouteWorld,
) -> None:
    workspace = await world.workspace()
    made = await world.post(workspace, {"provider": "openai", "label": "Work", "api_key": SECRET})
    assert made.status_code == 201, made.text
    connection_id = made.json()["id"]

    await world.pool.execute(
        "UPDATE core.workspaces SET status = 'suspended' WHERE id = $1", workspace
    )
    listed = await world.get(workspace)
    assert listed.status_code == 200, listed.text
    assert [item["id"] for item in listed.json()["connections"]] == [connection_id]
    assert listed.headers["cache-control"] == "no-store"
    usage = await world.get(workspace, "/usage")
    assert usage.status_code == 200, usage.text
    assert usage.headers["cache-control"] == "no-store"
    assert [item["id"] for item in usage.json()["connections"]] == [connection_id]

    refused = [
        await world.post(workspace, {"provider": "anthropic", "api_key": OTHER_SECRET}),
        await world.patch(workspace, connection_id, {"label": "Changed"}),
        await world.delete(workspace, connection_id),
    ]
    for reply in refused:
        assert (reply.status_code, reply.json()["code"]) == (403, "WORKSPACE_SUSPENDED")
        assert SECRET not in reply.text and OTHER_SECRET not in reply.text

    await world.pool.execute(
        "UPDATE core.workspaces SET status = 'active' WHERE id = $1", workspace
    )
    assert (await world.patch(workspace, connection_id, {"label": "Changed"})).status_code == 200
    assert (await world.delete(workspace, connection_id)).status_code == 204


async def test_plan_usage_route_is_workspace_scoped_and_has_no_secret_or_ciphertext(
    pool: db.Database,
) -> None:
    from .test_plan_usage_integration import make_app as plan_app

    access = Access(pool)
    store = ConnectionStore(pool, SEED)
    plans = PlanUsageStore(pool)
    people: dict[str, Person] = {}

    async def make_person(workspace: str) -> None:
        subject = f"owner-{workspace}"
        account = await pool.fetchval(
            "INSERT INTO core.accounts (issuer, subject, email)"
            " VALUES ('test', $1, 'x') RETURNING id",
            subject,
        )
        await pool.execute(
            "INSERT INTO core.members (workspace_id, account_id, role) VALUES ($1, $2, $3)",
            workspace,
            account,
            "owner",
        )
        people[subject] = Person(account, "x")

    ours, theirs = await make_workspace(pool), await make_workspace(pool)
    await make_person(ours)
    await make_person(theirs)
    made = await store.create(ours, "opencode-go", "Go", SECRET, None)
    credential = await pool.fetchval(
        "SELECT credential FROM core.connections WHERE id = $1", made.id
    )
    assert isinstance(credential, str)
    app = plan_app(access, store, plans, people)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        own = await client.get(
            f"/v1/workspaces/{ours}/connections/usage",
            headers={"who": f"owner-{ours}"},
        )
        assert own.status_code == 200, own.text
        assert own.headers["cache-control"] == "no-store"
        assert [item["id"] for item in own.json()["connections"]] == [str(made.id)]
        assert SECRET not in own.text and credential not in own.text
        assert "credential" not in own.text
        stolen = await client.get(
            f"/v1/workspaces/{ours}/connections/usage",
            headers={"who": f"owner-{theirs}"},
        )
        assert (stolen.status_code, stolen.json()["code"]) == (404, "NOT_FOUND")
        assert SECRET not in stolen.text and credential not in stolen.text


async def test_enabled_connections_skip_suspended_and_deleted_workspaces(
    pool: db.Database,
) -> None:
    store = ConnectionStore(pool, SEED)
    active = await make_workspace(pool)
    suspended = await make_workspace(pool)
    deleted = await make_workspace(pool)
    await pool.execute("UPDATE core.workspaces SET status = 'suspended' WHERE id = $1", suspended)
    await pool.execute(
        "UPDATE core.workspaces SET status = 'suspended', deleted_at = now() WHERE id = $1",
        deleted,
    )
    for workspace in (active, suspended, deleted):
        await pool.execute(
            "INSERT INTO core.connections"
            " (workspace_id, provider, label, credential, ending)"
            " VALUES ($1, 'openai', 'OpenAI', 'ciphertext', '1234')",
            workspace,
        )
    found = {row.workspace for row in await store.enabled()}
    assert active in found
    assert suspended not in found
    assert deleted not in found


async def test_secret_reads_are_workspace_scoped_and_wrong_secret_is_generic(
    world: RouteWorld,
) -> None:
    ours, theirs = await world.workspace(), await world.workspace()
    made = await world.post(ours, {"provider": "openai", "label": "Ours", "api_key": SECRET})
    assert made.status_code == 201, made.text
    connection_id = uuid.UUID(made.json()["id"])
    assert await world.store.secret_for(ours, connection_id) == SECRET
    with pytest.raises(ApiError) as missing:
        await world.store.secret_for(theirs, connection_id)
    assert (missing.value.status, missing.value.code) == (404, "NOT_FOUND")
    assert SECRET not in str(missing.value)

    wrong = ConnectionStore(world.pool, OTHER_SECRET)
    with pytest.raises(ApiError) as refused:
        await wrong.secret_for(ours, connection_id)
    assert (refused.value.status, refused.value.code) == (503, "CONNECTIONS_UNAVAILABLE")
    assert SECRET not in str(refused.value) and OTHER_SECRET not in str(refused.value)
    assert (await world.delete(ours, str(connection_id))).status_code == 204


# --- Refresh redirect and key forwarding ----------------------------------------------------


async def test_refresh_refuses_off_origin_redirects_and_never_forwards_the_key() -> None:
    key = "sk-refresh-secret-key-123456"
    seen: list[httpx.Request] = []

    def redirect_elsewhere(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(302, headers={"location": "https://api.openai.com:8443/v1/models"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(redirect_elsewhere)) as client:
        with pytest.raises(FetchError) as caught:
            await download(
                client,
                "https://api.openai.com/v1/models",
                headers={"Authorization": f"Bearer {key}"},
            )
    assert "another host" in str(caught.value)
    assert len(seen) == 1
    assert seen[0].headers["authorization"] == f"Bearer {key}"
    assert key not in str(caught.value)

    asked: list[httpx.Request] = []

    def never(request: httpx.Request) -> httpx.Response:  # pragma: no cover - must not run
        asked.append(request)
        return httpx.Response(200, content=b"{}")

    async with httpx.AsyncClient(transport=httpx.MockTransport(never)) as client:
        with pytest.raises(FetchError, match="username or password"):
            await download(
                client,
                "https://user:pass@api.openai.com/v1/models",
                headers={"Authorization": f"Bearer {key}"},
            )
    assert asked == []


# --- Adapters, refusals and plan usage headers ---------------------------------------------


ADAPTER_FORMATS: dict[str, Any] = {
    "openrouter": Chat(),
    "openai": Chat(),
    "anthropic": Messages(),
    "google-ai-studio": Chat(),
    "opencode-go": Chat(),
    "opencode-zen": Chat(),
    "vercel": Chat(),
}


@pytest.mark.parametrize("provider", sorted(ADAPTER_FORMATS))
async def test_every_adapter_keeps_retry_headers_without_leaking_the_key(
    provider: str,
) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            429,
            headers={"Retry-After": "7"},
            json={"error": {"type": "rate_limit_error", "message": "busy"}},
        )

    route = route_for(provider, SECRET)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        adapter = adapter_for(client, route, 5.0)
        with pytest.raises(ProviderRefused) as caught:
            await adapter.open(
                ADAPTER_FORMATS[provider],
                b'{"model":"m","messages":[{"role":"user","content":"hi"}]}',
                stream=False,
            )
    assert caught.value.status == 429
    assert caught.value.headers.get("retry-after") == "7"
    assert SECRET not in repr(caught.value)
    assert SECRET not in str(caught.value)
    assert len(seen) == 1
    assert provider_of(provider).id == provider


async def test_refusal_headers_alone_record_a_limited_plan(pool: db.Database) -> None:
    workspace = await make_workspace(pool)
    store = ConnectionStore(pool, SEED)
    made = await store.create(workspace, "openai", "OpenAI", SECRET, None)
    plans = PlanUsageStore(pool, clock=lambda: NOW)
    snapshot = await record_call_refusal(
        plans,
        connection_id=made.id,
        provider="openai",
        status=429,
        reason=None,
        headers={"Retry-After": "7"},
        at=NOW,
    )
    assert snapshot is not None
    assert snapshot.state.value == "limited"
    assert snapshot.renews_at is None
    assert snapshot.next_check_at == NOW + timedelta(seconds=7)


# --- Hold invariants during routing/failover ------------------------------------------------


async def test_with_offers_limits_model_choice_to_connected_provider_offers() -> None:
    from .test_offer_catalog import MODEL as OFFER_MODEL
    from .test_offer_catalog import OTHER, make_ask, make_base_catalog, make_card, make_offer
    from .test_offer_catalog import connection as offer_connection

    connected = offer_connection("openrouter", id=uuid.uuid4())
    chat_card = make_card(OFFER_MODEL, provider="anthropic")
    other_card = make_card(OTHER, provider="openai")
    live = LiveRouter(make_base_catalog(chat_card, other_card))
    assert set(live.allowed(Rules())) == {OFFER_MODEL, OTHER}
    stored = FakeOfferStore(
        {"openrouter": [make_offer("openrouter", model_id=OFFER_MODEL, maker="anthropic")]}
    )
    service = ConnectionService(
        cast(ConnectionStore, FakeConnectionStore([connected], {connected.id: SECRET})),
        cast(Any, stored),
        None,
        cards=(chat_card, other_card),
        clock=lambda: NOW,
    )
    view = await service.with_offers(live, "workspace", format_name="chat", ask=make_ask())
    assert view is not live
    assert set(view.allowed(Rules())) == {OFFER_MODEL}


async def test_no_adapter_available_releases_the_hold_for_whole_and_stream(
    pool: db.Database,
) -> None:
    workspace = await make_workspace(pool)
    ledger = Ledger(pool, 60)
    route = Route(
        connection_id=uuid.uuid4(),
        provider="openai",
        base_url=BY_ID["openai"].base_url,
        api_key=SECRET,
    )
    plan = Plan(
        model=MODEL,
        effort=None,
        payload=b'{"model":"maker/model","messages":[]}',
        held_nanos=1_000,
        decision={"data_collection": "allow", "reason": "test"},
        session=None,
        route=route,
    )
    calls = Calls(ledger, cast(OpenRouter, None), NoRest(), 5.0, spawn)

    hold = Hold(uuid.uuid4(), uuid.uuid4())
    await ledger.reserve(
        workspace,
        plan.model,
        plan.held_nanos,
        b"whole",
        None,
        "chat",
        "auto",
        plan.decision,
        plan.session,
        hold=hold,
    )
    with pytest.raises(ApiError) as caught:
        await calls.whole(Call(fmt=Chat(), hold=hold, plan=plan, backups=(), keep_reply=True))
    assert (caught.value.status, caught.value.code) == (503, "CONNECTIONS_UNAVAILABLE")
    assert await ledger.balance(workspace) == Balance(CAP, 0, 0)
    row = await pool.fetchrow(
        "SELECT state, cost_nanos FROM core.attempts WHERE id = $1", hold.attempt_id
    )
    assert row is not None and (row["state"], row["cost_nanos"]) == ("released", 0)

    second = Hold(uuid.uuid4(), uuid.uuid4())
    await ledger.reserve(
        workspace,
        plan.model,
        plan.held_nanos,
        b"stream",
        None,
        "chat",
        "auto",
        plan.decision,
        plan.session,
        hold=second,
    )
    never = asyncio.Event()

    async def receive() -> Message:
        await never.wait()
        return {"type": "http.disconnect"}

    request = Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/v1/chat/completions",
            "headers": [],
            "query_string": b"",
            "http_version": "1.1",
            "scheme": "http",
            "server": ("test", 80),
            "client": ("127.0.0.1", 1234),
        },
        receive,
    )
    with pytest.raises(ApiError) as streamed:
        await calls.stream(
            Call(fmt=Chat(), hold=second, plan=plan, backups=(), keep_reply=False), request
        )
    assert (streamed.value.status, streamed.value.code) == (503, "CONNECTIONS_UNAVAILABLE")
    assert await ledger.balance(workspace) == Balance(CAP, 0, 0)
    row = await pool.fetchrow(
        "SELECT state, cost_nanos FROM core.attempts WHERE id = $1", second.attempt_id
    )
    assert row is not None and (row["state"], row["cost_nanos"]) == ("released", 0)


async def test_failover_recalculates_cost_from_the_new_connections_offer(
    pool: db.Database,
) -> None:
    workspace = await make_workspace(pool)
    first = connection("openai", id=uuid.uuid4(), workspace=workspace, position=0, label="OpenAI")
    second = connection(
        "opencode-zen", id=uuid.uuid4(), workspace=workspace, position=1, label="Zen"
    )
    connections = FakeConnectionStore([first, second], {first.id: SECRET, second.id: OTHER_SECRET})
    offers = FakeOfferStore(
        {
            "openai": [offer("openai", prices=price_lines("1", "2"))],
            "opencode-zen": [offer("opencode-zen", prices=price_lines("10", "20"))],
        }
    )
    service = make_service(connections, offers, FakePlanStore())
    serving = await service.resolve(workspace, model=MODEL, format_name="chat", ask=asking())
    assert serving is not None and serving.choice.connection_id == first.id
    plan = plan_for(serving)
    ledger = Ledger(pool, 60)
    hold = Hold(uuid.uuid4(), uuid.uuid4())
    await ledger.reserve(
        workspace,
        plan.model,
        plan.held_nanos,
        b"pricing",
        None,
        "chat",
        "auto",
        plan.decision,
        plan.session,
        hold=hold,
    )

    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.host)
        if request.url.host == "api.openai.com":
            return httpx.Response(429, json={"error": {"message": "busy"}})
        return httpx.Response(
            200,
            json={
                "id": "gen-1",
                "object": "chat.completion",
                "model": MODEL,
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": "hi"},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"prompt_tokens": 1000, "completion_tokens": 500, "total_tokens": 1500},
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        calls = Calls(
            ledger,
            cast(OpenRouter, None),
            NoRest(),
            5.0,
            spawn,
            client=client,
            idle_timeout_s=5.0,
            connections=service,
        )
        response = await calls.whole(
            Call(fmt=Chat(), hold=hold, plan=plan, backups=(), keep_reply=True)
        )
    assert response.status_code == 200
    assert seen == ["api.openai.com", "opencode.ai"]
    rows = await pool.fetch(
        "SELECT state, cost_nanos, cost_source FROM core.attempts WHERE request_id = $1",
        hold.request_id,
    )
    by_state = {row["state"]: row for row in rows}
    assert by_state["released"]["cost_nanos"] == 0
    assert by_state["settled"]["cost_source"] == "calculated"
    assert by_state["settled"]["cost_nanos"] == 20_000_000


async def test_connection_failover_checks_updated_workspace_policy(
    pool: db.Database,
) -> None:
    workspace = await make_workspace(pool)
    first = connection("openai", id=uuid.uuid4(), workspace=workspace, position=0, label="OpenAI")
    second = connection(
        "opencode-zen", id=uuid.uuid4(), workspace=workspace, position=1, label="Zen"
    )
    connections = FakeConnectionStore([first, second], {first.id: SECRET, second.id: OTHER_SECRET})
    offers = FakeOfferStore(
        {
            "openai": [offer("openai", prices=price_lines("1", "2"))],
            "opencode-zen": [offer("opencode-zen", prices=price_lines("10", "20"))],
        }
    )
    service = make_service(connections, offers, FakePlanStore())
    serving = await service.resolve(workspace, model=MODEL, format_name="chat", ask=asking())
    assert serving is not None and serving.choice.connection_id == first.id
    plan = plan_for(serving)
    ledger = Ledger(pool, 60)
    hold = Hold(uuid.uuid4(), uuid.uuid4())
    await ledger.reserve(
        workspace,
        plan.model,
        plan.held_nanos,
        b"policy",
        None,
        "chat",
        "auto",
        plan.decision,
        plan.session,
        hold=hold,
    )
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.host)
        if request.url.host == "api.openai.com":
            return httpx.Response(429, json={"error": {"message": "busy"}})
        return httpx.Response(200, json={"object": "chat.completion", "choices": []})

    checked: list[str] = []

    async def allowed(model: str) -> bool:
        checked.append(model)
        return False

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        calls = Calls(
            ledger,
            cast(OpenRouter, None),
            NoRest(),
            5.0,
            spawn,
            client=client,
            idle_timeout_s=5.0,
            connections=service,
        )
        with pytest.raises(ApiError) as caught:
            await calls.whole(
                Call(
                    fmt=Chat(),
                    hold=hold,
                    plan=plan,
                    backups=(),
                    keep_reply=True,
                    allowed=allowed,
                )
            )
    assert (caught.value.status, caught.value.code) == (429, "PROVIDER_BUSY")
    assert seen == ["api.openai.com"]
    assert checked == [MODEL]
    assert await ledger.balance(workspace) == Balance(CAP, 0, 0)
    rows = await pool.fetch(
        "SELECT state, cost_nanos FROM core.attempts WHERE request_id = $1", hold.request_id
    )
    assert [(row["state"], row["cost_nanos"]) for row in rows] == [("released", 0)]


# --- Leaving, offers and scorecard removal --------------------------------------------------


async def test_migration_0021_removes_old_embedding_and_reranking_offers_safely() -> None:
    migration = (
        Path(__file__).resolve().parents[1]
        / "migrations"
        / "0021_remove_embedding_rerank_offers.sql"
    ).read_text(encoding="utf-8")
    async with new_database() as found:
        pool = await db.connect(found.url)
        try:
            await db.migrate(pool)
            offers = [
                ("openrouter", "embed-one", "embedding"),
                ("openrouter", "rerank-one", "reranking"),
                ("openrouter", "embed-case", "Embeddings"),
                ("openrouter", "keep-chat", "chat"),
            ]
            for connection_name, offer_id, kind in offers:
                offer_json = json.dumps(
                    {
                        "connection": connection_name,
                        "id": offer_id,
                        "name": offer_id,
                        "kind": kind,
                        "read_at": "2026-12-24T12:00:00Z",
                    }
                )
                await pool.execute(
                    "INSERT INTO core.offers"
                    " (connection, id, offer, content_hash, first_seen, last_seen)"
                    " VALUES ($1, $2, $3::jsonb, $4, now(), now())",
                    connection_name,
                    offer_id,
                    offer_json,
                    b"\x01" * 32,
                )
                await pool.execute(
                    "INSERT INTO core.offer_changes (at, connection, offer_id, what, fields)"
                    " VALUES (now(), $1, $2, 'changed', '{}'::jsonb)",
                    connection_name,
                    offer_id,
                )
            await pool.execute(migration)
            left_offers = [
                row["id"] for row in await pool.fetch("SELECT id FROM core.offers ORDER BY id")
            ]
            left_changes = [
                row["offer_id"]
                for row in await pool.fetch(
                    "SELECT offer_id FROM core.offer_changes ORDER BY offer_id"
                )
            ]
            assert left_offers == ["keep-chat"]
            assert left_changes == ["keep-chat"]
        finally:
            await pool.close()


def test_catalog_filters_removed_embedder_and_reranker_cards(tmp_path: Path) -> None:
    cards = [
        {"model_id": "maker/chat", "modality": {"input": ["text"], "output": ["text"]}},
        {"model_id": "maker/embed", "modality": {"input": ["text"], "output": ["embeddings"]}},
        {"model_id": "maker/rerank", "modality": {"input": ["text"], "output": ["rerank"]}},
    ]
    path = tmp_path / "scorecard.json"
    path.write_text(json.dumps({"models": cards}), encoding="utf-8")
    assert [card["model_id"] for card in read_cards(path)] == ["maker/chat"]
    assert "embeddings" in REMOVED_OUTPUTS and "reranking" in REMOVED_OUTPUTS


# --- Real server route inheritance ----------------------------------------------------------


async def test_real_app_connection_routes_inherit_auth_origin_and_suspension(
    gateway: Any,
    signed_in: SignIn,
) -> None:
    email = address("owner")
    workspace = await new_workspace(gateway, email)
    owner, _ = await signed_in(email)
    site = str(owner.base_url).rstrip("/")
    key = await new_key(owner, workspace)

    by_key = await gateway.client.get(
        f"/v1/workspaces/{workspace}/connections",
        headers={"Authorization": f"Bearer {key['key']}"},
    )
    assert by_key.status_code == 401

    listed = await owner.get(f"/v1/workspaces/{workspace}/connections")
    assert listed.status_code == 200, listed.text
    assert listed.headers["cache-control"] == "no-store"
    assert listed.json()["available"] is False

    usage = await owner.get(f"/v1/workspaces/{workspace}/connections/usage")
    assert usage.status_code == 200, usage.text
    assert usage.headers["cache-control"] == "no-store"
    assert usage.json() == {"connections": []}

    wrong = await owner.post(
        f"/v1/workspaces/{workspace}/connections",
        json={"provider": "openai", "api_key": SECRET},
        headers={"Origin": "https://evil.example"},
    )
    assert (wrong.status_code, wrong.json()["error"]["code"]) == (403, "WRONG_ORIGIN")

    no_secret = await owner.post(
        f"/v1/workspaces/{workspace}/connections",
        json={"provider": "openai", "api_key": SECRET},
        headers={"Origin": site},
    )
    assert (no_secret.status_code, no_secret.json()["error"]["code"]) == (
        503,
        "CONNECTIONS_UNAVAILABLE",
    )
    assert SECRET not in no_secret.text

    operator = {"Authorization": f"Bearer {OPERATOR_KEY}"}
    suspended = await gateway.client.patch(
        f"/v1/operator/workspaces/{workspace}",
        json={"status": "suspended"},
        headers=operator,
    )
    assert suspended.status_code == 204
    refused = await owner.post(
        f"/v1/workspaces/{workspace}/connections",
        json={"provider": "openai", "api_key": SECRET},
        headers={"Origin": site},
    )
    assert (refused.status_code, refused.json()["error"]["code"]) == (
        403,
        "WORKSPACE_SUSPENDED",
    )
    assert SECRET not in refused.text


async def test_real_app_deleted_workspace_connection_routes_are_gone(
    gateway: Any,
    signed_in: SignIn,
) -> None:
    email = address("owner")
    workspace = await new_workspace(gateway, email)
    owner, _ = await signed_in(email)
    key = await new_key(owner, workspace)
    deleted = await owner.post(f"/v1/workspaces/{workspace}/delete", json={"typed": "Acme"})
    assert deleted.status_code == 204, deleted.text
    for suffix in ("", "/usage"):
        reply = await owner.get(f"/v1/workspaces/{workspace}/connections{suffix}")
        assert (reply.status_code, reply.json()["error"]["code"]) == (404, "NOT_FOUND")
    by_key = await gateway.client.get(
        f"/v1/workspaces/{workspace}/connections",
        headers={"Authorization": f"Bearer {key['key']}"},
    )
    assert by_key.status_code == 401
    assert key["key"] not in by_key.text
