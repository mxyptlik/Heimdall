"""Regression tests for the third-round sticky pin, task and sweep fixes."""

import uuid
from collections.abc import AsyncIterator
from typing import Any

import pytest

from heimdall_api import db
from heimdall_api.access import Key
from heimdall_api.ledger import Attribution, Ending, Hold, Ledger, Session, Usage, Work
from heimdall_api.preferences import PreferenceStore

from .conftest import new_database
from .test_connection_serving import cid, insert_connection, make_workspace, memory_row
from .test_sticky_concurrency2 import committed_pin, pin_row, reserve_session


@pytest.fixture
async def database_url() -> AsyncIterator[str]:
    async with new_database() as database:
        pool = await db.connect(database.url)
        try:
            await db.migrate(pool)
        finally:
            await pool.close()
        yield database.url


async def session_row(pool: db.Database, workspace: str, key: bytes) -> dict[str, Any] | None:
    row = await pool.fetchrow(
        "SELECT model, effort, task, task_id, connection_id, written_by_request,"
        " written_ticket, revision, committed_model, committed_effort, committed_task,"
        " committed_task_id, committed_connection_id, committed_ticket"
        " FROM core.sessions WHERE workspace_id = $1 AND key = $2",
        workspace,
        key,
    )
    return None if row is None else dict(row)


async def connection_memory(pool: db.Database, workspace: str, key: bytes) -> dict[str, Any] | None:
    row = await pool.fetchrow(
        "SELECT connection_id, committed_connection_id, written_by_request,"
        " written_ticket, committed_ticket, revision"
        " FROM core.session_connections WHERE workspace_id = $1 AND key = $2",
        workspace,
        key,
    )
    return None if row is None else dict(row)


async def saved_pin(store: PreferenceStore, workspace: str, key: bytes) -> tuple[Any, bytes] | None:
    _, _, saved = await store.with_balance(Key(uuid.uuid4(), workspace), [key])
    return saved


async def reserve_task_session(
    ledger: Ledger,
    workspace: str,
    memory: Any,
    connection_id: uuid.UUID,
    provider: str,
    *,
    model: str,
    effort: str | None,
    task: str | None,
    before: tuple[str, str | None, str | None, uuid.UUID | None] | None,
    work: Work,
) -> tuple[Hold, Session]:
    session = Session(memory.key, model, effort, task, before, work, connection_id=connection_id)
    hold = Hold(uuid.uuid4(), uuid.uuid4())
    await ledger.reserve(
        workspace,
        model,
        1_000,
        uuid.uuid4().bytes,
        None,
        "chat",
        "auto",
        {},
        session,
        hold=hold,
        attribution=Attribution(connection_id, provider, "test", "use"),
        memory=memory,
    )
    return hold, session


async def commit_task_pin(
    pool: db.Database,
    ledger: Ledger,
    store: PreferenceStore,
    workspace: str,
    key: bytes,
    connection_id: uuid.UUID,
    provider: str,
    *,
    model: str,
    effort: str | None,
    task: str | None,
) -> tuple[uuid.UUID, tuple[str, str | None, str | None, uuid.UUID]]:
    memory = await store.connection_for(workspace, [key])
    assert memory is not None
    work = Work(None, True, task, "first", None, True)
    hold, _ = await reserve_task_session(
        ledger,
        workspace,
        memory,
        connection_id,
        provider,
        model=model,
        effort=effort,
        task=task,
        before=None,
        work=work,
    )
    task_id = await pool.fetchval(
        "SELECT task_id FROM core.requests WHERE id = $1", hold.request_id
    )
    assert task_id is not None
    await ledger.settle(hold, Usage(1), Ending("succeeded"), memory=memory)
    return task_id, (model, effort, task, connection_id)


# --- Fresh and established overlapping failures leave no ghost pin ---------------------------


