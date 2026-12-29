"""Regression tests for the Task 3 sticky-connection review findings."""

import asyncio
import json
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import pytest

from heimdall_api import db
from heimdall_api.access import Access, Limits
from heimdall_api.connection_policy import ConnectionTarget
from heimdall_api.ledger import Attribution, Ending, Hold, Ledger, Session, Usage
from heimdall_api.preferences import Preferences, PreferenceStore

from .conftest import new_database
from .test_connection_serving import (
    MODEL,
    cid,
    insert_connection,
    make_workspace,
    memory_row,
    start_marked_request,
)
from .test_integration_e2e import (
    KEYS,
    chat_body,
    offer,
    remembered_connections,
    running_app,
)


@pytest.fixture
async def database_url() -> AsyncIterator[str]:
    async with new_database() as database:
        pool = await db.connect(database.url)
        try:
            await db.migrate(pool)
        finally:
            await pool.close()
        yield database.url


async def committed(
    ledger: Ledger,
    store: PreferenceStore,
    workspace: str,
    key: bytes,
    connection_id: uuid.UUID,
    provider: str,
) -> None:
    hold, memory = await start_marked_request(
        ledger, store, workspace, key, connection_id, provider
    )
    await ledger.settle(hold, Usage(1), Ending("succeeded"), memory=memory)


async def reserve_marked(
    ledger: Ledger,
    workspace: str,
    memory: Any,
    connection_id: uuid.UUID,
    provider: str,
    *,
    api_key: uuid.UUID | None = None,
) -> Hold:
    hold = Hold(uuid.uuid4(), uuid.uuid4(), api_key)
    await ledger.reserve(
        workspace,
        MODEL,
        1_000,
        uuid.uuid4().bytes,
        None,
        "chat",
        "auto",
        {},
        None,
        hold=hold,
        attribution=Attribution(connection_id, provider, "test", "use"),
        memory=memory,
    )
    return hold


# --- Finding 1: policy-aware sticky rollback -------------------------------------------------


async def test_rollback_refuses_s0_disallowed_by_workspace_policy() -> None:
    async with new_database() as database:
        pool = await db.connect(database.url)
        await db.migrate(pool)
        try:
            workspace = await make_workspace(pool)
            prior, attempted = cid(1), cid(2)
            await insert_connection(pool, workspace, prior, "openai")
            await insert_connection(pool, workspace, attempted, "opencode-go")
            ledger, store = Ledger(pool, 60), PreferenceStore(pool)
            key = b"p" * 32
            await committed(ledger, store, workspace, key, prior, "openai")
            assert await memory_row(pool, workspace, key) == (prior, None, 2)

            await store.save(
                workspace,
                Preferences(
                    connection_mode="only",
                    connection_targets=(ConnectionTarget("provider", "opencode-go"),),
                ),
            )
            memory = await store.connection_for(workspace, [key])
            assert memory is not None and memory.before == prior
            hold = await reserve_marked(ledger, workspace, memory, attempted, "opencode-go")
            await ledger.release(hold, "PROVIDER_REFUSED", memory=memory)
            assert await memory_row(pool, workspace, key) is None
        finally:
            await pool.close()


async def test_rollback_refuses_s0_disallowed_by_key_narrowing() -> None:
    async with new_database() as database:
        pool = await db.connect(database.url)
        await db.migrate(pool)
        try:
            workspace = await make_workspace(pool)
            access = Access(pool)
            secret = "sk-sticky-key-narrowing-000000000001"
            await access.set_environment(workspace, Limits(10**12, 1000, 1000), secret)
            key_row = await access.key_for(secret)
            prior, attempted = cid(1), cid(2)
            await insert_connection(pool, workspace, prior, "openai")
            await insert_connection(pool, workspace, attempted, "opencode-go")
            ledger, store = Ledger(pool, 60), PreferenceStore(pool)
            key = b"k" * 32
            await committed(ledger, store, workspace, key, prior, "openai")
            await pool.execute(
                "UPDATE core.api_keys SET connection_targets = $2::jsonb WHERE id = $1",
                key_row.id,
                json.dumps([{"kind": "provider", "id": "opencode-go"}]),
            )

            memory = await store.connection_for(workspace, [key])
            assert memory is not None and memory.before == prior
            hold = await reserve_marked(
                ledger, workspace, memory, attempted, "opencode-go", api_key=key_row.id
            )
            await ledger.release(hold, "PROVIDER_REFUSED", memory=memory)
            assert await memory_row(pool, workspace, key) is None
        finally:
            await pool.close()


