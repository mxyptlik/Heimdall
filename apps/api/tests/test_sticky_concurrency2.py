"""Regression tests for overlapping sticky connection writes and auto pin ownership."""

import json
import uuid
from collections.abc import AsyncIterator
from typing import Any

import pytest

from heimdall_api import db
from heimdall_api.ledger import Attribution, Ending, Hold, Ledger, Session, Usage
from heimdall_api.preferences import Preferences, PreferenceStore

from .conftest import new_database
from .test_connection_serving import (
    cid,
    insert_connection,
    make_workspace,
    memory_row,
)
from .test_sticky_review_fixes import committed, reserve_marked

ZERO = ("model/one", "low", "zero")


@pytest.fixture
async def database_url() -> AsyncIterator[str]:
    async with new_database() as database:
        pool = await db.connect(database.url)
        try:
            await db.migrate(pool)
        finally:
            await pool.close()
        yield database.url


async def pin_row(
    pool: db.Database, workspace: str, key: bytes
) -> tuple[str, str | None, str | None, uuid.UUID | None] | None:
    row = await pool.fetchrow(
        "SELECT model, effort, task, connection_id FROM core.sessions"
        " WHERE workspace_id = $1 AND key = $2",
        workspace,
        key,
    )
    if row is None:
        return None
    return (row["model"], row["effort"], row["task"], row["connection_id"])


async def committed_pin(
    ledger: Ledger,
    store: PreferenceStore,
    workspace: str,
    key: bytes,
    connection_id: uuid.UUID,
    provider: str,
    *,
    model: str = ZERO[0],
    effort: str | None = ZERO[1],
    task: str | None = ZERO[2],
    before: tuple[str, str | None, str | None, uuid.UUID | None] | None = None,
) -> tuple[Hold, Any]:
    memory = await store.connection_for(workspace, [key])
    assert memory is not None
    session = Session(key, model, effort, task, before, connection_id=connection_id)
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
    await ledger.settle(hold, Usage(1), Ending("succeeded"), memory=memory)
    return hold, memory


async def reserve_session(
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
) -> tuple[Hold, Session]:
    session = Session(memory.key, model, effort, task, before, connection_id=connection_id)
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


async def insert_offer(pool: db.Database, provider: str, trains: str, keeps: str) -> None:
    await pool.execute(
        "INSERT INTO core.offers"
        " (connection, id, offer, content_hash, first_seen, last_seen)"
        " VALUES ($1, $2, $3::jsonb, decode(repeat('00', 32), 'hex'), now(), now())",
        provider,
        "maker/model",
        json.dumps({"privacy": {"trains_on_data": trains, "keeps_data": keeps}}),
    )


# --- Overlapping connection memory writes ---------------------------------------------------


async def test_pending_overlap_older_success_then_newer_failure_keeps_older_success() -> None:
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
            key = b"a" * 32
            await committed(ledger, store, workspace, key, prior, "openai")

            m1 = await store.connection_for(workspace, [key])
            assert m1 is not None and m1.before == prior
            h1 = await reserve_marked(ledger, workspace, m1, first, "openrouter")
            m2 = await store.connection_for(workspace, [key])
            assert m2 is not None and m2.before == prior
            h2 = await reserve_marked(ledger, workspace, m2, second, "opencode-zen")
            await ledger.settle(h1, Usage(1), Ending("succeeded"), memory=m1)
            assert await memory_row(pool, workspace, key) == (second, h2.request_id, 4)
            await ledger.release(h2, "PROVIDER_REFUSED", memory=m2)

            row = await memory_row(pool, workspace, key)
            assert row is not None and (row[0], row[1]) == (first, None)
        finally:
            await pool.close()


