"""Holding and settling in one database trip each."""

import asyncio
import uuid
from collections.abc import AsyncIterator

import pytest

from heimdall_api import db
from heimdall_api.access import Access, Limits
from heimdall_api.ledger import (
    Balance,
    Ending,
    Hold,
    KeyReused,
    KeyRevoked,
    Ledger,
    Lookup,
    OutcomeUnknown,
    OverCap,
    OverKeyLimit,
    ResponseExpired,
    Session,
    StillRunning,
    Suspended,
    TooManyRunning,
    Usage,
    Work,
)


@pytest.fixture
async def pool() -> AsyncIterator[db.Database]:
    from .conftest import new_database

    async with new_database() as found:
        pool = await db.connect(found.url)
        await db.migrate(pool)
        yield pool
        await pool.close()


async def ready(
    pool: db.Database,
    *,
    cap: int = 10**9,
    limit: int | None = 10**9,
    period: str | None = None,
    concurrent: int = 1000,
) -> tuple[Ledger, str, uuid.UUID]:
    name = f"w-{uuid.uuid4().hex[:8]}"
    access = Access(pool)
    await access.set_environment(name, Limits(cap, 1000, concurrent), name * 4)
    key = (await access.key_for(name * 4)).id
    await pool.execute(
        "UPDATE core.api_keys SET limit_nanos = $2, limit_period = $3 WHERE id = $1",
        key,
        limit,
        period,
    )
    return Ledger(pool, 60), name, key


async def reserve(
    ledger: Ledger,
    workspace: str,
    api_key: uuid.UUID | None,
    nanos: int = 10,
    key: str | None = None,
    body_hash: bytes = b"h",
) -> Hold:
    hold = Hold(uuid.uuid4(), uuid.uuid4(), api_key)
    claimed = await ledger.reserve(
        workspace, "m", nanos, body_hash, key, "chat", "m", {}, None, hold=hold
    )
    assert isinstance(claimed, Hold)
    return hold


async def snapshot(pool: db.Database) -> dict[str, list[str]]:
    tables = await pool.fetch(
        "SELECT table_name FROM information_schema.tables"
        " WHERE table_schema = 'core' ORDER BY table_name"
    )
    return {
        row["table_name"]: [
            found["row"]
            for found in await pool.fetch(
                f'SELECT row_to_json(t)::text AS row FROM core."{row["table_name"]}" t ORDER BY 1'
            )
        ]
        for row in tables
    }


async def check_refused(
    pool: db.Database,
    ledger: Ledger,
    name: str,
    key: uuid.UUID,
    expected: type[Exception],
    *,
    key_id: str | None = None,
    body_hash: bytes = b"h",
) -> None:
    before = await snapshot(pool)
    hold = Hold(uuid.uuid4(), uuid.uuid4(), key)
    session = Session(
        b"s" * 32,
        "m",
        None,
        "write",
        ("m", None, None),
        Work(uuid.uuid4(), False, "write", "next", None, True, ("STUCK",), 1),
    )
    with pytest.raises(expected):
        await ledger.reserve(name, "m", 10, body_hash, key_id, "chat", "m", {}, session, hold=hold)
    assert await snapshot(pool) == before
    assert await pool.fetchval("SELECT 1") == 1  # the connection is still usable


async def test_fifty_at_once_take_only_ten_holds(pool: db.Database) -> None:
    cap = 100
    ledger, name, key = await ready(pool, cap=cap)

    async def one() -> Hold | Exception:
        try:
            return await reserve(ledger, name, key, 10)
        except Exception as exc:
            return exc

    found = await asyncio.gather(*(one() for _ in range(50)))
    held = [f for f in found if isinstance(f, Hold)]
    refused = [f for f in found if not isinstance(f, Hold)]
    assert len(held) == 10
    assert all(isinstance(f, OverCap) for f in refused)
    assert await ledger.balance(name) == Balance(cap_nanos=cap, held_nanos=100, spent_nanos=0)
    rows = await pool.fetch(
        "SELECT (SELECT count(*) FROM core.requests WHERE workspace_id = $1) AS requests,"
        " (SELECT count(*) FROM core.attempts WHERE workspace_id = $1) AS attempts",
        name,
    )
    assert (rows[0]["requests"], rows[0]["attempts"]) == (10, 10)
    assert await pool.fetchval("SELECT held_nanos FROM core.api_keys WHERE id = $1", key) == 100