async def test_rollback_refuses_restoring_auto_switch_off_paid_s0() -> None:
    async with new_database() as database:
        pool = await db.connect(database.url)
        await db.migrate(pool)
        try:
            workspace = await make_workspace(pool)
            prior, attempted = cid(1), cid(2)
            await insert_connection(pool, workspace, prior, "openai")
            await insert_connection(pool, workspace, attempted, "opencode-go")
            ledger, store = Ledger(pool, 60), PreferenceStore(pool)

            key = b"a" * 32
            await committed(ledger, store, workspace, key, prior, "openai")
            await pool.execute(
                "UPDATE core.connections SET auto_switch = false WHERE id = $1", prior
            )
            memory = await store.connection_for(workspace, [key])
            assert memory is not None and memory.before == prior
            hold = await reserve_marked(ledger, workspace, memory, attempted, "opencode-go")
            await ledger.release(hold, "PROVIDER_REFUSED", memory=memory)
            assert await memory_row(pool, workspace, key) is None

            # A request that explicitly named that connection may still restore it.
            named_key = b"n" * 32
            await committed(ledger, store, workspace, named_key, prior, "openai")
            named_memory = await store.connection_for(workspace, [named_key])
            assert named_memory is not None and named_memory.before == prior
            named_memory.named_connection = prior
            named_hold = await reserve_marked(
                ledger, workspace, named_memory, attempted, "opencode-go"
            )
            await ledger.release(named_hold, "PROVIDER_REFUSED", memory=named_memory)
            row = await memory_row(pool, workspace, named_key)
            assert row is not None and row[0] == prior and row[1] is None
        finally:
            await pool.close()


async def test_rollback_refuses_restoring_disabled_s0() -> None:
    async with new_database() as database:
        pool = await db.connect(database.url)
        await db.migrate(pool)
        try:
            workspace = await make_workspace(pool)
            prior, attempted = cid(1), cid(2)
            await insert_connection(pool, workspace, prior, "openai")
            await insert_connection(pool, workspace, attempted, "opencode-go")
            ledger, store = Ledger(pool, 60), PreferenceStore(pool)
            key = b"d" * 32
            await committed(ledger, store, workspace, key, prior, "openai")
            await pool.execute("UPDATE core.connections SET enabled = false WHERE id = $1", prior)
            memory = await store.connection_for(workspace, [key])
            assert memory is not None and memory.before == prior
            hold = await reserve_marked(ledger, workspace, memory, attempted, "opencode-go")
            await ledger.release(hold, "PROVIDER_REFUSED", memory=memory)
            assert await memory_row(pool, workspace, key) is None
        finally:
            await pool.close()