@pytest.mark.parametrize("fail_first", [True, False])
async def test_pending_overlap_both_fail_restores_prior_s0(fail_first: bool) -> None:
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
            key = b"b" * 32
            await committed(ledger, store, workspace, key, prior, "openai")

            m1 = await store.connection_for(workspace, [key])
            h1 = await reserve_marked(ledger, workspace, m1, first, "openrouter")
            m2 = await store.connection_for(workspace, [key])
            assert m2 is not None and m2.before == prior
            h2 = await reserve_marked(ledger, workspace, m2, second, "opencode-zen")
            order = [(h1, m1), (h2, m2)] if fail_first else [(h2, m2), (h1, m1)]
            for hold, memory in order:
                await ledger.release(hold, "PROVIDER_REFUSED", memory=memory)

            row = await memory_row(pool, workspace, key)
            assert row is not None and (row[0], row[1]) == (prior, None)
        finally:
            await pool.close()


async def test_pending_overlap_no_prior_older_success_then_newer_failure_keeps_success() -> None:
    async with new_database() as database:
        pool = await db.connect(database.url)
        await db.migrate(pool)
        try:
            workspace = await make_workspace(pool)
            first, second = cid(1), cid(2)
            await insert_connection(pool, workspace, first, "openrouter")
            await insert_connection(pool, workspace, second, "opencode-zen")
            ledger, store = Ledger(pool, 60), PreferenceStore(pool)
            key = b"c" * 32

            m1 = await store.connection_for(workspace, [key])
            h1 = await reserve_marked(ledger, workspace, m1, first, "openrouter")
            m2 = await store.connection_for(workspace, [key])
            assert m2 is not None and m2.before is None
            h2 = await reserve_marked(ledger, workspace, m2, second, "opencode-zen")
            await ledger.settle(h1, Usage(1), Ending("succeeded"), memory=m1)
            await ledger.release(h2, "PROVIDER_REFUSED", memory=m2)

            row = await memory_row(pool, workspace, key)
            assert row is not None and (row[0], row[1]) == (first, None)
        finally:
            await pool.close()


@pytest.mark.parametrize("with_prior", [True, False])
@pytest.mark.parametrize("older_success", [True, False])
async def test_pending_overlap_newer_success_wins(with_prior: bool, older_success: bool) -> None:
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
            key = b"d" * 32
            if with_prior:
                await committed(ledger, store, workspace, key, prior, "openai")

            m1 = await store.connection_for(workspace, [key])
            h1 = await reserve_marked(ledger, workspace, m1, first, "openrouter")
            m2 = await store.connection_for(workspace, [key])
            assert m2 is not None
            h2 = await reserve_marked(ledger, workspace, m2, second, "opencode-zen")
            await ledger.settle(h2, Usage(1), Ending("succeeded"), memory=m2)
            if older_success:
                await ledger.settle(h1, Usage(1), Ending("succeeded"), memory=m1)
            else:
                await ledger.release(h1, "PROVIDER_REFUSED", memory=m1)

            row = await memory_row(pool, workspace, key)
            assert row is not None and (row[0], row[1]) == (second, None)
        finally:
            await pool.close()


# --- Concurrent auto model/effort/task/connection pin ownership -----------------------------


async def test_stale_reserve_failure_leaves_no_pin_and_older_success_commits() -> None:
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
            key = b"e" * 32
            await committed_pin(ledger, store, workspace, key, prior, "openai", before=None)
            assert await pin_row(pool, workspace, key) == (ZERO[0], ZERO[1], ZERO[2], prior)
            s0 = (ZERO[0], ZERO[1], ZERO[2], prior)

            m1 = await store.connection_for(workspace, [key])
            m2 = await store.connection_for(workspace, [key])
            assert m1 is not None and m2 is not None
            h1, _ = await reserve_session(
                ledger,
                workspace,
                m1,
                first,
                "openrouter",
                model="model/one",
                effort="low",
                task="one",
                before=s0,
            )
            # The second request used the same snapshot and loses the pending CAS.
            h2, _ = await reserve_session(
                ledger,
                workspace,
                m2,
                second,
                "opencode-zen",
                model="model/two",
                effort="high",
                task="two",
                before=s0,
            )
            assert m2.revision is None
            assert await pin_row(pool, workspace, key) == ("model/one", "low", "one", first)

            await ledger.release(h2, "PROVIDER_REFUSED", memory=m2)
            assert await pin_row(pool, workspace, key) == ("model/one", "low", "one", first)
            await ledger.settle(h1, Usage(1), Ending("succeeded"), memory=m1)
            assert await pin_row(pool, workspace, key) == ("model/one", "low", "one", first)

            row = await memory_row(pool, workspace, key)
            assert row is not None and (row[0], row[1]) == (first, None)
        finally:
            await pool.close()


