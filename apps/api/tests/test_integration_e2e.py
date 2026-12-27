"""Cross-layer end-to-end checks through the real FastAPI app and a stand-in upstream."""

import json
import uuid
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any
from unittest.mock import patch

import httpx
import pytest

from heimdall_api import app as app_module
from heimdall_api import config as config_module
from heimdall_api import db
from heimdall_api.adapters import Route
from heimdall_api.calls import Plan, _in_conversation
from heimdall_api.catalog import Catalog
from heimdall_api.config import Settings, load_settings
from heimdall_api.connections import BY_ID, Connection
from heimdall_api.ledger import ConnectionMemory
from heimdall_api.offer import Abilities, Door, Limits, Offer, Price, Privacy
from heimdall_api.offer import Media as OfferMedia
from heimdall_api.plan_usage import PlanSnapshot, PlanState, PlanWindow

from .conftest import POOL, new_database

READ_AT = datetime(2026, 12, 25, 12, 0, tzinfo=UTC)
MODEL = "test/model"
SECRET = "e2e-connection-secret-that-is-long-enough"
API_KEY = "e2e-api-key-that-is-long-enough-0001"
KEYS = {
    "openrouter": "sk-openrouter-e2e-secret-0001",
    "openai": "sk-openai-e2e-secret-0002",
    "anthropic": "sk-anthropic-e2e-secret-0003",
    "opencode-go": "sk-opencode-go-e2e-secret-0004",
}
TEXT: frozenset[OfferMedia] = frozenset({"text"})


def offer(
    provider: str,
    *,
    model: str = MODEL,
    maker: str = "test",
    usd_in: str = "1",
    usd_out: str = "2",
) -> Offer:
    known = BY_ID[provider]
    return Offer(
        connection=provider,
        id=model,
        name="Model",
        kind="chat",
        read_at=READ_AT,
        maker=maker,
        reads=TEXT,
        writes=TEXT,
        limits=Limits(context=200_000, input=100_000, output=16_000),
        can=Abilities(tools=True, structured_output=True),
        doors=tuple(Door(format=fmt, base_url=known.base_url) for fmt in known.formats),
        privacy=Privacy(trains_on_data="none", keeps_data="none"),
        prices=(
            Price(what="input", usd=Decimal(usd_in)),
            Price(what="output", usd=Decimal(usd_out)),
        ),
    )


def reply_for(path: str) -> dict[str, Any]:
    if path.endswith("/messages"):
        return {
            "id": "msg-1",
            "type": "message",
            "role": "assistant",
            "model": MODEL,
            "content": [{"type": "text", "text": "hello"}],
            "stop_reason": "end_turn",
            "stop_sequence": None,
            "usage": {"input_tokens": 9, "output_tokens": 3},
        }
    if path.endswith("/responses"):
        return {
            "id": "resp-1",
            "object": "response",
            "created_at": 1,
            "model": MODEL,
            "status": "completed",
            "output": [],
            "usage": {
                "input_tokens": 9,
                "output_tokens": 3,
                "total_tokens": 12,
            },
        }
    return {
        "id": "gen-1",
        "model": MODEL,
        "object": "chat.completion",
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": "hello"},
                "finish_reason": "stop",
            }
        ],
        "usage": {
            "prompt_tokens": 9,
            "completion_tokens": 3,
            "total_tokens": 12,
        },
    }


class StandIn:
    """A stand-in upstream that records every request and answers each format."""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.bodies: list[dict[str, Any]] = []
        self.respond: Callable[[httpx.Request], httpx.Response] | None = None

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        try:
            self.bodies.append(json.loads(request.content))
        except ValueError:
            self.bodies.append({})
        if self.respond is not None:
            return self.respond(request)
        return httpx.Response(200, json=reply_for(request.url.path))


class Client:
    """The running FastAPI app, its database, and the stand-in upstream it calls."""

    def __init__(
        self,
        app: Any,
        client: httpx.AsyncClient,
        pool: db.Database,
        upstream: StandIn,
        workspace: str,
    ) -> None:
        self.app = app
        self.client = client
        self.pool = pool
        self.upstream = upstream
        self.workspace = workspace

    async def connect(
        self,
        provider: str,
        key: str,
        *,
        label: str = "",
        auto_switch: bool = True,
        offers: list[Offer] | None = None,
    ) -> Connection:
        made: Connection = await self.app.state.connections.create(
            self.workspace, provider, label, key, None, auto_switch=auto_switch
        )
        if offers:
            await self.store_offers(provider, offers)
        return made

    async def store_offers(self, provider: str, offers: list[Offer]) -> None:
        store = self.app.state.offers
        await store.ensure([provider])
        now = datetime.now(UTC)
        token = uuid.uuid4()
        claimed = await store.claim(provider, token, now, now + timedelta(seconds=30))
        assert claimed
        result = await store.apply_reading(provider, token, now, offers)
        assert result.ok, result

    async def plan(
        self,
        connection_id: uuid.UUID,
        *,
        provider: str = "opencode-go",
        state: PlanState = PlanState.OK,
        remaining: Decimal | None = Decimal(50),
        renews_at: datetime | None = None,
    ) -> None:
        windows: tuple[PlanWindow, ...] = ()
        if remaining is not None or renews_at is not None:
            windows = (
                PlanWindow(
                    name="monthly",
                    remaining=remaining,
                    limit=Decimal(100) if remaining is not None else None,
                    renews_at=renews_at,
                    status="rate-limited" if state is not PlanState.OK else "ok",
                ),
            )
        await self.app.state.plan_usage.record(
            PlanSnapshot(
                connection_id=connection_id,
                provider=provider,
                windows=windows,
                observed_at=datetime.now(UTC),
                state=state,
                limit_reached=state is not PlanState.OK,
                renews_at=renews_at,
            )
        )


@asynccontextmanager
async def running_app(
    database_url: str,
    tmp_path: Path,
    *,
    pool_file: bool = True,
    env: dict[str, str] | None = None,
    catalog: Catalog | None = None,
) -> AsyncIterator[Client]:
    workspace = f"ws-{uuid.uuid4().hex[:8]}"
    values = {
        "HEIMDALL_DATABASE_URL": database_url,
        "HEIMDALL_API_KEY": API_KEY,
        "OPENROUTER_API_KEY": "stand-in",
        "HEIMDALL_WORKSPACE_ID": workspace,
        "HEIMDALL_CAP_USD": "100",
        "HEIMDALL_OFFER_INTERVAL_S": "0",
        "HEIMDALL_PROVIDER_URL": "https://stand-in/openrouter",
        "HEIMDALL_PROVIDER_TIMEOUT_S": "20",
        "HEIMDALL_CONNECTION_SECRET": SECRET,
        "HEIMDALL_REQUESTS_PER_MINUTE": "10000",
        "HEIMDALL_CONCURRENT_REQUESTS": "1000",
    }
    if pool_file:
        path = tmp_path / f"pool-{workspace}.json"
        path.write_text(json.dumps(POOL))
        values["HEIMDALL_POOL_FILE"] = str(path)
    values.update(env or {})
    if catalog is None:
        settings: Settings = load_settings(values)
    else:
        with patch.object(config_module, "load_catalog", return_value=catalog):
            settings = load_settings(values)
    app = app_module.create_app(settings)
    upstream = StandIn()
    async with app.router.lifespan_context(app):
        pool = app.state.ledger.pool
        service = app.state.connection_service

        async def local_route(workspace_id: str, choice: Any) -> Route:
            provider = BY_ID[choice.provider_id]
            secret = await app.state.connections.secret_for(workspace_id, choice.connection_id)
            return Route(
                connection_id=choice.connection_id,
                provider=provider.id,
                base_url=f"https://stand-in/{provider.id}",
                api_key=secret,
            )

        object.__setattr__(service, "_route", local_route)
        upstream_client = httpx.AsyncClient(transport=httpx.MockTransport(upstream.handler))
        calls = app.state.answers._calls
        original_client = calls._client
        calls._client = upstream_client
        original_provider_client = calls._provider._client
        calls._provider._client = upstream_client
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport,
            base_url="http://heimdall",
            headers={"Authorization": f"Bearer {API_KEY}"},
        ) as client:
            try:
                yield Client(app, client, pool, upstream, workspace)
            finally:
                calls._client = original_client
                calls._provider._client = original_provider_client
                await upstream_client.aclose()


@pytest.fixture
async def database_url() -> AsyncIterator[str]:
    async with new_database() as database:
        pool = await db.connect(database.url)
        try:
            await db.migrate(pool)
        finally:
            await pool.close()
        yield database.url


async def test_named_model_through_stored_connection_all_formats_with_calculated_cost(
    database_url: str, tmp_path: Path
) -> None:
    async with running_app(database_url, tmp_path) as world:
        connection = await world.connect(
            "openrouter", KEYS["openrouter"], label="OpenRouter", offers=[offer("openrouter")]
        )
        stored = await world.pool.fetchval(
            "SELECT credential FROM core.connections WHERE id = $1", connection.id
        )
        assert isinstance(stored, str)
        assert KEYS["openrouter"] not in stored
        assert (
            await world.app.state.connections.secret_for(world.workspace, connection.id)
            == KEYS["openrouter"]
        )
        for path, body in (
            (
                "/v1/chat/completions",
                {
                    "model": MODEL,
                    "max_tokens": 10,
                    "messages": [{"role": "user", "content": "hi"}],
                },
            ),
            (
                "/v1/messages",
                {
                    "model": MODEL,
                    "max_tokens": 10,
                    "messages": [{"role": "user", "content": "hi"}],
                },
            ),
            (
                "/v1/responses",
                {"model": MODEL, "max_output_tokens": 10, "input": "hi"},
            ),
        ):
            response = await world.client.post(path, json=body)
            assert response.status_code == 200, response.text
            request_id = response.headers["heimdall-request-id"]
            receipt = await world.client.get(f"/v1/requests/{request_id}")
            assert receipt.status_code == 200, receipt.text
            found = receipt.json()
            (attempt,) = found["attempts"]
            assert attempt["connection_id"] == str(connection.id)
            assert attempt["connection_provider"] == "openrouter"
            assert attempt["connection_reason"] == "cheapest_paid_by_use"
            assert attempt["connection_paid_by"] == "use"
            assert attempt["connection_fallback"] is False
            assert attempt["cost_source"] == "calculated"
            assert attempt["cost"] == "0.000015000"
            assert KEYS["openrouter"] not in response.text
            assert KEYS["openrouter"] not in receipt.text
        assert [r.url.path for r in world.upstream.requests] == [
            "/openrouter/chat/completions",
            "/openrouter/messages",
            "/openrouter/responses",
        ]
        rows = await world.pool.fetch(
            "SELECT connection_id, connection_provider, connection_reason,"
            " connection_paid_by, connection_fallback, cost_source, cost_nanos"
            " FROM core.attempts WHERE workspace_id = $1",
            world.workspace,
        )
        assert len(rows) == 3
        for row in rows:
            assert row["connection_id"] == connection.id
            assert row["connection_provider"] == "openrouter"
            assert row["connection_reason"] == "cheapest_paid_by_use"
            assert row["connection_paid_by"] == "use"
            assert row["connection_fallback"] is False
            assert row["cost_source"] == "calculated"
            assert row["cost_nanos"] == 15_000
        usage = await world.client.get("/v1/usage/history", params={"by": "connection"})
        assert usage.status_code == 200, usage.text
        shown_usage = usage.json()
        assert shown_usage["total"]["requests"] == 3
        assert shown_usage["total"]["cost"] == "0.000045000"
        assert shown_usage["total"]["fallback_requests"] == 0
        (group,) = shown_usage["groups"]
        assert group["id"] == str(connection.id)
        assert group["name"] == "OpenRouter"
        assert group["provider"] == "openrouter"
        assert group["reason"] == "cheapest_paid_by_use"
        assert group["paid_by"] == "use"
        assert group["fallback"] is False
        assert KEYS["openrouter"] not in usage.text