async def test_each_refusal_leaves_every_table_unchanged(pool: db.Database) -> None:
    ledger, name, key = await ready(pool)
    await pool.execute("UPDATE core.workspaces SET status = 'suspended' WHERE id = $1", name)
    await check_refused(pool, ledger, name, key, Suspended)

    ledger, name, key = await ready(pool)
    await pool.execute("UPDATE core.api_keys SET revoked_at = now() WHERE id = $1", key)
    await check_refused(pool, ledger, name, key, KeyRevoked)

    ledger, name, key = await ready(pool, cap=5)
    await check_refused(pool, ledger, name, key, OverCap)

    ledger, name, key = await ready(pool, limit=5)
    await check_refused(pool, ledger, name, key, OverKeyLimit)

    ledger, name, key = await ready(pool, concurrent=1)
    await reserve(ledger, name, key, 1)
    await check_refused(pool, ledger, name, key, TooManyRunning)

    ledger, name, key = await ready(pool)
    await reserve(ledger, name, key, 10, key="k", body_hash=b"a")
    await check_refused(pool, ledger, name, key, StillRunning, key_id="k", body_hash=b"a")
    await check_refused(pool, ledger, name, key, KeyReused, key_id="k", body_hash=b"b")

    ledger, name, key = await ready(pool)
    unknown = await reserve(ledger, name, key, 10, key="u")
    await ledger.settle_unknown(unknown, Ending("unknown"))
    await check_refused(pool, ledger, name, key, OutcomeUnknown, key_id="u")

    ledger, name, key = await ready(pool)
    done = await reserve(ledger, name, key, 10, key="d")
    await ledger.settle(done, Usage(2), Ending("succeeded", response=b"ok"))
    await pool.execute(
        "UPDATE core.requests SET response_expires_at = now() - interval '1 second' WHERE id = $1",
        done.request_id,
    )
    await check_refused(pool, ledger, name, key, ResponseExpired, key_id="d")

    ledger, name, key = await ready(pool)
    before = await snapshot(pool)
    with pytest.raises(LookupError):
        await ledger.settle(Hold(uuid.uuid4(), uuid.uuid4(), key), Usage(1), Ending("succeeded"))
    with pytest.raises(LookupError):
        await ledger.settle_unknown(Hold(uuid.uuid4(), uuid.uuid4(), key), Ending("unknown"))
    assert await snapshot(pool) == before
    assert await pool.fetchval("SELECT 1") == 1


async def test_settling_twice_changes_nothing(pool: db.Database) -> None:
    ledger, name, key = await ready(pool)
    hold = await reserve(ledger, name, key, 10)
    usage = Usage(
        4,
        served_model="m-1",
        input_tokens=2,
        output_tokens=3,
        cache_read_tokens=1,
        cache_write_tokens=0,
    )
    ending = Ending("succeeded", response=b"answer", signs=("STUCK",))
    await ledger.settle(hold, usage, ending)
    once = await snapshot(pool)
    assert await ledger.balance(name) == Balance(cap_nanos=10**9, held_nanos=0, spent_nanos=4)
    await ledger.settle(hold, Usage(9), Ending("cancelled", "OTHER"))
    assert await snapshot(pool) == once
    await ledger.settle_unknown(hold, Ending("unknown"))
    assert await snapshot(pool) == once