async def test_older_failover_replace_keeps_only_owner_pin_and_commits() -> None:
    async with new_database() as database:
        pool = await db.connect(database.url)
        await db.migrate(pool)
        try:
            workspace = await make_workspace(pool)
            prior, first, second, moved = cid(1), cid(2), cid(3), cid(4)
            await insert_connection(pool, workspace, prior, "openai")
            await insert_connection(pool, workspace, first, "openrouter")
            await insert_connection(pool, workspace, second, "opencode-zen")
            await insert_connection(pool, workspace, moved, "vercel")
            ledger, store = Ledger(pool, 60), PreferenceStore(pool)
            key = b"f" * 32
            await committed_pin(ledger, store, workspace, key, prior, "openai", before=None)
            s0 = (ZERO[0], ZERO[1], ZERO[2], prior)

            m1 = await store.connection_for(workspace, [key])
            m2 = await store.connection_for(workspace, [key])
            assert m1 is not None and m2 is not None
            h1, _ = await reserve_session(
                ledger,
                workspace,
                m1,
                first,
                "openrouter",
                model="model/one",
                effort="low",
                task="one",
                before=s0,
            )
            h2, _ = await reserve_session(
                ledger,
                workspace,
                m2,
                second,
                "opencode-zen",
                model="model/two",
                effort="high",
                task="two",
                before=s0,
            )
            assert m2.revision is None
            fresh = Hold(h1.request_id, uuid.uuid4())
            failover = Session(
                key,
                "model/one",
                "low",
                "one",
                s0,
                connection_id=moved,
            )
            await ledger.replace(
                h1,
                "model/one",
                1_000,
                {},
                failover,
                fresh=fresh,
                attribution=Attribution(moved, "vercel", "test", "use"),
                memory=m1,
            )
            assert await pin_row(pool, workspace, key) == ("model/one", "low", "one", moved)
            await ledger.settle(fresh, Usage(1), Ending("succeeded"), memory=m1)
            await ledger.release(h2, "PROVIDER_REFUSED", memory=m2)
            assert await pin_row(pool, workspace, key) == ("model/one", "low", "one", moved)
        finally:
            await pool.close()


async def test_same_model_older_failure_does_not_revert_newer_success_pin() -> None:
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
            key = b"g" * 32
            await committed_pin(
                ledger,
                store,
                workspace,
                key,
                prior,
                "openai",
                model="model/one",
                effort="low",
                task="zero",
                before=None,
            )
            s0 = ("model/one", "low", "zero", prior)

            m1 = await store.connection_for(workspace, [key])
            m2 = await store.connection_for(workspace, [key])
            assert m1 is not None and m2 is not None
            h1, s1 = await reserve_session(
                ledger,
                workspace,
                m1,
                first,
                "openrouter",
                model="model/one",
                effort="low",
                task="one",
                before=s0,
            )
            h2, s2 = await reserve_session(
                ledger,
                workspace,
                m2,
                second,
                "opencode-zen",
                model="model/one",
                effort="high",
                task="two",
                before=s0,
            )
            assert m2.revision is None
            await ledger.settle(h2, Usage(1), Ending("succeeded"), memory=m2)
            assert await pin_row(pool, workspace, key) == (
                "model/one",
                "high",
                "two",
                second,
            )
            await ledger.release(h1, "PROVIDER_REFUSED", s1, memory=m1)
            assert await pin_row(pool, workspace, key) == (
                "model/one",
                "high",
                "two",
                second,
            )
            row = await memory_row(pool, workspace, key)
            assert row is not None and (row[0], row[1]) == (second, None)
        finally:
            await pool.close()