async def receipt_for(
    world: Client, response: httpx.Response
) -> tuple[dict[str, Any], httpx.Response]:
    assert response.status_code == 200, response.text
    request_id = response.headers["heimdall-request-id"]
    shown = await world.client.get(f"/v1/requests/{request_id}")
    assert shown.status_code == 200, shown.text
    return shown.json(), shown


async def test_every_provider_adapter_dispatches_through_the_app(
    database_url: str, tmp_path: Path
) -> None:
    async with running_app(database_url, tmp_path) as world:
        connected = {
            "openrouter": await world.connect(
                "openrouter", KEYS["openrouter"], label="OpenRouter", offers=[offer("openrouter")]
            ),
            "openai": await world.connect(
                "openai", KEYS["openai"], label="OpenAI", offers=[offer("openai")]
            ),
            "anthropic": await world.connect(
                "anthropic", KEYS["anthropic"], label="Anthropic", offers=[offer("anthropic")]
            ),
            "opencode-go": await world.connect(
                "opencode-go",
                KEYS["opencode-go"],
                label="OpenCode Go",
                offers=[offer("opencode-go")],
            ),
            "opencode-zen": await world.connect(
                "opencode-zen",
                "sk-opencode-zen-e2e-secret-0005",
                label="OpenCode Zen",
                offers=[offer("opencode-zen")],
            ),
            "google-ai-studio": await world.connect(
                "google-ai-studio",
                "sk-google-e2e-secret-0006",
                label="Google",
                offers=[offer("google-ai-studio")],
            ),
            "vercel": await world.connect(
                "vercel",
                "sk-vercel-e2e-secret-0007",
                label="Vercel",
                offers=[offer("vercel")],
            ),
        }
        cases = [
            ("openrouter", "/v1/chat/completions", "chat"),
            ("openai", "/v1/chat/completions", "chat"),
            ("anthropic", "/v1/messages", "messages"),
            ("opencode-go", "/v1/chat/completions", "chat"),
            ("opencode-zen", "/v1/chat/completions", "chat"),
            ("google-ai-studio", "/v1/chat/completions", "chat"),
            ("vercel", "/v1/responses", "responses"),
        ]
        for provider, path, fmt in cases:
            body: dict[str, Any]
            if fmt == "responses":
                body = {"model": MODEL, "max_output_tokens": 10, "input": "hi"}
            else:
                body = {
                    "model": MODEL,
                    "max_tokens": 10,
                    "messages": [{"role": "user", "content": "hi"}],
                }
            headers = {
                "Heimdall-Connection": str(connected[provider].id),
                "Authorization": f"Bearer {API_KEY}",
            }
            response = await world.client.post(path, json=body, headers=headers)
            found, shown = await receipt_for(world, response)
            (attempt,) = found["attempts"]
            assert attempt["connection_id"] == str(connected[provider].id)
            assert attempt["connection_provider"] == provider
            assert attempt["connection_reason"] == "named_connection"
            assert attempt["connection_paid_by"] == ("plan" if provider == "opencode-go" else "use")
            assert attempt["connection_fallback"] is False
            assert attempt["cost_source"] == "calculated"
            assert attempt["cost"] == "0.000015000"
            sent = world.upstream.requests[-1]
            assert sent.url.path.startswith(f"/{provider}/")
            key = connected[provider]
            secret = await world.app.state.connections.secret_for(world.workspace, key.id)
            assert secret not in response.text
            assert secret not in shown.text
            if provider == "anthropic":
                assert sent.headers["x-api-key"] == secret
                assert "authorization" not in sent.headers
            elif provider == "google-ai-studio":
                assert "x-goog-api-key" not in sent.headers
                assert sent.headers["authorization"] == f"Bearer {secret}"
            else:
                assert sent.headers["authorization"] == f"Bearer {secret}"
            if provider in {"opencode-go", "opencode-zen"}:
                assert sent.headers["x-opencode-session"].startswith("heimdall-")
            assert sent.headers.get("x-heimdall-connection") is None

        bad = await world.client.post(
            "/v1/chat/completions",
            json={
                "model": MODEL,
                "max_tokens": 10,
                "messages": [{"role": "user", "content": "hi"}],
            },
            headers={"Heimdall-Connection": "not-a-connection-id"},
        )
        assert bad.status_code == 400
        assert bad.json()["error"]["code"] == "INVALID_REQUEST"


async def test_legacy_zero_connections_keeps_the_environment_openrouter_path(
    database_url: str, tmp_path: Path
) -> None:
    async with running_app(database_url, tmp_path) as world:
        await world.store_offers("openrouter", [offer("openrouter")])
        for path, body in (
            (
                "/v1/chat/completions",
                {"model": MODEL, "max_tokens": 10, "messages": [{"role": "user", "content": "hi"}]},
            ),
            (
                "/v1/messages",
                {"model": MODEL, "max_tokens": 10, "messages": [{"role": "user", "content": "hi"}]},
            ),
            ("/v1/responses", {"model": MODEL, "max_output_tokens": 10, "input": "hi"}),
        ):
            response = await world.client.post(path, json=body)
            found, shown = await receipt_for(world, response)
            (attempt,) = found["attempts"]
            assert attempt["connection"] is None
            assert attempt["connection_id"] is None
            assert attempt["connection_fallback"] is False
            assert attempt["cost_source"] == "calculated"
            assert "stand-in" not in shown.text
            sent = world.upstream.requests[-1]
            assert sent.url.host == "stand-in"
            assert sent.url.path.startswith("/openrouter/")
            assert sent.headers["authorization"] == "Bearer stand-in"
        assert [r.url.path for r in world.upstream.requests] == [
            "/openrouter/chat/completions",
            "/openrouter/messages",
            "/openrouter/responses",
        ]
        assert len(world.upstream.requests) == 3
        named = await world.client.post(
            "/v1/chat/completions",
            json={
                "model": MODEL,
                "max_tokens": 10,
                "messages": [{"role": "user", "content": "hi"}],
            },
            headers={"Heimdall-Connection": str(uuid.uuid4())},
        )
        assert named.status_code == 403
        assert named.json()["error"]["code"] == "CONNECTION_NOT_ALLOWED"
        assert "named_connection_not_found" not in named.json()["error"]["message"]


async def test_plan_connection_then_exhausted_plan_falls_back_to_paid_and_usage_shows_it(
    database_url: str, tmp_path: Path
) -> None:
    async with running_app(database_url, tmp_path) as world:
        plan_connection = await world.connect(
            "opencode-go",
            KEYS["opencode-go"],
            label="Plan",
            offers=[offer("opencode-go", usd_in="1", usd_out="2")],
        )
        paid_connection = await world.connect(
            "openai",
            KEYS["openai"],
            label="Paid",
            offers=[offer("openai", usd_in="5", usd_out="10")],
        )
        renews = datetime.now(UTC) + timedelta(hours=2)
        await world.plan(
            plan_connection.id,
            provider="opencode-go",
            remaining=Decimal(50),
            renews_at=renews,
        )
        body = {
            "model": MODEL,
            "max_tokens": 10,
            "messages": [{"role": "user", "content": "hi"}],
        }
        first = await world.client.post("/v1/chat/completions", json=body)
        found, shown = await receipt_for(world, first)
        (attempt,) = found["attempts"]
        assert attempt["connection_id"] == str(plan_connection.id)
        assert attempt["connection_provider"] == "opencode-go"
        assert attempt["connection_reason"] == "plan_renews_soonest"
        assert attempt["connection_paid_by"] == "plan"
        assert attempt["connection_fallback"] is False
        assert attempt["cost_source"] == "calculated"
        assert attempt["cost"] == "0.000015000"
        assert attempt["why"] and "renews soonest" in attempt["why"].lower()
        assert attempt["fallback_why"] is None
        assert KEYS["opencode-go"] not in shown.text

        await world.plan(
            plan_connection.id,
            provider="opencode-go",
            state=PlanState.EXHAUSTED,
            remaining=Decimal(0),
            renews_at=renews,
        )
        second = await world.client.post("/v1/chat/completions", json=body)
        fallback_found, fallback_shown = await receipt_for(world, second)
        (fallback_attempt,) = fallback_found["attempts"]
        assert fallback_attempt["connection_id"] == str(paid_connection.id)
        assert fallback_attempt["connection_provider"] == "openai"
        assert fallback_attempt["connection_reason"] == "cheapest_paid_by_use"
        assert fallback_attempt["connection_paid_by"] == "use"
        assert fallback_attempt["connection_fallback"] is True
        assert fallback_attempt["cost_source"] == "calculated"
        assert fallback_attempt["cost"] == "0.000075000"
        assert fallback_attempt["fallback_why"] is not None
        assert "plan ran out" in fallback_attempt["fallback_why"].lower()
        assert KEYS["openai"] not in fallback_shown.text
        assert [r.url.path for r in world.upstream.requests] == [
            "/opencode-go/chat/completions",
            "/openai/chat/completions",
        ]

        usage = await world.client.get("/v1/usage/history", params={"by": "connection"})
        assert usage.status_code == 200, usage.text
        data = usage.json()
        assert data["total"]["requests"] == 2
        assert data["total"]["fallback_requests"] == 1
        assert data["total"]["fallback_cost"] == "0.000075000"
        groups = {group["id"]: group for group in data["groups"]}
        assert set(groups) == {str(plan_connection.id), str(paid_connection.id)}
        assert groups[str(plan_connection.id)]["paid_by"] == "plan"
        assert groups[str(plan_connection.id)]["fallback_requests"] == 0
        paid_group = groups[str(paid_connection.id)]
        assert paid_group["name"] == "Paid"
        assert paid_group["provider"] == "openai"
        assert paid_group["reason"] == "cheapest_paid_by_use"
        assert paid_group["paid_by"] == "use"
        assert paid_group["fallback"] is True
        assert paid_group["fallback_requests"] == 1
        assert paid_group["fallback_cost"] == "0.000075000"
        assert "plan ran out" in paid_group["fallback_why"].lower()
        assert KEYS["openai"] not in usage.text
        assert KEYS["opencode-go"] not in usage.text