@pytest.mark.parametrize("newer_fails_first", [True, False])
async def test_fresh_overlap_both_fail_leaves_no_ghost_pin(newer_fails_first: bool) -> None:
    async with new_database() as database:
        pool = await db.connect(database.url)
        await db.migrate(pool)
        try:
            workspace = await make_workspace(pool)
            first, second = cid(1), cid(2)
            await insert_connection(pool, workspace, first, "openrouter")
            await insert_connection(pool, workspace, second, "opencode-zen")
            ledger, store = Ledger(pool, 60), PreferenceStore(pool)
            key = b"n" * 32

            m1 = await store.connection_for(workspace, [key])
            assert m1 is not None and m1.before is None
            h1, s1 = await reserve_session(
                ledger,
                workspace,
                m1,
                first,
                "openrouter",
                model="model/one",
                effort="low",
                task="task-a",
                before=None,
            )
            assert await pin_row(pool, workspace, key) == ("model/one", "low", "task-a", first)
            assert await saved_pin(store, workspace, key) is None

            m2 = await store.connection_for(workspace, [key])
            assert m2 is not None and m2.before is None
            assert await saved_pin(store, workspace, key) is None
            h2, s2 = await reserve_session(
                ledger,
                workspace,
                m2,
                second,
                "opencode-zen",
                model="model/two",
                effort="high",
                task="task-b",
                before=None,
            )
            assert await saved_pin(store, workspace, key) is None

            order = (
                [(h2, s2, m2), (h1, s1, m1)]
                if newer_fails_first
                else [
                    (h1, s1, m1),
                    (h2, s2, m2),
                ]
            )
            for hold, session, memory in order:
                await ledger.release(hold, "PROVIDER_REFUSED", session, memory=memory)

            assert await pin_row(pool, workspace, key) is None
            assert await session_row(pool, workspace, key) is None
            assert await memory_row(pool, workspace, key) is None
            assert await saved_pin(store, workspace, key) is None
        finally:
            await pool.close()