async def test_older_success_preserved_when_newer_pending_fails() -> None:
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
            key = b"h" * 32
            await committed_pin(ledger, store, workspace, key, prior, "openai", before=None)
            s0 = (ZERO[0], ZERO[1], ZERO[2], prior)

            m1 = await store.connection_for(workspace, [key])
            assert m1 is not None
            h1, _ = await reserve_session(
                ledger,
                workspace,
                m1,
                first,
                "openrouter",
                model="model/one",
                effort="low",
                task="one",
                before=s0,
            )
            m2 = await store.connection_for(workspace, [key])
            assert m2 is not None and m2.before == prior
            h2, s2 = await reserve_session(
                ledger,
                workspace,
                m2,
                second,
                "opencode-zen",
                model="model/two",
                effort="high",
                task="two",
                before=s0,
            )
            await ledger.settle(h1, Usage(1), Ending("succeeded"), memory=m1)
            assert await pin_row(pool, workspace, key) == ("model/two", "high", "two", second)
            await ledger.release(h2, "PROVIDER_REFUSED", s2, memory=m2)

            assert await pin_row(pool, workspace, key) == ("model/one", "low", "one", first)
            row = await memory_row(pool, workspace, key)
            assert row is not None and (row[0], row[1]) == (first, None)
        finally:
            await pool.close()


@pytest.mark.parametrize("older_first", [True, False])
async def test_both_pin_requests_fail_restores_prior_pin(older_first: bool) -> None:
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
            key = b"i" * 32
            await committed_pin(ledger, store, workspace, key, prior, "openai", before=None)
            s0 = (ZERO[0], ZERO[1], ZERO[2], prior)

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
                task="one",
                before=s0,
            )
            m2 = await store.connection_for(workspace, [key])
            assert m2 is not None and m2.before == prior
            h2, s2 = await reserve_session(
                ledger,
                workspace,
                m2,
                second,
                "opencode-zen",
                model="model/two",
                effort="high",
                task="two",
                before=s0,
            )
            order = [(h1, s1, m1), (h2, s2, m2)] if older_first else [(h2, s2, m2), (h1, s1, m1)]
            for hold, session, memory in order:
                await ledger.release(hold, "PROVIDER_REFUSED", session, memory=memory)

            assert await pin_row(pool, workspace, key) == (ZERO[0], ZERO[1], ZERO[2], prior)
            row = await memory_row(pool, workspace, key)
            assert row is not None and (row[0], row[1]) == (prior, None)
        finally:
            await pool.close()


@pytest.mark.parametrize("newer_first", [True, False])
async def test_pin_newer_success_is_preserved(newer_first: bool) -> None:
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
            key = b"j" * 32
            await committed_pin(ledger, store, workspace, key, prior, "openai", before=None)
            s0 = (ZERO[0], ZERO[1], ZERO[2], prior)

            m1 = await store.connection_for(workspace, [key])
            assert m1 is not None
            h1, _ = await reserve_session(
                ledger,
                workspace,
                m1,
                first,
                "openrouter",
                model="model/one",
                effort="low",
                task="one",
                before=s0,
            )
            m2 = await store.connection_for(workspace, [key])
            assert m2 is not None
            h2, _ = await reserve_session(
                ledger,
                workspace,
                m2,
                second,
                "opencode-zen",
                model="model/two",
                effort="high",
                task="two",
                before=s0,
            )
            if newer_first:
                await ledger.settle(h2, Usage(1), Ending("succeeded"), memory=m2)
                await ledger.settle(h1, Usage(1), Ending("succeeded"), memory=m1)
            else:
                await ledger.settle(h1, Usage(1), Ending("succeeded"), memory=m1)
                await ledger.settle(h2, Usage(1), Ending("succeeded"), memory=m2)

            assert await pin_row(pool, workspace, key) == ("model/two", "high", "two", second)
            row = await memory_row(pool, workspace, key)
            assert row is not None and (row[0], row[1]) == (second, None)
        finally:
            await pool.close()