async def test_auto_switch_off_blocks_until_named_and_no_eligible_connection_is_clear(
    database_url: str, tmp_path: Path
) -> None:
    async with running_app(database_url, tmp_path) as world:
        paid = await world.connect(
            "openai",
            KEYS["openai"],
            label="Paid",
            auto_switch=False,
            offers=[offer("openai")],
        )
        body = {
            "model": MODEL,
            "max_tokens": 10,
            "messages": [{"role": "user", "content": "hi"}],
        }
        blocked = await world.client.post("/v1/chat/completions", json=body)
        assert blocked.status_code == 503
        error = blocked.json()["error"]
        assert error["code"] == "NO_SUITABLE_CONNECTION"
        assert "auto_switch_off" in error["message"]
        assert KEYS["openai"] not in blocked.text
        assert world.upstream.requests == []

        named = await world.client.post(
            "/v1/chat/completions", json=body, headers={"Heimdall-Connection": str(paid.id)}
        )
        found, _ = await receipt_for(world, named)
        assert found["attempts"][0]["connection_reason"] == "named_connection"
        assert found["attempts"][0]["connection_paid_by"] == "use"

        # The provider only serves chat; a Messages request is refused clearly, never sent.
        before = len(world.upstream.requests)
        messages = await world.client.post(
            "/v1/messages",
            json={
                "model": MODEL,
                "max_tokens": 10,
                "messages": [{"role": "user", "content": "hi"}],
            },
        )
        assert messages.status_code == 503
        assert messages.json()["error"]["code"] == "NO_SUITABLE_CONNECTION"
        assert "format_not_supported" in messages.json()["error"]["message"]
        assert len(world.upstream.requests) == before


async def test_sticky_conversation_connection_persists_and_is_shared_with_named_model(
    database_url: str, tmp_path: Path
) -> None:
    async with running_app(database_url, tmp_path) as world:
        plan_connection = await world.connect(
            "opencode-go",
            KEYS["opencode-go"],
            label="Plan",
            offers=[offer("opencode-go")],
        )
        paid_connection = await world.connect(
            "openai", KEYS["openai"], label="Paid", offers=[offer("openai")]
        )
        await world.plan(
            plan_connection.id,
            provider="opencode-go",
            remaining=Decimal(50),
            renews_at=datetime.now(UTC) + timedelta(hours=2),
        )
        body = {
            "model": "auto",
            "max_tokens": 10,
            "messages": [{"role": "user", "content": "hi"}],
        }
        sticky_headers = {"Heimdall-Session": "sticky-conversation-1"}
        first = await world.client.post(
            "/v1/chat/completions",
            json=body,
            headers={**sticky_headers, "Heimdall-Connection": str(paid_connection.id)},
        )
        first_found, _ = await receipt_for(world, first)
        assert first_found["attempts"][0]["connection_id"] == str(paid_connection.id)
        assert first_found["attempts"][0]["connection_reason"] == "named_connection"

        # Mid tool loop, so the remembered paid connection is kept though a plan could serve.
        next_messages = TOOL_TURN
        second = await world.client.post(
            "/v1/chat/completions",
            json={**body, "messages": next_messages},
            headers=sticky_headers,
        )
        second_found, _ = await receipt_for(world, second)
        attempt = second_found["attempts"][0]
        assert attempt["connection_id"] == str(paid_connection.id)
        assert attempt["connection_reason"] == "same_conversation"
        assert attempt["connection_paid_by"] == "use"
        assert world.upstream.requests[-1].url.path == "/openai/chat/completions"

        # Named model requests share the connection memory but never write an auto model pin.
        named_body = {**body, "model": MODEL}
        named_headers = {"Heimdall-Session": "named-model-conversation-1"}
        named_first = await world.client.post(
            "/v1/chat/completions",
            json=named_body,
            headers={**named_headers, "Heimdall-Connection": str(paid_connection.id)},
        )
        named_first_found, _ = await receipt_for(world, named_first)
        assert named_first_found["attempts"][0]["connection_id"] == str(paid_connection.id)
        saved = await world.pool.fetchval(
            "SELECT count(*) FROM core.sessions WHERE workspace_id = $1",
            world.workspace,
        )
        assert saved == 1  # only the auto conversation above was saved
        named_second = await world.client.post(
            "/v1/chat/completions",
            json={**named_body, "messages": next_messages},
            headers=named_headers,
        )
        named_second_found, _ = await receipt_for(world, named_second)
        assert named_second_found["attempts"][0]["connection_id"] == str(paid_connection.id)
        assert named_second_found["attempts"][0]["connection_reason"] == "same_conversation"


async def test_same_model_failover_only_before_bytes_and_when_certainly_unbilled(
    database_url: str, tmp_path: Path
) -> None:
    async with running_app(database_url, tmp_path) as world:
        plan_connection = await world.connect(
            "opencode-go",
            KEYS["opencode-go"],
            label="Plan",
            offers=[offer("opencode-go", usd_in="1", usd_out="2")],
        )
        paid_connection = await world.connect(
            "openai",
            KEYS["openai"],
            label="Paid",
            offers=[offer("openai", usd_in="5", usd_out="10")],
        )
        await world.plan(
            plan_connection.id,
            provider="opencode-go",
            remaining=Decimal(50),
            renews_at=datetime.now(UTC) + timedelta(hours=2),
        )
        body = {
            "model": MODEL,
            "max_tokens": 10,
            "messages": [{"role": "user", "content": "hi"}],
        }

        def refuse_first(request: httpx.Request) -> httpx.Response:
            if request.url.path.startswith("/opencode-go/"):
                return httpx.Response(402, json={"error": {"message": "plan limit"}})
            return httpx.Response(200, json=reply_for(request.url.path))

        world.upstream.respond = refuse_first
        response = await world.client.post("/v1/chat/completions", json=body)
        found, _ = await receipt_for(world, response)
        attempts = {
            a["connection_id"]: (
                a["state"],
                a["connection_provider"],
                a["connection_paid_by"],
                a["connection_fallback"],
                a["cost"],
            )
            for a in found["attempts"]
        }
        assert attempts == {
            str(plan_connection.id): (
                "released",
                "opencode-go",
                "plan",
                False,
                "0.000000000",
            ),
            str(paid_connection.id): ("settled", "openai", "use", True, "0.000075000"),
        }
        assert [r.url.path for r in world.upstream.requests] == [
            "/opencode-go/chat/completions",
            "/openai/chat/completions",
        ]

        # The 402 above excluded the plan until its next check. Restore a healthy plan
        # snapshot (as a successful usage refresh would) so the next request starts there.
        await world.plan(
            plan_connection.id,
            provider="opencode-go",
            remaining=Decimal(50),
            renews_at=datetime.now(UTC) + timedelta(hours=2),
        )
        # An uncertain 5xx must not move the request to another connection.
        world.upstream.requests.clear()

        def uncertain(request: httpx.Request) -> httpx.Response:
            if request.url.path.startswith("/opencode-go/"):
                return httpx.Response(500, json={"error": {"message": "boom"}})
            return httpx.Response(200, json=reply_for(request.url.path))

        world.upstream.respond = uncertain
        failed = await world.client.post("/v1/chat/completions", json=body)
        assert failed.status_code == 502
        assert failed.json()["error"]["code"] == "PROVIDER_FAILED"
        assert [r.url.path for r in world.upstream.requests] == ["/opencode-go/chat/completions"]
        (row,) = await world.pool.fetch(
            "SELECT connection_id, state FROM core.attempts ORDER BY created_at DESC LIMIT 1"
        )
        assert (row["connection_id"], row["state"]) == (plan_connection.id, "unknown")


async def test_named_connection_unknown_or_disabled_is_refused_without_fallback(
    database_url: str, tmp_path: Path
) -> None:
    async with running_app(database_url, tmp_path) as world:
        openai = await world.connect(
            "openai",
            KEYS["openai"],
            label="OpenAI",
            offers=[offer("openai", usd_in="1", usd_out="2")],
        )
        zen = await world.connect(
            "opencode-zen",
            "sk-opencode-zen-e2e-secret-0005",
            label="Zen",
            offers=[offer("opencode-zen", usd_in="5", usd_out="10")],
        )
        before = len(world.upstream.requests)
        unknown = await world.client.post(
            "/v1/chat/completions",
            json=chat_body(),
            headers={"Heimdall-Connection": str(uuid.uuid4())},
        )
        assert (unknown.status_code, unknown.json()["error"]["code"]) == (
            403,
            "CONNECTION_NOT_ALLOWED",
        )
        assert "openai" not in unknown.json()["error"]["message"].lower()
        assert len(world.upstream.requests) == before

        await world.app.state.connections.update(world.workspace, openai.id, enabled=False)
        disabled = await world.client.post(
            "/v1/chat/completions",
            json=chat_body(),
            headers={"Heimdall-Connection": str(openai.id)},
        )
        assert (disabled.status_code, disabled.json()["error"]["code"]) == (
            503,
            "NO_SUITABLE_CONNECTION",
        )
        assert "disabled" in disabled.json()["error"]["message"]
        assert len(world.upstream.requests) == before

        automatic = await world.client.post("/v1/chat/completions", json=chat_body())
        found, _ = await receipt_for(world, automatic)
        assert found["attempts"][0]["connection_id"] == str(zen.id)


