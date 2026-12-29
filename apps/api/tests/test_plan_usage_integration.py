"""Plan usage integration: background refresh, safe API shape, renewal and limit observations."""

import asyncio
import json
import logging
import uuid
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Any, cast

import httpx
import pytest
from fastapi import FastAPI, Header, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from heimdall_api import app as app_module
from heimdall_api import db
from heimdall_api.access import Access, Limits, Person
from heimdall_api.calls import Call, Calls, Plan
from heimdall_api.config import ConfigError, load_settings
from heimdall_api.connection_routes import connection_routes
from heimdall_api.connection_service import plan_states
from heimdall_api.connections import Connection, ConnectionStore
from heimdall_api.errors import ApiError, invalid
from heimdall_api.formats import FORMATS
from heimdall_api.ledger import Hold, Ledger
from heimdall_api.plan_routes import (
    PlanUsageRefresher,
    keep_plan_usage,
    record_call_refusal,
    record_call_success,
    record_limit_observation,
    record_provider_refusal,
    record_serving_usage,
    show_plan_snapshot,
    supports_plan_usage,
)
from heimdall_api.plan_usage import (
    BACKOFF_START,
    OPENCODE_GO_USAGE_URL,
    OPENROUTER_CREDITS_URL,
    BackoffSchedule,
    PlanSnapshot,
    PlanState,
    PlanUsageStore,
    PlanWindow,
    is_available_at,
)
from heimdall_api.provider import OpenRouter, ProviderRefused

from .conftest import POOL, new_database

NOW = datetime(2026, 12, 25, 12, 0, tzinfo=UTC)
SEED = "plan-usage-connection-secret-for-tests-0001"
GO_KEY = "sk-opencode-go-secret-key-123456"
ROUTER_KEY = "sk-openrouter-secret-key-999999"
OPENCODE_USAGE = {
    "usage": {
        "rolling": {"status": "ok", "percent": 30, "resetsAt": "2026-12-25T15:00:00.000Z"},
        "weekly": {
            "status": "rate-limited",
            "percent": 100,
            "resetsAt": "2026-12-27T00:00:00.000Z",
        },
        "monthly": {"status": "ok", "percent": 50, "resetsAt": "2027-01-01T00:00:00.000Z"},
    }
}
OPENCODE_OK = {
    "usage": {
        "rolling": {"status": "ok", "percent": 10},
        "weekly": {"status": "ok", "percent": 20},
        "monthly": {"status": "ok", "percent": 30},
    }
}


@dataclass
class World:
    pool: db.Database
    access: Access
    store: ConnectionStore
    plans: PlanUsageStore
    now: list[datetime]
    client: httpx.AsyncClient
    people: dict[str, Person]

    async def workspace(self) -> str:
        suffix = uuid.uuid4().hex[:10]
        made = await self.access.create_workspace(
            f"Acme {suffix}", f"owner-{suffix}@a.example", Limits(1, 1, 1)
        )
        for role in ("owner", "admin", "developer", "viewer"):
            await self.join(made, role)
        return made

    async def join(self, workspace: str, role: str) -> Person:
        subject = f"{role}-{workspace}"
        account = await self.pool.fetchval(
            "INSERT INTO core.accounts (issuer, subject, email) VALUES ('test', $1, 'x')"
            " RETURNING id",
            subject,
        )
        await self.pool.execute(
            "INSERT INTO core.members (workspace_id, account_id, role) VALUES ($1, $2, $3)",
            workspace,
            account,
            role,
        )
        person = Person(account, "x")
        self.people[subject] = person
        return person

    def headers(self, workspace: str, who: str = "owner") -> dict[str, str]:
        return {"who": f"{who}-{workspace}"}

    def path(self, workspace: str) -> str:
        return f"/v1/workspaces/{workspace}/connections/usage"

    async def usage(self, workspace: str, who: str = "owner") -> httpx.Response:
        return await self.client.get(self.path(workspace), headers=self.headers(workspace, who))

    async def try_now(
        self, workspace: str, connection: uuid.UUID | str, who: str = "owner"
    ) -> httpx.Response:
        return await self.client.post(
            f"/v1/workspaces/{workspace}/connections/{connection}/try-now",
            headers=self.headers(workspace, who),
        )

    async def create(self, workspace: str, provider: str, label: str, key: str) -> Connection:
        return await self.store.create(workspace, provider, label, key, None)


def make_app(
    access: Access,
    store: ConnectionStore,
    plans: PlanUsageStore,
    people: dict[str, Person],
) -> FastAPI:
    app = FastAPI()

    @app.exception_handler(ApiError)
    async def on_api_error(_: Request, exc: ApiError) -> JSONResponse:
        return JSONResponse({"code": exc.code, "message": exc.message}, exc.status)

    @app.exception_handler(RequestValidationError)
    async def on_bad_input(_: Request, __: RequestValidationError) -> JSONResponse:
        error = invalid("The request is not in the expected form.")
        return JSONResponse({"code": error.code, "message": error.message}, error.status)

    async def me(who: Annotated[str, Header()] = "") -> Person:
        if who not in people:
            raise ApiError(401, "UNAUTHENTICATED", "Please sign in.")
        return people[who]

    app.include_router(connection_routes(me, lambda: access, lambda: store, lambda: plans))
    return app


@pytest.fixture(scope="module")
async def pool() -> AsyncIterator[db.Database]:
    async with new_database() as found:
        database = await db.connect(found.url)
        await db.migrate(database)
        yield database
        await database.close()


@pytest.fixture(scope="module")
async def world(pool: db.Database) -> AsyncIterator[World]:
    access = Access(pool)
    store = ConnectionStore(pool, SEED)
    current = [NOW]
    plans = PlanUsageStore(pool, clock=lambda: current[0])
    people: dict[str, Person] = {}
    app = make_app(access, store, plans, people)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        yield World(pool, access, store, plans, current, client, people)


def usage_handler(
    calls: list[tuple[str, str]],
    *,
    opencode: object = OPENCODE_USAGE,
    openrouter: bytes | httpx.Response = b'{"data":{"total_credits":100.50,"total_usage":25.75}}',
) -> Callable[[httpx.Request], httpx.Response]:
    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((str(request.url), request.headers.get("authorization", "")))
        if str(request.url) == OPENCODE_GO_USAGE_URL:
            if isinstance(opencode, httpx.Response):
                return opencode
            return httpx.Response(200, json=opencode)
        if str(request.url) == OPENROUTER_CREDITS_URL:
            if isinstance(openrouter, httpx.Response):
                return openrouter
            return httpx.Response(
                200,
                content=openrouter,
                headers={"content-type": "application/json"},
            )
        return httpx.Response(404)

    return handler


def assert_no_secrets(text: str, *secrets: str) -> None:
    for secret in secrets:
        assert secret not in text


async def test_background_refresh_is_a_no_op_without_a_secret_or_enabled_usage_connection(
    world: World,
) -> None:
    calls: list[tuple[str, str]] = []
    async with httpx.AsyncClient(transport=httpx.MockTransport(usage_handler(calls))) as client:
        no_secret = ConnectionStore(world.pool, None)
        without_secret = PlanUsageRefresher(no_secret, world.plans, client, clock=lambda: NOW)
        assert await without_secret.run_due() == []
        assert calls == []

        workspace = await world.workspace()
        go = await world.create(workspace, "opencode-go", "Go", GO_KEY)
        openai = await world.create(workspace, "openai", "OpenAI", "sk-openai-secret-key-0001")
        assert go.enabled and openai.enabled
        disabled = await world.store.update(workspace, go.id, enabled=False)
        assert disabled.enabled is False
        refresher = PlanUsageRefresher(world.store, world.plans, client, clock=lambda: NOW)
        assert await refresher.run_due() == []
        assert calls == []
        assert supports_plan_usage("opencode-go") is True
        assert supports_plan_usage("openrouter") is True
        assert supports_plan_usage("openai") is False
        assert supports_plan_usage("anthropic") is False