# --- Policy-aware restore: privacy and malformed stored policy ------------------------------


async def test_restore_refuses_nonprivate_s0_when_no_training_is_on() -> None:
    async with new_database() as database:
        pool = await db.connect(database.url)
        await db.migrate(pool)
        try:
            workspace = await make_workspace(pool)
            prior, attempted = cid(1), cid(2)
            await insert_connection(pool, workspace, prior, "openai")
            await insert_connection(pool, workspace, attempted, "opencode-zen")
            await insert_offer(pool, "openai", "all", "some")
            ledger, store = Ledger(pool, 60), PreferenceStore(pool)
            key = b"k" * 32
            await committed(ledger, store, workspace, key, prior, "openai")
            await store.save(workspace, Preferences(no_training=True))

            memory = await store.connection_for(workspace, [key])
            assert memory is not None and memory.before == prior
            hold = await reserve_marked(ledger, workspace, memory, attempted, "opencode-zen")
            await ledger.release(hold, "PROVIDER_REFUSED", memory=memory)
            assert await memory_row(pool, workspace, key) is None
        finally:
            await pool.close()


async def test_restore_keeps_private_s0_when_no_training_is_on() -> None:
    async with new_database() as database:
        pool = await db.connect(database.url)
        await db.migrate(pool)
        try:
            workspace = await make_workspace(pool)
            prior, attempted = cid(1), cid(2)
            await insert_connection(pool, workspace, prior, "openai")
            await insert_connection(pool, workspace, attempted, "opencode-zen")
            await insert_offer(pool, "openai", "none", "none")
            ledger, store = Ledger(pool, 60), PreferenceStore(pool)
            key = b"l" * 32
            await committed(ledger, store, workspace, key, prior, "openai")
            await store.save(workspace, Preferences(no_training=True))

            memory = await store.connection_for(workspace, [key])
            assert memory is not None and memory.before == prior
            hold = await reserve_marked(ledger, workspace, memory, attempted, "opencode-zen")
            await ledger.release(hold, "PROVIDER_REFUSED", memory=memory)
            row = await memory_row(pool, workspace, key)
            assert row is not None and (row[0], row[1]) == (prior, None)
        finally:
            await pool.close()


async def test_release_clears_safely_when_stored_policy_is_malformed() -> None:
    async with new_database() as database:
        pool = await db.connect(database.url)
        await db.migrate(pool)
        try:
            workspace = await make_workspace(pool)
            prior, attempted = cid(1), cid(2)
            await insert_connection(pool, workspace, prior, "openai")
            await insert_connection(pool, workspace, attempted, "opencode-zen")
            ledger, store = Ledger(pool, 60), PreferenceStore(pool)
            key = b"m" * 32
            await committed(ledger, store, workspace, key, prior, "openai")
            await store.save(workspace, Preferences())
            await pool.execute(
                "UPDATE core.preferences SET connection_targets = '{\"bad\": true}'::jsonb"
                " WHERE workspace_id = $1",
                workspace,
            )

            memory = await store.connection_for(workspace, [key])
            assert memory is not None and memory.before == prior
            hold = await reserve_marked(ledger, workspace, memory, attempted, "opencode-zen")
            await ledger.release(hold, "PROVIDER_REFUSED", memory=memory)
            assert await memory_row(pool, workspace, key) is None
        finally:
            await pool.close()