async def test_named_connection_failover_tries_next_eligible_connection(
    database_url: str, tmp_path: Path
) -> None:
    async with running_app(database_url, tmp_path) as world:
        openai = await world.connect(
            "openai",
            KEYS["openai"],
            label="OpenAI",
            offers=[offer("openai", usd_in="1", usd_out="2")],
        )
        zen = await world.connect(
            "opencode-zen",
            "sk-opencode-zen-e2e-secret-0005",
            label="Zen",
            offers=[offer("opencode-zen", usd_in="5", usd_out="10")],
        )

        def respond(request: httpx.Request) -> httpx.Response:
            if request.url.path.startswith("/openai/"):
                return httpx.Response(429, json={"error": {"message": "busy"}})
            return httpx.Response(200, json=reply_for(request.url.path))

        world.upstream.respond = respond
        reply = await world.client.post(
            "/v1/chat/completions",
            json=chat_body(),
            headers={"Heimdall-Connection": str(openai.id)},
        )
        found, _ = await receipt_for(world, reply)
        attempts = {
            attempt["connection_id"]: (attempt["state"], attempt["connection_provider"])
            for attempt in found["attempts"]
        }
        assert attempts == {
            str(openai.id): ("released", "openai"),
            str(zen.id): ("settled", "opencode-zen"),
        }
        assert [request.url.path for request in world.upstream.requests] == [
            "/openai/chat/completions",
            "/opencode-zen/chat/completions",
        ]

        world.upstream.respond = None
        world.upstream.requests.clear()
        after = await world.client.post("/v1/chat/completions", json=chat_body())
        after_found, _ = await receipt_for(world, after)
        assert after_found["attempts"][0]["connection_id"] == str(zen.id)
        assert world.upstream.requests[-1].url.path == "/opencode-zen/chat/completions"


async def test_live_offer_backed_ineligible_named_and_pinned_models_are_503(
    database_url: str, tmp_path: Path
) -> None:
    from .test_offer_catalog import make_card

    catalog = custom_catalog(make_card(MODEL, provider="test", input_price=1, output_price=2))
    async with running_app(database_url, tmp_path, pool_file=False, catalog=catalog) as world:
        conn = await world.connect(
            "openai",
            KEYS["openai"],
            label="OpenAI",
            offers=[offer("openai")],
        )
        await world.app.state.connections.update(world.workspace, conn.id, auto_switch=False)
        for model in ("auto", MODEL):
            reply = await world.client.post("/v1/chat/completions", json=chat_body(model))
            assert (reply.status_code, reply.json()["error"]["code"]) == (
                503,
                "NO_SUITABLE_CONNECTION",
            )
            assert "auto_switch_off" in reply.json()["error"]["message"]
            assert reply.json()["error"]["message"]
        assert world.upstream.requests == []

        named = await world.client.post(
            "/v1/chat/completions",
            json=chat_body(MODEL),
            headers={"Heimdall-Connection": str(conn.id)},
        )
        assert named.status_code == 200, named.text

        await world.app.state.connections.update(
            world.workspace, conn.id, enabled=False, auto_switch=True
        )
        from heimdall_api.preferences import Preferences

        await world.app.state.preferences.save(world.workspace, Preferences(pinned_model=MODEL))
        pinned = await world.client.post("/v1/chat/completions", json=chat_body("auto"))
        assert (pinned.status_code, pinned.json()["error"]["code"]) == (
            503,
            "NO_SUITABLE_CONNECTION",
        )
        assert "disabled" in pinned.json()["error"]["message"]
        disabled_named = await world.client.post(
            "/v1/chat/completions",
            json=chat_body(MODEL),
            headers={"Heimdall-Connection": str(conn.id)},
        )
        assert (disabled_named.status_code, disabled_named.json()["error"]["code"]) == (
            503,
            "NO_SUITABLE_CONNECTION",
        )
        assert "disabled" in disabled_named.json()["error"]["message"]


async def test_live_offer_backed_skips_unusable_plan_offer_for_auto_and_named(
    database_url: str, tmp_path: Path
) -> None:
    from .test_offer_catalog import make_card

    catalog = custom_catalog(make_card(MODEL, provider="test", input_price=1, output_price=2))
    async with running_app(database_url, tmp_path, pool_file=False, catalog=catalog) as world:
        plan_bad = offer("opencode-go", model=MODEL, maker="test").model_copy(update={"prices": ()})
        plan_connection = await world.connect(
            "opencode-go",
            KEYS["opencode-go"],
            label="Plan",
            offers=[plan_bad],
        )
        paid = await world.connect(
            "openai",
            KEYS["openai"],
            label="Paid",
            offers=[offer("openai", model=MODEL, maker="test", usd_in="5", usd_out="10")],
        )
        for model in ("auto", MODEL):
            reply = await world.client.post("/v1/chat/completions", json=chat_body(model))
            found, _ = await receipt_for(world, reply)
            (attempt,) = found["attempts"]
            assert attempt["connection_id"] == str(paid.id)
            assert attempt["connection_provider"] == "openai"
        blocked = await world.client.post(
            "/v1/chat/completions",
            json=chat_body(MODEL),
            headers={"Heimdall-Connection": str(plan_connection.id)},
        )
        assert (blocked.status_code, blocked.json()["error"]["code"]) == (
            503,
            "NO_SUITABLE_CONNECTION",
        )


@pytest.mark.parametrize(
    "status, rests",
    [
        (None, True),
        (401, True),
        (403, True),
        (404, True),
        (429, True),
        (502, True),
        (503, True),
        (504, True),
        (529, True),
        (400, False),
        (413, False),
        (422, False),
    ],
)
async def test_refusal_cools_connection_for_the_next_request(
    status: int | None,
    rests: bool,
    database_url: str,
    tmp_path: Path,
) -> None:
    async with running_app(database_url, tmp_path) as world:
        await world.connect(
            "openai",
            KEYS["openai"],
            label="First",
            offers=[offer("openai", usd_in="0.1", usd_out="0.2")],
        )
        await world.connect(
            "opencode-zen",
            "sk-opencode-zen-e2e-secret-0005",
            label="Second",
            offers=[offer("opencode-zen", usd_in="5", usd_out="10")],
        )

        def respond(request: httpx.Request) -> httpx.Response:
            if request.url.path.startswith("/openai/"):
                if status is None:
                    raise httpx.ConnectError("unreachable")
                return httpx.Response(status, json={"error": {"message": "refused"}})
            return httpx.Response(200, json=reply_for(request.url.path))

        world.upstream.respond = respond
        first = await world.client.post("/v1/chat/completions", json=chat_body())
        if status in (502, 504, 529):
            assert first.status_code == 502, first.text
        else:
            assert first.status_code == 200, first.text

        world.upstream.respond = None
        world.upstream.requests.clear()
        second = await world.client.post("/v1/chat/completions", json=chat_body())
        assert second.status_code == 200, second.text
        if rests:
            assert world.upstream.requests[-1].url.path == "/opencode-zen/chat/completions"
        else:
            assert world.upstream.requests[-1].url.path == "/openai/chat/completions"


async def test_cross_workspace_connections_are_never_used(
    database_url: str, tmp_path: Path
) -> None:
    async with running_app(database_url, tmp_path) as world:
        other_workspace = f"ws-other-{uuid.uuid4().hex[:8]}"
        await world.pool.execute(
            "INSERT INTO core.workspaces (id, cap_nanos) VALUES ($1, $2)",
            other_workspace,
            1_000_000_000_000,
        )
        theirs = await world.app.state.connections.create(
            other_workspace, "openai", "Theirs", KEYS["openai"], None
        )
        await world.store_offers("openai", [offer("openai")])
        body = {
            "model": MODEL,
            "max_tokens": 10,
            "messages": [{"role": "user", "content": "hi"}],
        }
        # This workspace has no connections, so it must use its legacy env path, not theirs.
        legacy = await world.client.post("/v1/chat/completions", json=body)
        found, _ = await receipt_for(world, legacy)
        assert found["attempts"][0]["connection_id"] is None
        assert world.upstream.requests[-1].url.path == "/openrouter/chat/completions"
        assert world.upstream.requests[-1].headers["authorization"] == "Bearer stand-in"
        # Naming another workspace's connection is not found, and never sends anything.
        before = len(world.upstream.requests)
        named = await world.client.post(
            "/v1/chat/completions", json=body, headers={"Heimdall-Connection": str(theirs.id)}
        )
        assert named.status_code == 403
        assert named.json()["error"]["code"] == "CONNECTION_NOT_ALLOWED"
        assert "named_connection_not_found" not in named.json()["error"]["message"]
        assert KEYS["openai"] not in named.text
        assert len(world.upstream.requests) == before


def custom_catalog(
    *cards: dict[str, Any],
) -> Catalog:
    from heimdall_api.catalog import make_model
    from heimdall_api.ranking import Ranker

    today = datetime.now(UTC).date()
    return Catalog(
        version="test-scorecard",
        cards=tuple(cards),
        models={card["model_id"]: make_model(card, today) for card in cards},
        ranker=Ranker([], {}),
        tasks={},
        replaced={},
        known=frozenset(card["model_id"] for card in cards),
    )


def card(model_id: str, *, input_price: int, output_price: int) -> dict[str, Any]:
    from .test_offer_catalog import make_card

    return make_card(model_id, provider="maker", input_price=input_price, output_price=output_price)


async def test_auto_model_choice_uses_the_best_stored_offer_cost(
    database_url: str, tmp_path: Path
) -> None:
    catalog = custom_catalog(
        card("maker/a", input_price=1, output_price=2),
        card("maker/b", input_price=100, output_price=200),
    )
    async with running_app(database_url, tmp_path, pool_file=False, catalog=catalog) as world:
        await world.connect(
            "openrouter",
            KEYS["openrouter"],
            label="OpenRouter",
            offers=[
                offer("openrouter", model="maker/a", maker="maker", usd_in="100", usd_out="200"),
                offer("openrouter", model="maker/b", maker="maker", usd_in="0.01", usd_out="0.02"),
            ],
        )
        response = await world.client.post(
            "/v1/chat/completions",
            json={
                "model": "auto",
                "max_tokens": 10,
                "messages": [{"role": "user", "content": "hi"}],
            },
        )
        found, shown = await receipt_for(world, response)
        assert found["decision"]["model"] == "maker/b"
        (attempt,) = found["attempts"]
        assert attempt["model"] == "maker/b"
        assert attempt["connection_provider"] == "openrouter"
        assert attempt["cost_source"] == "calculated"
        assert attempt["cost"] == "0.000000150"
        assert world.upstream.bodies[-1]["model"] == "maker/b"
        assert KEYS["openrouter"] not in shown.text


async def test_stored_offer_resolves_only_by_proven_card_identity(
    database_url: str, tmp_path: Path
) -> None:
    catalog = custom_catalog(card("maker/card", input_price=1, output_price=2))
    async with running_app(database_url, tmp_path, pool_file=False, catalog=catalog) as world:
        await world.connect(
            "openai",
            KEYS["openai"],
            label="OpenAI",
            offers=[
                offer("openai", model="maker/card:free", maker="maker", usd_in="0.01"),
            ],
        )
        # The lookalike carries the canonical id but is a free variant: no card match.
        response = await world.client.post(
            "/v1/chat/completions",
            json={
                "model": "maker/card",
                "max_tokens": 10,
                "messages": [{"role": "user", "content": "hi"}],
            },
        )
        assert response.status_code == 503
        error = response.json()["error"]
        assert error["code"] == "NO_SUITABLE_CONNECTION"
        assert world.upstream.requests == []
        assert KEYS["openai"] not in response.text