async def test_a_period_rolling_over_between_hold_and_settle_counts_as_before(
    pool: db.Database,
) -> None:
    ledger, name, key = await ready(pool, limit=100, period="day")
    hold = await reserve(ledger, name, key, 10)
    today = await pool.fetchval("SELECT core.period_start('day')")
    assert await pool.fetchval("SELECT period_start FROM core.api_keys WHERE id = $1", key) == today

    # The hold was made in the previous period, which already had some spending.
    await pool.execute(
        "UPDATE core.api_keys SET period_start = core.period_start(limit_period)"
        " - interval '1 day', spent_nanos = 30, held_nanos = 10 WHERE id = $1",
        key,
    )
    await ledger.settle(hold, Usage(4), Ending("succeeded"))
    row = await pool.fetchrow(
        "SELECT held_nanos, spent_nanos, period_start FROM core.api_keys WHERE id = $1", key
    )
    assert row is not None
    assert (row["held_nanos"], row["spent_nanos"], row["period_start"]) == (0, 4, today)
    assert await ledger.balance(name) == Balance(cap_nanos=10**9, held_nanos=0, spent_nanos=4)


async def test_settle_and_settle_unknown_keep_their_state_differences(
    pool: db.Database,
) -> None:
    ledger, name, key = await ready(pool)
    held = await reserve(ledger, name, key, 10)
    await ledger.settle_unknown(held, Ending("unknown", "PROVIDER_FAILED"))
    attempt = await pool.fetchrow(
        "SELECT state, cost_nanos, next_lookup_at FROM core.attempts WHERE id = $1",
        held.attempt_id,
    )
    assert attempt is not None
    assert attempt["state"] == "unknown" and attempt["cost_nanos"] is None
    assert attempt["next_lookup_at"] is not None
    assert await ledger.balance(name) == Balance(cap_nanos=10**9, held_nanos=0, spent_nanos=10)

    # settle on an unknown attempt replaces the whole hold with the real cost.
    await ledger.settle(held, Usage(4), Ending("succeeded"))
    attempt = await pool.fetchrow(
        "SELECT state, cost_nanos, cost_source FROM core.attempts WHERE id = $1",
        held.attempt_id,
    )
    assert attempt is not None
    assert (attempt["state"], attempt["cost_nanos"], attempt["cost_source"]) == (
        "settled",
        4,
        "response",
    )
    assert await ledger.balance(name) == Balance(cap_nanos=10**9, held_nanos=0, spent_nanos=4)
    usage = await pool.fetchrow(
        "SELECT held_nanos, spent_nanos FROM core.api_keys WHERE id = $1", key
    )
    assert usage is not None
    assert (usage["held_nanos"], usage["spent_nanos"]) == (0, 4)

    # A looked-up settlement can be replaced by the real response.
    ledger, name, key = await ready(pool)
    hold = await reserve(ledger, name, key, 10, key="late")
    await ledger.settle_unknown(hold, Ending("unknown"))
    await ledger.correct(Lookup(hold.attempt_id, "g", 1), Usage(6))
    assert (
        await pool.fetchval("SELECT cost_source FROM core.attempts WHERE id = $1", hold.attempt_id)
    ) == "lookup"
    assert (await ledger.balance(name)).spent_nanos == 6
    await ledger.settle(hold, Usage(4), Ending("succeeded", response=b"late"))
    attempt = await pool.fetchrow(
        "SELECT state, cost_nanos, cost_source FROM core.attempts WHERE id = $1",
        hold.attempt_id,
    )
    assert attempt is not None
    assert (attempt["state"], attempt["cost_nanos"], attempt["cost_source"]) == (
        "settled",
        4,
        "response",
    )
    request = await pool.fetchrow(
        "SELECT state, response FROM core.requests WHERE id = $1", hold.request_id
    )
    assert request is not None
    assert (request["state"], request["response"]) == ("succeeded", b"late")
    assert await ledger.balance(name) == Balance(cap_nanos=10**9, held_nanos=0, spent_nanos=4)
    assert await pool.fetchval("SELECT 1") == 1
