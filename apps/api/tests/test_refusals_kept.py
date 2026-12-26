"""A model refused as unavailable stays off that connection after a restart and on every server."""

import asyncio
import json
import uuid
from collections.abc import AsyncIterator, Coroutine
from datetime import timedelta
from typing import Any, cast

import pytest

from heimdall_api.calls import Call, Calls, Plan
from heimdall_api.connection_service import MODEL_RETRY_S, ConnectionService
from heimdall_api.connections import Connection, ConnectionStore
from heimdall_api.db import Database, connect, migrate
from heimdall_api.errors import ApiError
from heimdall_api.formats.chat import Chat
from heimdall_api.ledger import Hold, Ledger
from heimdall_api.offer_store import OfferStore
from heimdall_api.plan_usage import PlanUsageStore
from heimdall_api.provider import OpenRouter, ProviderRefused

from .conftest import Database as SharedDatabase
from .test_connection_serving import (
    CARDS,
    MODEL,
    NOW,
    FakeOfferStore,
    FakePlanStore,
    asking,
    offer,
)
from .test_model_unavailable import GOOGLE, RecordingRouter, refusal

PROVIDER = "google-ai-studio"
SECRET = "a-test-secret-for-connection-keys"


@pytest.fixture
async def pool(database: SharedDatabase) -> AsyncIterator[Database]:
    found = await connect(database.url)
    await migrate(found)
    yield found
    await found.close()


async def a_workspace(pool: Database) -> tuple[str, Connection]:
    name = f"ws-{uuid.uuid4().hex[:8]}"
    await pool.execute("INSERT INTO core.workspaces (id, cap_nanos) VALUES ($1, $2)", name, 10**12)
    made = await ConnectionStore(pool, SECRET).create(name, PROVIDER, "", "sk-test-key-0001")
    return name, made


def server(pool: Database, now: list[Any]) -> ConnectionService:
    """One server process: its own memory, the shared database."""
    return ConnectionService(
        ConnectionStore(pool, SECRET),
        cast(OfferStore, FakeOfferStore({PROVIDER: [offer(PROVIDER)]})),
        cast(PlanUsageStore, FakePlanStore()),
        cards=CARDS,
        clock=lambda: now[0],
    )


async def refuse(service: ConnectionService, connection: Connection) -> None:
    """The provider retires the model while this server serves a call."""
    spawned: list[asyncio.Task[Any]] = []

    def spawn[T](work: Coroutine[Any, Any, T]) -> "asyncio.Task[T]":
        task = asyncio.create_task(work)
        spawned.append(task)
        return task

    exc: ProviderRefused = await refusal(PROVIDER, 404, GOOGLE)
    calls = Calls(
        cast(Ledger, None),
        cast(OpenRouter, None),
        RecordingRouter(),
        5.0,
        spawn,
        connections=service,
    )
    sent = json.dumps({"model": "gemini-2.5-flash"}).encode()
    plan = Plan(MODEL, None, sent, 1, {}, None, connection_id=connection.id)
    await calls._fall_back(Call(Chat(), Hold(uuid.uuid4(), uuid.uuid4()), plan, (), False), exc)
    await asyncio.gather(*spawned)


async def served(service: ConnectionService, workspace: str) -> bool:
    try:
        found = await service.resolve(workspace, model=MODEL, format_name="chat", ask=asking())
    except ApiError as refused:
        assert "not available to the key" in refused.message
        return False
    return found is not None


async def test_a_refused_model_stays_off_after_a_restart_and_on_other_servers(
    pool: Database,
) -> None:
    now = [NOW]
    workspace, connection = await a_workspace(pool)
    other, _ = await a_workspace(pool)
    first, second = server(pool, now), server(pool, now)

    await refuse(first, connection)

    for found in (second, server(pool, now)):  # Already running, and just restarted.
        assert not await served(found, workspace)
        assert await served(found, other)
        stored = await ConnectionStore(pool, SECRET).every(workspace)
        until = NOW + timedelta(seconds=MODEL_RETRY_S)
        assert found.not_offered(stored) == {connection.id: [(MODEL, until)]}

    now[0] = NOW + timedelta(seconds=MODEL_RETRY_S + 1)
    assert await served(server(pool, now), workspace)


async def test_a_later_refusal_waits_longer_and_removal_forgets(pool: Database) -> None:
    now = [NOW]
    workspace, connection = await a_workspace(pool)
    await refuse(server(pool, now), connection)
    now[0] = NOW + timedelta(seconds=MODEL_RETRY_S + 1)
    await refuse(server(pool, now), connection)
    assert not await served(server(pool, now), workspace)

    await pool.execute("DELETE FROM core.connections WHERE id = $1", connection.id)
    assert not await pool.fetch(
        "SELECT 1 FROM core.connection_refusals WHERE connection_id = $1", connection.id
    )
    # A refusal that arrives after the removal is dropped quietly.
    await refuse(server(pool, now), connection)