CHAT_STREAM = (
    b'data: {"id":"chat-1","object":"chat.completion.chunk","created":1,"model":"test/model",'
    b'"choices":[{"index":0,"delta":{"role":"assistant","content":"hello"},'
    b'"finish_reason":null}]}\n\n'
    b'data: {"id":"chat-1","object":"chat.completion.chunk","created":1,"model":"test/model",'
    b'"choices":[{"index":0,"delta":{},"finish_reason":"stop"}],'
    b'"usage":{"prompt_tokens":9,"completion_tokens":3,"total_tokens":12}}\n\n'
    b"data: [DONE]\n\n"
)


class CutStream(httpx.AsyncByteStream):
    async def __aiter__(self) -> AsyncIterator[bytes]:
        yield (
            b'data: {"id":"chat-1","object":"chat.completion.chunk","created":1,'
            b'"model":"test/model","choices":[{"index":0,"delta":{"role":"assistant",'
            b'"content":"hello"},"finish_reason":null}]}\n\n'
        )
        raise httpx.ReadError("cut")

    async def aclose(self) -> None:
        return None


class StreamBody(httpx.AsyncByteStream):
    def __init__(self, content: bytes) -> None:
        self._content = content

    async def __aiter__(self) -> AsyncIterator[bytes]:
        yield self._content

    async def aclose(self) -> None:
        return None


async def test_streaming_connection_settles_calculated_cost(
    database_url: str, tmp_path: Path
) -> None:
    async with running_app(database_url, tmp_path) as world:
        await world.connect(
            "openrouter", KEYS["openrouter"], label="OpenRouter", offers=[offer("openrouter")]
        )
        world.upstream.respond = lambda request: httpx.Response(200, stream=StreamBody(CHAT_STREAM))
        response = await world.client.post(
            "/v1/chat/completions",
            json={
                "model": MODEL,
                "max_tokens": 10,
                "stream": True,
                "messages": [{"role": "user", "content": "hi"}],
            },
        )
        assert response.status_code == 200, response.text
        assert response.headers["cache-control"] == "no-store"
        assert response.headers["x-accel-buffering"] == "no"
        assert b"hello" in response.content
        found, shown = await receipt_for(world, response)
        (attempt,) = found["attempts"]
        assert attempt["state"] == "settled"
        assert attempt["connection_provider"] == "openrouter"
        assert attempt["connection_reason"] == "cheapest_paid_by_use"
        assert attempt["cost_source"] == "calculated"
        assert attempt["cost"] == "0.000015000"
        assert KEYS["openrouter"] not in shown.text


async def test_answer_bytes_arrived_does_not_fail_over_connections(
    database_url: str, tmp_path: Path
) -> None:
    async with running_app(database_url, tmp_path) as world:
        plan_connection = await world.connect(
            "opencode-go",
            KEYS["opencode-go"],
            label="Plan",
            offers=[offer("opencode-go")],
        )
        paid_connection = await world.connect(
            "openai", KEYS["openai"], label="Paid", offers=[offer("openai")]
        )
        await world.plan(
            plan_connection.id,
            provider="opencode-go",
            remaining=Decimal(50),
            renews_at=datetime.now(UTC) + timedelta(hours=2),
        )

        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path.startswith("/opencode-go/"):
                return httpx.Response(200, stream=CutStream())
            return httpx.Response(200, json=reply_for(request.url.path))

        world.upstream.respond = handler
        response = await world.client.post(
            "/v1/chat/completions",
            json={
                "model": MODEL,
                "max_tokens": 10,
                "stream": True,
                "messages": [{"role": "user", "content": "hi"}],
            },
        )
        assert [r.url.path for r in world.upstream.requests] == ["/opencode-go/chat/completions"]
        request_id = response.headers["heimdall-request-id"]
        shown = await world.client.get(f"/v1/requests/{request_id}")
        assert shown.status_code == 200, shown.text
        (attempt,) = shown.json()["attempts"]
        assert attempt["connection_id"] == str(plan_connection.id)
        assert attempt["state"] == "unknown"
        assert attempt["connection_id"] != str(paid_connection.id)
        rows = await world.pool.fetch(
            "SELECT connection_id, written_by_request FROM core.session_connections"
            " WHERE workspace_id = $1",
            world.workspace,
        )
        assert [(row["connection_id"], row["written_by_request"]) for row in rows] == [
            (plan_connection.id, None)
        ]


async def test_pre_byte_stream_refusal_fails_over_and_records_plan_usage(
    database_url: str, tmp_path: Path
) -> None:
    async with running_app(database_url, tmp_path) as world:
        plan_connection = await world.connect(
            "opencode-go",
            KEYS["opencode-go"],
            label="Plan",
            offers=[offer("opencode-go", usd_in="1", usd_out="2")],
        )
        paid_connection = await world.connect(
            "openai",
            KEYS["openai"],
            label="Paid",
            offers=[offer("openai", usd_in="5", usd_out="10")],
        )
        await world.plan(
            plan_connection.id,
            provider="opencode-go",
            remaining=Decimal(50),
            renews_at=datetime.now(UTC) + timedelta(hours=2),
        )

        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path.startswith("/opencode-go/"):
                return httpx.Response(402, json={"error": {"message": "plan limit"}})
            return httpx.Response(200, stream=StreamBody(CHAT_STREAM))

        world.upstream.respond = handler
        body = {
            "model": MODEL,
            "max_tokens": 10,
            "stream": True,
            "messages": [{"role": "user", "content": "hi"}],
        }
        first = await world.client.post("/v1/chat/completions", json=body)
        assert first.status_code == 200, first.text
        assert b"hello" in first.content
        found, _ = await receipt_for(world, first)
        assert [a["connection_provider"] for a in found["attempts"]] == [
            "opencode-go",
            "openai",
        ]
        assert found["attempts"][1]["connection_fallback"] is True
        assert found["attempts"][1]["cost"] == "0.000075000"

        # The refusal was observed and stored as plan usage.
        stored = await world.pool.fetchrow(
            "SELECT state, limit_reached FROM core.plan_usage WHERE connection_id = $1",
            plan_connection.id,
        )
        assert stored is not None
        assert stored["limit_reached"] is True
        # An exhausted snapshot with a known renewal keeps the next request off the plan.
        await world.plan(
            plan_connection.id,
            provider="opencode-go",
            state=PlanState.EXHAUSTED,
            remaining=Decimal(0),
            renews_at=datetime.now(UTC) + timedelta(hours=1),
        )
        world.upstream.requests.clear()
        world.upstream.respond = handler
        second = await world.client.post("/v1/chat/completions", json=body)
        assert second.status_code == 200, second.text
        assert [r.url.path for r in world.upstream.requests] == ["/openai/chat/completions"]
        second_found, _ = await receipt_for(world, second)
        (attempt,) = second_found["attempts"]
        assert attempt["connection_id"] == str(paid_connection.id)
        assert attempt["connection_fallback"] is True


async def test_successful_call_clears_error_based_unknown_limit(
    database_url: str, tmp_path: Path
) -> None:
    async with running_app(database_url, tmp_path) as world:
        made = await world.connect(
            "openai",
            KEYS["openai"],
            label="OpenAI",
            offers=[offer("openai")],
        )
        now = datetime.now(UTC)
        await world.app.state.plan_usage.record(
            PlanSnapshot(
                connection_id=made.id,
                provider="openai",
                observed_at=now - timedelta(seconds=1),
                source="error",
                state=PlanState.UNKNOWN,
                limit_reached=True,
                renews_at=None,
                next_check_at=now - timedelta(seconds=1),
                attempts=1,
                code="insufficient_quota",
                kind="quota",
            )
        )
        response = await world.client.post(
            "/v1/chat/completions",
            json={
                "model": MODEL,
                "max_tokens": 10,
                "messages": [{"role": "user", "content": "hi"}],
            },
        )
        assert response.status_code == 200, response.text
        stored = await world.pool.fetchrow(
            "SELECT state, limit_reached, attempts, renews_at, error, detail, code, kind"
            " FROM core.plan_usage WHERE connection_id = $1",
            made.id,
        )
        assert stored is not None
        assert (stored["state"], stored["limit_reached"], stored["attempts"]) == ("ok", False, 0)
        assert stored["renews_at"] is None
        assert stored["error"] is None
        assert stored["detail"] is None
        assert stored["code"] is None
        assert stored["kind"] is None


async def test_messages_failover_across_adapters_sends_the_next_offers_model_name(
    database_url: str, tmp_path: Path
) -> None:
    async with running_app(database_url, tmp_path) as world:
        await world.connect(
            "openrouter",
            KEYS["openrouter"],
            label="OpenRouter",
            offers=[offer("openrouter", usd_in="1", usd_out="2")],
        )
        await world.connect(
            "anthropic",
            KEYS["anthropic"],
            label="Anthropic",
            offers=[offer("anthropic", model="model", usd_in="3", usd_out="4")],
        )

        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path.startswith("/openrouter/"):
                return httpx.Response(429, json={"error": {"message": "busy"}})
            return httpx.Response(200, json=reply_for(request.url.path))

        world.upstream.respond = handler
        response = await world.client.post(
            "/v1/messages",
            json={
                "model": MODEL,
                "max_tokens": 10,
                "messages": [{"role": "user", "content": "hi"}],
            },
        )
        found, shown = await receipt_for(world, response)
        assert [r.url.path for r in world.upstream.requests] == [
            "/openrouter/messages",
            "/anthropic/messages",
        ]
        assert world.upstream.bodies[0]["model"] == MODEL
        assert world.upstream.bodies[1]["model"] == "model"
        assert world.upstream.requests[1].headers["x-api-key"] == KEYS["anthropic"]
        attempts = [
            (a["connection_provider"], a["state"], a["connection_paid_by"], a["cost"])
            for a in found["attempts"]
        ]
        assert attempts == [
            ("openrouter", "released", "use", "0.000000000"),
            ("anthropic", "settled", "use", "0.000039000"),
        ]
        assert KEYS["openrouter"] not in shown.text
        assert KEYS["anthropic"] not in shown.text