async def test_mocked_fetch_is_stored_and_api_returns_a_safe_shape(world: World) -> None:
    world.now[0] = NOW
    workspace = await world.workspace()
    go = await world.create(workspace, "opencode-go", "Go", GO_KEY)
    router = await world.create(workspace, "openrouter", "Paid", ROUTER_KEY)
    calls: list[tuple[str, str]] = []
    async with httpx.AsyncClient(transport=httpx.MockTransport(usage_handler(calls))) as client:
        refresher = PlanUsageRefresher(
            world.store,
            world.plans,
            client,
            interval=timedelta(hours=1),
            clock=lambda: NOW,
        )
        stored = await refresher.run_due()
    assert [snapshot.provider for snapshot in stored] == ["opencode-go", "openrouter"]
    assert calls == [
        (OPENCODE_GO_USAGE_URL, f"Bearer {GO_KEY}"),
        (OPENROUTER_CREDITS_URL, f"Bearer {ROUTER_KEY}"),
    ]

    go_snapshot = await world.plans.get(go.id, workspace=workspace, at=NOW)
    assert go_snapshot is not None
    assert go_snapshot.state is PlanState.EXHAUSTED
    assert [window.name for window in go_snapshot.windows] == ["5_hours", "weekly", "monthly"]
    router_snapshot = await world.plans.get(router.id, workspace=workspace, at=NOW)
    assert router_snapshot is not None
    assert router_snapshot.state is PlanState.OK
    assert router_snapshot.renews_at is None
    assert router_snapshot.remaining == Decimal("74.75")

    reply = await world.usage(workspace)
    assert reply.status_code == 200, reply.text
    assert reply.headers["cache-control"] == "no-store"
    body = reply.json()
    assert [item["id"] for item in body["connections"]] == [str(go.id), str(router.id)]
    go_shown, router_shown = body["connections"]

    assert go_shown["provider"] == "opencode-go"
    assert go_shown["provider_name"] == "OpenCode Go"
    assert go_shown["paid_by"] == "plan"
    assert go_shown["supported"] is True
    assert go_shown["state"] == "exhausted"
    assert go_shown["limit_reached"] is True
    assert go_shown["renews_at"] == "2026-12-27T00:00:00+00:00"
    assert go_shown["resets_at"] == go_shown["renews_at"]
    assert go_shown["next_check_at"] == go_shown["renews_at"]
    assert go_shown["observed_at"] == NOW.isoformat()
    assert go_shown["windows"] == go_shown["usage"]["windows"]
    assert [window["name"] for window in go_shown["windows"]] == [
        "5_hours",
        "weekly",
        "monthly",
    ]
    weekly = go_shown["windows"][1]
    assert weekly == {
        "name": "weekly",
        "key": "weekly",
        "used": "100",
        "remaining": "0",
        "limit": "100",
        "unit": "percent",
        "renews_at": "2026-12-27T00:00:00+00:00",
        "resets_at": "2026-12-27T00:00:00+00:00",
        "status": "rate-limited",
        "percent": "100",
    }

    assert router_shown["provider"] == "openrouter"
    assert router_shown["paid_by"] == "use"
    assert router_shown["supported"] is True
    assert router_shown["state"] == "ok"
    assert router_shown["limit_reached"] is False
    assert router_shown["renews_at"] is None
    assert router_shown["resets_at"] is None
    assert router_shown["next_check_at"] is None
    [credits] = router_shown["windows"]
    assert credits["name"] == "credits"
    assert credits["unit"] == "usd"
    assert (credits["used"], credits["remaining"], credits["limit"]) == (
        "25.75",
        "74.75",
        "100.50",
    )
    assert credits["renews_at"] is None

    credential = await world.pool.fetchval(
        "SELECT credential FROM core.connections WHERE id = $1", go.id
    )
    assert isinstance(credential, str)
    assert_no_secrets(reply.text, GO_KEY, ROUTER_KEY, credential, SEED)
    assert "credential" not in reply.text


async def test_renewal_expiration_re_enables_a_connection_in_the_api(world: World) -> None:
    world.now[0] = NOW
    workspace = await world.workspace()
    go = await world.create(workspace, "opencode-go", "Go", GO_KEY)
    renews = NOW + timedelta(hours=1)
    payload = {
        "usage": {
            "rolling": {
                "status": "rate-limited",
                "percent": 100,
                "resetsAt": renews.isoformat(),
            }
        }
    }
    world.now[0] = NOW
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(usage_handler([], opencode=payload))
    ) as client:
        refresher = PlanUsageRefresher(
            world.store,
            world.plans,
            client,
            clock=lambda: world.now[0],
        )
        assert len(await refresher.run_due()) == 1

    before = await world.usage(workspace)
    assert before.status_code == 200, before.text
    [shown] = before.json()["connections"]
    assert shown["id"] == str(go.id)
    assert shown["state"] == "exhausted"
    assert shown["limit_reached"] is True
    assert shown["renews_at"] == renews.isoformat()
    assert shown["usage"]["windows"][0]["remaining"] == "0"

    world.now[0] = renews
    after = await world.usage(workspace)
    assert after.status_code == 200, after.text
    [renewed] = after.json()["connections"]
    assert renewed["id"] == str(go.id)
    assert renewed["state"] == "ok"
    assert renewed["limit_reached"] is False
    assert renewed["renews_at"] is None
    assert renewed["next_check_at"] is None
    [rolling] = renewed["windows"]
    assert (rolling["status"], rolling["used"], rolling["remaining"]) == ("ok", "0", "100")
    assert rolling["renews_at"] is None
    assert renewed["usage"]["state"] == "ok"


async def test_unknown_renewal_uses_growing_backoff_and_skips_until_due(world: World) -> None:
    world.now[0] = NOW
    workspace = await world.workspace()
    await world.create(workspace, "opencode-go", "Go", GO_KEY)
    payload = {
        "usage": {
            "rolling": {
                "status": "rate-limited",
                "percent": 100,
            }
        }
    }
    calls: list[tuple[str, str]] = []
    world.now[0] = NOW
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(usage_handler(calls, opencode=payload))
    ) as client:
        refresher = PlanUsageRefresher(
            world.store,
            world.plans,
            client,
            interval=timedelta(hours=1),
            clock=lambda: world.now[0],
        )
        [first] = await refresher.run_due()
        assert first.state is PlanState.UNKNOWN
        assert first.limit_reached is True
        assert first.renews_at is None
        assert first.next_check_at == NOW + BACKOFF_START
        assert first.attempts == 0
        assert len(calls) == 1

        world.now[0] = NOW + BACKOFF_START - timedelta(seconds=1)
        assert await refresher.run_due() == []
        assert len(calls) == 1

        world.now[0] = NOW + BACKOFF_START
        [second] = await refresher.run_due()
        assert second.state is PlanState.UNKNOWN
        assert second.renews_at is None
        assert second.attempts == 1
        second_check = NOW + BACKOFF_START + timedelta(minutes=30)
        assert second.next_check_at == second_check
        assert len(calls) == 2

    reply = await world.usage(workspace)
    assert reply.status_code == 200, reply.text
    [shown] = reply.json()["connections"]
    assert shown["state"] == "unknown"
    assert shown["renews_at"] is None
    assert shown["next_check_at"] == second_check.isoformat()
    assert shown["usage"]["next_check_at"] == shown["next_check_at"]


async def test_limit_observations_mark_limited_or_unknown_with_backoff(world: World) -> None:
    world.now[0] = NOW
    workspace = await world.workspace()
    router = await world.create(workspace, "openrouter", "Paid", ROUTER_KEY)
    go = await world.create(workspace, "opencode-go", "Go", GO_KEY)

    credits = await record_limit_observation(
        world.plans,
        connection_id=router.id,
        provider="openrouter",
        status=402,
        body={"error": {"code": 402, "message": "Insufficient credits"}},
        at=NOW,
    )
    assert credits is not None
    assert credits.state is PlanState.UNKNOWN
    assert credits.limit_reached is True
    assert credits.kind == "credits"
    assert credits.renews_at is None
    assert credits.next_check_at == NOW + BACKOFF_START
    assert credits.attempts == 1

    rate_limited = await record_limit_observation(
        world.plans,
        connection_id=router.id,
        provider="openrouter",
        status=429,
        headers={"Retry-After": "5"},
        body={"error": {"code": 429, "message": "Rate limit exceeded"}},
        at=NOW,
    )
    assert rate_limited is not None
    assert rate_limited.state is PlanState.LIMITED
    assert rate_limited.renews_at is None
    assert rate_limited.next_check_at == NOW + timedelta(seconds=5)
    assert rate_limited.attempts == 2

    refused = await record_provider_refusal(
        world.plans,
        go,
        ProviderRefused(429, "rate limit or plan quota reached"),
        at=NOW,
    )
    assert refused is not None
    assert refused.state is PlanState.LIMITED
    assert refused.limit_reached is True
    assert refused.renews_at is None
    assert refused.next_check_at == NOW + BACKOFF_START

    not_a_limit = await record_call_refusal(
        world.plans,
        connection_id=go.id,
        provider="opencode-go",
        status=400,
        reason="bad request",
        at=NOW,
    )
    assert not_a_limit is None

    reply = await world.usage(workspace)
    assert reply.status_code == 200, reply.text
    shown = {item["id"]: item for item in reply.json()["connections"]}
    assert shown[str(router.id)]["state"] == "limited"
    assert shown[str(router.id)]["renews_at"] is None
    assert shown[str(router.id)]["next_check_at"] == (NOW + timedelta(seconds=5)).isoformat()
    assert shown[str(go.id)]["state"] == "limited"
    assert shown[str(go.id)]["renews_at"] is None
    assert shown[str(go.id)]["next_check_at"] == (NOW + BACKOFF_START).isoformat()
    assert_no_secrets(reply.text, GO_KEY, ROUTER_KEY)


