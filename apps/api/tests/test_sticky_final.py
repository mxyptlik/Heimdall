"""Final consensus regressions for sticky sweep, settle, reads and locking."""

import asyncio
import uuid
from collections.abc import AsyncIterator
from typing import Any, Literal

import pytest

from heimdall_api import db
from heimdall_api.access import Key
from heimdall_api.connection_policy import ConnectionTarget
from heimdall_api.ledger import Ending, Hold, Ledger, Usage, Work
from heimdall_api.preferences import Preferences, PreferenceStore

from .conftest import new_database
from .test_connection_serving import cid, insert_connection, make_workspace
from .test_sticky_concurrency2 import reserve_session
from .test_sticky_concurrency3 import (
    commit_task_pin,
    connection_memory,
    reserve_task_session,
    saved_pin,
    session_row,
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


async def _swept_pending(
    pool: db.Database,
    ledger: Ledger,
    store: PreferenceStore,
    workspace: str,
    key: bytes,
    prior: uuid.UUID,
    chosen: uuid.UUID,
) -> tuple[uuid.UUID, Any, Hold, int, uuid.UUID]:
    task0, s0 = await commit_task_pin(
        pool,
        ledger,
        store,
        workspace,
        key,
        prior,
        "openai",
        model="model/zero",
        effort="low",
        task="zero",
    )
    memory = await store.connection_for(workspace, [key])
    assert memory is not None
    hold, _ = await reserve_task_session(
        ledger,
        workspace,
        memory,
        chosen,
        "openrouter",
        model="model/one",
        effort="high",
        task="one",
        before=s0,
        work=Work(task0, True, "one", "next", None, True),
    )
    task1 = await pool.fetchval("SELECT task_id FROM core.requests WHERE id = $1", hold.request_id)
    assert isinstance(task1, uuid.UUID) and task1 != task0
    ticket = memory.ticket
    assert ticket is not None
    await pool.execute(
        "UPDATE core.attempts SET lease_expires_at = now() - interval '1 second'"
        " WHERE request_id = $1",
        hold.request_id,
    )
    assert await ledger.sweep() == 1
    return task0, memory, hold, ticket, task1


async def _views(
    ledger: Ledger,
    store: PreferenceStore,
    workspace: str,
    keys: list[bytes],
) -> tuple[Any, Any]:
    found = await ledger.session(workspace, *keys)
    _, _, saved = await store.with_balance(Key(uuid.uuid4(), workspace), keys)
    return found, saved


# --- Sweep guards and non-running ownership ---------------------------------------------------


async def test_sweep_age_prune_skips_live_pending_rows_in_both_tables() -> None:
    async with new_database() as database:
        pool = await db.connect(database.url)
        await db.migrate(pool)
        try:
            workspace = await make_workspace(pool)
            first, second = cid(1), cid(2)
            await insert_connection(pool, workspace, first, "openai")
            await insert_connection(pool, workspace, second, "openrouter")
            ledger = Ledger(pool, 60)
            running = uuid.uuid4()
            await pool.execute(
                "INSERT INTO core.requests"
                " (id, workspace_id, body_hash, requested_model, state)"
                " VALUES ($1, $2, $3, $4, 'running')",
                running,
                workspace,
                uuid.uuid4().bytes,
                "model/one",
            )
            old_key, pending_key = b"a" * 32, b"b" * 32
            await pool.execute(
                "INSERT INTO core.sessions"
                " (workspace_id, key, model, effort, task, connection_id, used_at,"
                "  written_by_request, written_ticket, revision, committed_model,"
                "  committed_effort, committed_task, committed_connection_id,"
                "  committed_ticket)"
                " VALUES"
                " ($1, $2, 'model/zero', 'low', 'zero', $4, now() - interval '31 days',"
                "  NULL, 1, 1, 'model/zero', 'low', 'zero', $4, 1),"
                " ($1, $3, 'model/one', 'high', 'one', $5, now() - interval '31 days',"
                "  $6, 7, 3, 'model/zero', 'low', 'zero', $4, 1)",
                workspace,
                old_key,
                pending_key,
                first,
                second,
                running,
            )
            await pool.execute(
                "INSERT INTO core.session_connections"
                " (workspace_id, key, connection_id, written_by_request, revision,"
                "  updated_at, written_ticket, committed_connection_id, committed_ticket)"
                " VALUES"
                " ($1, $2, $4, NULL, 1, now() - interval '31 days', 1, $4, 1),"
                " ($1, $3, $5, $6, 3, now() - interval '31 days', 7, $4, 1)",
                workspace,
                old_key,
                pending_key,
                first,
                second,
                running,
            )

            assert await ledger.sweep() == 0

            assert await session_row(pool, workspace, old_key) is None
            assert await connection_memory(pool, workspace, old_key) is None
            row = await session_row(pool, workspace, pending_key)
            assert row is not None
            assert (row["model"], row["connection_id"], row["written_by_request"]) == (
                "model/one",
                second,
                running,
            )
            raw = await connection_memory(pool, workspace, pending_key)
            assert raw is not None
            assert (
                raw["connection_id"],
                raw["committed_connection_id"],
                raw["written_by_request"],
            ) == (second, first, running)
        finally:
            await pool.close()


async def test_sweep_unknown_pending_restores_baseline_or_deletes_fresh() -> None:
    async with new_database() as database:
        pool = await db.connect(database.url)
        await db.migrate(pool)
        try:
            workspace = await make_workspace(pool)
            prior, chosen, other = cid(1), cid(2), cid(3)
            await insert_connection(pool, workspace, prior, "openai")
            await insert_connection(pool, workspace, chosen, "openrouter")
            await insert_connection(pool, workspace, other, "opencode-zen")
            ledger, store = Ledger(pool, 60), PreferenceStore(pool)
            with_key, fresh_key = b"w" * 32, b"f" * 32
            task0, s0 = await commit_task_pin(
                pool,
                ledger,
                store,
                workspace,
                with_key,
                prior,
                "openai",
                model="model/zero",
                effort="low",
                task="zero",
            )
            baseline_row = await session_row(pool, workspace, with_key)
            baseline_memory = await connection_memory(pool, workspace, with_key)
            assert baseline_row is not None and baseline_memory is not None
            committed_pin_ticket = baseline_row["committed_ticket"]
            committed_memory_ticket = baseline_memory["committed_ticket"]

            m1 = await store.connection_for(workspace, [with_key])
            assert m1 is not None and m1.before == prior
            h1, _ = await reserve_task_session(
                ledger,
                workspace,
                m1,
                chosen,
                "openrouter",
                model="model/one",
                effort="high",
                task="one",
                before=s0,
                work=Work(task0, True, "one", "next", None, True),
            )
            m2 = await store.connection_for(workspace, [fresh_key])
            assert m2 is not None and m2.before is None
            h2, _ = await reserve_task_session(
                ledger,
                workspace,
                m2,
                other,
                "opencode-zen",
                model="model/two",
                effort="low",
                task="two",
                before=None,
                work=Work(None, True, "two", "first", None, True),
            )
            await pool.execute(
                "UPDATE core.requests SET state = 'unknown' WHERE id = ANY($1::uuid[])",
                [h1.request_id, h2.request_id],
            )

            await ledger.sweep()

            row = await session_row(pool, workspace, with_key)
            assert row is not None
            assert (row["model"], row["effort"], row["task"], row["task_id"]) == (
                "model/zero",
                "low",
                "zero",
                task0,
            )
            assert (row["connection_id"], row["written_by_request"]) == (prior, None)
            assert row["written_ticket"] == 0
            assert row["committed_model"] == "model/zero"
            assert (row["committed_task"], row["committed_task_id"]) == ("zero", task0)
            assert row["committed_connection_id"] == prior
            assert row["committed_ticket"] == committed_pin_ticket
            raw = await connection_memory(pool, workspace, with_key)
            assert raw is not None
            assert raw["connection_id"] == prior
            assert raw["committed_connection_id"] == prior
            assert raw["written_by_request"] is None
            assert raw["written_ticket"] == 0
            assert raw["committed_ticket"] == committed_memory_ticket

            assert await session_row(pool, workspace, fresh_key) is None
            assert await connection_memory(pool, workspace, fresh_key) is None
            assert await saved_pin(store, workspace, fresh_key) is None
        finally:
            await pool.close()


# --- Late settle and settle_unknown under ticket ordering -------------------------------------


async def test_late_success_after_sweep_restore_commits_when_ticket_wins() -> None:
    async with new_database() as database:
        pool = await db.connect(database.url)
        await db.migrate(pool)
        try:
            workspace = await make_workspace(pool)
            prior, chosen = cid(1), cid(2)
            await insert_connection(pool, workspace, prior, "openai")
            await insert_connection(pool, workspace, chosen, "openrouter")
            ledger, store = Ledger(pool, 60), PreferenceStore(pool)
            key = b"1" * 32
            _, memory, hold, ticket, task1 = await _swept_pending(
                pool, ledger, store, workspace, key, prior, chosen
            )

            await ledger.settle(hold, Usage(1), Ending("succeeded"), memory=memory)

            raw = await connection_memory(pool, workspace, key)
            assert raw is not None
            assert (
                raw["connection_id"],
                raw["committed_connection_id"],
                raw["written_by_request"],
            ) == (chosen, chosen, None)
            assert raw["committed_ticket"] == ticket
            assert raw["written_ticket"] == ticket
            row = await session_row(pool, workspace, key)
            assert row is not None
            assert (row["model"], row["effort"], row["task"], row["task_id"]) == (
                "model/one",
                "high",
                "one",
                task1,
            )
            assert (
                row["connection_id"],
                row["committed_model"],
                row["committed_task"],
                row["committed_task_id"],
                row["committed_connection_id"],
                row["written_by_request"],
            ) == (chosen, "model/one", "one", task1, chosen, None)
            assert row["committed_ticket"] == ticket
            assert row["written_ticket"] == ticket
        finally:
            await pool.close()


async def test_late_success_after_sweep_blocked_by_newer_committed_ticket() -> None:
    async with new_database() as database:
        pool = await db.connect(database.url)
        await db.migrate(pool)
        try:
            workspace = await make_workspace(pool)
            prior, chosen, newer = cid(1), cid(2), cid(3)
            await insert_connection(pool, workspace, prior, "openai")
            await insert_connection(pool, workspace, chosen, "openrouter")
            await insert_connection(pool, workspace, newer, "opencode-zen")
            ledger, store = Ledger(pool, 60), PreferenceStore(pool)
            key = b"2" * 32
            task0, memory, hold, ticket, task1 = await _swept_pending(
                pool, ledger, store, workspace, key, prior, chosen
            )
            s0 = ("model/zero", "low", "zero", prior)

            m2 = await store.connection_for(workspace, [key])
            assert m2 is not None and m2.before == prior
            h2, _ = await reserve_task_session(
                ledger,
                workspace,
                m2,
                newer,
                "opencode-zen",
                model="model/two",
                effort="low",
                task="two",
                before=s0,
                work=Work(task0, True, "two", "next", None, True),
            )
            ticket2 = m2.ticket
            assert ticket2 is not None and ticket2 > ticket
            task2 = await pool.fetchval(
                "SELECT task_id FROM core.requests WHERE id = $1", h2.request_id
            )
            assert isinstance(task2, uuid.UUID) and task2 != task1
            await ledger.settle(h2, Usage(1), Ending("succeeded"), memory=m2)

            await ledger.settle(hold, Usage(1), Ending("succeeded"), memory=memory)

            raw = await connection_memory(pool, workspace, key)
            assert raw is not None
            assert raw["connection_id"] == newer
            assert raw["committed_connection_id"] == newer
            assert raw["committed_ticket"] == ticket2
            assert raw["written_ticket"] == ticket2
            assert raw["written_by_request"] is None
            row = await session_row(pool, workspace, key)
            assert row is not None
            assert (row["model"], row["effort"], row["task"], row["task_id"]) == (
                "model/two",
                "low",
                "two",
                task2,
            )
            assert (row["connection_id"], row["committed_connection_id"]) == (
                newer,
                newer,
            )
            assert row["committed_ticket"] == ticket2
            assert row["written_ticket"] == ticket2
        finally:
            await pool.close()


async def test_late_success_after_sweep_deleted_fresh_pending_commits() -> None:
    async with new_database() as database:
        pool = await db.connect(database.url)
        await db.migrate(pool)
        try:
            workspace = await make_workspace(pool)
            chosen = cid(1)
            await insert_connection(pool, workspace, chosen, "openrouter")
            ledger, store = Ledger(pool, 60), PreferenceStore(pool)
            key = b"3" * 32
            memory = await store.connection_for(workspace, [key])
            assert memory is not None
            hold, _ = await reserve_task_session(
                ledger,
                workspace,
                memory,
                chosen,
                "openrouter",
                model="model/one",
                effort="high",
                task="one",
                before=None,
                work=Work(None, True, "one", "first", None, True),
            )
            task1 = await pool.fetchval(
                "SELECT task_id FROM core.requests WHERE id = $1", hold.request_id
            )
            assert isinstance(task1, uuid.UUID)
            ticket = memory.ticket
            assert ticket is not None
            await pool.execute(
                "UPDATE core.attempts SET lease_expires_at = now() - interval '1 second'"
                " WHERE request_id = $1",
                hold.request_id,
            )
            assert await ledger.sweep() == 1
            assert await session_row(pool, workspace, key) is None
            assert await connection_memory(pool, workspace, key) is None

            await ledger.settle(hold, Usage(1), Ending("succeeded"), memory=memory)

            raw = await connection_memory(pool, workspace, key)
            assert raw is not None
            assert (
                raw["connection_id"],
                raw["committed_connection_id"],
                raw["committed_ticket"],
                raw["written_ticket"],
            ) == (chosen, chosen, ticket, ticket)
            row = await session_row(pool, workspace, key)
            assert row is not None
            assert (row["model"], row["task"], row["task_id"], row["connection_id"]) == (
                "model/one",
                "one",
                task1,
                chosen,
            )
            assert row["committed_ticket"] == ticket
        finally:
            await pool.close()


async def test_late_deleted_target_after_sweep_restores_s0_with_ticket_barrier() -> None:
    async with new_database() as database:
        pool = await db.connect(database.url)
        await db.migrate(pool)
        try:
            workspace = await make_workspace(pool)
            prior, chosen = cid(1), cid(2)
            await insert_connection(pool, workspace, prior, "openai")
            await insert_connection(pool, workspace, chosen, "openrouter")
            ledger, store = Ledger(pool, 60), PreferenceStore(pool)
            key = b"0" * 32
            _, memory, hold, ticket, task1 = await _swept_pending(
                pool, ledger, store, workspace, key, prior, chosen
            )
            await pool.execute("DELETE FROM core.connections WHERE id = $1", chosen)

            await ledger.settle(hold, Usage(1), Ending("succeeded"), memory=memory)

            raw = await connection_memory(pool, workspace, key)
            assert raw is not None
            assert (raw["connection_id"], raw["committed_connection_id"]) == (
                prior,
                prior,
            )
            assert raw["written_ticket"] == ticket
            assert raw["committed_ticket"] < ticket
            row = await session_row(pool, workspace, key)
            assert row is not None
            assert (row["model"], row["task_id"], row["connection_id"]) == (
                "model/one",
                task1,
                prior,
            )
            assert row["written_ticket"] == ticket
            assert row["committed_ticket"] < ticket
        finally:
            await pool.close()


@pytest.mark.parametrize("newer", [False, True])
async def test_late_non_success_settle_unknown_after_sweep_preserves_or_keeps_newer(
    newer: bool,
) -> None:
    async with new_database() as database:
        pool = await db.connect(database.url)
        await db.migrate(pool)
        try:
            workspace = await make_workspace(pool)
            prior, chosen, later = cid(1), cid(2), cid(3)
            await insert_connection(pool, workspace, prior, "openai")
            await insert_connection(pool, workspace, chosen, "openrouter")
            await insert_connection(pool, workspace, later, "opencode-zen")
            ledger, store = Ledger(pool, 60), PreferenceStore(pool)
            key = b"4" * 32
            task0, memory, hold, ticket, _ = await _swept_pending(
                pool, ledger, store, workspace, key, prior, chosen
            )
            expected_connection = prior
            expected_model = "model/zero"
            expected_task = task0
            if newer:
                m2 = await store.connection_for(workspace, [key])
                assert m2 is not None
                h2, _ = await reserve_task_session(
                    ledger,
                    workspace,
                    m2,
                    later,
                    "opencode-zen",
                    model="model/two",
                    effort="low",
                    task="two",
                    before=("model/zero", "low", "zero", prior),
                    work=Work(task0, True, "two", "next", None, True),
                )
                ticket2 = m2.ticket
                assert ticket2 is not None and ticket2 > ticket
                expected_connection = later
                expected_model = "model/two"
                expected_task = await pool.fetchval(
                    "SELECT task_id FROM core.requests WHERE id = $1", h2.request_id
                )
                await ledger.settle(h2, Usage(1), Ending("succeeded"), memory=m2)

            await ledger.settle_unknown(hold, Ending("unknown"), memory=memory)

            raw = await connection_memory(pool, workspace, key)
            assert raw is not None
            assert raw["connection_id"] == expected_connection
            assert raw["committed_connection_id"] == expected_connection
            row = await session_row(pool, workspace, key)
            assert row is not None
            assert (row["model"], row["task_id"], row["connection_id"]) == (
                expected_model,
                expected_task,
                expected_connection,
            )
            assert (
                await pool.fetchval(
                    "SELECT state FROM core.requests WHERE id = $1", hold.request_id
                )
                == "unknown"
            )
        finally:
            await pool.close()


async def test_live_owned_settle_unknown_commits_pending_state_over_s0() -> None:
    async with new_database() as database:
        pool = await db.connect(database.url)
        await db.migrate(pool)
        try:
            workspace = await make_workspace(pool)
            prior, chosen = cid(1), cid(2)
            await insert_connection(pool, workspace, prior, "openai")
            await insert_connection(pool, workspace, chosen, "openrouter")
            ledger, store = Ledger(pool, 60), PreferenceStore(pool)
            key = b"5" * 32
            task0, s0 = await commit_task_pin(
                pool,
                ledger,
                store,
                workspace,
                key,
                prior,
                "openai",
                model="model/zero",
                effort="low",
                task="zero",
            )
            memory = await store.connection_for(workspace, [key])
            assert memory is not None and memory.before == prior
            hold, _ = await reserve_task_session(
                ledger,
                workspace,
                memory,
                chosen,
                "openrouter",
                model="model/one",
                effort="high",
                task="one",
                before=s0,
                work=Work(task0, True, "one", "next", None, True),
            )
            ticket = memory.ticket
            assert ticket is not None
            task1 = await pool.fetchval(
                "SELECT task_id FROM core.requests WHERE id = $1", hold.request_id
            )
            assert isinstance(task1, uuid.UUID) and task1 != task0

            await ledger.settle_unknown(hold, Ending("unknown"), memory=memory)

            raw = await connection_memory(pool, workspace, key)
            assert raw is not None
            assert (
                raw["connection_id"],
                raw["committed_connection_id"],
                raw["committed_ticket"],
                raw["written_ticket"],
                raw["written_by_request"],
            ) == (chosen, chosen, ticket, ticket, None)
            row = await session_row(pool, workspace, key)
            assert row is not None
            assert (
                row["committed_model"],
                row["committed_effort"],
                row["committed_task"],
                row["committed_task_id"],
                row["committed_connection_id"],
                row["committed_ticket"],
                row["written_by_request"],
            ) == ("model/one", "high", "one", task1, chosen, ticket, None)
            assert (
                await pool.fetchval(
                    "SELECT state FROM core.requests WHERE id = $1", hold.request_id
                )
                == "unknown"
            )
        finally:
            await pool.close()


@pytest.mark.parametrize("newer_succeeds", [False, True])
async def test_late_success_with_newer_pending_keeps_owner_revision(
    newer_succeeds: bool,
) -> None:
    async with new_database() as database:
        pool = await db.connect(database.url)
        await db.migrate(pool)
        try:
            workspace = await make_workspace(pool)
            prior, old_connection, new_connection = cid(1), cid(2), cid(3)
            await insert_connection(pool, workspace, prior, "openai")
            await insert_connection(pool, workspace, old_connection, "openrouter")
            await insert_connection(pool, workspace, new_connection, "opencode-zen")
            ledger, store = Ledger(pool, 60), PreferenceStore(pool)
            key = b"6" * 32
            task0, s0 = await commit_task_pin(
                pool,
                ledger,
                store,
                workspace,
                key,
                prior,
                "openai",
                model="model/zero",
                effort="low",
                task="zero",
            )
            m_old = await store.connection_for(workspace, [key])
            assert m_old is not None and m_old.before == prior
            h_old, _ = await reserve_task_session(
                ledger,
                workspace,
                m_old,
                old_connection,
                "openrouter",
                model="model/one",
                effort="low",
                task="one",
                before=s0,
                work=Work(task0, True, "one", "next", None, True),
            )
            m_new = await store.connection_for(workspace, [key])
            assert m_new is not None and m_new.before == prior
            h_new, s_new = await reserve_task_session(
                ledger,
                workspace,
                m_new,
                new_connection,
                "opencode-zen",
                model="model/two",
                effort="high",
                task="two",
                before=s0,
                work=Work(task0, True, "two", "next", None, True),
            )
            ticket_old, ticket_new = m_old.ticket, m_new.ticket
            assert ticket_old is not None and ticket_new is not None
            assert ticket_new > ticket_old
            task_old = await pool.fetchval(
                "SELECT task_id FROM core.requests WHERE id = $1", h_old.request_id
            )
            task_new = await pool.fetchval(
                "SELECT task_id FROM core.requests WHERE id = $1", h_new.request_id
            )
            assert isinstance(task_old, uuid.UUID) and task_old != task0
            assert isinstance(task_new, uuid.UUID) and task_new != task0
            before_memory = await connection_memory(pool, workspace, key)
            before_session = await session_row(pool, workspace, key)
            assert before_memory is not None and before_session is not None
            memory_revision = before_memory["revision"]
            pin_revision = before_session["revision"]

            await pool.execute(
                "UPDATE core.attempts SET lease_expires_at = now() - interval '1 second'"
                " WHERE request_id = $1",
                h_old.request_id,
            )
            assert await ledger.sweep() == 1
            after_sweep_memory = await connection_memory(pool, workspace, key)
            after_sweep_session = await session_row(pool, workspace, key)
            assert after_sweep_memory is not None and after_sweep_memory == before_memory
            assert after_sweep_session is not None and after_sweep_session == before_session

            await ledger.settle(h_old, Usage(1), Ending("succeeded"), memory=m_old)

            current_memory = await connection_memory(pool, workspace, key)
            assert current_memory is not None
            assert current_memory["connection_id"] == new_connection
            assert current_memory["written_by_request"] == h_new.request_id
            assert current_memory["revision"] == memory_revision
            assert current_memory["committed_connection_id"] == old_connection
            assert current_memory["committed_ticket"] == ticket_old
            current_session = await session_row(pool, workspace, key)
            assert current_session is not None
            assert current_session["model"] == "model/two"
            assert current_session["connection_id"] == new_connection
            assert current_session["written_by_request"] == h_new.request_id
            assert current_session["revision"] == pin_revision
            assert current_session["committed_model"] == "model/one"
            assert current_session["committed_task_id"] == task_old
            assert current_session["committed_connection_id"] == old_connection

            if newer_succeeds:
                await ledger.settle(h_new, Usage(1), Ending("succeeded"), memory=m_new)
                raw = await connection_memory(pool, workspace, key)
                assert raw is not None
                assert (raw["connection_id"], raw["written_by_request"]) == (
                    new_connection,
                    None,
                )
                row = await session_row(pool, workspace, key)
                assert row is not None
                assert (row["model"], row["task_id"], row["connection_id"]) == (
                    "model/two",
                    task_new,
                    new_connection,
                )
            else:
                await ledger.release(h_new, "PROVIDER_REFUSED", s_new, memory=m_new)
                raw = await connection_memory(pool, workspace, key)
                assert raw is not None
                assert (raw["connection_id"], raw["written_by_request"]) == (
                    old_connection,
                    None,
                )
                assert raw["committed_ticket"] == ticket_old
                row = await session_row(pool, workspace, key)
                assert row is not None
                assert (
                    row["model"],
                    row["task"],
                    row["task_id"],
                    row["connection_id"],
                    row["written_by_request"],
                ) == ("model/one", "one", task_old, old_connection, None)
        finally:
            await pool.close()


# --- Session read parity with PreferenceStore and connection_for anchoring --------------------


async def test_session_and_preferences_skip_fresh_pending_to_later_committed_key() -> None:
    async with new_database() as database:
        pool = await db.connect(database.url)
        await db.migrate(pool)
        try:
            workspace = await make_workspace(pool)
            first, second = cid(1), cid(2)
            await insert_connection(pool, workspace, first, "openrouter")
            await insert_connection(pool, workspace, second, "opencode-zen")
            ledger, store = Ledger(pool, 60), PreferenceStore(pool)
            pending_key, committed_key = b"p" * 32, b"c" * 32
            pending_memory = await store.connection_for(workspace, [pending_key])
            assert pending_memory is not None
            hold, _ = await reserve_task_session(
                ledger,
                workspace,
                pending_memory,
                first,
                "openrouter",
                model="model/one",
                effort="high",
                task="one",
                before=None,
                work=Work(None, True, "one", "first", None, True),
            )
            pending_task = await pool.fetchval(
                "SELECT task_id FROM core.requests WHERE id = $1", hold.request_id
            )
            assert isinstance(pending_task, uuid.UUID)
            assert await saved_pin(store, workspace, pending_key) is None

            task0, _ = await commit_task_pin(
                pool,
                ledger,
                store,
                workspace,
                committed_key,
                second,
                "opencode-zen",
                model="model/zero",
                effort="low",
                task="zero",
            )
            found, saved = await _views(ledger, store, workspace, [pending_key, committed_key])
            assert found is not None
            assert bytes(found["key"]) == committed_key
            assert (
                found["model"],
                found["effort"],
                found["task"],
                found["task_id"],
                found["connection_id"],
            ) == ("model/zero", "low", "zero", task0, second)
            assert saved is not None
            pin, under = saved
            assert under == committed_key
            assert (
                pin.model,
                pin.effort,
                pin.task,
                pin.task_id,
                pin.connection_id,
            ) == ("model/zero", "low", "zero", task0, second)
        finally:
            await pool.close()


async def test_session_and_preferences_return_committed_fields_over_pending() -> None:
    async with new_database() as database:
        pool = await db.connect(database.url)
        await db.migrate(pool)
        try:
            workspace = await make_workspace(pool)
            prior, chosen = cid(1), cid(2)
            await insert_connection(pool, workspace, prior, "openai")
            await insert_connection(pool, workspace, chosen, "openrouter")
            ledger, store = Ledger(pool, 60), PreferenceStore(pool)
            key = b"q" * 32
            task0, s0 = await commit_task_pin(
                pool,
                ledger,
                store,
                workspace,
                key,
                prior,
                "openai",
                model="model/zero",
                effort="low",
                task="zero",
            )
            memory = await store.connection_for(workspace, [key])
            assert memory is not None and memory.before == prior
            hold, _ = await reserve_task_session(
                ledger,
                workspace,
                memory,
                chosen,
                "openrouter",
                model="model/one",
                effort="high",
                task="one",
                before=s0,
                work=Work(task0, True, "one", "next", None, True),
            )
            pending_task = await pool.fetchval(
                "SELECT task_id FROM core.requests WHERE id = $1", hold.request_id
            )
            assert isinstance(pending_task, uuid.UUID) and pending_task != task0

            found, saved = await _views(ledger, store, workspace, [key])
            assert found is not None
            assert (
                found["model"],
                found["effort"],
                found["task"],
                found["task_id"],
                found["connection_id"],
            ) == ("model/zero", "low", "zero", task0, prior)
            assert saved is not None
            pin, under = saved
            assert under == key
            assert (
                pin.model,
                pin.effort,
                pin.task,
                pin.task_id,
                pin.connection_id,
            ) == ("model/zero", "low", "zero", task0, prior)
        finally:
            await pool.close()


async def test_legacy_pending_null_committed_task_id_reads_null_not_pending_task() -> None:
    async with new_database() as database:
        pool = await db.connect(database.url)
        await db.migrate(pool)
        try:
            workspace = await make_workspace(pool)
            prior, chosen = cid(1), cid(2)
            await insert_connection(pool, workspace, prior, "openai")
            await insert_connection(pool, workspace, chosen, "openrouter")
            ledger, store = Ledger(pool, 60), PreferenceStore(pool)
            key = b"l" * 32
            task0, s0 = await commit_task_pin(
                pool,
                ledger,
                store,
                workspace,
                key,
                prior,
                "openai",
                model="model/zero",
                effort="low",
                task="zero",
            )
            memory = await store.connection_for(workspace, [key])
            assert memory is not None
            hold, _ = await reserve_task_session(
                ledger,
                workspace,
                memory,
                chosen,
                "openrouter",
                model="model/one",
                effort="high",
                task="one",
                before=s0,
                work=Work(task0, True, "one", "next", None, True),
            )
            pending_task = await pool.fetchval(
                "SELECT task_id FROM core.requests WHERE id = $1", hold.request_id
            )
            assert isinstance(pending_task, uuid.UUID) and pending_task != task0
            await pool.execute(
                "UPDATE core.sessions SET committed_task_id = NULL"
                " WHERE workspace_id = $1 AND key = $2",
                workspace,
                key,
            )

            found, saved = await _views(ledger, store, workspace, [key])
            assert found is not None
            assert (
                found["model"],
                found["effort"],
                found["task"],
                found["task_id"],
                found["connection_id"],
            ) == ("model/zero", "low", "zero", None, prior)
            assert saved is not None
            pin, _ = saved
            assert (pin.model, pin.effort, pin.task, pin.task_id, pin.connection_id) == (
                "model/zero",
                "low",
                "zero",
                None,
                prior,
            )
        finally:
            await pool.close()


async def test_connection_for_anchors_first_existing_pending_row() -> None:
    async with new_database() as database:
        pool = await db.connect(database.url)
        await db.migrate(pool)
        try:
            workspace = await make_workspace(pool)
            first, second = cid(1), cid(2)
            await insert_connection(pool, workspace, first, "openrouter")
            await insert_connection(pool, workspace, second, "opencode-zen")
            ledger, store = Ledger(pool, 60), PreferenceStore(pool)
            pending_key, committed_key, missing_key = b"1" * 32, b"2" * 32, b"3" * 32
            m1 = await store.connection_for(workspace, [pending_key])
            assert m1 is not None
            await reserve_session(
                ledger,
                workspace,
                m1,
                first,
                "openrouter",
                model="model/one",
                effort="high",
                task="one",
                before=None,
            )
            raw_pending = await connection_memory(pool, workspace, pending_key)
            assert raw_pending is not None

            await commit_task_pin(
                pool,
                ledger,
                store,
                workspace,
                committed_key,
                second,
                "opencode-zen",
                model="model/zero",
                effort="low",
                task="zero",
            )
            raw_committed = await connection_memory(pool, workspace, committed_key)
            assert raw_committed is not None

            memory = await store.connection_for(workspace, [pending_key, committed_key])
            assert memory is not None
            assert memory.key == pending_key
            assert memory.before is None
            assert memory.snapshotted
            assert memory.snapshot_revision == raw_pending["revision"]

            other = await store.connection_for(workspace, [committed_key, pending_key])
            assert other is not None
            assert other.key == committed_key
            assert other.before == second
            assert other.snapshot_revision == raw_committed["revision"]

            memory_missing = await store.connection_for(workspace, [missing_key, pending_key])
            assert memory_missing is not None
            assert memory_missing.key == pending_key
            assert memory_missing.before is None

            found, saved = await _views(ledger, store, workspace, [pending_key, committed_key])
            assert found is not None and bytes(found["key"]) == committed_key
            assert saved is not None and saved[1] == committed_key
        finally:
            await pool.close()


async def test_connection_for_anchors_first_fresh_pending_when_only_pending() -> None:
    async with new_database() as database:
        pool = await db.connect(database.url)
        await db.migrate(pool)
        try:
            workspace = await make_workspace(pool)
            first, second = cid(1), cid(2)
            await insert_connection(pool, workspace, first, "openrouter")
            await insert_connection(pool, workspace, second, "opencode-zen")
            ledger, store = Ledger(pool, 60), PreferenceStore(pool)
            key1, key2 = b"4" * 32, b"5" * 32
            for key, connection_id, provider in (
                (key1, first, "openrouter"),
                (key2, second, "opencode-zen"),
            ):
                memory = await store.connection_for(workspace, [key])
                assert memory is not None
                await reserve_session(
                    ledger,
                    workspace,
                    memory,
                    connection_id,
                    provider,
                    model="model/one",
                    effort="high",
                    task="one",
                    before=None,
                )
            raw1 = await connection_memory(pool, workspace, key1)
            raw2 = await connection_memory(pool, workspace, key2)
            assert raw1 is not None and raw2 is not None

            anchored = await store.connection_for(workspace, [key1, key2])
            assert anchored is not None
            assert (anchored.key, anchored.before) == (key1, None)
            assert anchored.snapshot_revision == raw1["revision"]
            anchored2 = await store.connection_for(workspace, [key2, key1])
            assert anchored2 is not None
            assert (anchored2.key, anchored2.before) == (key2, None)
            assert anchored2.snapshot_revision == raw2["revision"]

            found, saved = await _views(ledger, store, workspace, [key1, key2])
            assert found is None and saved is None
        finally:
            await pool.close()


# --- Settle-after-delete, policy independence, dangling baselines and barriers ---------------


async def test_successful_settle_after_delete_ignores_policy_and_disabled_s0() -> None:
    async with new_database() as database:
        pool = await db.connect(database.url)
        await db.migrate(pool)
        try:
            workspace = await make_workspace(pool)
            prior, chosen = cid(1), cid(2)
            await insert_connection(pool, workspace, prior, "openai")
            await insert_connection(pool, workspace, chosen, "opencode-zen")
            ledger, store = Ledger(pool, 60), PreferenceStore(pool)
            key = b"7" * 32
            task0, s0 = await commit_task_pin(
                pool,
                ledger,
                store,
                workspace,
                key,
                prior,
                "openai",
                model="model/zero",
                effort="low",
                task="zero",
            )
            await pool.execute(
                "UPDATE core.connections SET enabled = false, auto_switch = false WHERE id = $1",
                prior,
            )
            await store.save(
                workspace,
                Preferences(
                    no_training=True,
                    connection_mode="only",
                    connection_targets=(ConnectionTarget("provider", "openrouter"),),
                ),
            )
            memory = await store.connection_for(workspace, [key])
            assert memory is not None and memory.before == prior
            hold, _ = await reserve_task_session(
                ledger,
                workspace,
                memory,
                chosen,
                "opencode-zen",
                model="model/one",
                effort="high",
                task="one",
                before=s0,
                work=Work(task0, True, "one", "next", None, True),
            )
            task1 = await pool.fetchval(
                "SELECT task_id FROM core.requests WHERE id = $1", hold.request_id
            )
            assert isinstance(task1, uuid.UUID)
            await pool.execute("DELETE FROM core.connections WHERE id = $1", chosen)

            await ledger.settle(hold, Usage(1), Ending("succeeded"), memory=memory)

            raw = await connection_memory(pool, workspace, key)
            assert raw is not None
            assert (raw["connection_id"], raw["committed_connection_id"]) == (
                prior,
                prior,
            )
            assert raw["written_by_request"] is None
            row = await session_row(pool, workspace, key)
            assert row is not None
            assert (row["model"], row["task_id"], row["connection_id"]) == (
                "model/one",
                task1,
                prior,
            )
            assert row["committed_connection_id"] == prior
            assert row["committed_model"] == "model/one"
            saved = await saved_pin(store, workspace, key)
            assert saved is not None and saved[0].connection_id == prior
        finally:
            await pool.close()


async def test_successful_settle_fallback_with_deleted_s0_sets_null_and_deletes_row() -> None:
    async with new_database() as database:
        pool = await db.connect(database.url)
        await db.migrate(pool)
        try:
            workspace = await make_workspace(pool)
            prior, chosen = cid(1), cid(2)
            await insert_connection(pool, workspace, prior, "openai")
            await insert_connection(pool, workspace, chosen, "openrouter")
            ledger, store = Ledger(pool, 60), PreferenceStore(pool)
            key = b"8" * 32
            task0, s0 = await commit_task_pin(
                pool,
                ledger,
                store,
                workspace,
                key,
                prior,
                "openai",
                model="model/zero",
                effort="low",
                task="zero",
            )
            memory = await store.connection_for(workspace, [key])
            assert memory is not None
            hold, _ = await reserve_task_session(
                ledger,
                workspace,
                memory,
                chosen,
                "openrouter",
                model="model/one",
                effort="high",
                task="one",
                before=s0,
                work=Work(task0, True, "one", "next", None, True),
            )
            task1 = await pool.fetchval(
                "SELECT task_id FROM core.requests WHERE id = $1", hold.request_id
            )
            assert isinstance(task1, uuid.UUID)
            await pool.execute(
                "DELETE FROM core.connections WHERE id = ANY($1::uuid[])",
                [prior, chosen],
            )

            await ledger.settle(hold, Usage(1), Ending("succeeded"), memory=memory)

            assert await connection_memory(pool, workspace, key) is None
            row = await session_row(pool, workspace, key)
            assert row is not None
            assert (row["model"], row["task"], row["task_id"]) == (
                "model/one",
                "one",
                task1,
            )
            assert (row["connection_id"], row["committed_connection_id"]) == (
                None,
                None,
            )
            assert row["committed_model"] == "model/one"
            assert row["committed_task_id"] == task1
            saved = await saved_pin(store, workspace, key)
            assert saved is not None
            assert (saved[0].model, saved[0].connection_id) == ("model/one", None)
        finally:
            await pool.close()


async def test_successful_settle_fallback_with_foreign_s0_sets_null_and_deletes_row() -> None:
    async with new_database() as database:
        pool = await db.connect(database.url)
        await db.migrate(pool)
        try:
            workspace = await make_workspace(pool)
            other_workspace = await make_workspace(pool)
            prior, chosen, foreign = cid(1), cid(2), cid(3)
            await insert_connection(pool, workspace, prior, "openai")
            await insert_connection(pool, workspace, chosen, "openrouter")
            await insert_connection(pool, other_workspace, foreign, "opencode-zen")
            ledger, store = Ledger(pool, 60), PreferenceStore(pool)
            key = b"9" * 32
            task0, s0 = await commit_task_pin(
                pool,
                ledger,
                store,
                workspace,
                key,
                prior,
                "openai",
                model="model/zero",
                effort="low",
                task="zero",
            )
            await pool.execute(
                "UPDATE core.session_connections"
                " SET committed_connection_id = $3"
                " WHERE workspace_id = $1 AND key = $2",
                workspace,
                key,
                foreign,
            )
            await pool.execute(
                "UPDATE core.sessions SET committed_connection_id = $3"
                " WHERE workspace_id = $1 AND key = $2",
                workspace,
                key,
                foreign,
            )
            memory = await store.connection_for(workspace, [key])
            assert memory is not None and memory.before == foreign
            hold, _ = await reserve_task_session(
                ledger,
                workspace,
                memory,
                chosen,
                "openrouter",
                model="model/one",
                effort="high",
                task="one",
                before=("model/zero", "low", "zero", foreign),
                work=Work(task0, True, "one", "next", None, True),
            )
            task1 = await pool.fetchval(
                "SELECT task_id FROM core.requests WHERE id = $1", hold.request_id
            )
            assert isinstance(task1, uuid.UUID)
            await pool.execute("DELETE FROM core.connections WHERE id = $1", chosen)

            await ledger.settle(hold, Usage(1), Ending("succeeded"), memory=memory)

            assert await connection_memory(pool, workspace, key) is None
            row = await session_row(pool, workspace, key)
            assert row is not None
            assert (row["model"], row["task"], row["task_id"]) == (
                "model/one",
                "one",
                task1,
            )
            assert (row["connection_id"], row["committed_connection_id"]) == (
                None,
                None,
            )
            assert (
                await pool.fetchval("SELECT count(*) FROM core.connections WHERE id = $1", foreign)
                == 1
            )
        finally:
            await pool.close()


async def test_settle_after_delete_ticket_barrier_blocks_older_late_settle() -> None:
    async with new_database() as database:
        pool = await db.connect(database.url)
        await db.migrate(pool)
        try:
            workspace = await make_workspace(pool)
            prior, old_connection, deleted = cid(1), cid(2), cid(3)
            await insert_connection(pool, workspace, prior, "openai")
            await insert_connection(pool, workspace, old_connection, "openrouter")
            await insert_connection(pool, workspace, deleted, "opencode-zen")
            ledger, store = Ledger(pool, 60), PreferenceStore(pool)
            key = b"z" * 32
            task0, s0 = await commit_task_pin(
                pool,
                ledger,
                store,
                workspace,
                key,
                prior,
                "openai",
                model="model/zero",
                effort="low",
                task="zero",
            )
            m_old = await store.connection_for(workspace, [key])
            assert m_old is not None and m_old.before == prior
            h_old, _ = await reserve_task_session(
                ledger,
                workspace,
                m_old,
                old_connection,
                "openrouter",
                model="model/old",
                effort="low",
                task="old",
                before=s0,
                work=Work(task0, True, "old", "next", None, True),
            )
            m_new = await store.connection_for(workspace, [key])
            assert m_new is not None and m_new.before == prior
            h_new, _ = await reserve_task_session(
                ledger,
                workspace,
                m_new,
                deleted,
                "opencode-zen",
                model="model/new",
                effort="high",
                task="new",
                before=s0,
                work=Work(task0, True, "new", "next", None, True),
            )
            task_new = await pool.fetchval(
                "SELECT task_id FROM core.requests WHERE id = $1", h_new.request_id
            )
            assert isinstance(task_new, uuid.UUID)
            ticket_old, ticket_new = m_old.ticket, m_new.ticket
            assert ticket_old is not None and ticket_new is not None
            assert ticket_new > ticket_old
            await pool.execute("DELETE FROM core.connections WHERE id = $1", deleted)

            await ledger.settle(h_new, Usage(1), Ending("succeeded"), memory=m_new)

            raw = await connection_memory(pool, workspace, key)
            assert raw is not None
            assert raw["connection_id"] == prior
            assert raw["committed_connection_id"] == prior
            assert raw["written_ticket"] == ticket_new
            assert raw["committed_ticket"] < ticket_new
            row = await session_row(pool, workspace, key)
            assert row is not None
            assert row["model"] == "model/new"
            assert row["task_id"] == task_new
            assert row["connection_id"] == prior
            assert row["written_ticket"] == ticket_new
            assert row["committed_ticket"] < ticket_new

            await ledger.settle(h_old, Usage(1), Ending("succeeded"), memory=m_old)

            after = await connection_memory(pool, workspace, key)
            assert after is not None
            assert after["connection_id"] == prior
            assert after["written_ticket"] == ticket_new
            after_row = await session_row(pool, workspace, key)
            assert after_row is not None
            assert (
                after_row["model"],
                after_row["task_id"],
                after_row["connection_id"],
            ) == ("model/new", task_new, prior)
        finally:
            await pool.close()


async def test_concurrent_delete_and_settle_preserve_s0_without_deadlock() -> None:
    async with new_database() as database:
        pool = await db.connect(database.url)
        await db.migrate(pool)
        try:
            workspace = await make_workspace(pool)
            prior, chosen = cid(1), cid(2)
            await insert_connection(pool, workspace, prior, "openai")
            await insert_connection(pool, workspace, chosen, "openrouter")
            ledger, store = Ledger(pool, 60), PreferenceStore(pool)
            key = b"c" * 32
            task0, s0 = await commit_task_pin(
                pool,
                ledger,
                store,
                workspace,
                key,
                prior,
                "openai",
                model="model/zero",
                effort="low",
                task="zero",
            )
            memory = await store.connection_for(workspace, [key])
            assert memory is not None and memory.before == prior
            hold, _ = await reserve_task_session(
                ledger,
                workspace,
                memory,
                chosen,
                "openrouter",
                model="model/one",
                effort="high",
                task="one",
                before=s0,
                work=Work(task0, True, "one", "next", None, True),
            )
            ticket = memory.ticket
            assert ticket is not None
            task1 = await pool.fetchval(
                "SELECT task_id FROM core.requests WHERE id = $1", hold.request_id
            )
            assert isinstance(task1, uuid.UUID)

            async with pool.acquire() as holder:
                async with holder.transaction():
                    await holder.execute("DELETE FROM core.connections WHERE id = $1", chosen)
                    settling = asyncio.create_task(
                        ledger.settle(hold, Usage(1), Ending("succeeded"), memory=memory)
                    )
                    await asyncio.sleep(0.2)
                    assert not settling.done()
                await asyncio.wait_for(settling, timeout=5)

            raw = await connection_memory(pool, workspace, key)
            assert raw is not None
            assert (raw["connection_id"], raw["written_by_request"]) == (
                prior,
                None,
            )
            assert raw["written_ticket"] == ticket
            row = await session_row(pool, workspace, key)
            assert row is not None
            assert (row["model"], row["task_id"], row["connection_id"]) == (
                "model/one",
                task1,
                prior,
            )
            assert row["committed_connection_id"] == prior
        finally:
            await pool.close()


# --- Bug 4: legacy NULL committed_task_id stays NULL on recovery -----------------------------


@pytest.mark.parametrize("recover", ["release", "sweep"])
async def test_legacy_null_committed_task_id_never_promotes_pending_task(
    recover: str,
) -> None:
    async with new_database() as database:
        pool = await db.connect(database.url)
        await db.migrate(pool)
        try:
            workspace = await make_workspace(pool)
            prior, chosen = cid(1), cid(2)
            await insert_connection(pool, workspace, prior, "openai")
            await insert_connection(pool, workspace, chosen, "openrouter")
            ledger, store = Ledger(pool, 60), PreferenceStore(pool)
            key = b"v" * 32
            task0, s0 = await commit_task_pin(
                pool,
                ledger,
                store,
                workspace,
                key,
                prior,
                "openai",
                model="model/zero",
                effort="low",
                task="zero",
            )
            memory = await store.connection_for(workspace, [key])
            assert memory is not None
            hold, session = await reserve_task_session(
                ledger,
                workspace,
                memory,
                chosen,
                "openrouter",
                model="model/one",
                effort="high",
                task="one",
                before=s0,
                work=Work(task0, True, "one", "next", None, True),
            )
            task1 = await pool.fetchval(
                "SELECT task_id FROM core.requests WHERE id = $1", hold.request_id
            )
            assert isinstance(task1, uuid.UUID) and task1 != task0
            await pool.execute(
                "UPDATE core.sessions SET committed_task_id = NULL"
                " WHERE workspace_id = $1 AND key = $2",
                workspace,
                key,
            )
            if recover == "release":
                await ledger.release(hold, "PROVIDER_REFUSED", session, memory=memory)
            else:
                await pool.execute(
                    "UPDATE core.attempts SET lease_expires_at = now()"
                    " - interval '1 second' WHERE request_id = $1",
                    hold.request_id,
                )
                assert await ledger.sweep() == 1

            row = await session_row(pool, workspace, key)
            assert row is not None
            assert (row["model"], row["effort"], row["task"], row["task_id"]) == (
                "model/zero",
                "low",
                "zero",
                None,
            )
            assert (
                row["committed_model"],
                row["committed_effort"],
                row["committed_task"],
                row["committed_task_id"],
            ) == ("model/zero", "low", "zero", None)
            assert (row["connection_id"], row["committed_connection_id"]) == (
                prior,
                prior,
            )
            assert row["written_by_request"] is None
            found, saved = await _views(ledger, store, workspace, [key])
            assert found is not None
            assert (
                found["model"],
                found["task"],
                found["task_id"],
                found["connection_id"],
            ) == ("model/zero", "zero", None, prior)
            assert saved is not None
            pin, _ = saved
            assert (pin.model, pin.task, pin.task_id, pin.connection_id) == (
                "model/zero",
                "zero",
                None,
                prior,
            )
            # The pending task is never promoted into the committed pin.
            assert row["task_id"] != task1
        finally:
            await pool.close()


# --- Deleted target committed-only update with a newer pending owner -------------------------


@pytest.mark.parametrize("settle_unknown", [False, True])
@pytest.mark.parametrize("newer_settles", [True, False])
async def test_deleted_old_target_older_committed_only_with_newer_pending(
    settle_unknown: bool, newer_settles: bool
) -> None:
    async with new_database() as database:
        pool = await db.connect(database.url)
        await db.migrate(pool)
        try:
            workspace = await make_workspace(pool)
            prior, old_connection, new_connection = cid(1), cid(2), cid(3)
            await insert_connection(pool, workspace, prior, "openai")
            await insert_connection(pool, workspace, old_connection, "openrouter")
            await insert_connection(pool, workspace, new_connection, "opencode-zen")
            ledger, store = Ledger(pool, 60), PreferenceStore(pool)
            key = b"d" * 32
            task0, s0 = await commit_task_pin(
                pool,
                ledger,
                store,
                workspace,
                key,
                prior,
                "openai",
                model="model/zero",
                effort="low",
                task="zero",
            )
            m_old = await store.connection_for(workspace, [key])
            assert m_old is not None and m_old.before == prior
            h_old, _ = await reserve_task_session(
                ledger,
                workspace,
                m_old,
                old_connection,
                "openrouter",
                model="model/old",
                effort="low",
                task="old",
                before=s0,
                work=Work(task0, True, "old", "next", None, True),
            )
            task_old = await pool.fetchval(
                "SELECT task_id FROM core.requests WHERE id = $1", h_old.request_id
            )
            assert isinstance(task_old, uuid.UUID) and task_old != task0
            m_new = await store.connection_for(workspace, [key])
            assert m_new is not None and m_new.before == prior
            h_new, s_new = await reserve_task_session(
                ledger,
                workspace,
                m_new,
                new_connection,
                "opencode-zen",
                model="model/new",
                effort="high",
                task="new",
                before=s0,
                work=Work(task0, True, "new", "next", None, True),
            )
            task_new = await pool.fetchval(
                "SELECT task_id FROM core.requests WHERE id = $1", h_new.request_id
            )
            assert isinstance(task_new, uuid.UUID) and task_new != task0
            ticket_old, ticket_new = m_old.ticket, m_new.ticket
            assert ticket_old is not None and ticket_new is not None
            assert ticket_new > ticket_old
            before_memory = await connection_memory(pool, workspace, key)
            before_session = await session_row(pool, workspace, key)
            assert before_memory is not None and before_session is not None
            assert before_memory["connection_id"] == new_connection
            assert before_memory["written_by_request"] == h_new.request_id
            memory_revision = before_memory["revision"]
            pin_revision = before_session["revision"]

            await pool.execute("DELETE FROM core.connections WHERE id = $1", old_connection)

            if settle_unknown:
                await ledger.settle_unknown(h_old, Ending("succeeded"), memory=m_old)
            else:
                await ledger.settle(h_old, Usage(1), Ending("succeeded"), memory=m_old)

            assert await connection_memory(pool, workspace, key) == before_memory
            row = await session_row(pool, workspace, key)
            assert row is not None
            assert row["revision"] == pin_revision
            assert (
                row["committed_model"],
                row["committed_effort"],
                row["committed_task"],
                row["committed_task_id"],
            ) == ("model/old", "low", "old", task_old)
            assert row["committed_connection_id"] == prior
            assert row["committed_ticket"] == before_session["committed_ticket"]
            assert (row["model"], row["effort"], row["task"], row["task_id"]) == (
                "model/new",
                "high",
                "new",
                task_new,
            )
            assert row["connection_id"] == new_connection
            assert row["written_by_request"] == h_new.request_id
            assert row["written_ticket"] == ticket_new

            if newer_settles:
                await ledger.settle(h_new, Usage(1), Ending("succeeded"), memory=m_new)
                raw = await connection_memory(pool, workspace, key)
                assert raw is not None
                assert (
                    raw["connection_id"],
                    raw["committed_connection_id"],
                    raw["written_by_request"],
                ) == (new_connection, new_connection, None)
                assert raw["revision"] == memory_revision + 1
                final = await session_row(pool, workspace, key)
                assert final is not None
                assert (final["model"], final["task_id"], final["connection_id"]) == (
                    "model/new",
                    task_new,
                    new_connection,
                )
                assert final["committed_task_id"] == task_new
                assert final["written_by_request"] is None
            else:
                await ledger.release(h_new, "PROVIDER_REFUSED", s_new, memory=m_new)
                raw = await connection_memory(pool, workspace, key)
                assert raw is not None
                assert (
                    raw["connection_id"],
                    raw["committed_connection_id"],
                    raw["written_by_request"],
                ) == (prior, prior, None)
                assert raw["revision"] == memory_revision + 1
                final = await session_row(pool, workspace, key)
                assert final is not None
                assert final["connection_id"] == prior
                assert final["written_by_request"] is None
        finally:
            await pool.close()


# --- Late non-success settle never resurrects swept pending state -----------------------------


@pytest.mark.parametrize("settle_unknown", [False, True])
@pytest.mark.parametrize("state", ["cancelled", "unknown"])
async def test_late_non_success_settle_after_sweep_preserves_restored_baseline(
    settle_unknown: bool, state: Literal["cancelled", "unknown"]
) -> None:
    async with new_database() as database:
        pool = await db.connect(database.url)
        await db.migrate(pool)
        try:
            workspace = await make_workspace(pool)
            prior, chosen = cid(1), cid(2)
            await insert_connection(pool, workspace, prior, "openai")
            await insert_connection(pool, workspace, chosen, "openrouter")
            ledger, store = Ledger(pool, 60), PreferenceStore(pool)
            key = b"s" * 32
            task0, memory, hold, _, _ = await _swept_pending(
                pool, ledger, store, workspace, key, prior, chosen
            )
            baseline_memory = await connection_memory(pool, workspace, key)
            baseline_session = await session_row(pool, workspace, key)
            assert baseline_memory is not None and baseline_session is not None
            assert (
                baseline_memory["connection_id"],
                baseline_memory["committed_connection_id"],
                baseline_memory["written_by_request"],
                baseline_memory["written_ticket"],
            ) == (prior, prior, None, 0)
            assert (
                baseline_session["connection_id"],
                baseline_session["written_by_request"],
                baseline_session["written_ticket"],
            ) == (prior, None, 0)

            if settle_unknown:
                await ledger.settle_unknown(hold, Ending(state), memory=memory)
            else:
                await ledger.settle(hold, Usage(1), Ending(state), memory=memory)

            assert await connection_memory(pool, workspace, key) == baseline_memory
            assert await session_row(pool, workspace, key) == baseline_session
            restored = await store.connection_for(workspace, [key])
            assert restored is not None and restored.before == prior
            saved = await saved_pin(store, workspace, key)
            assert saved is not None and saved[0].connection_id == prior
            assert saved[0].task_id == task0
            assert (
                await pool.fetchval(
                    "SELECT state FROM core.requests WHERE id = $1", hold.request_id
                )
                == state
            )
        finally:
            await pool.close()


@pytest.mark.parametrize("settle_unknown", [False, True])
@pytest.mark.parametrize("state", ["cancelled", "unknown"])
async def test_late_non_success_settle_after_sweep_keeps_fresh_row_deleted(
    settle_unknown: bool, state: Literal["cancelled", "unknown"]
) -> None:
    async with new_database() as database:
        pool = await db.connect(database.url)
        await db.migrate(pool)
        try:
            workspace = await make_workspace(pool)
            chosen = cid(1)
            await insert_connection(pool, workspace, chosen, "openrouter")
            ledger, store = Ledger(pool, 60), PreferenceStore(pool)
            key = b"f" * 32
            memory = await store.connection_for(workspace, [key])
            assert memory is not None
            hold, _ = await reserve_task_session(
                ledger,
                workspace,
                memory,
                chosen,
                "openrouter",
                model="model/one",
                effort="high",
                task="one",
                before=None,
                work=Work(None, True, "one", "first", None, True),
            )
            await pool.execute(
                "UPDATE core.attempts SET lease_expires_at = now() - interval '1 second'"
                " WHERE request_id = $1",
                hold.request_id,
            )
            assert await ledger.sweep() == 1
            assert await connection_memory(pool, workspace, key) is None
            assert await session_row(pool, workspace, key) is None
            assert await saved_pin(store, workspace, key) is None

            if settle_unknown:
                await ledger.settle_unknown(hold, Ending(state), memory=memory)
            else:
                await ledger.settle(hold, Usage(1), Ending(state), memory=memory)

            assert await connection_memory(pool, workspace, key) is None
            assert await session_row(pool, workspace, key) is None
            assert await saved_pin(store, workspace, key) is None
            restored = await store.connection_for(workspace, [key])
            assert restored is not None and restored.before is None
            assert (
                await pool.fetchval(
                    "SELECT state FROM core.requests WHERE id = $1", hold.request_id
                )
                == state
            )
        finally:
            await pool.close()


@pytest.mark.parametrize("settle_unknown", [False, True])
@pytest.mark.parametrize("state", ["cancelled", "unknown"])
async def test_live_owned_non_success_settle_retains_pending_connection(
    settle_unknown: bool, state: Literal["cancelled", "unknown"]
) -> None:
    async with new_database() as database:
        pool = await db.connect(database.url)
        await db.migrate(pool)
        try:
            workspace = await make_workspace(pool)
            prior, chosen = cid(1), cid(2)
            await insert_connection(pool, workspace, prior, "openai")
            await insert_connection(pool, workspace, chosen, "openrouter")
            ledger, store = Ledger(pool, 60), PreferenceStore(pool)
            key = b"l" * 32
            task0, s0 = await commit_task_pin(
                pool,
                ledger,
                store,
                workspace,
                key,
                prior,
                "openai",
                model="model/zero",
                effort="low",
                task="zero",
            )
            memory = await store.connection_for(workspace, [key])
            assert memory is not None and memory.before == prior
            hold, _ = await reserve_task_session(
                ledger,
                workspace,
                memory,
                chosen,
                "openrouter",
                model="model/one",
                effort="high",
                task="one",
                before=s0,
                work=Work(task0, True, "one", "next", None, True),
            )
            ticket = memory.ticket
            assert ticket is not None
            task1 = await pool.fetchval(
                "SELECT task_id FROM core.requests WHERE id = $1", hold.request_id
            )
            assert isinstance(task1, uuid.UUID) and task1 != task0

            if settle_unknown:
                await ledger.settle_unknown(hold, Ending(state), memory=memory)
            else:
                await ledger.settle(hold, Usage(1), Ending(state), memory=memory)

            raw = await connection_memory(pool, workspace, key)
            assert raw is not None
            assert (
                raw["connection_id"],
                raw["committed_connection_id"],
                raw["committed_ticket"],
                raw["written_ticket"],
                raw["written_by_request"],
            ) == (chosen, chosen, ticket, ticket, None)
            row = await session_row(pool, workspace, key)
            assert row is not None
            assert (
                row["committed_model"],
                row["committed_effort"],
                row["committed_task"],
                row["committed_task_id"],
                row["committed_connection_id"],
                row["written_by_request"],
            ) == ("model/one", "high", "one", task1, chosen, None)
            assert (row["model"], row["task_id"], row["connection_id"]) == (
                "model/one",
                task1,
                chosen,
            )
            assert (
                await pool.fetchval(
                    "SELECT state FROM core.requests WHERE id = $1", hold.request_id
                )
                == state
            )
        finally:
            await pool.close()