def test_plan_states_clears_remaining_after_renewal() -> None:
    from heimdall_api.connection_service import plan_states

    now = datetime(2026, 12, 25, 12, 0, tzinfo=UTC)
    connection_id = uuid.uuid4()
    snapshot = PlanSnapshot(
        connection_id=connection_id,
        provider="opencode-go",
        windows=(
            PlanWindow(
                name="monthly",
                remaining=Decimal(0),
                limit=Decimal(100),
                renews_at=now - timedelta(minutes=1),
                status="rate-limited",
            ),
        ),
        observed_at=now - timedelta(minutes=2),
        state=PlanState.EXHAUSTED,
        limit_reached=True,
        renews_at=now - timedelta(minutes=1),
    )
    states = plan_states([snapshot], now)
    assert states[connection_id].used_up is False
    assert states[connection_id].remaining == Decimal(100)
    assert states[connection_id].exhausted is False


async def test_exhausted_paid_connection_is_excluded(database_url: str, tmp_path: Path) -> None:
    async with running_app(database_url, tmp_path) as world:
        openrouter = await world.connect(
            "openrouter",
            KEYS["openrouter"],
            label="OpenRouter",
            offers=[offer("openrouter", usd_in="1", usd_out="2")],
        )
        openai = await world.connect(
            "openai",
            KEYS["openai"],
            label="OpenAI",
            offers=[offer("openai", usd_in="5", usd_out="10")],
        )
        await world.plan(
            openrouter.id,
            provider="openrouter",
            state=PlanState.EXHAUSTED,
            remaining=Decimal(0),
            renews_at=datetime.now(UTC) + timedelta(hours=1),
        )
        body = {
            "model": MODEL,
            "max_tokens": 10,
            "messages": [{"role": "user", "content": "hi"}],
        }
        response = await world.client.post("/v1/chat/completions", json=body)
        found, _ = await receipt_for(world, response)
        (attempt,) = found["attempts"]
        assert (attempt["connection_id"], attempt["connection_provider"]) == (
            str(openai.id),
            "openai",
        )
        assert attempt["cost"] == "0.000075000"
        assert [r.url.path for r in world.upstream.requests] == ["/openai/chat/completions"]

        await world.app.state.connections.update(world.workspace, openai.id, enabled=False)
        refused = await world.client.post("/v1/chat/completions", json=body)
        assert refused.status_code == 503
        error = refused.json()["error"]
        assert error["code"] == "NO_SUITABLE_CONNECTION"
        assert "connection_used_up" in error["message"]
        assert "no allowance left" in error["message"]
        assert len(world.upstream.requests) == 1


async def remembered_connections(world: Client) -> list[uuid.UUID | None]:
    rows = await world.pool.fetch(
        "SELECT connection_id FROM core.session_connections WHERE workspace_id = $1 ORDER BY key",
        world.workspace,
    )
    return [row["connection_id"] for row in rows]