@pytest.mark.parametrize("newer_fails_first", [True, False])
async def test_fresh_overlap_ignores_sibling_pending_before_on_failure(
    newer_fails_first: bool,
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
            key = b"o" * 32

            m1 = await store.connection_for(workspace, [key])
            assert m1 is not None
            h1, s1 = await reserve_session(
                ledger,
                workspace,
                m1,
                first,
                "openrouter",
                model="model/one",
                effort="low",
                task="task-a",
                before=None,
            )
            pending_a = ("model/one", "low", "task-a", first)
            m2 = await store.connection_for(workspace, [key])
            assert m2 is not None and m2.snapshotted
            h2, s2 = await reserve_session(
                ledger,
                workspace,
                m2,
                second,
                "opencode-zen",
                model="model/two",
                effort="high",
                task="task-b",
                before=pending_a,
            )
            order = (
                [(h2, s2, m2), (h1, s1, m1)]
                if newer_fails_first
                else [
                    (h1, s1, m1),
                    (h2, s2, m2),
                ]
            )
            for hold, session, memory in order:
                await ledger.release(hold, "PROVIDER_REFUSED", session, memory=memory)

            assert await pin_row(pool, workspace, key) is None
            assert await saved_pin(store, workspace, key) is None
        finally:
            await pool.close()


@pytest.mark.parametrize("newer_fails_first", [True, False])
async def test_prior_pin_overlap_both_fail_restores_s0_not_pending(
    newer_fails_first: bool,
) -> None:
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
            key = b"p" * 32
            await committed_pin(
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
            s0 = ("model/zero", "low", "zero", prior)

            m1 = await store.connection_for(workspace, [key])
            assert m1 is not None and m1.before == prior
            h1, s1 = await reserve_session(
                ledger,
                workspace,
                m1,
                first,
                "openrouter",
                model="model/one",
                effort="low",
                task="task-a",
                before=s0,
            )
            saved = await saved_pin(store, workspace, key)
            assert saved is not None
            assert (
                saved[0].model,
                saved[0].effort,
                saved[0].task,
                saved[0].connection_id,
            ) == s0

            m2 = await store.connection_for(workspace, [key])
            assert m2 is not None and m2.before == prior
            saved = await saved_pin(store, workspace, key)
            assert saved is not None
            before2 = (
                saved[0].model,
                saved[0].effort,
                saved[0].task,
                saved[0].connection_id,
            )
            h2, s2 = await reserve_session(
                ledger,
                workspace,
                m2,
                second,
                "opencode-zen",
                model="model/two",
                effort="high",
                task="task-b",
                before=before2,
            )
            order = (
                [(h2, s2, m2), (h1, s1, m1)]
                if newer_fails_first
                else [
                    (h1, s1, m1),
                    (h2, s2, m2),
                ]
            )
            for hold, session, memory in order:
                await ledger.release(hold, "PROVIDER_REFUSED", session, memory=memory)

            assert await pin_row(pool, workspace, key) == s0
            row = await session_row(pool, workspace, key)
            assert row is not None
            assert row["written_by_request"] is None
            assert (
                row["committed_model"],
                row["committed_effort"],
                row["committed_task"],
                row["committed_connection_id"],
            ) == s0
            saved = await saved_pin(store, workspace, key)
            assert saved is not None
            assert (
                saved[0].model,
                saved[0].effort,
                saved[0].task,
                saved[0].connection_id,
            ) == s0
        finally:
            await pool.close()


# --- Stale CAS-losing success keeps its task; rollback preserves tasks -------------------------


async def test_stale_cas_losing_success_keeps_task_and_older_failure_does_not_orphan_it() -> None:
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
            key = b"t" * 32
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

            m1 = await store.connection_for(workspace, [key])
            m2 = await store.connection_for(workspace, [key])
            assert m1 is not None and m2 is not None
            w1 = Work(task0, True, "one", "next", None, True)
            w2 = Work(task0, True, "two", "next", None, True)
            h1, s1 = await reserve_task_session(
                ledger,
                workspace,
                m1,
                first,
                "openrouter",
                model="model/one",
                effort="low",
                task="one",
                before=s0,
                work=w1,
            )
            h2, s2 = await reserve_task_session(
                ledger,
                workspace,
                m2,
                second,
                "opencode-zen",
                model="model/two",
                effort="high",
                task="two",
                before=s0,
                work=w2,
            )
            assert m2.revision is None
            task1 = await pool.fetchval(
                "SELECT task_id FROM core.requests WHERE id = $1", h1.request_id
            )
            task2 = await pool.fetchval(
                "SELECT task_id FROM core.requests WHERE id = $1", h2.request_id
            )
            assert task1 is not None and task2 is not None and task1 != task2

            await ledger.settle(h2, Usage(1), Ending("succeeded"), memory=m2)
            row = await session_row(pool, workspace, key)
            assert row is not None
            assert (row["model"], row["effort"], row["task"], row["task_id"]) == (
                "model/two",
                "high",
                "two",
                task2,
            )
            assert row["committed_task_id"] == task2
            assert row["written_by_request"] is None

            await ledger.release(h1, "PROVIDER_REFUSED", s1, memory=m1)
            after = await session_row(pool, workspace, key)
            assert after is not None
            assert (after["model"], after["effort"], after["task"], after["task_id"]) == (
                "model/two",
                "high",
                "two",
                task2,
            )
            assert after["committed_task_id"] == task2
            assert await pool.fetchval("SELECT count(*) FROM core.tasks WHERE id = $1", task2) == 1
            assert (
                await pool.fetchval(
                    "SELECT task_id FROM core.requests WHERE id = $1", h2.request_id
                )
                == task2
            )
            assert await pool.fetchval("SELECT count(*) FROM core.tasks WHERE id = $1", task1) == 0
        finally:
            await pool.close()


async def test_failed_pending_restores_committed_task_and_keeps_it() -> None:
    async with new_database() as database:
        pool = await db.connect(database.url)
        await db.migrate(pool)
        try:
            workspace = await make_workspace(pool)
            prior, first = cid(1), cid(2)
            await insert_connection(pool, workspace, prior, "openai")
            await insert_connection(pool, workspace, first, "openrouter")
            ledger, store = Ledger(pool, 60), PreferenceStore(pool)
            key = b"u" * 32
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
            m = await store.connection_for(workspace, [key])
            assert m is not None
            work = Work(task0, True, "one", "next", None, True)
            hold, session = await reserve_task_session(
                ledger,
                workspace,
                m,
                first,
                "openrouter",
                model="model/one",
                effort="low",
                task="one",
                before=s0,
                work=work,
            )
            task1 = await pool.fetchval(
                "SELECT task_id FROM core.requests WHERE id = $1", hold.request_id
            )
            assert task1 is not None and task1 != task0
            await ledger.release(hold, "PROVIDER_REFUSED", session, memory=m)

            row = await session_row(pool, workspace, key)
            assert row is not None
            assert (row["model"], row["effort"], row["task"], row["task_id"]) == (
                "model/zero",
                "low",
                "zero",
                task0,
            )
            assert row["committed_task_id"] == task0
            assert row["written_by_request"] is None
            assert await pool.fetchval("SELECT count(*) FROM core.tasks WHERE id = $1", task0) == 1
            assert await pool.fetchval("SELECT count(*) FROM core.tasks WHERE id = $1", task1) == 0
        finally:
            await pool.close()


async def test_success_without_new_task_keeps_existing_task_and_committed_task() -> None:
    async with new_database() as database:
        pool = await db.connect(database.url)
        await db.migrate(pool)
        try:
            workspace = await make_workspace(pool)
            prior, first = cid(1), cid(2)
            await insert_connection(pool, workspace, prior, "openai")
            await insert_connection(pool, workspace, first, "openrouter")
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
            m = await store.connection_for(workspace, [key])
            assert m is not None
            hold, _ = await reserve_session(
                ledger,
                workspace,
                m,
                first,
                "openrouter",
                model="model/one",
                effort="low",
                task=None,
                before=s0,
            )
            await ledger.settle(hold, Usage(1), Ending("succeeded"), memory=m)

            row = await session_row(pool, workspace, key)
            assert row is not None
            assert (row["model"], row["task"], row["task_id"]) == (
                "model/one",
                "zero",
                task0,
            )
            assert (row["committed_task"], row["committed_task_id"]) == ("zero", task0)
            assert await pool.fetchval("SELECT count(*) FROM core.tasks WHERE id = $1", task0) == 1
        finally:
            await pool.close()


# --- Sweep heals abandoned pending session pins ------------------------------------------------


async def test_sweep_restores_committed_pin_after_a_crash() -> None:
    async with new_database() as database:
        pool = await db.connect(database.url)
        await db.migrate(pool)
        try:
            workspace = await make_workspace(pool)
            prior, first = cid(1), cid(2)
            await insert_connection(pool, workspace, prior, "openai")
            await insert_connection(pool, workspace, first, "openrouter")
            ledger, store = Ledger(pool, 60), PreferenceStore(pool)
            key = b"w" * 32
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
            m = await store.connection_for(workspace, [key])
            assert m is not None
            work = Work(task0, True, "one", "next", None, True)
            hold, _ = await reserve_task_session(
                ledger,
                workspace,
                m,
                first,
                "openrouter",
                model="model/one",
                effort="low",
                task="one",
                before=s0,
                work=work,
            )
            assert await pin_row(pool, workspace, key) == ("model/one", "low", "one", first)
            committed = await connection_memory(pool, workspace, key)
            assert committed is not None
            committed_ticket = committed["committed_ticket"]

            await pool.execute(
                "UPDATE core.attempts SET lease_expires_at = now() - interval '1 second'"
                " WHERE request_id = $1",
                hold.request_id,
            )
            assert await ledger.sweep() == 1

            row = await session_row(pool, workspace, key)
            assert row is not None
            assert (row["model"], row["effort"], row["task"], row["task_id"]) == (
                "model/zero",
                "low",
                "zero",
                task0,
            )
            assert (row["committed_task"], row["committed_task_id"]) == ("zero", task0)
            assert (row["connection_id"], row["written_by_request"]) == (prior, None)
            assert row["written_ticket"] == 0
            memory = await connection_memory(pool, workspace, key)
            assert memory is not None
            assert memory["connection_id"] == prior
            assert memory["committed_connection_id"] == prior
            assert memory["written_by_request"] is None
            assert memory["written_ticket"] == 0
            assert memory["committed_ticket"] == committed_ticket
            restored = await store.connection_for(workspace, [key])
            assert restored is not None and restored.before == prior
            assert (
                await pool.fetchval(
                    "SELECT state FROM core.requests WHERE id = $1", hold.request_id
                )
                == "unknown"
            )
        finally:
            await pool.close()


async def test_sweep_deletes_abandoned_fresh_pending_pin() -> None:
    async with new_database() as database:
        pool = await db.connect(database.url)
        await db.migrate(pool)
        try:
            workspace = await make_workspace(pool)
            first = cid(1)
            await insert_connection(pool, workspace, first, "openrouter")
            ledger, store = Ledger(pool, 60), PreferenceStore(pool)
            key = b"x" * 32
            m = await store.connection_for(workspace, [key])
            assert m is not None
            work = Work(None, True, "one", "first", None, True)
            hold, _ = await reserve_task_session(
                ledger,
                workspace,
                m,
                first,
                "openrouter",
                model="model/one",
                effort="low",
                task="one",
                before=None,
                work=work,
            )
            assert await pin_row(pool, workspace, key) == ("model/one", "low", "one", first)

            await pool.execute(
                "UPDATE core.attempts SET lease_expires_at = now() - interval '1 second'"
                " WHERE request_id = $1",
                hold.request_id,
            )
            assert await ledger.sweep() == 1

            assert await session_row(pool, workspace, key) is None
            assert await saved_pin(store, workspace, key) is None
            assert await connection_memory(pool, workspace, key) is None
            assert (
                await pool.fetchval(
                    "SELECT state FROM core.requests WHERE id = $1", hold.request_id
                )
                == "unknown"
            )
            memory = await store.connection_for(workspace, [key])
            assert memory is not None and memory.before is None
        finally:
            await pool.close()


# --- Replace without connection memory does not write an unguarded pin ------------------------


async def test_replace_without_memory_does_not_rewrite_session_pin() -> None:
    async with new_database() as database:
        pool = await db.connect(database.url)
        await db.migrate(pool)
        try:
            workspace = await make_workspace(pool)
            first = cid(1)
            await insert_connection(pool, workspace, first, "openrouter")
            ledger, store = Ledger(pool, 60), PreferenceStore(pool)
            key = b"y" * 32
            m = await store.connection_for(workspace, [key])
            assert m is not None
            hold, _ = await reserve_session(
                ledger,
                workspace,
                m,
                first,
                "openrouter",
                model="model/one",
                effort="low",
                task="task-a",
                before=None,
            )
            assert await pin_row(pool, workspace, key) == ("model/one", "low", "task-a", first)

            other = Ledger(pool, 60)
            fresh = Hold(hold.request_id, uuid.uuid4())
            moved = Session(key, "model/two", "high", "task-b", None, connection_id=None)
            await other.replace(hold, "model/two", 1_000, {}, moved, fresh=fresh)

            row = await session_row(pool, workspace, key)
            assert row is not None
            assert (row["model"], row["effort"], row["task"], row["connection_id"]) == (
                "model/one",
                "low",
                "task-a",
                first,
            )
            assert row["written_by_request"] == hold.request_id
            assert row["committed_model"] is None
        finally:
            await pool.close()


# --- Session reads skip fresh pending rows and expose committed task ids ---------------------


async def test_session_skips_fresh_pending_row_and_falls_through() -> None:
    async with new_database() as database:
        pool = await db.connect(database.url)
        await db.migrate(pool)
        try:
            workspace = await make_workspace(pool)
            first, second = cid(1), cid(2)
            await insert_connection(pool, workspace, first, "openrouter")
            await insert_connection(pool, workspace, second, "opencode-zen")
            ledger, store = Ledger(pool, 60), PreferenceStore(pool)
            pending_key, committed_key = b"1" * 32, b"2" * 32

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
            assert pending_task is not None
            assert (
                await pool.fetchval(
                    "SELECT task_id FROM core.sessions WHERE workspace_id = $1 AND key = $2",
                    workspace,
                    pending_key,
                )
                == pending_task
            )
            assert await ledger.session(workspace, pending_key) is None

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
            found = await ledger.session(workspace, pending_key, committed_key)
            assert found is not None
            assert bytes(found["key"]) == committed_key
            assert (
                found["model"],
                found["effort"],
                found["task"],
                found["task_id"],
                found["connection_id"],
            ) == ("model/zero", "low", "zero", task0, second)
        finally:
            await pool.close()


async def test_session_pending_over_committed_exposes_committed_task_id() -> None:
    async with new_database() as database:
        pool = await db.connect(database.url)
        await db.migrate(pool)
        try:
            workspace = await make_workspace(pool)
            prior, chosen = cid(1), cid(2)
            await insert_connection(pool, workspace, prior, "openai")
            await insert_connection(pool, workspace, chosen, "openrouter")
            ledger, store = Ledger(pool, 60), PreferenceStore(pool)
            key = b"3" * 32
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
            assert pending_task is not None and pending_task != task0
            found = await ledger.session(workspace, key)
            assert found is not None
            assert (
                found["model"],
                found["effort"],
                found["task"],
                found["task_id"],
                found["connection_id"],
            ) == ("model/zero", "low", "zero", task0, prior)
        finally:
            await pool.close()


# --- Deleting the serving connection keeps the prior committed sticky connection -------------


async def test_settle_after_serving_connection_deleted_keeps_prior_committed_s0() -> None:
    async with new_database() as database:
        pool = await db.connect(database.url)
        await db.migrate(pool)
        try:
            workspace = await make_workspace(pool)
            prior, chosen = cid(1), cid(2)
            await insert_connection(pool, workspace, prior, "openai")
            await insert_connection(pool, workspace, chosen, "opencode-zen")
            ledger, store = Ledger(pool, 60), PreferenceStore(pool)
            key = b"4" * 32
            _, s0 = await commit_task_pin(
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
            before = await connection_memory(pool, workspace, key)
            assert before is not None and before["committed_connection_id"] == prior
            committed_ticket = before["committed_ticket"]
            before_session = await session_row(pool, workspace, key)
            assert before_session is not None
            session_committed_ticket = before_session["committed_ticket"]

            memory = await store.connection_for(workspace, [key])
            assert memory is not None and memory.before == prior
            hold, _ = await reserve_session(
                ledger,
                workspace,
                memory,
                chosen,
                "opencode-zen",
                model="model/one",
                effort="high",
                task="one",
                before=s0,
            )
            ticket = memory.ticket
            assert ticket is not None
            await pool.execute("DELETE FROM core.connections WHERE id = $1", chosen)
            await ledger.settle(hold, Usage(1), Ending("succeeded"), memory=memory)

            raw = await connection_memory(pool, workspace, key)
            assert raw is not None
            assert raw["connection_id"] == prior
            assert raw["committed_connection_id"] == prior
            assert raw["committed_ticket"] == committed_ticket
            assert raw["written_by_request"] is None
            assert raw["written_ticket"] == ticket
            restored = await store.connection_for(workspace, [key])
            assert restored is not None and restored.before == prior

            row = await session_row(pool, workspace, key)
            assert row is not None
            assert row["connection_id"] == prior
            assert row["committed_connection_id"] == prior
            assert row["committed_ticket"] == session_committed_ticket
            assert (
                await pool.fetchval("SELECT count(*) FROM core.connections WHERE id = $1", chosen)
                == 0
            )
            saved = await saved_pin(store, workspace, key)
            assert saved is not None and saved[0].connection_id == prior
        finally:
            await pool.close()