async def test_e2e_workspace_policy_change_clears_restored_sticky(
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
        await world.plan(
            plan_connection.id,
            provider="opencode-go",
            remaining=Decimal(50),
            renews_at=datetime.now(UTC) + timedelta(hours=2),
        )
        headers = {"Heimdall-Session": "policy-change-clears-sticky"}
        seeded = await world.client.post(
            "/v1/chat/completions",
            json=chat_body("auto"),
            headers={**headers, "Heimdall-Connection": str(prior.id)},
        )
        assert seeded.status_code == 200, seeded.text
        assert await remembered_connections(world) == [prior.id]

        await world.app.state.preferences.save(
            world.workspace,
            Preferences(
                connection_mode="only",
                connection_targets=(ConnectionTarget("provider", "opencode-go"),),
            ),
        )
        world.upstream.respond = lambda request: httpx.Response(
            400, json={"error": {"message": "bad request"}}
        )
        failed = await world.client.post(
            "/v1/chat/completions",
            json=chat_body(
                "auto",
                [
                    {"role": "user", "content": "hi"},
                    {"role": "assistant", "content": "hello"},
                    {"role": "user", "content": "again"},
                ],
            ),
            headers=headers,
        )
        assert failed.status_code >= 400
        assert await remembered_connections(world) == []
        assert world.upstream.requests[-1].url.path == "/opencode-go/chat/completions"


async def test_e2e_key_narrowing_clears_restored_sticky(database_url: str, tmp_path: Path) -> None:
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
        await world.plan(
            plan_connection.id,
            provider="opencode-go",
            remaining=Decimal(50),
            renews_at=datetime.now(UTC) + timedelta(hours=2),
        )
        headers = {"Heimdall-Session": "key-narrowing-clears-sticky"}
        seeded = await world.client.post(
            "/v1/chat/completions",
            json=chat_body("auto"),
            headers={**headers, "Heimdall-Connection": str(prior.id)},
        )
        assert seeded.status_code == 200, seeded.text
        assert await remembered_connections(world) == [prior.id]

        await world.pool.execute(
            "UPDATE core.api_keys SET connection_targets = $2::jsonb WHERE workspace_id = $1",
            world.workspace,
            json.dumps([{"kind": "provider", "id": "opencode-go"}]),
        )
        world.upstream.respond = lambda request: httpx.Response(
            400, json={"error": {"message": "bad request"}}
        )
        failed = await world.client.post(
            "/v1/chat/completions",
            json=chat_body(
                "auto",
                [
                    {"role": "user", "content": "hi"},
                    {"role": "assistant", "content": "hello"},
                    {"role": "user", "content": "again"},
                ],
            ),
            headers=headers,
        )
        assert failed.status_code >= 400
        assert await remembered_connections(world) == []
        assert world.upstream.requests[-1].url.path == "/opencode-go/chat/completions"


# --- Finding 2: simultaneous sticky requests -------------------------------------------------


async def test_simultaneous_snapshots_first_failure_then_second_success_commits() -> None:
    async with new_database() as database:
        pool = await db.connect(database.url)
        await db.migrate(pool)
        try:
            workspace = await make_workspace(pool)
            prior, first, second = cid(1), cid(2), cid(3)
            await insert_connection(pool, workspace, prior, "openai")
            await insert_connection(pool, workspace, first, "openrouter")
            await insert_connection(pool, workspace, second, "opencode-zen")
            ledger, store = Ledger(pool, 60), PreferenceStore(pool)
            key = b"1" * 32
            await committed(ledger, store, workspace, key, prior, "openai")
            assert await memory_row(pool, workspace, key) == (prior, None, 2)

            m1 = await store.connection_for(workspace, [key])
            m2 = await store.connection_for(workspace, [key])
            assert m1 is not None and m2 is not None
            assert (m1.before, m1.snapshot_revision) == (prior, 2)
            assert (m2.before, m2.snapshot_revision) == (prior, 2)
            h1 = await reserve_marked(ledger, workspace, m1, first, "openrouter")
            h2 = await reserve_marked(ledger, workspace, m2, second, "opencode-zen")
            await ledger.release(h1, "PROVIDER_REFUSED", memory=m1)
            await ledger.settle(h2, Usage(1), Ending("succeeded"), memory=m2)

            row = await memory_row(pool, workspace, key)
            assert row is not None and (row[0], row[1]) == (second, None)
        finally:
            await pool.close()


async def test_simultaneous_snapshots_second_success_then_first_failure_commits() -> None:
    async with new_database() as database:
        pool = await db.connect(database.url)
        await db.migrate(pool)
        try:
            workspace = await make_workspace(pool)
            prior, first, second = cid(1), cid(2), cid(3)
            await insert_connection(pool, workspace, prior, "openai")
            await insert_connection(pool, workspace, first, "openrouter")
            await insert_connection(pool, workspace, second, "opencode-zen")
            ledger, store = Ledger(pool, 60), PreferenceStore(pool)
            key = b"2" * 32
            await committed(ledger, store, workspace, key, prior, "openai")

            m1 = await store.connection_for(workspace, [key])
            m2 = await store.connection_for(workspace, [key])
            assert m1 is not None and m2 is not None
            h1 = await reserve_marked(ledger, workspace, m1, first, "openrouter")
            h2 = await reserve_marked(ledger, workspace, m2, second, "opencode-zen")
            await ledger.settle(h2, Usage(1), Ending("succeeded"), memory=m2)
            await ledger.release(h1, "PROVIDER_REFUSED", memory=m1)

            row = await memory_row(pool, workspace, key)
            assert row is not None and (row[0], row[1]) == (second, None)
        finally:
            await pool.close()


@pytest.mark.parametrize("settle_first", [False, True])
async def test_simultaneous_snapshots_without_prior_row_second_success_is_saved(
    settle_first: bool,
) -> None:
    async with new_database() as database:
        pool = await db.connect(database.url)
        await db.migrate(pool)
        try:
            workspace = await make_workspace(pool)
            first, second = cid(1), cid(2)
            await insert_connection(pool, workspace, first, "openrouter")
            await insert_connection(pool, workspace, second, "opencode-zen")
            ledger, store = Ledger(pool, 60), PreferenceStore(pool)
            key = b"3" * 32

            m1 = await store.connection_for(workspace, [key])
            m2 = await store.connection_for(workspace, [key])
            assert m1 is not None and m2 is not None
            assert m1.snapshot_revision is None and m2.snapshot_revision is None
            h1 = await reserve_marked(ledger, workspace, m1, first, "openrouter")
            h2 = await reserve_marked(ledger, workspace, m2, second, "opencode-zen")
            if settle_first:
                await ledger.settle(h2, Usage(1), Ending("succeeded"), memory=m2)
                await ledger.release(h1, "PROVIDER_REFUSED", memory=m1)
            else:
                await ledger.release(h1, "PROVIDER_REFUSED", memory=m1)
                await ledger.settle(h2, Usage(1), Ending("succeeded"), memory=m2)

            row = await memory_row(pool, workspace, key)
            assert row is not None and (row[0], row[1]) == (second, None)
        finally:
            await pool.close()


@pytest.mark.parametrize("second_first", [False, True])
async def test_simultaneous_snapshots_newer_success_wins(second_first: bool) -> None:
    async with new_database() as database:
        pool = await db.connect(database.url)
        await db.migrate(pool)
        try:
            workspace = await make_workspace(pool)
            prior, first, second = cid(1), cid(2), cid(3)
            await insert_connection(pool, workspace, prior, "openai")
            await insert_connection(pool, workspace, first, "openrouter")
            await insert_connection(pool, workspace, second, "opencode-zen")
            ledger, store = Ledger(pool, 60), PreferenceStore(pool)
            key = b"4" * 32
            await committed(ledger, store, workspace, key, prior, "openai")

            m1 = await store.connection_for(workspace, [key])
            m2 = await store.connection_for(workspace, [key])
            assert m1 is not None and m2 is not None
            h1 = await reserve_marked(ledger, workspace, m1, first, "openrouter")
            h2 = await reserve_marked(ledger, workspace, m2, second, "opencode-zen")
            if second_first:
                await ledger.settle(h2, Usage(1), Ending("succeeded"), memory=m2)
                await ledger.settle(h1, Usage(1), Ending("succeeded"), memory=m1)
            else:
                await ledger.settle(h1, Usage(1), Ending("succeeded"), memory=m1)
                await ledger.settle(h2, Usage(1), Ending("succeeded"), memory=m2)

            row = await memory_row(pool, workspace, key)
            assert row is not None and (row[0], row[1]) == (second, None)
        finally:
            await pool.close()


async def test_older_success_does_not_clobber_newer_pending() -> None:
    async with new_database() as database:
        pool = await db.connect(database.url)
        await db.migrate(pool)
        try:
            workspace = await make_workspace(pool)
            prior, first, second = cid(1), cid(2), cid(3)
            await insert_connection(pool, workspace, prior, "openai")
            await insert_connection(pool, workspace, first, "openrouter")
            await insert_connection(pool, workspace, second, "opencode-zen")
            ledger, store = Ledger(pool, 60), PreferenceStore(pool)
            key = b"7" * 32
            await committed(ledger, store, workspace, key, prior, "openai")

            m1 = await store.connection_for(workspace, [key])
            assert m1 is not None
            h1 = await reserve_marked(ledger, workspace, m1, first, "openrouter")
            m2 = await store.connection_for(workspace, [key])
            assert m2 is not None
            h2 = await reserve_marked(ledger, workspace, m2, second, "opencode-zen")
            assert await memory_row(pool, workspace, key) == (second, h2.request_id, 4)

            await ledger.settle(h1, Usage(1), Ending("succeeded"), memory=m1)
            assert await memory_row(pool, workspace, key) == (second, h2.request_id, 4)
            await ledger.settle(h2, Usage(1), Ending("succeeded"), memory=m2)
            row = await memory_row(pool, workspace, key)
            assert row is not None and (row[0], row[1]) == (second, None)
        finally:
            await pool.close()


async def test_newer_failure_does_not_erase_older_success() -> None:
    async with new_database() as database:
        pool = await db.connect(database.url)
        await db.migrate(pool)
        try:
            workspace = await make_workspace(pool)
            prior, first, second = cid(1), cid(2), cid(3)
            await insert_connection(pool, workspace, prior, "openai")
            await insert_connection(pool, workspace, first, "openrouter")
            await insert_connection(pool, workspace, second, "opencode-zen")
            ledger, store = Ledger(pool, 60), PreferenceStore(pool)
            key = b"5" * 32
            await committed(ledger, store, workspace, key, prior, "openai")

            m1 = await store.connection_for(workspace, [key])
            m2 = await store.connection_for(workspace, [key])
            assert m1 is not None and m2 is not None
            h1 = await reserve_marked(ledger, workspace, m1, first, "openrouter")
            h2 = await reserve_marked(ledger, workspace, m2, second, "opencode-zen")
            await ledger.settle(h1, Usage(1), Ending("succeeded"), memory=m1)
            await ledger.release(h2, "PROVIDER_REFUSED", memory=m2)

            row = await memory_row(pool, workspace, key)
            assert row is not None and (row[0], row[1]) == (first, None)
        finally:
            await pool.close()


async def test_concurrent_ledger_outcomes_keep_second_success() -> None:
    async with new_database() as database:
        pool = await db.connect(database.url)
        await db.migrate(pool)
        try:
            workspace = await make_workspace(pool)
            prior, first, second = cid(1), cid(2), cid(3)
            await insert_connection(pool, workspace, prior, "openai")
            await insert_connection(pool, workspace, first, "openrouter")
            await insert_connection(pool, workspace, second, "opencode-zen")
            ledger, store = Ledger(pool, 60), PreferenceStore(pool)
            key = b"6" * 32
            await committed(ledger, store, workspace, key, prior, "openai")

            m1 = await store.connection_for(workspace, [key])
            m2 = await store.connection_for(workspace, [key])
            assert m1 is not None and m2 is not None
            h1 = await reserve_marked(ledger, workspace, m1, first, "openrouter")
            h2 = await reserve_marked(ledger, workspace, m2, second, "opencode-zen")
            await asyncio.gather(
                ledger.release(h1, "PROVIDER_REFUSED", memory=m1),
                ledger.settle(h2, Usage(1), Ending("succeeded"), memory=m2),
            )

            row = await memory_row(pool, workspace, key)
            assert row is not None and (row[0], row[1]) == (second, None)
        finally:
            await pool.close()


# --- Finding 3: older request must not clobber newer core.sessions pin -----------------------


async def _two_sessions(
    pool: db.Database, workspace: str, key: bytes
) -> tuple[Ledger, Hold, Hold, Session, Session, Any, Any]:
    ledger = Ledger(pool, 60)
    store = PreferenceStore(pool)
    first, second, third = cid(1), cid(2), cid(3)
    await insert_connection(pool, workspace, first, "openai")
    await insert_connection(pool, workspace, second, "openrouter")
    await insert_connection(pool, workspace, third, "opencode-zen")

    m1 = await store.connection_for(workspace, [key])
    assert m1 is not None
    s1 = Session(key, "model/one", "low", "one", None, connection_id=first)
    h1 = Hold(uuid.uuid4(), uuid.uuid4())
    await ledger.reserve(
        workspace,
        "model/one",
        1_000,
        uuid.uuid4().bytes,
        None,
        "chat",
        "auto",
        {},
        s1,
        hold=h1,
        attribution=Attribution(first, "openai", "test", "use"),
        memory=m1,
    )

    m2 = await store.connection_for(workspace, [key])
    assert m2 is not None
    s2 = Session(
        key,
        "model/two",
        "high",
        "two",
        ("model/one", "low", "one", first),
        connection_id=second,
    )
    h2 = Hold(uuid.uuid4(), uuid.uuid4())
    await ledger.reserve(
        workspace,
        "model/two",
        1_000,
        uuid.uuid4().bytes,
        None,
        "chat",
        "auto",
        {},
        s2,
        hold=h2,
        attribution=Attribution(second, "openrouter", "test", "use"),
        memory=m2,
    )
    return ledger, h1, h2, s1, s2, m1, m2


async def test_older_replace_does_not_update_newer_session_pin() -> None:
    async with new_database() as database:
        pool = await db.connect(database.url)
        await db.migrate(pool)
        try:
            workspace = await make_workspace(pool)
            key = b"s" * 32
            ledger, h1, h2, s1, _, m1, _ = await _two_sessions(pool, workspace, key)
            assert await memory_row(pool, workspace, key) == (cid(2), h2.request_id, 2)
            row = await pool.fetchrow(
                "SELECT model, effort, task, connection_id FROM core.sessions"
                " WHERE workspace_id = $1 AND key = $2",
                workspace,
                key,
            )
            assert row is not None
            assert (row["model"], row["effort"], row["task"], row["connection_id"]) == (
                "model/two",
                "high",
                "two",
                cid(2),
            )

            fresh = Hold(h1.request_id, uuid.uuid4())
            moved = Session(
                key,
                "model/one",
                "low",
                "one",
                None,
                connection_id=cid(3),
            )
            await ledger.replace(
                h1,
                "model/one",
                1_000,
                {},
                moved,
                fresh=fresh,
                attribution=Attribution(cid(3), "opencode-zen", "test", "use"),
                memory=m1,
            )

            after = await pool.fetchrow(
                "SELECT model, effort, task, connection_id FROM core.sessions"
                " WHERE workspace_id = $1 AND key = $2",
                workspace,
                key,
            )
            assert after is not None
            assert (after["model"], after["effort"], after["task"], after["connection_id"]) == (
                "model/two",
                "high",
                "two",
                cid(2),
            )
            assert await memory_row(pool, workspace, key) == (cid(2), h2.request_id, 2)
        finally:
            await pool.close()


async def test_older_release_does_not_revert_newer_session_pin() -> None:
    async with new_database() as database:
        pool = await db.connect(database.url)
        await db.migrate(pool)
        try:
            workspace = await make_workspace(pool)
            key = b"t" * 32
            ledger, h1, h2, s1, _, m1, m2 = await _two_sessions(pool, workspace, key)
            await ledger.release(h1, "PROVIDER_REFUSED", s1, memory=m1)

            row = await pool.fetchrow(
                "SELECT model, effort, task, connection_id FROM core.sessions"
                " WHERE workspace_id = $1 AND key = $2",
                workspace,
                key,
            )
            assert row is not None
            assert (row["model"], row["effort"], row["task"], row["connection_id"]) == (
                "model/two",
                "high",
                "two",
                cid(2),
            )
            assert await memory_row(pool, workspace, key) == (cid(2), h2.request_id, 2)

            await ledger.settle(h2, Usage(1), Ending("succeeded"), memory=m2)
            assert await memory_row(pool, workspace, key) == (cid(2), None, 3)
        finally:
            await pool.close()


# --- Finding 4: sweep prunes session_connections ---------------------------------------------


async def test_sweep_prunes_old_session_connections_and_abandoned_pending() -> None:
    async with new_database() as database:
        pool = await db.connect(database.url)
        await db.migrate(pool)
        try:
            workspace = await make_workspace(pool)
            first, second, third = cid(1), cid(2), cid(3)
            await insert_connection(pool, workspace, first, "openai")
            await insert_connection(pool, workspace, second, "openrouter")
            await insert_connection(pool, workspace, third, "opencode-zen")
            running_request = uuid.uuid4()
            await pool.execute(
                "INSERT INTO core.requests"
                " (id, workspace_id, body_hash, requested_model, state)"
                " VALUES ($1, $2, $3, $4, 'running')",
                running_request,
                workspace,
                uuid.uuid4().bytes,
                MODEL,
            )
            await pool.execute(
                "INSERT INTO core.session_connections"
                " (workspace_id, key, connection_id, written_by_request, revision,"
                "  updated_at, written_ticket)"
                " VALUES"
                " ($1, $2, $5, NULL, 4, now() - interval '31 days', 1),"
                " ($1, $3, $6, NULL, 2, now() - interval '1 day', 2),"
                " ($1, $4, $7, $8, 3, now() - interval '1 hour', 3)",
                workspace,
                b"old" * 10,
                b"recent" * 5,
                b"running" * 4,
                first,
                second,
                third,
                running_request,
            )
            await pool.execute(
                "INSERT INTO core.session_connections"
                " (workspace_id, key, connection_id, written_by_request, revision,"
                "  updated_at, written_ticket)"
                " VALUES ($1, $2, $3, $4, 1, now() - interval '1 hour', 4)",
                workspace,
                b"abandoned",
                third,
                uuid.uuid4(),
            )

            await Ledger(pool, 60).sweep()
            rows = await pool.fetch(
                "SELECT key, connection_id, written_by_request"
                " FROM core.session_connections WHERE workspace_id = $1",
                workspace,
            )
            by_key = {bytes(row["key"]): row for row in rows}
            assert b"old" * 10 not in by_key
            assert b"abandoned" not in by_key
            assert (
                by_key[b"recent" * 5]["connection_id"],
                by_key[b"recent" * 5]["written_by_request"],
            ) == (
                second,
                None,
            )
            assert by_key[b"running" * 4]["written_by_request"] == running_request
        finally:
            await pool.close()