def chat_body(model: str = MODEL, messages: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    return {
        "model": model,
        "max_tokens": 10,
        "messages": messages or [{"role": "user", "content": "hi"}],
    }


FOLLOW_UP = [
    {"role": "user", "content": "hi"},
    {"role": "assistant", "content": "hello"},
    {"role": "user", "content": "again"},
]


async def test_auto_success_saves_connection_and_failover_commits_the_final_connection(
    database_url: str, tmp_path: Path
) -> None:
    async with running_app(database_url, tmp_path) as world:
        plan_connection = await world.connect(
            "opencode-go",
            KEYS["opencode-go"],
            label="Plan",
            offers=[offer("opencode-go", usd_in="1", usd_out="2")],
        )
        paid_connection = await world.connect(
            "openai",
            KEYS["openai"],
            label="Paid",
            offers=[offer("openai", usd_in="5", usd_out="10")],
        )
        await world.plan(
            plan_connection.id,
            provider="opencode-go",
            remaining=Decimal(50),
            renews_at=datetime.now(UTC) + timedelta(hours=2),
        )
        headers = {"Heimdall-Session": "auto-failover-conversation"}
        first = await world.client.post(
            "/v1/chat/completions", json=chat_body("auto"), headers=headers
        )
        first_found, _ = await receipt_for(world, first)
        assert first_found["attempts"][0]["connection_id"] == str(plan_connection.id)
        assert await remembered_connections(world) == [plan_connection.id]

        def fail_plan(request: httpx.Request) -> httpx.Response:
            if request.url.path.startswith("/opencode-go/"):
                return httpx.Response(402, json={"error": {"message": "plan limit"}})
            return httpx.Response(200, json=reply_for(request.url.path))

        world.upstream.respond = fail_plan
        second = await world.client.post(
            "/v1/chat/completions",
            json=chat_body("auto", FOLLOW_UP),
            headers=headers,
        )
        found, _ = await receipt_for(world, second)
        assert [a["connection_provider"] for a in found["attempts"]] == [
            "opencode-go",
            "openai",
        ]
        assert [a["state"] for a in found["attempts"]] == ["released", "settled"]
        assert await remembered_connections(world) == [paid_connection.id]


@pytest.mark.parametrize("status", [429, 401, 503, 400, 413, 422])
async def test_prior_connection_is_cleared_when_all_attempts_fail_unbilled(
    status: int, database_url: str, tmp_path: Path
) -> None:
    async with running_app(database_url, tmp_path) as world:
        first = await world.connect(
            "openai", KEYS["openai"], label="First", offers=[offer("openai", usd_in="1")]
        )
        await world.connect(
            "openrouter",
            KEYS["openrouter"],
            label="Second",
            offers=[offer("openrouter", usd_in="5", usd_out="10")],
        )
        headers = {"Heimdall-Session": f"clear-on-failure-{status}"}
        seeded = await world.client.post(
            "/v1/chat/completions",
            json=chat_body(),
            headers={**headers, "Heimdall-Connection": str(first.id)},
        )
        assert seeded.status_code == 200, seeded.text
        assert await remembered_connections(world) == [first.id]

        def fail_all(request: httpx.Request) -> httpx.Response:
            if request.url.path.startswith("/openai/"):
                return httpx.Response(status, json={"error": {"message": "refused"}})
            return httpx.Response(400, json={"error": {"message": "bad request"}})

        world.upstream.respond = fail_all
        failed = await world.client.post(
            "/v1/chat/completions",
            json=chat_body(messages=FOLLOW_UP),
            headers=headers,
        )
        assert failed.status_code >= 400
        assert await remembered_connections(world) == []
        tried = {r.url.path.split("/")[1] for r in world.upstream.requests[-2:]}
        assert tried == {"openai", "openrouter"}


async def test_prior_connection_is_restored_when_named_header_and_other_tried_connection_fail(
    database_url: str, tmp_path: Path
) -> None:
    async with running_app(database_url, tmp_path) as world:
        prior = await world.connect(
            "openai", KEYS["openai"], label="Prior", offers=[offer("openai")]
        )
        first = await world.connect(
            "openrouter",
            KEYS["openrouter"],
            label="First",
            offers=[offer("openrouter", model="test/strong")],
        )
        await world.connect(
            "vercel",
            "sk-vercel-e2e-secret-0007",
            label="Second",
            offers=[offer("vercel", model="test/strong")],
        )
        headers = {"Heimdall-Session": "restore-untried-prior"}
        seeded = await world.client.post(
            "/v1/chat/completions",
            json=chat_body(),
            headers={**headers, "Heimdall-Connection": str(prior.id)},
        )
        assert seeded.status_code == 200, seeded.text
        assert await remembered_connections(world) == [prior.id]

        def fail_both(request: httpx.Request) -> httpx.Response:
            if request.url.path.startswith("/openrouter/"):
                return httpx.Response(400, json={"error": {"message": "bad request"}})
            return httpx.Response(503, json={"error": {"message": "unavailable"}})

        world.upstream.respond = fail_both
        failed = await world.client.post(
            "/v1/chat/completions",
            json=chat_body("test/strong", FOLLOW_UP),
            headers={**headers, "Heimdall-Connection": str(first.id)},
        )
        assert failed.status_code >= 400
        tried = {r.url.path.split("/")[1] for r in world.upstream.requests[-2:]}
        assert tried == {"openrouter", "vercel"}
        assert await remembered_connections(world) == [prior.id]


async def test_no_prior_failure_leaves_no_row_and_single_failure_clears_prior(
    database_url: str, tmp_path: Path
) -> None:
    async with running_app(database_url, tmp_path) as world:
        connection = await world.connect(
            "openai", KEYS["openai"], label="Only", offers=[offer("openai")]
        )
        headers = {"Heimdall-Session": "single-failure"}
        world.upstream.respond = lambda request: httpx.Response(
            400, json={"error": {"message": "bad request"}}
        )
        failed = await world.client.post("/v1/chat/completions", json=chat_body(), headers=headers)
        assert failed.status_code >= 400
        assert await remembered_connections(world) == []

        world.upstream.respond = None
        saved = await world.client.post("/v1/chat/completions", json=chat_body(), headers=headers)
        assert saved.status_code == 200, saved.text
        assert await remembered_connections(world) == [connection.id]

        world.upstream.respond = lambda request: httpx.Response(
            400, json={"error": {"message": "bad request"}}
        )
        failed_again = await world.client.post(
            "/v1/chat/completions", json=chat_body(messages=FOLLOW_UP), headers=headers
        )
        assert failed_again.status_code >= 400
        assert await remembered_connections(world) == []


async def test_uncertain_billing_retains_the_last_written_connection(
    database_url: str, tmp_path: Path
) -> None:
    async with running_app(database_url, tmp_path) as world:
        prior = await world.connect(
            "openai", KEYS["openai"], label="Prior", offers=[offer("openai")]
        )
        other = await world.connect(
            "vercel",
            "sk-vercel-e2e-secret-0007",
            label="Other",
            offers=[offer("vercel")],
        )
        headers = {"Heimdall-Session": "uncertain-billing"}
        seeded = await world.client.post(
            "/v1/chat/completions",
            json=chat_body(),
            headers={**headers, "Heimdall-Connection": str(prior.id)},
        )
        assert seeded.status_code == 200, seeded.text
        assert await remembered_connections(world) == [prior.id]

        world.upstream.respond = lambda request: httpx.Response(
            500, json={"error": {"message": "boom"}}
        )
        failed = await world.client.post(
            "/v1/chat/completions",
            json=chat_body(messages=FOLLOW_UP),
            headers={**headers, "Heimdall-Connection": str(other.id)},
        )
        assert failed.status_code == 502
        found, _ = await receipt_for(world, failed) if failed.status_code == 200 else (None, None)
        assert found is None
        rows = await world.pool.fetch(
            "SELECT connection_id, written_by_request FROM core.session_connections"
            " WHERE workspace_id = $1",
            world.workspace,
        )
        assert len(rows) == 1
        assert rows[0]["connection_id"] == other.id
        assert rows[0]["written_by_request"] is None


async def test_named_model_reuses_eligible_saved_auto_connection_without_touching_auto_pin(
    database_url: str, tmp_path: Path
) -> None:
    async with running_app(database_url, tmp_path) as world:
        connection = await world.connect(
            "openai",
            KEYS["openai"],
            label="Shared",
            offers=[offer("openai"), offer("openai", model="test/strong")],
        )
        headers = {"Heimdall-Session": "shared-auto-named"}
        auto = await world.client.post(
            "/v1/chat/completions", json=chat_body("auto"), headers=headers
        )
        auto_found, _ = await receipt_for(world, auto)
        assert auto_found["attempts"][0]["connection_id"] == str(connection.id)
        assert await remembered_connections(world) == [connection.id]
        pin = await world.pool.fetchrow(
            "SELECT model, effort, task, task_id FROM core.sessions WHERE workspace_id = $1",
            world.workspace,
        )
        assert pin is not None
        task_count = await world.pool.fetchval(
            "SELECT count(*) FROM core.tasks WHERE workspace_id = $1", world.workspace
        )
        assert task_count

        named = await world.client.post(
            "/v1/chat/completions",
            json=chat_body("test/strong", FOLLOW_UP),
            headers=headers,
        )
        named_found, _ = await receipt_for(world, named)
        (attempt,) = named_found["attempts"]
        assert attempt["model"] == "test/strong"
        assert attempt["connection_id"] == str(connection.id)
        assert attempt["connection_reason"] == "same_conversation"
        assert world.upstream.bodies[-1]["model"] == "test/strong"

        after = await world.pool.fetchrow(
            "SELECT model, effort, task, task_id FROM core.sessions WHERE workspace_id = $1",
            world.workspace,
        )
        assert after == pin
        assert (
            await world.pool.fetchval(
                "SELECT count(*) FROM core.tasks WHERE workspace_id = $1", world.workspace
            )
            == task_count
        )
        assert await remembered_connections(world) == [connection.id]


async def test_named_model_falls_back_and_saves_its_serving_connection(
    database_url: str, tmp_path: Path
) -> None:
    async with running_app(database_url, tmp_path) as world:
        auto_connection = await world.connect(
            "openai", KEYS["openai"], label="Auto", offers=[offer("openai")]
        )
        named_connection = await world.connect(
            "openrouter",
            KEYS["openrouter"],
            label="Named",
            offers=[offer("openrouter", model="test/strong")],
        )
        headers = {"Heimdall-Session": "auto-then-named-fallback"}
        auto = await world.client.post(
            "/v1/chat/completions", json=chat_body("auto"), headers=headers
        )
        assert auto.status_code == 200, auto.text
        assert await remembered_connections(world) == [auto_connection.id]
        pin = await world.pool.fetchrow(
            "SELECT model, effort, task, task_id FROM core.sessions WHERE workspace_id = $1",
            world.workspace,
        )

        named = await world.client.post(
            "/v1/chat/completions",
            json=chat_body("test/strong", FOLLOW_UP),
            headers=headers,
        )
        named_found, _ = await receipt_for(world, named)
        (attempt,) = named_found["attempts"]
        assert attempt["model"] == "test/strong"
        assert attempt["connection_id"] == str(named_connection.id)
        assert attempt["connection_reason"] == "cheapest_paid_by_use"
        assert world.upstream.bodies[-1]["model"] == "test/strong"
        assert await remembered_connections(world) == [named_connection.id]
        assert (
            await world.pool.fetchrow(
                "SELECT model, effort, task, task_id FROM core.sessions WHERE workspace_id = $1",
                world.workspace,
            )
            == pin
        )

        named_again = await world.client.post(
            "/v1/chat/completions",
            json=chat_body("test/strong", FOLLOW_UP),
            headers=headers,
        )
        again_found, _ = await receipt_for(world, named_again)
        assert again_found["attempts"][0]["connection_id"] == str(named_connection.id)
        assert again_found["attempts"][0]["connection_reason"] == "same_conversation"


async def test_tightening_auto_switch_prevents_restoring_sticky_connection(
    database_url: str, tmp_path: Path
) -> None:
    async with running_app(database_url, tmp_path) as world:
        prior = await world.connect(
            "openai", KEYS["openai"], label="Prior", offers=[offer("openai")]
        )
        plan_connection = await world.connect(
            "opencode-go",
            KEYS["opencode-go"],
            label="Plan",
            offers=[offer("opencode-go")],
        )
        named_failure = await world.connect(
            "vercel",
            "sk-vercel-e2e-secret-0007",
            label="Named",
            offers=[offer("vercel", model="test/strong")],
        )
        await world.plan(
            plan_connection.id,
            provider="opencode-go",
            remaining=Decimal(50),
            renews_at=datetime.now(UTC) + timedelta(hours=2),
        )
        headers = {"Heimdall-Session": "tighten-policy"}
        seeded = await world.client.post(
            "/v1/chat/completions",
            json=chat_body("auto"),
            headers={**headers, "Heimdall-Connection": str(prior.id)},
        )
        assert seeded.status_code == 200, seeded.text
        assert await remembered_connections(world) == [prior.id]

        await world.app.state.connections.update(world.workspace, prior.id, auto_switch=False)
        world.upstream.respond = lambda request: httpx.Response(
            400, json={"error": {"message": "bad request"}}
        )
        failed = await world.client.post(
            "/v1/chat/completions",
            json=chat_body("test/strong", FOLLOW_UP),
            headers={**headers, "Heimdall-Connection": str(named_failure.id)},
        )
        assert failed.status_code >= 400
        assert await remembered_connections(world) == []

        world.upstream.respond = None
        later = await world.client.post(
            "/v1/chat/completions",
            json=chat_body("auto", FOLLOW_UP),
            headers=headers,
        )
        later_found, _ = await receipt_for(world, later)
        (attempt,) = later_found["attempts"]
        assert attempt["connection_id"] == str(plan_connection.id)
        assert attempt["connection_provider"] == "opencode-go"
        assert attempt["connection_reason"] == "plan_renews_soonest"


async def test_deleting_a_connection_nulls_memory_and_rollback_does_not_recreate_it(
    database_url: str, tmp_path: Path
) -> None:
    async with running_app(database_url, tmp_path) as world:
        prior = await world.connect(
            "openai", KEYS["openai"], label="Prior", offers=[offer("openai")]
        )
        headers = {"Heimdall-Session": "deleted-connection"}
        seeded = await world.client.post(
            "/v1/chat/completions",
            json=chat_body(),
            headers={**headers, "Heimdall-Connection": str(prior.id)},
        )
        assert seeded.status_code == 200, seeded.text
        await world.app.state.connections.delete(world.workspace, prior.id)
        rows = await world.pool.fetch(
            "SELECT connection_id FROM core.session_connections WHERE workspace_id = $1",
            world.workspace,
        )
        assert [row["connection_id"] for row in rows] == [None]

        world.upstream.respond = lambda request: httpx.Response(
            400, json={"error": {"message": "bad request"}}
        )
        failed = await world.client.post(
            "/v1/chat/completions",
            json=chat_body(messages=FOLLOW_UP),
            headers=headers,
        )
        assert failed.status_code >= 400
        assert not await world.pool.fetch(
            "SELECT 1 FROM core.session_connections WHERE connection_id = $1", prior.id
        )
        assert not await world.pool.fetch("SELECT 1 FROM core.connections WHERE id = $1", prior.id)


@pytest.mark.parametrize(
    ("status", "message", "ran_out"),
    [
        (402, "no balance", True),
        (429, "usage limit reached", True),
        (429, "too many requests", False),
        (401, "Invalid API key. Check your credits dashboard", False),
        (429, "upstream load balancer is busy", False),
        (429, "Request suspended, rate limit", False),
        (401, "bad key", False),
        (402, "Subscription required", False),
        (402, "You have no entitlement for this model", False),
        (429, "tokens-per-minute quota exceeded", False),
    ],
)
async def test_a_switch_says_a_plan_ran_out_only_when_the_refusal_shows_it(
    database_url: str, tmp_path: Path, status: int, message: str, ran_out: bool
) -> None:
    async with running_app(database_url, tmp_path) as world:
        await world.connect(
            "opencode-go",
            KEYS["opencode-go"],
            label="Plan",
            offers=[offer("opencode-go", usd_in="1", usd_out="2")],
        )
        paid = await world.connect(
            "openai",
            KEYS["openai"],
            label="Paid",
            offers=[offer("openai", usd_in="5", usd_out="10")],
        )

        def refuse_plan(request: httpx.Request) -> httpx.Response:
            if request.url.path.startswith("/opencode-go/"):
                return httpx.Response(status, json={"error": {"message": message}})
            return httpx.Response(200, json=reply_for(request.url.path))

        world.upstream.respond = refuse_plan
        said = "plan ran out" if ran_out else "could not serve"
        # The next request, which only has what was stored, must say the same as the first.
        for _ in range(2):
            world.app.state.connection_service._cooling.clear()
            sent = await world.client.post(
                "/v1/chat/completions",
                json={
                    "model": MODEL,
                    "max_tokens": 10,
                    "messages": [{"role": "user", "content": "hi"}],
                },
            )
            found, _ = await receipt_for(world, sent)
            attempt = found["attempts"][-1]
            assert attempt["connection_id"] == str(paid.id)
            if attempt["fallback_why"] is not None:
                assert said in attempt["fallback_why"].lower()
        usage = await world.client.get("/v1/usage/history", params={"by": "connection"})
        groups = {group["id"]: group for group in usage.json()["groups"]}
        assert said in groups[str(paid.id)]["fallback_why"].lower()


@pytest.mark.parametrize(
    ("first", "second", "ran_out"),
    [
        ((402, "no balance"), (503, "outage"), False),
        ((402, "no balance"), (401, "bad key"), False),
        ((401, "bad key"), (402, "no balance"), False),
        ((402, "no balance"), (402, "no balance"), True),
    ],
)
async def test_every_plan_passed_over_must_be_proven_used_up(
    database_url: str,
    tmp_path: Path,
    first: tuple[int, str],
    second: tuple[int, str],
    ran_out: bool,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Only one real provider is paid by plan, so a second one is made of another here.
    monkeypatch.setitem(BY_ID, "openai", replace(BY_ID["openai"], paid_by="plan"))
    async with running_app(database_url, tmp_path) as world:
        await world.connect(
            "opencode-go",
            KEYS["opencode-go"],
            label="One",
            offers=[offer("opencode-go", usd_in="1", usd_out="2")],
        )
        await world.connect(
            "openai",
            KEYS["openai"],
            label="Two",
            offers=[offer("openai", usd_in="3", usd_out="6")],
        )
        paid = await world.connect(
            "openrouter",
            KEYS["openrouter"],
            label="Paid",
            offers=[offer("openrouter", usd_in="5", usd_out="10")],
        )
        refusals = iter([first, second])

        def refuse_plans(request: httpx.Request) -> httpx.Response:
            if request.url.path.startswith(("/opencode-go/", "/openai/")):
                status, message = next(refusals)
                return httpx.Response(status, json={"error": {"message": message}})
            return httpx.Response(200, json=reply_for(request.url.path))

        world.upstream.respond = refuse_plans
        sent = await world.client.post(
            "/v1/chat/completions",
            json={
                "model": MODEL,
                "max_tokens": 10,
                "messages": [{"role": "user", "content": "hi"}],
            },
        )
        found, _ = await receipt_for(world, sent)
        attempt = found["attempts"][-1]
        assert attempt["connection_id"] == str(paid.id)
        said = "plan ran out" if ran_out else "could not serve"
        assert said in attempt["fallback_why"].lower()


async def test_a_later_paid_to_paid_switch_is_not_the_plan_running_out(
    database_url: str, tmp_path: Path
) -> None:
    async with running_app(database_url, tmp_path) as world:
        plan = await world.connect(
            "opencode-go",
            KEYS["opencode-go"],
            label="Plan",
            offers=[offer("opencode-go", usd_in="1", usd_out="2")],
        )
        cheap = await world.connect(
            "openai",
            KEYS["openai"],
            label="Cheap",
            offers=[offer("openai", usd_in="3", usd_out="6")],
        )
        dear = await world.connect(
            "openrouter",
            KEYS["openrouter"],
            label="Dear",
            offers=[offer("openrouter", usd_in="5", usd_out="10")],
        )
        await world.plan(
            plan.id,
            provider="opencode-go",
            state=PlanState.EXHAUSTED,
            remaining=Decimal(0),
            renews_at=datetime.now(UTC) + timedelta(hours=2),
        )

        def refuse_cheap(request: httpx.Request) -> httpx.Response:
            if request.url.path.startswith("/openai/"):
                return httpx.Response(401, json={"error": {"message": "bad key"}})
            return httpx.Response(200, json=reply_for(request.url.path))

        world.upstream.respond = refuse_cheap
        sent = await world.client.post(
            "/v1/chat/completions",
            json={
                "model": MODEL,
                "max_tokens": 10,
                "messages": [{"role": "user", "content": "hi"}],
            },
        )
        found, _ = await receipt_for(world, sent)
        attempts = {a["connection_id"]: a for a in found["attempts"]}
        assert set(attempts) == {str(cheap.id), str(dear.id)}
        assert "plan ran out" in attempts[str(cheap.id)]["fallback_why"].lower()
        assert "could not serve" in attempts[str(dear.id)]["fallback_why"]
        usage = await world.client.get("/v1/usage/history", params={"by": "connection"})
        groups = {group["id"]: group for group in usage.json()["groups"]}
        assert "could not serve" in groups[str(dear.id)]["fallback_why"]


TOOL_TURN = [
    {"role": "user", "content": "hi"},
    {"role": "assistant", "content": "hello"},
    {"role": "user", "content": "look"},
    {
        "role": "assistant",
        "content": None,
        "tool_calls": [
            {"id": "c1", "type": "function", "function": {"name": "f", "arguments": "{}"}}
        ],
    },
    {"role": "tool", "tool_call_id": "c1", "content": "found"},
]


@pytest.mark.parametrize("stream", [False, True])
async def test_a_conversation_moves_back_to_a_renewed_plan_only_between_tool_calls(
    stream: bool, database_url: str, tmp_path: Path
) -> None:
    async with running_app(database_url, tmp_path) as world:
        plan = await world.connect(
            "opencode-go", KEYS["opencode-go"], offers=[offer("opencode-go")]
        )
        paid = await world.connect(
            "openai", KEYS["openai"], offers=[offer("openai", usd_in="5", usd_out="10")]
        )
        refusing = False

        def upstream(request: httpx.Request) -> httpx.Response:
            if refusing and request.url.path.startswith("/opencode-go/"):
                return httpx.Response(402, json={"error": {"message": "plan limit"}})
            if stream:
                return httpx.Response(
                    200, content=CHAT_STREAM, headers={"content-type": "text/event-stream"}
                )
            return httpx.Response(200, json=reply_for(request.url.path))

        world.upstream.respond = upstream

        async def renew(remaining: int) -> None:
            await world.plan(
                plan.id,
                remaining=Decimal(remaining),
                renews_at=datetime.now(UTC) + timedelta(hours=2),
            )

        async def served(messages: list[Any]) -> dict[str, Any]:
            body = {**chat_body(messages=messages), "stream": stream}
            response = await world.client.post("/v1/chat/completions", json=body)
            assert response.status_code == 200, response.text
            found, _ = await receipt_for(world, response)
            return dict(found["attempts"][-1])

        await renew(0)
        assert (await served([{"role": "user", "content": "hi"}]))["connection_id"] == str(paid.id)

        await renew(50)
        mid_tool = await served(TOOL_TURN)
        assert mid_tool["connection_id"] == str(paid.id)

        # A refused move back returns to the paid connection, which stays remembered.
        refusing = True
        world.upstream.requests.clear()
        refused = await served(FOLLOW_UP)
        assert refused["connection_id"] == str(paid.id)
        assert [r.url.path.split("/")[1] for r in world.upstream.requests] == [
            "opencode-go",
            "openai",
        ]

        refusing = False
        world.app.state.connection_service._cooling.clear()
        await renew(50)
        moved = await served(FOLLOW_UP)
        assert (moved["connection_id"], moved["connection_reason"]) == (
            str(plan.id),
            "back_to_plan",
        )
        assert (await served(TOOL_TURN))["connection_id"] == str(plan.id)


async def test_one_conversation_keeps_one_provider_session_that_no_other_shares(
    database_url: str, tmp_path: Path
) -> None:
    async with running_app(database_url, tmp_path) as world:
        await world.connect("opencode-go", KEYS["opencode-go"], offers=[offer("opencode-go")])
        sent = []
        for name, messages in (
            ("conversation-1", [{"role": "user", "content": "hi"}]),
            ("conversation-1", FOLLOW_UP),
            (
                "conversation-1",
                [*FOLLOW_UP, {"role": "assistant", "content": "ok"}, FOLLOW_UP[0]],
            ),
            ("conversation-2", [{"role": "user", "content": "hi"}]),
        ):
            response = await world.client.post(
                "/v1/chat/completions",
                json=chat_body(messages=messages),
                headers={"Heimdall-Session": name},
            )
            assert response.status_code == 200, response.text
            found = world.upstream.requests[-1].headers["x-opencode-session"]
            assert name not in found and world.workspace not in found
            sent.append(found)
        assert sent[0] == sent[1] == sent[2] != sent[3]


def test_a_provider_session_differs_by_workspace_key_connection_and_conversation() -> None:
    def session(
        workspace: str = "a", key: int = 1, connection: int = 1, conversation: bytes = b"c"
    ) -> str | None:
        memory = ConnectionMemory(key=conversation, workspace=workspace, api_key=uuid.UUID(int=key))
        plan = Plan("m", None, b"", 0, {}, None, connection_memory=memory)
        route = Route(uuid.UUID(int=connection), "opencode-go", "https://x", "secret")
        return _in_conversation(plan, route).session

    assert session() == session()
    others = [
        session(workspace="b"),
        session(key=2),
        session(connection=2),
        session(conversation=b"d"),
    ]
    assert len({session(), *others}) == 5


@pytest.mark.parametrize("model", ["maker/only", "auto"])
async def test_only_rate_limited_connections_answer_429_with_the_remaining_wait(
    model: str, database_url: str, tmp_path: Path
) -> None:
    from .test_offer_catalog import make_card

    catalog = custom_catalog(
        make_card("maker/only", provider="maker", input_price=1, output_price=2)
    )
    async with running_app(database_url, tmp_path, pool_file=False, catalog=catalog) as world:
        await world.connect(
            "openai", KEYS["openai"], offers=[offer("openai", model="maker/only", maker="maker")]
        )
        world.upstream.respond = lambda _: httpx.Response(429, headers={"retry-after": "600"})
        first = await world.client.post("/v1/chat/completions", json=chat_body(model))
        assert first.status_code == 429
        sent = len(world.upstream.requests)
        again = await world.client.post("/v1/chat/completions", json=chat_body(model))
        assert (again.status_code, again.json()["error"]["code"]) == (429, "PROVIDER_BUSY")
        assert 590 <= int(again.headers["retry-after"]) <= 600
        assert len(world.upstream.requests) == sent


async def test_reply_billed_to_balance_asks_for_an_early_plan_check(
    database_url: str, tmp_path: Path
) -> None:
    async with running_app(database_url, tmp_path) as world:
        connection = await world.connect(
            "opencode-go", KEYS["opencode-go"], label="Plan", offers=[offer("opencode-go")]
        )
        await world.plan(connection.id, renews_at=datetime.now(UTC) + timedelta(hours=2))
        billed = "go"
        streamed = False

        def respond(request: httpx.Request) -> httpx.Response:
            reply = reply_for(request.url.path)
            reply["usage"]["opencode"] = {"billing_source": billed}
            if not streamed:
                return httpx.Response(200, json=reply)
            reply["object"] = "chat.completion.chunk"
            reply["choices"] = [{"index": 0, "delta": {}, "finish_reason": "stop"}]
            return httpx.Response(
                200,
                content=f"data: {json.dumps(reply)}\n\ndata: [DONE]\n\n".encode(),
                headers={"content-type": "text/event-stream"},
            )

        world.upstream.respond = respond

        async def check_after_call() -> datetime | None:
            await world.pool.execute(
                "UPDATE core.plan_usage SET next_check_at = NULL,"
                " updated_at = now() - interval '1 hour' WHERE connection_id = $1",
                connection.id,
            )
            response = await world.client.post(
                "/v1/chat/completions",
                json={
                    "model": MODEL,
                    "max_tokens": 10,
                    "stream": streamed,
                    "messages": [{"role": "user", "content": "hi"}],
                },
            )
            assert response.status_code == 200, response.text
            found: datetime | None = await world.pool.fetchval(
                "SELECT next_check_at FROM core.plan_usage WHERE connection_id = $1",
                connection.id,
            )
            return found

        assert await check_after_call() is None
        billed = "balance"
        assert await check_after_call() is not None
        streamed = True
        assert await check_after_call() is not None