async def test_failed_refresh_logs_no_key_and_continues_with_other_connections(
    world: World, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    world.now[0] = NOW
    workspace = await world.workspace()
    go = await world.create(workspace, "opencode-go", "Go", GO_KEY)
    router = await world.create(workspace, "openrouter", "Paid", ROUTER_KEY)
    calls: list[tuple[str, str]] = []
    handler = usage_handler(
        calls,
        opencode=httpx.Response(500, json={"error": {"message": "boom"}}),
    )
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        refresher = PlanUsageRefresher(
            world.store,
            world.plans,
            client,
            clock=lambda: NOW,
        )
        stored = await refresher.run_due(at=NOW)
    assert [snapshot.provider for snapshot in stored] == ["openrouter"]
    assert len(calls) == 2
    assert await world.plans.get(go.id, workspace=workspace, at=NOW) is None
    assert await world.plans.get(router.id, workspace=workspace, at=NOW) is not None
    assert "plan usage refresh failed for opencode-go" in caplog.text
    assert "FetchError" in caplog.text
    assert_no_secrets(caplog.text, GO_KEY, ROUTER_KEY, SEED)
    assert_no_secrets(str(stored), GO_KEY, ROUTER_KEY, SEED)


async def test_failed_background_refresh_uses_backoff_and_keeps_provider_data(
    world: World,
) -> None:
    world.now[0] = NOW
    workspace = await world.workspace()
    key = "sk-failed-refresh-backoff-unique-01"
    go = await world.create(workspace, "opencode-go", "Go", key)
    windows = (
        PlanWindow(
            name="5_hours",
            used=Decimal("100"),
            remaining=Decimal("0"),
            limit=Decimal("100"),
            unit="percent",
            status="rate-limited",
            percent=Decimal("100"),
            key="rolling",
        ),
    )
    observed = NOW - timedelta(minutes=5)
    await world.plans.record(
        PlanSnapshot(
            connection_id=go.id,
            provider="opencode-go",
            windows=windows,
            observed_at=observed,
            plan="opencode-go",
            source="opencode-go-usage",
            state=PlanState.UNKNOWN,
            limit_reached=True,
            renews_at=None,
            next_check_at=NOW - timedelta(minutes=1),
            attempts=0,
            code="429",
            kind="rate_limit",
        )
    )
    calls: list[tuple[str, str]] = []
    handler = usage_handler(
        calls,
        opencode=httpx.Response(500, json={"error": {"message": "boom"}}),
    )
    schedule = BackoffSchedule(
        start=timedelta(minutes=15),
        factor=2,
        cap=timedelta(hours=8),
    )
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        refresher = PlanUsageRefresher(
            world.store,
            world.plans,
            client,
            backoff=schedule,
            clock=lambda: world.now[0],
        )
        stored_first = await refresher.run_due()
        assert all(snapshot.connection_id != go.id for snapshot in stored_first)
        ours = [url for url, auth in calls if auth == f"Bearer {key}"]
        assert ours == [OPENCODE_GO_USAGE_URL]
        first = await world.plans.get(go.id, workspace=workspace, raw=True)
        assert first is not None
        assert first.state is PlanState.UNKNOWN
        assert first.limit_reached is True
        assert first.renews_at is None
        assert first.windows == windows
        assert first.observed_at == observed
        assert first.code == "429"
        assert first.kind == "rate_limit"
        assert first.attempts == 1
        assert first.next_check_at == NOW + timedelta(minutes=15)

        world.now[0] = NOW + timedelta(seconds=60)
        stored_early = await refresher.run_due()
        assert all(snapshot.connection_id != go.id for snapshot in stored_early)
        assert [url for url, auth in calls if auth == f"Bearer {key}"] == [OPENCODE_GO_USAGE_URL]

        world.now[0] = NOW + timedelta(minutes=15)
        stored_second = await refresher.run_due()
        assert all(snapshot.connection_id != go.id for snapshot in stored_second)
        ours = [url for url, auth in calls if auth == f"Bearer {key}"]
        assert ours == [OPENCODE_GO_USAGE_URL, OPENCODE_GO_USAGE_URL]
        second = await world.plans.get(go.id, workspace=workspace, raw=True)
        assert second is not None
        assert second.attempts == 2
        assert second.next_check_at == NOW + timedelta(minutes=15) + timedelta(minutes=30)
        assert second.windows == windows
        assert second.observed_at == observed
        assert second.renews_at is None
        assert_no_secrets(str(second), key)


async def test_failed_first_refresh_without_snapshot_uses_backoff(world: World) -> None:
    world.now[0] = NOW
    workspace = await world.workspace()
    key = "sk-first-refresh-backoff-unique-00001"
    go = await world.create(workspace, "opencode-go", "Go", key)
    calls: list[tuple[str, str]] = []
    handler = usage_handler(
        calls,
        opencode=httpx.Response(500, json={"error": {"message": "boom"}}),
    )
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        refresher = PlanUsageRefresher(
            world.store,
            world.plans,
            client,
            clock=lambda: world.now[0],
        )
        assert all(snapshot.connection_id != go.id for snapshot in await refresher.run_due())
        ours = [url for url, auth in calls if auth == f"Bearer {key}"]
        assert ours == [OPENCODE_GO_USAGE_URL]
        assert await world.plans.get(go.id, workspace=workspace, raw=True) is None

        # Still inside the 15 minute first backoff: no 60s retry hammer.
        for seconds in (60, 120, 14 * 60 + 59):
            world.now[0] = NOW + timedelta(seconds=seconds)
            assert all(snapshot.connection_id != go.id for snapshot in await refresher.run_due())
        ours = [url for url, auth in calls if auth == f"Bearer {key}"]
        assert ours == [OPENCODE_GO_USAGE_URL]
        assert await world.plans.get(go.id, workspace=workspace, raw=True) is None

        # The next attempt is due after the configured first wait, then doubles.
        world.now[0] = NOW + BACKOFF_START
        assert all(snapshot.connection_id != go.id for snapshot in await refresher.run_due())
        ours = [url for url, auth in calls if auth == f"Bearer {key}"]
        assert ours == [OPENCODE_GO_USAGE_URL, OPENCODE_GO_USAGE_URL]
        world.now[0] = NOW + BACKOFF_START + timedelta(minutes=29, seconds=59)
        assert all(snapshot.connection_id != go.id for snapshot in await refresher.run_due())
        ours = [url for url, auth in calls if auth == f"Bearer {key}"]
        assert len(ours) == 2
        world.now[0] = NOW + BACKOFF_START + timedelta(minutes=30)
        assert all(snapshot.connection_id != go.id for snapshot in await refresher.run_due())
        ours = [url for url, auth in calls if auth == f"Bearer {key}"]
        assert len(ours) == 3


async def test_first_refresh_backoff_map_is_not_shared_between_refresher_instances(
    world: World,
) -> None:
    world.now[0] = NOW
    workspace = await world.workspace()
    key = "sk-first-refresh-instances-unique-01"
    go = await world.create(workspace, "opencode-go", "Go", key)
    calls: list[tuple[str, str]] = []
    handler = usage_handler(
        calls,
        opencode=httpx.Response(500, json={"error": {"message": "boom"}}),
    )

    def ours() -> list[str]:
        return [url for url, auth in calls if auth == f"Bearer {key}"]

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        first = PlanUsageRefresher(world.store, world.plans, client, clock=lambda: world.now[0])
        second = PlanUsageRefresher(world.store, world.plans, client, clock=lambda: world.now[0])
        await first.run_due()
        assert ours() == [OPENCODE_GO_USAGE_URL]

        world.now[0] = NOW + timedelta(seconds=60)
        await first.run_due()
        assert ours() == [OPENCODE_GO_USAGE_URL]

        await second.run_due()
        assert ours() == [OPENCODE_GO_USAGE_URL, OPENCODE_GO_USAGE_URL]
        assert await world.plans.get(go.id, workspace=workspace, raw=True) is None

        world.now[0] = NOW + timedelta(seconds=120)
        await second.run_due()
        assert len(ours()) == 2


async def test_first_refresh_backoff_entry_is_cleared_when_connection_is_disabled(
    world: World,
) -> None:
    world.now[0] = NOW
    workspace = await world.workspace()
    key = "sk-first-refresh-removal-unique-01"
    go = await world.create(workspace, "opencode-go", "Go", key)
    calls: list[tuple[str, str]] = []
    handler = usage_handler(
        calls,
        opencode=httpx.Response(500, json={"error": {"message": "boom"}}),
    )

    def ours() -> list[str]:
        return [url for url, auth in calls if auth == f"Bearer {key}"]

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        refresher = PlanUsageRefresher(world.store, world.plans, client, clock=lambda: world.now[0])
        await refresher.run_due()
        assert ours() == [OPENCODE_GO_USAGE_URL]

        world.now[0] = NOW + timedelta(seconds=60)
        await world.store.update(workspace, go.id, enabled=False)
        await refresher.run_due()
        assert ours() == [OPENCODE_GO_USAGE_URL]

        world.now[0] = NOW + timedelta(seconds=120)
        await world.store.update(workspace, go.id, enabled=True)
        await refresher.run_due()
        assert ours() == [OPENCODE_GO_USAGE_URL, OPENCODE_GO_USAGE_URL]


async def test_first_refresh_success_clears_no_snapshot_retry(world: World) -> None:
    world.now[0] = NOW
    workspace = await world.workspace()
    key = "sk-first-refresh-recovery-unique-01"
    go = await world.create(workspace, "opencode-go", "Go", key)
    failing = usage_handler([], opencode=httpx.Response(500, json={"error": {"message": "boom"}}))
    async with httpx.AsyncClient(transport=httpx.MockTransport(failing)) as client:
        failing_refresher = PlanUsageRefresher(
            world.store, world.plans, client, clock=lambda: world.now[0]
        )
        await failing_refresher.run_due()
    assert await world.plans.get(go.id, workspace=workspace, raw=True) is None

    calls: list[tuple[str, str]] = []
    working = usage_handler(calls, opencode=OPENCODE_OK)
    world.now[0] = NOW + BACKOFF_START
    async with httpx.AsyncClient(transport=httpx.MockTransport(working)) as client:
        refresher = PlanUsageRefresher(world.store, world.plans, client, clock=lambda: world.now[0])
        stored = await refresher.run_due()
    assert any(snapshot.connection_id == go.id for snapshot in stored)
    assert [url for url, auth in calls if auth == f"Bearer {key}"] == [OPENCODE_GO_USAGE_URL]
    saved = await world.plans.get(go.id, workspace=workspace, raw=True)
    assert saved is not None and saved.state is PlanState.OK

    # A later failure is now scheduled through the row's snapshot, not the no-row map.
    world.now[0] = NOW + BACKOFF_START + timedelta(hours=2)
    broken_calls: list[tuple[str, str]] = []
    broken = usage_handler(
        broken_calls,
        opencode=httpx.Response(500, json={"error": {"message": "boom"}}),
    )
    async with httpx.AsyncClient(transport=httpx.MockTransport(broken)) as client:
        again = PlanUsageRefresher(world.store, world.plans, client, clock=lambda: world.now[0])
        await again.run_due()
    assert await world.plans.get(go.id, workspace=workspace, raw=True) is not None
    assert [url for url, auth in broken_calls if auth == f"Bearer {key}"] == [OPENCODE_GO_USAGE_URL]


async def test_failed_background_refresh_after_expired_renewal_waits_for_backoff(
    world: World,
) -> None:
    world.now[0] = NOW
    workspace = await world.workspace()
    key = "sk-expired-refresh-backoff-unique-1"
    go = await world.create(workspace, "opencode-go", "Go", key)
    renews = NOW - timedelta(minutes=1)
    observed = NOW - timedelta(minutes=10)
    await world.plans.record(
        PlanSnapshot(
            connection_id=go.id,
            provider="opencode-go",
            observed_at=observed,
            plan="opencode-go",
            source="opencode-go-usage",
            state=PlanState.EXHAUSTED,
            limit_reached=True,
            renews_at=renews,
            next_check_at=renews,
            attempts=0,
        )
    )
    calls: list[tuple[str, str]] = []
    handler = usage_handler(
        calls,
        opencode=httpx.Response(500, json={"error": {"message": "boom"}}),
    )
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        refresher = PlanUsageRefresher(
            world.store,
            world.plans,
            client,
            clock=lambda: world.now[0],
        )
        stored_first = await refresher.run_due()
        assert all(snapshot.connection_id != go.id for snapshot in stored_first)
        assert [url for url, auth in calls if auth == f"Bearer {key}"] == [OPENCODE_GO_USAGE_URL]
        stored = await world.plans.get(go.id, workspace=workspace, raw=True)
        assert stored is not None
        assert stored.state is PlanState.EXHAUSTED
        assert stored.observed_at == observed
        assert stored.renews_at == renews
        assert stored.next_check_at == NOW + BACKOFF_START
        assert stored.attempts == 1

        world.now[0] = NOW + timedelta(seconds=60)
        stored_early = await refresher.run_due()
        assert all(snapshot.connection_id != go.id for snapshot in stored_early)
        assert [url for url, auth in calls if auth == f"Bearer {key}"] == [OPENCODE_GO_USAGE_URL]


async def test_failed_refresh_cas_does_not_overwrite_newer_provider_data(world: World) -> None:
    world.now[0] = NOW
    workspace = await world.workspace()
    key = "sk-failed-refresh-cas-unique-key-001"
    go = await world.create(workspace, "opencode-go", "Go", key)
    await world.plans.record(
        PlanSnapshot(
            connection_id=go.id,
            provider="opencode-go",
            observed_at=NOW - timedelta(minutes=5),
            plan="opencode-go",
            source="opencode-go-usage",
            state=PlanState.UNKNOWN,
            limit_reached=True,
            renews_at=None,
            next_check_at=NOW - timedelta(minutes=1),
            attempts=0,
        )
    )
    stale = await world.plans.get(go.id, workspace=workspace, raw=True)
    assert stale is not None
    newer = await world.plans.record(
        PlanSnapshot(
            connection_id=go.id,
            provider="opencode-go",
            observed_at=NOW,
            plan="opencode-go",
            source="serving",
            state=PlanState.OK,
            limit_reached=False,
            renews_at=None,
            next_check_at=None,
            attempts=0,
        )
    )
    assert newer is not None
    deferred = await world.plans.defer_refresh(go.id, previous=stale, at=NOW)
    assert deferred is None
    current = await world.plans.get(go.id, workspace=workspace, raw=True)
    assert current is not None
    assert current.state is PlanState.OK
    assert current.limit_reached is False
    assert current.observed_at == NOW
    assert current.next_check_at is None
    assert current.revision == newer.revision


async def test_usage_route_allows_every_member_and_enforces_workspace_isolation(
    world: World,
) -> None:
    world.now[0] = NOW
    ours, theirs = await world.workspace(), await world.workspace()
    mine = await world.create(ours, "openrouter", "Mine", ROUTER_KEY)
    await world.create(theirs, "openrouter", "Theirs", "sk-theirs-secret-key-0001")
    await world.plans.record(
        PlanSnapshot(
            connection_id=mine.id,
            provider="openrouter",
            observed_at=NOW,
            plan="credits",
            source="openrouter-credits",
            state=PlanState.OK,
            windows=(),
        )
    )
    for who in ("owner", "admin", "developer", "viewer"):
        reply = await world.usage(ours, who)
        assert reply.status_code == 200, (who, reply.text)
        assert reply.headers["cache-control"] == "no-store"
        assert [item["id"] for item in reply.json()["connections"]] == [str(mine.id)]
        assert_no_secrets(reply.text, ROUTER_KEY, "sk-theirs-secret-key-0001")
    assert (await world.usage(ours, "nobody")).status_code == 401
    stolen = await world.client.get(world.path(ours), headers=world.headers(theirs, "owner"))
    assert (stolen.status_code, stolen.json()["code"]) == (404, "NOT_FOUND")


async def test_cross_workspace_usage_read_is_not_found(world: World) -> None:
    world.now[0] = NOW
    ours, theirs = await world.workspace(), await world.workspace()
    await world.create(ours, "opencode-go", "Ours", GO_KEY)
    reply = await world.usage(ours, "owner")
    assert reply.status_code == 200
    # A member of another workspace gets the same NOT_FOUND as for a missing workspace.
    foreign = await world.client.get(world.path(ours), headers=world.headers(theirs, "owner"))
    assert (foreign.status_code, foreign.json()["code"]) == (404, "NOT_FOUND")
    assert (
        await world.client.get(world.path("ws_none"), headers=world.headers(theirs, "owner"))
    ).json() == foreign.json()
    assert_no_secrets(foreign.text, GO_KEY)


async def test_keep_plan_usage_runs_until_cancelled_and_logs_failures(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    started = asyncio.Event()
    runs = 0

    class FakeRefresher:
        async def run_due(self, at: datetime | None = None) -> list[PlanSnapshot]:
            nonlocal runs
            runs += 1
            if runs == 1:
                raise RuntimeError("a failure must not stop the loop or leak a key")
            started.set()
            return []

    task = asyncio.create_task(
        keep_plan_usage(cast(PlanUsageRefresher, FakeRefresher()), check_seconds=0.01)
    )
    await asyncio.wait_for(started.wait(), timeout=2)
    assert runs >= 2
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert task.cancelled()
    assert task.done()
    assert "plan usage refresh failed unexpectedly" in caplog.text
    assert runs >= 2


async def test_forbidden_limit_observations_keep_provider_details(world: World) -> None:
    world.now[0] = NOW
    workspace = await world.workspace()
    go = await world.create(workspace, "opencode-go", "Go", GO_KEY)
    router = await world.create(workspace, "openrouter", "Paid", ROUTER_KEY)

    entitlement = await record_limit_observation(
        world.plans,
        connection_id=go.id,
        provider="opencode-go",
        status=403,
        body={
            "type": "error",
            "error": {
                "type": "EntitlementError",
                "message": "OpenCode Go subscription required.",
            },
        },
        at=NOW,
    )
    assert entitlement is not None
    assert entitlement.state is PlanState.UNKNOWN
    assert entitlement.kind == "entitlement"
    assert entitlement.limit_reached is True
    assert entitlement.renews_at is None
    assert entitlement.next_check_at == NOW + BACKOFF_START

    resets = NOW + timedelta(minutes=10)
    budget = await record_limit_observation(
        world.plans,
        connection_id=router.id,
        provider="openrouter",
        status=403,
        body={
            "error": {
                "code": 403,
                "message": "Budget limit exceeded",
                "metadata": {
                    "limit_source": "openrouter_guardrail_budget",
                    "resets_at": resets.isoformat(),
                },
            }
        },
        at=NOW,
    )
    assert budget is not None
    assert budget.state is PlanState.EXHAUSTED
    assert budget.kind == "spend_limit"
    assert budget.limit_reached is True
    assert budget.renews_at == resets
    assert budget.next_check_at == resets
    assert budget.attempts == 0


async def test_calls_observer_receives_a_refusal_and_never_breaks_the_call(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    connection_id = uuid.uuid4()
    observed: list[tuple[uuid.UUID | None, str | None, int | None]] = []

    class RefusingProvider:
        async def open(
            self, fmt: object, body: bytes, *, stream: bool, sent: object = None
        ) -> object:
            raise ProviderRefused(429)

    class NoRest:
        def rest(self, model: str, *, not_private: bool = False, **_: Any) -> None:
            return None

    class FakeLedger:
        async def release(self, hold: Hold, code: str, session: object) -> None:
            return None

    async def observe(plan: Plan, exc: ProviderRefused) -> None:
        observed.append((plan.connection_id, plan.connection_provider, exc.status))

    calls = Calls(
        cast(Ledger, FakeLedger()),
        cast(OpenRouter, RefusingProvider()),
        NoRest(),
        1.0,
        lambda work: asyncio.create_task(work),
        observe_refusal=observe,
    )
    plan = Plan(
        model="test/model",
        effort=None,
        payload=b"{}",
        held_nanos=1,
        decision={"data_collection": "allow", "reason": "test"},
        session=None,
        connection_id=connection_id,
        connection_provider="opencode-go",
    )
    call = Call(
        fmt=FORMATS[0],
        hold=Hold(uuid.uuid4(), uuid.uuid4()),
        plan=plan,
        backups=(),
        keep_reply=False,
    )
    with pytest.raises(ApiError) as caught:
        await calls._whole(call)
    assert caught.value.status == 429
    assert observed == [(connection_id, "opencode-go", 429)]

    async def broken(plan: Plan, exc: ProviderRefused) -> None:
        raise RuntimeError("observer failed")

    calls_broken = Calls(
        cast(Ledger, FakeLedger()),
        cast(OpenRouter, RefusingProvider()),
        NoRest(),
        1.0,
        lambda work: asyncio.create_task(work),
        observe_refusal=broken,
    )
    with pytest.raises(ApiError) as still_refused:
        await calls_broken._whole(call)
    assert still_refused.value.status == 429
    assert "plan usage observation failed: RuntimeError" in caplog.text


def app_env(database_url: str, pool_file: Path, **extra: str) -> dict[str, str]:
    return {
        "HEIMDALL_DATABASE_URL": database_url,
        "HEIMDALL_API_KEY": "k" * 32,
        "OPENROUTER_API_KEY": "stand-in",
        "HEIMDALL_WORKSPACE_ID": "ws-plan",
        "HEIMDALL_CAP_USD": "1",
        "HEIMDALL_POOL_FILE": str(pool_file),
        "HEIMDALL_CONNECTION_SECRET": SEED,
        **extra,
    }


async def test_app_lifespan_starts_and_cancels_the_plan_refresher(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pool_file = tmp_path / "pool.json"
    pool_file.write_text(json.dumps(POOL))
    async with new_database() as database:
        off = app_module.create_app(
            load_settings(app_env(database.url, pool_file, HEIMDALL_OFFER_INTERVAL_S="0"))
        )
        async with off.router.lifespan_context(off):
            assert isinstance(off.state.plan_refresher, PlanUsageRefresher)
            assert isinstance(off.state.plan_usage, PlanUsageStore)

        started = asyncio.Event()
        stopped = asyncio.Event()

        async def fake_keep(refresher: PlanUsageRefresher, *, check_seconds: float = 60.0) -> None:
            assert isinstance(refresher, PlanUsageRefresher)
            started.set()
            try:
                await asyncio.Event().wait()
            finally:
                stopped.set()

        monkeypatch.setattr(app_module, "keep_plan_usage", fake_keep)
        on = app_module.create_app(
            load_settings(app_env(database.url, pool_file, HEIMDALL_OFFER_INTERVAL_S="60"))
        )
        async with on.router.lifespan_context(on):
            await asyncio.wait_for(started.wait(), timeout=2)
        assert stopped.is_set()
        assert off.state.plan_refresher is not on.state.plan_refresher


async def test_show_plan_snapshot_without_a_snapshot_is_unknown_and_safe() -> None:
    shown = show_plan_snapshot(None, provider="opencode-go")
    assert shown["state"] == "unknown"
    assert shown["windows"] == []
    assert shown["renews_at"] is None
    assert shown["next_check_at"] is None
    assert_no_secrets(json.dumps(shown), GO_KEY, ROUTER_KEY, SEED)


def test_plan_backoff_settings_defaults_overrides_and_validation() -> None:
    base = {
        "HEIMDALL_DATABASE_URL": "postgresql://u:pass@db.example/x",
        "HEIMDALL_API_KEY": "k" * 32,
        "OPENROUTER_API_KEY": "provider-secret",
        "HEIMDALL_WORKSPACE_ID": "ws",
        "HEIMDALL_CAP_USD": "1",
    }
    plain = load_settings(base)
    assert (
        plain.plan_backoff_start_s,
        plain.plan_backoff_factor,
        plain.plan_backoff_cap_s,
    ) == (900.0, 2, 28800.0)
    assert plain.plan_backoff == BackoffSchedule(
        start=timedelta(minutes=15), factor=2, cap=timedelta(hours=8)
    )
    custom = load_settings(
        base
        | {
            "HEIMDALL_PLAN_BACKOFF_START_S": "60",
            "HEIMDALL_PLAN_BACKOFF_FACTOR": "3",
            "HEIMDALL_PLAN_BACKOFF_CAP_S": "600",
        }
    )
    assert [custom.plan_backoff.delay(step) for step in range(4)] == [
        timedelta(seconds=60),
        timedelta(seconds=180),
        timedelta(seconds=540),
        timedelta(seconds=600),
    ]
    for bad in (
        {"HEIMDALL_PLAN_BACKOFF_START_S": "0"},
        {"HEIMDALL_PLAN_BACKOFF_START_S": "many"},
        {"HEIMDALL_PLAN_BACKOFF_CAP_S": "-1"},
        {"HEIMDALL_PLAN_BACKOFF_FACTOR": "0"},
        {"HEIMDALL_PLAN_BACKOFF_FACTOR": "many"},
    ):
        with pytest.raises(ConfigError):
            load_settings(base | bad)


async def test_stale_background_refresh_does_not_overwrite_a_newer_error(world: World) -> None:
    world.now[0] = NOW
    workspace = await world.workspace()
    key = "sk-stale-refresh-unique-key-00001"
    go = await world.create(workspace, "opencode-go", "Go", key)
    started = asyncio.Event()
    release = asyncio.Event()

    async def handler(request: httpx.Request) -> httpx.Response:
        if request.headers.get("authorization") == f"Bearer {key}":
            started.set()
            await release.wait()
        if str(request.url) == OPENCODE_GO_USAGE_URL:
            return httpx.Response(200, json=OPENCODE_OK)
        return httpx.Response(
            200,
            json={"data": {"total_credits": 100, "total_usage": 10}},
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        refresher = PlanUsageRefresher(world.store, world.plans, client, clock=lambda: world.now[0])
        running = asyncio.create_task(refresher.run_due())
        await asyncio.wait_for(started.wait(), timeout=5)
        newer = await record_limit_observation(
            world.plans,
            connection_id=go.id,
            provider="opencode-go",
            status=429,
            body={"error": {"type": "rate_limit_error"}},
            at=NOW + timedelta(seconds=1),
        )
        assert newer is not None
        assert newer.state is PlanState.LIMITED
        release.set()
        written = await running
    assert all(snapshot.connection_id != go.id for snapshot in written)
    stored = await world.plans.get(go.id, workspace=workspace, at=NOW + timedelta(seconds=2))
    assert stored is not None
    assert stored.state is PlanState.LIMITED
    assert stored.limit_reached is True
    assert stored.renews_at is None
    assert stored.attempts == 1
    assert stored.next_check_at == NOW + timedelta(seconds=1) + BACKOFF_START


async def test_two_workers_do_not_duplicate_a_plan_refresh(world: World) -> None:
    world.now[0] = NOW
    workspace = await world.workspace()
    key = "sk-lease-refresh-unique-key-00001"
    go = await world.create(workspace, "opencode-go", "Go", key)
    started = asyncio.Event()
    release = asyncio.Event()
    our_calls = 0

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal our_calls
        if request.headers.get("authorization") == f"Bearer {key}":
            our_calls += 1
            started.set()
            await release.wait()
        if str(request.url) == OPENCODE_GO_USAGE_URL:
            return httpx.Response(200, json=OPENCODE_OK)
        return httpx.Response(
            200,
            json={"data": {"total_credits": 100, "total_usage": 10}},
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        first = PlanUsageRefresher(world.store, world.plans, client, clock=lambda: world.now[0])
        second = PlanUsageRefresher(world.store, world.plans, client, clock=lambda: world.now[0])
        running = asyncio.create_task(first.run_due())
        await asyncio.wait_for(started.wait(), timeout=5)
        other = await second.run_due()
        assert all(snapshot.connection_id != go.id for snapshot in other)
        release.set()
        written = await running
    assert our_calls == 1
    assert any(snapshot.connection_id == go.id for snapshot in written)
    stored = await world.plans.get(go.id, workspace=workspace, at=NOW)
    assert stored is not None
    assert stored.state is PlanState.OK
    assert stored.attempts == 0


async def test_newer_successful_refresh_clears_error_limit_and_attempts(world: World) -> None:
    world.now[0] = NOW
    workspace = await world.workspace()
    key = "sk-success-refresh-unique-key-0001"
    go = await world.create(workspace, "opencode-go", "Go", key)
    failed = await record_limit_observation(
        world.plans,
        connection_id=go.id,
        provider="opencode-go",
        status=402,
        body={"error": {"message": "Monthly quota exceeded"}},
        at=NOW,
    )
    assert failed is not None
    assert failed.state is PlanState.UNKNOWN
    assert failed.attempts == 1
    world.now[0] = NOW + BACKOFF_START
    calls: list[tuple[str, str]] = []
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(usage_handler(calls, opencode=OPENCODE_OK))
    ) as client:
        refresher = PlanUsageRefresher(
            world.store,
            world.plans,
            client,
            interval=timedelta(hours=1),
            clock=lambda: world.now[0],
        )
        written = await refresher.run_due()
    assert any((OPENCODE_GO_USAGE_URL, f"Bearer {key}") == (url, auth) for url, auth in calls)
    ours = next(snapshot for snapshot in written if snapshot.connection_id == go.id)
    assert ours.state is PlanState.OK
    assert ours.limit_reached is False
    assert ours.renews_at is None
    assert ours.next_check_at is None
    assert ours.attempts == 0
    assert ours.error is None
    assert ours.detail is None
    assert ours.code is None
    assert ours.kind is None


async def test_success_observation_clears_error_limit_but_not_known_renewal(
    world: World,
) -> None:
    world.now[0] = NOW
    workspace = await world.workspace()
    made = await world.create(workspace, "openai", "OpenAI", "sk-success-serving-unique-key-01")
    limited = await record_limit_observation(
        world.plans,
        connection_id=made.id,
        provider="openai",
        status=429,
        body={"error": {"type": "rate_limit_error"}},
        at=NOW,
    )
    assert limited is not None
    assert limited.state is PlanState.LIMITED
    assert limited.attempts == 1
    cleared = await record_call_success(
        world.plans,
        connection_id=made.id,
        provider="openai",
        at=NOW + timedelta(seconds=1),
    )
    assert cleared is not None
    assert cleared.state is PlanState.OK
    assert cleared.limit_reached is False
    assert cleared.attempts == 0
    assert cleared.error is None
    assert cleared.detail is None
    assert cleared.code is None
    assert cleared.kind is None

    explicit = await record_limit_observation(
        world.plans,
        connection_id=made.id,
        provider="openai",
        status=429,
        headers={"x-ratelimit-reset": (NOW + timedelta(hours=1)).isoformat()},
        body={"error": {"type": "rate_limit_error"}},
        at=NOW + timedelta(seconds=2),
    )
    assert explicit is not None
    assert explicit.state is PlanState.LIMITED
    assert explicit.renews_at == NOW + timedelta(hours=1)
    kept = await record_call_success(
        world.plans,
        connection_id=made.id,
        provider="openai",
        at=NOW + timedelta(seconds=3),
    )
    assert kept is None
    stored = await world.plans.get(made.id, workspace=workspace, at=NOW + timedelta(seconds=3))
    assert stored is not None
    assert stored.state is PlanState.LIMITED
    assert stored.limit_reached is True
    assert stored.renews_at == NOW + timedelta(hours=1)


async def test_many_try_now_presses_at_once_all_answer(world: World) -> None:
    """Twice the pool's size: a press must not hold one connection while it takes another."""
    world.now[0] = NOW
    ours = await world.workspace()
    go = await world.create(ours, "opencode-go", "Go", "sk-try-now-many-unique-key-00001")
    async with asyncio.timeout(8):
        replies = await asyncio.gather(*(world.try_now(ours, go.id) for _ in range(20)))
    assert {reply.status_code for reply in replies} == {409}, replies[0].text


async def test_try_now_roles_scope_and_conflicts(world: World) -> None:
    world.now[0] = NOW
    ours, theirs = await world.workspace(), await world.workspace()
    key = "sk-try-now-role-unique-key-00001"
    go = await world.create(ours, "opencode-go", "Go", key)

    assert (await world.try_now(ours, go.id, "nobody")).status_code == 401
    for who in ("viewer", "developer"):
        denied = await world.try_now(ours, go.id, who)
        assert denied.status_code == 403
        assert_no_secrets(denied.text, key)
    not_limited = await world.try_now(ours, go.id)
    assert not_limited.status_code == 409
    assert not_limited.json()["code"] == "NOT_LIMITED"
    assert "not limited" in not_limited.json()["message"].lower()
    foreign = await world.try_now(theirs, go.id)
    assert (foreign.status_code, foreign.json()["code"]) == (404, "NOT_FOUND")

    recorded = await record_limit_observation(
        world.plans,
        connection_id=go.id,
        provider="opencode-go",
        status=429,
        body={"error": {"type": "rate_limit_error"}},
        at=NOW,
    )
    assert recorded is not None
    assert recorded.attempts == 1
    for who in ("viewer", "developer"):
        denied = await world.try_now(ours, go.id, who)
        assert denied.status_code == 403
        assert_no_secrets(denied.text, key)
    for who in ("owner", "admin"):
        reply = await world.try_now(ours, go.id, who)
        assert reply.status_code == 200, reply.text
        assert reply.headers["cache-control"] == "no-store"
        shown = reply.json()
        assert shown["id"] == str(go.id)
        assert shown["state"] == "limited"
        assert shown["limit_reached"] is True
        assert shown["renews_at"] is None
        assert shown["next_check_at"] == NOW.isoformat()
        assert shown["attempts"] == 1
        assert_no_secrets(reply.text, key)

    raw = await world.plans.get(go.id, workspace=ours, raw=True)
    assert raw is not None
    assert raw.limit_reached is True
    assert raw.renews_at is None
    assert raw.next_check_at == NOW
    assert raw.attempts == 1
    snapshots = await world.plans.for_workspace(ours, at=NOW)
    states = plan_states(snapshots, NOW)
    assert states[go.id].used_up is False

    renews = NOW + timedelta(hours=2)
    known = await record_limit_observation(
        world.plans,
        connection_id=go.id,
        provider="opencode-go",
        status=429,
        headers={"x-ratelimit-reset": renews.isoformat()},
        body={"error": {"type": "rate_limit_error"}},
        at=NOW + timedelta(seconds=1),
    )
    assert known is not None
    assert known.renews_at == renews
    refused = await world.try_now(ours, go.id)
    assert refused.status_code == 409
    assert refused.json()["code"] == "KNOWN_RESET_TIME"
    assert "known reset time" in refused.json()["message"].lower()
    after = await world.plans.get(go.id, workspace=ours, raw=True)
    assert after is not None
    assert after.renews_at == renews
    assert after.limit_reached is True

    await world.plans.record(
        PlanSnapshot(
            connection_id=go.id,
            provider="opencode-go",
            observed_at=NOW + timedelta(seconds=2),
            source="success",
            state=PlanState.OK,
            limit_reached=False,
        )
    )
    again = await world.try_now(ours, go.id)
    assert again.status_code == 409
    assert again.json()["code"] == "NOT_LIMITED"
    assert "not limited" in again.json()["message"].lower()


async def test_try_now_treats_an_expired_stored_renewal_as_not_limited(world: World) -> None:
    world.now[0] = NOW
    workspace = await world.workspace()
    key = "sk-try-now-expired-unique-key-0001"
    go = await world.create(workspace, "opencode-go", "Go", key)
    renews = NOW - timedelta(minutes=1)
    recorded = await world.plans.record(
        PlanSnapshot(
            connection_id=go.id,
            provider="opencode-go",
            observed_at=NOW - timedelta(minutes=10),
            plan="opencode-go",
            source="opencode-go-usage",
            state=PlanState.EXHAUSTED,
            limit_reached=True,
            renews_at=renews,
            next_check_at=renews,
            attempts=0,
        )
    )
    assert recorded is not None
    effective = await world.plans.get(go.id, workspace=workspace, at=NOW)
    assert effective is not None
    assert effective.state is PlanState.OK
    assert effective.limit_reached is False
    reply = await world.try_now(workspace, go.id)
    assert reply.status_code == 409
    assert reply.json()["code"] == "NOT_LIMITED"
    assert "not limited" in reply.json()["message"].lower()
    raw = await world.plans.get(go.id, workspace=workspace, raw=True)
    assert raw is not None
    assert raw.renews_at == renews
    assert_no_secrets(reply.text, key)


async def test_try_now_makes_refresh_due_and_a_failed_probe_grows_backoff(
    world: World,
) -> None:
    world.now[0] = NOW
    workspace = await world.workspace()
    key = "sk-try-now-probe-unique-key-00001"
    go = await world.create(workspace, "opencode-go", "Go", key)
    first = await record_limit_observation(
        world.plans,
        connection_id=go.id,
        provider="opencode-go",
        status=429,
        body={"error": {"type": "rate_limit_error"}},
        at=NOW,
    )
    assert first is not None
    assert first.state is PlanState.LIMITED
    assert first.attempts == 1
    assert first.renews_at is None
    probe = await world.try_now(workspace, go.id)
    assert probe.status_code == 200, probe.text
    assert probe.json()["next_check_at"] == NOW.isoformat()
    assert probe.json()["limit_reached"] is True
    assert probe.json()["renews_at"] is None
    assert probe.json()["attempts"] == 1

    calls: list[tuple[str, str]] = []
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(usage_handler(calls, opencode=OPENCODE_OK))
    ) as client:
        refresher = PlanUsageRefresher(
            world.store,
            world.plans,
            client,
            interval=timedelta(hours=1),
            clock=lambda: world.now[0],
        )
        written = await refresher.run_due()
    assert any((url, auth) == (OPENCODE_GO_USAGE_URL, f"Bearer {key}") for url, auth in calls)
    assert any(snapshot.connection_id == go.id for snapshot in written)

    other_workspace = await world.workspace()
    other_key = "sk-try-now-probe-unique-key-00002"
    other = await world.create(other_workspace, "opencode-go", "Go", other_key)
    started = await record_limit_observation(
        world.plans,
        connection_id=other.id,
        provider="opencode-go",
        status=402,
        body={"error": {"message": "Monthly quota exceeded"}},
        at=NOW,
    )
    assert started is not None
    assert started.state is PlanState.UNKNOWN
    assert started.attempts == 1
    assert started.renews_at is None
    probe_other = await world.try_now(other_workspace, other.id)
    assert probe_other.status_code == 200, probe_other.text
    failed = await record_limit_observation(
        world.plans,
        connection_id=other.id,
        provider="opencode-go",
        status=429,
        body={"error": {"type": "rate_limit_error"}},
        at=NOW + timedelta(seconds=1),
    )
    assert failed is not None
    assert failed.state is PlanState.LIMITED
    assert failed.limit_reached is True
    assert failed.attempts == 2
    assert failed.renews_at is None
    assert failed.next_check_at == NOW + timedelta(seconds=1) + timedelta(minutes=30)


async def test_limit_observation_stores_no_raw_provider_text_and_api_hides_it(
    world: World,
) -> None:
    world.now[0] = NOW
    workspace = await world.workspace()
    key = "sk-safe-storage-unique-key-00001"
    go = await world.create(workspace, "opencode-go", "Go", key)
    raw_secret = "sk-raw-provider-body-secret-never-show"
    raw_message = f"quota exhausted for {raw_secret} <script>raw()</script>"
    recorded = await record_limit_observation(
        world.plans,
        connection_id=go.id,
        provider="opencode-go",
        status=429,
        headers={"Retry-After": "30"},
        body={
            "error": {
                "message": raw_message,
                "code": raw_secret,
                "detail": raw_message,
                "metadata": {"raw": raw_secret},
            },
            "choices": [{"error": {"message": raw_message}}],
        },
        at=NOW,
    )
    assert recorded is not None
    assert recorded.error is None
    assert recorded.detail is None
    assert raw_secret not in repr(recorded)
    assert "<script>" not in repr(recorded)
    row = await world.pool.fetchrow("SELECT * FROM core.plan_usage WHERE connection_id = $1", go.id)
    assert row is not None
    stored_text = json.dumps({name: str(value) for name, value in dict(row).items()})
    assert_no_secrets(stored_text, raw_secret)
    assert "<script>" not in stored_text

    reply = await world.usage(workspace)
    assert reply.status_code == 200, reply.text
    assert_no_secrets(reply.text, key, raw_secret)
    assert "<script>" not in reply.text
    assert "plan limit:" not in reply.text
    [shown] = reply.json()["connections"]
    assert "error" not in shown
    assert "detail" not in shown

    risky = PlanSnapshot(
        connection_id=go.id,
        provider="opencode-go",
        observed_at=NOW,
        source="error",
        state=PlanState.UNKNOWN,
        limit_reached=True,
        renews_at=None,
        next_check_at=NOW + BACKOFF_START,
        error=raw_message,
        detail=raw_message,
        code=raw_secret,
        kind=raw_secret,
    )
    shown_risky = show_plan_snapshot(risky, provider="opencode-go", connection_id=go.id)
    risky_text = json.dumps(shown_risky)
    assert_no_secrets(risky_text, raw_secret)
    assert "<script>" not in risky_text
    assert "error" not in shown_risky
    assert "detail" not in shown_risky
    assert shown_risky["code"] is None
    assert shown_risky["kind"] is None


async def test_plan_usage_renewal_is_due_at_renews_at_even_if_effective_view_cleared(
    world: World,
) -> None:
    world.now[0] = NOW
    workspace = await world.workspace()
    key = "sk-renewal-due-unique-key-000001"
    go = await world.create(workspace, "opencode-go", "Go", key)
    renews = NOW + timedelta(minutes=5)
    await world.plans.record(
        PlanSnapshot(
            connection_id=go.id,
            provider="opencode-go",
            observed_at=NOW,
            plan="opencode-go",
            source="opencode-go-usage",
            state=PlanState.EXHAUSTED,
            limit_reached=True,
            renews_at=renews,
            next_check_at=renews,
            windows=(),
        )
    )
    effective = await world.plans.get(go.id, workspace=workspace, at=renews)
    assert effective is not None
    assert effective.state is PlanState.OK
    assert effective.limit_reached is False
    raw = await world.plans.get(go.id, workspace=workspace, raw=True)
    assert raw is not None
    assert raw.state is PlanState.EXHAUSTED
    assert raw.next_check_at == renews
    world.now[0] = renews
    calls: list[tuple[str, str]] = []
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(usage_handler(calls, opencode=OPENCODE_OK))
    ) as client:
        refresher = PlanUsageRefresher(
            world.store,
            world.plans,
            client,
            interval=timedelta(hours=1),
            clock=lambda: world.now[0],
        )
        await refresher.run_due()
    assert any((url, auth) == (OPENCODE_GO_USAGE_URL, f"Bearer {key}") for url, auth in calls)


async def test_balance_billing_marks_only_this_workspaces_connection_due_once(
    world: World,
) -> None:
    world.now[0] = NOW
    workspace = await world.workspace()
    other = await world.workspace()
    go = await world.create(workspace, "opencode-go", "Go", "sk-balance-due-unique-key-0001")
    await world.plans.record(
        PlanSnapshot(
            connection_id=go.id,
            provider="opencode-go",
            observed_at=NOW,
            source="opencode-go-usage",
            state=PlanState.OK,
            windows=(PlanWindow(name="weekly", remaining=Decimal(5), limit=Decimal(100)),),
        )
    )

    async def age() -> None:
        await world.pool.execute(
            "UPDATE core.plan_usage SET updated_at = now() - interval '6 minutes'"
            " WHERE connection_id = $1",
            go.id,
        )

    async def billed(source: str, asker: str | None, provider: str = "opencode-go") -> bool:
        return await record_serving_usage(
            world.plans,
            connection_id=go.id,
            provider=provider,
            workspace=asker,
            usage={"opencode": {"billing_source": source}},
            at=NOW,
        )

    before = await world.plans.get(go.id, raw=True)
    assert before is not None
    assert not await billed("balance", workspace)  # written too recently
    await age()
    assert not await billed("go", workspace)
    assert not await billed("balance", other)
    assert not await billed("balance", None)
    assert not await billed("balance", workspace, provider="openrouter")
    assert await world.plans.get(go.id, raw=True) == before

    assert await billed("balance", workspace)
    marked = await world.plans.get(go.id, raw=True)
    assert marked == replace(before, next_check_at=NOW)

    calls: list[tuple[str, str]] = []
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(usage_handler(calls, opencode=OPENCODE_OK))
    ) as client:
        refresher = PlanUsageRefresher(
            world.store, world.plans, client, interval=timedelta(hours=1), clock=lambda: NOW
        )
        written = await refresher.run_due()
    assert go.id in {snapshot.connection_id for snapshot in written}
    # The check that just ran holds the next one back.
    assert not await billed("balance", workspace)


async def test_balance_billing_leaves_a_limit_with_unknown_renewal_alone(world: World) -> None:
    workspace = await world.workspace()
    go = await world.create(workspace, "opencode-go", "Go", "sk-balance-limited-unique-key-01")
    await record_limit_observation(
        world.plans,
        connection_id=go.id,
        provider="opencode-go",
        status=429,
        body={"error": {"type": "rate_limit_error"}},
        at=NOW,
    )
    await world.pool.execute(
        "UPDATE core.plan_usage SET updated_at = now() - interval '6 minutes'"
        " WHERE connection_id = $1",
        go.id,
    )
    before = await world.plans.get(go.id, raw=True)
    assert not await world.plans.mark_due(go.id, workspace=workspace, at=NOW)
    assert await world.plans.get(go.id, raw=True) == before


async def test_balance_billing_does_not_lift_a_limit_with_a_known_reset(world: World) -> None:
    workspace = await world.workspace()
    go = await world.create(workspace, "opencode-go", "Go", "sk-balance-reset-unique-key-0001")
    reset = NOW + timedelta(hours=3)
    await world.plans.record(
        PlanSnapshot(
            connection_id=go.id,
            provider="opencode-go",
            observed_at=NOW,
            source="error",
            state=PlanState.LIMITED,
            limit_reached=True,
            renews_at=reset,
            next_check_at=reset,
        )
    )
    await world.pool.execute(
        "UPDATE core.plan_usage SET updated_at = now() - interval '6 minutes'"
        " WHERE connection_id = $1",
        go.id,
    )
    before = await world.plans.get(go.id, raw=True)
    assert not await world.plans.mark_due(go.id, workspace=workspace, at=NOW)
    assert await world.plans.get(go.id, raw=True) == before
    shown = await world.plans.get(go.id, at=NOW)
    assert shown is not None
    assert not is_available_at(shown, NOW)


async def test_a_failed_early_check_backs_off_and_is_not_marked_again(world: World) -> None:
    workspace = await world.workspace()
    go = await world.create(workspace, "opencode-go", "Go", "sk-balance-backoff-unique-key-01")
    await world.plans.record(
        PlanSnapshot(
            connection_id=go.id,
            provider="opencode-go",
            observed_at=NOW,
            source="opencode-go-usage",
            state=PlanState.OK,
        )
    )
    stored = await world.plans.get(go.id, raw=True)
    assert stored is not None
    deferred = await world.plans.defer_refresh(go.id, previous=stored, at=NOW)
    assert deferred is not None and deferred.next_check_at is not None
    later = deferred.next_check_at + timedelta(seconds=1)
    async with httpx.AsyncClient() as client:
        refresher = PlanUsageRefresher(
            world.store, world.plans, client, interval=timedelta(hours=1)
        )
        assert not refresher._due(deferred, later)
    await world.pool.execute(
        "UPDATE core.plan_usage SET updated_at = now() - interval '6 minutes'"
        " WHERE connection_id = $1",
        go.id,
    )
    assert not await world.plans.mark_due(go.id, workspace=workspace, at=NOW)


async def test_a_passed_check_time_on_a_limited_row_does_not_bring_its_poll_forward(
    world: World,
) -> None:
    # One window used up with no reset time beside one with a known future reset.
    snapshot = PlanSnapshot(
        connection_id=uuid.uuid4(),
        provider="opencode-go",
        observed_at=NOW,
        source="opencode-go-usage",
        state=PlanState.UNKNOWN,
        limit_reached=True,
        renews_at=NOW + timedelta(days=2),
        next_check_at=NOW + BACKOFF_START,
    )
    async with httpx.AsyncClient() as client:
        refresher = PlanUsageRefresher(world.store, world.plans, client)
        assert not refresher._due(snapshot, NOW + BACKOFF_START + timedelta(hours=1))


def _go_usage(percent: int, resets: datetime, *, status: str = "ok") -> dict[str, Any]:
    window = {"status": status, "percent": percent, "resetsAt": resets.isoformat()}
    return {"usage": {"rolling": window}}


class EarlyChecks:
    """One healthy OpenCode Go plan that keeps being billed to the balance."""

    def __init__(self, world: World, workspace: str, go: Connection) -> None:
        self.world, self.workspace, self.go = world, workspace, go

    async def check(self, body: object, at: datetime = NOW) -> None:
        calls: list[tuple[str, str]] = []
        transport = httpx.MockTransport(usage_handler(calls, opencode=body))
        async with httpx.AsyncClient(transport=transport) as client:
            refresher = PlanUsageRefresher(
                self.world.store,
                self.world.plans,
                client,
                interval=timedelta(hours=24),
                clock=lambda: at,
            )
            written = await refresher.run_due()
        assert self.go.id in {snapshot.connection_id for snapshot in written}

    async def marked_after(self, minutes: int, at: datetime = NOW) -> bool:
        await self.world.pool.execute(
            "UPDATE core.plan_usage SET updated_at = now() - make_interval(mins => $2)"
            " WHERE connection_id = $1",
            self.go.id,
            minutes,
        )
        return await self.world.plans.mark_due(self.go.id, workspace=self.workspace, at=at)

    async def expect_gap(self, minutes: int, body: object, at: datetime = NOW) -> None:
        assert not await self.marked_after(minutes - 1, at), f"marked before {minutes} minutes"
        assert await self.marked_after(minutes, at), f"not marked after {minutes} minutes"
        await self.check(body, at)


async def _early_checks(world: World, key: str) -> EarlyChecks:
    world.now[0] = NOW
    workspace = await world.workspace()
    go = await world.create(workspace, "opencode-go", "Go", key)
    early = EarlyChecks(world, workspace, go)
    await early.check(_go_usage(30, NOW + timedelta(hours=3)))
    return early


async def test_healthy_early_checks_back_off_to_hourly(world: World) -> None:
    early = await _early_checks(world, "sk-early-backoff-unique-key-001")
    body = _go_usage(30, NOW + timedelta(hours=3))
    for minutes in (5, 10, 20, 40, 60, 60, 60):
        await early.expect_gap(minutes, body)
    shown = await world.plans.get(early.go.id, at=NOW)
    assert shown is not None and not shown.limit_reached and shown.attempts == 0


async def test_a_renewal_resets_the_early_check_back_off(world: World) -> None:
    early = await _early_checks(world, "sk-early-renewal-unique-key-001")
    reset = NOW + timedelta(hours=3)
    for minutes in (5, 10, 20):
        await early.expect_gap(minutes, _go_usage(30, reset))
    after = reset + timedelta(minutes=1)
    await early.expect_gap(40, _go_usage(0, after + timedelta(hours=5)), after)
    await early.expect_gap(5, _go_usage(1, after + timedelta(hours=5)), after)


async def test_a_passed_reset_time_with_unchanged_usage_keeps_the_back_off(world: World) -> None:
    early = await _early_checks(world, "sk-early-idle-unique-key-00001")
    reset = NOW + timedelta(hours=3)
    for minutes in (5, 10):
        await early.expect_gap(minutes, _go_usage(0, reset))
    after = reset + timedelta(minutes=1)
    await early.expect_gap(20, _go_usage(0, after + timedelta(hours=5)), after)
    await early.expect_gap(40, _go_usage(0, after + timedelta(hours=5)), after)


async def test_a_change_of_state_resets_the_early_check_back_off(world: World) -> None:
    early = await _early_checks(world, "sk-early-state-unique-key-0001")
    reset = NOW + timedelta(hours=3)
    healthy = _go_usage(30, reset)
    for minutes in (5, 10, 20):
        await early.expect_gap(minutes, healthy)
    await early.expect_gap(40, _go_usage(100, reset, status="rate-limited"))
    assert not await early.marked_after(600)  # a used-up plan is left to its renewal
    after = reset + timedelta(minutes=1)
    await early.check(_go_usage(0, after + timedelta(hours=5)), after)
    await early.expect_gap(5, _go_usage(0, after + timedelta(hours=5)), after)


async def test_a_refusal_resets_the_early_check_back_off(world: World) -> None:
    early = await _early_checks(world, "sk-early-refusal-unique-key-01")
    body = _go_usage(30, NOW + timedelta(hours=3))
    for minutes in (5, 10, 20):
        await early.expect_gap(minutes, body)
    await record_limit_observation(
        world.plans,
        connection_id=early.go.id,
        provider="opencode-go",
        status=429,
        body={"error": {"type": "rate_limit_error"}},
        at=NOW,
    )
    assert not await early.marked_after(600)
    await record_call_success(
        world.plans, connection_id=early.go.id, provider="opencode-go", at=NOW
    )
    await early.expect_gap(5, body)
