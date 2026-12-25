"""Cost lookups go back to the provider connection that served the call."""

import uuid
from typing import cast

import httpx

from heimdall_api import db
from heimdall_api.adapter_vercel import VercelAdapter
from heimdall_api.books import _look_up
from heimdall_api.connection_service import ConnectionService
from heimdall_api.connections import ConnectionStore
from heimdall_api.ledger import Ledger, Lookup, Usage
from heimdall_api.provider import OpenRouter

from .conftest import new_database

SECRET = "sk-vercel-lookup-secret-0001"


class FakeConnectionStore:
    def __init__(self, workspace: str, connection_id: uuid.UUID) -> None:
        self.workspace = workspace
        self.connection_id = connection_id

    async def secret_for(self, workspace: str, connection_id: uuid.UUID) -> str:
        assert (workspace, connection_id) == (self.workspace, self.connection_id)
        return SECRET


class RecordingLedger:
    def __init__(self) -> None:
        self.corrected: list[tuple[Lookup, Usage]] = []
        self.postponed: list[Lookup] = []

    async def correct(self, lookup: Lookup, usage: Usage) -> None:
        self.corrected.append((lookup, usage))

    async def postpone(self, lookup: Lookup) -> None:
        self.postponed.append(lookup)


class NeverCalled:
    async def look_up(self, generation_id: str) -> Usage | None:
        raise AssertionError("the legacy provider must not be asked for a connection's call")


class FoundAdapter:
    async def look_up(self, generation_id: str) -> Usage | None:
        return Usage(cost_nanos=420 if generation_id == "gen-found" else 0)


class RecordingConnections:
    def __init__(self) -> None:
        self.asked: list[tuple[str, uuid.UUID, str, float]] = []

    async def lookup_adapter(
        self,
        workspace: str,
        connection_id: uuid.UUID,
        provider_name: str,
        client: httpx.AsyncClient,
        idle_timeout_s: float,
    ) -> FoundAdapter:
        self.asked.append((workspace, connection_id, provider_name, idle_timeout_s))
        return FoundAdapter()


async def test_connection_service_builds_an_adapter_for_the_stored_connection() -> None:
    connection_id = uuid.uuid4()
    service = ConnectionService(
        cast(
            ConnectionStore,
            FakeConnectionStore("ws-lookup", connection_id),
        )
    )
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            200,
            json={"data": {"total_cost": 0.0005, "model": "claude-fable-5.2"}},
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        adapter = await service.lookup_adapter("ws-lookup", connection_id, "vercel", client, 12.0)
        assert isinstance(adapter, VercelAdapter)
        usage = await adapter.look_up("gen-1")

    assert usage is not None and usage.cost_nanos == 500_000
    assert len(seen) == 1
    assert str(seen[0].url) == "https://ai-gateway.vercel.sh/v1/generation?id=gen-1"
    assert seen[0].headers["authorization"] == f"Bearer {SECRET}"


async def test_look_up_dispatches_to_the_connection_adapter_not_the_legacy_provider() -> None:
    connection_id = uuid.uuid4()
    lookup = Lookup(uuid.uuid4(), "gen-found", 5.0, "ws-lookup", connection_id, "vercel")
    ledger = RecordingLedger()
    connections = RecordingConnections()
    async with httpx.AsyncClient() as client:
        await _look_up(
            cast(Ledger, ledger),
            cast(OpenRouter, NeverCalled()),
            lookup,
            connections=cast(ConnectionService, connections),
            client=client,
            idle_timeout_s=7.5,
        )
    assert connections.asked == [("ws-lookup", connection_id, "vercel", 7.5)]
    assert ledger.corrected == [(lookup, Usage(cost_nanos=420))]
    assert ledger.postponed == []


async def test_look_up_without_a_connection_uses_the_legacy_provider() -> None:
    lookup = Lookup(uuid.uuid4(), "gen-legacy", 5.0)
    ledger = RecordingLedger()

    class Legacy:
        async def look_up(self, generation_id: str) -> Usage | None:
            assert generation_id == "gen-legacy"
            return Usage(cost_nanos=77)

    connections = RecordingConnections()
    await _look_up(
        cast(Ledger, ledger),
        cast(OpenRouter, Legacy()),
        lookup,
        connections=cast(ConnectionService, connections),
    )
    assert connections.asked == []
    assert ledger.corrected == [(lookup, Usage(cost_nanos=77))]
    assert ledger.postponed == []


async def test_look_up_postpones_when_a_connection_cannot_be_resolved() -> None:
    lookup = Lookup(uuid.uuid4(), "gen-1", 5.0, "ws-lookup", uuid.uuid4(), "vercel")
    ledger = RecordingLedger()
    await _look_up(cast(Ledger, ledger), cast(OpenRouter, NeverCalled()), lookup)
    assert ledger.corrected == []
    assert ledger.postponed == [lookup]


async def test_due_lookups_carry_the_connection_that_served_them() -> None:
    async with new_database() as database:
        pool = await db.connect(database.url)
        try:
            await db.migrate(pool)
            workspace = f"ws-{uuid.uuid4().hex[:8]}"
            request_id, attempt_id, connection_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
            await pool.execute(
                "INSERT INTO core.workspaces (id, cap_nanos) VALUES ($1, $2)",
                workspace,
                1_000_000,
            )
            await pool.execute(
                "INSERT INTO core.requests"
                " (id, workspace_id, body_hash, requested_model, state, api, decision)"
                " VALUES ($1, $2, $3, 'auto', 'succeeded', 'chat', '{}'::jsonb)",
                request_id,
                workspace,
                b"hash",
            )
            await pool.execute(
                "INSERT INTO core.attempts"
                " (id, request_id, workspace_id, model, state, held_nanos, lease_expires_at,"
                "  provider_request_id, next_lookup_at, connection_id, connection_provider,"
                "  finished_at)"
                " VALUES ($1, $2, $3, 'test/model', 'unknown', 1000, now(), 'gen-1', now(),"
                "  $4, 'vercel', now())",
                attempt_id,
                request_id,
                workspace,
                connection_id,
            )
            ledger = Ledger(pool, 60)
            found = await ledger.due_lookups()
            assert len(found) == 1
            lookup = found[0]
            assert (
                lookup.attempt_id,
                lookup.generation_id,
                lookup.workspace_id,
                lookup.connection_id,
                lookup.provider,
            ) == (attempt_id, "gen-1", workspace, connection_id, "vercel")
        finally:
            await pool.close()
