"""A workspace's own provider keys are counted apart from the operator's cap."""

import asyncio
import importlib.util
import json
import random
import subprocess
import sys
import time
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from types import ModuleType
from typing import Any

import httpx
import pytest

from heimdall_api import db
from heimdall_api.access import Access, Limits, Person
from heimdall_api.errors import ApiError
from heimdall_api.keys import _count_again, key_usage
from heimdall_api.ledger import (
    Attribution,
    Ending,
    Hold,
    Ledger,
    Lookup,
    OverCap,
    OverKeyLimit,
    OverOwnLimit,
    Usage,
)
from heimdall_api.plan_usage import PlanState

from .conftest import new_database
from .test_integration_e2e import (
    KEYS,
    MODEL,
    Client,
    offer,
    reply_for,
    running_app,
)
from .test_migrations import _apply_between, _apply_through

DONE = Ending("succeeded")
# The servers a rolling update may run beside this one.
OLD_SERVERS = ("de52c4e", "479c758")


@pytest.fixture
async def pool() -> AsyncIterator[db.Database]:
    async with new_database() as found:
        pool = await db.connect(found.url)
        await db.migrate(pool)
        yield pool
        await pool.close()


async def ready(
    pool: db.Database, *, cap: int = 1000, own: int | None = None, limit: int | None = None
) -> tuple[str, uuid.UUID]:
    name = f"w-{uuid.uuid4().hex[:8]}"
    access = Access(pool)
    await access.set_environment(name, Limits(cap, 1000, 1000), name * 4)
    key = (await access.key_for(name * 4)).id
    await pool.execute("UPDATE core.workspaces SET own_cap_nanos = $2 WHERE id = $1", name, own)
    await pool.execute("UPDATE core.api_keys SET limit_nanos = $2 WHERE id = $1", key, limit)
    return name, key


def paid(by: str = "use", connection: uuid.UUID | None = None) -> Attribution:
    return Attribution(connection or uuid.uuid4(), "p", "r", by)


async def reserve(
    ledger: Any,
    workspace: str,
    key: uuid.UUID,
    nanos: int = 10,
    attribution: Any = None,
) -> Hold:
    hold = Hold(uuid.uuid4(), uuid.uuid4(), key)
    await ledger.reserve(
        workspace,
        "m",
        nanos,
        b"h",
        None,
        "chat",
        "m",
        {},
        None,
        hold=hold,
        attribution=attribution,
    )
    return hold


async def totals(pool: db.Database, workspace: str) -> tuple[int, int, int, int]:
    """The operator's held and spent, then what counts to the own limit: held and spent."""
    row = await pool.fetchrow(
        "SELECT held_nanos - own_held_nanos, spent_nanos - own_spent_nanos, own_held_nanos,"
        " own_spent_nanos - own_covered_nanos FROM core.workspaces WHERE id = $1",
        workspace,
    )
    assert row is not None
    return (row[0], row[1], row[2], row[3])


async def unknown_with_lookup(pool: db.Database, ledger: Any, hold: Hold) -> Lookup:
    await ledger.accepted(hold, f"gen-{hold.attempt_id}")
    await ledger.settle_unknown(hold, Ending("unknown"))
    return Lookup(hold.attempt_id, "gen", 100.0)


async def test_switched_off_a_call_on_an_own_key_counts_as_it_always_did(
    pool: db.Database,
) -> None:
    workspace, key = await ready(pool, cap=100, own=0)
    ledger = Ledger(pool, 60)
    hold = await reserve(ledger, workspace, key, 60, paid())
    assert await totals(pool, workspace) == (60, 0, 0, 0)
    with pytest.raises(OverCap):
        await reserve(ledger, workspace, key, 60, paid())
    await ledger.settle(hold, Usage(cost_nanos=7, billing_source="go"), DONE)
    assert await totals(pool, workspace) == (0, 7, 0, 0)


async def test_own_and_operator_money_are_counted_and_limited_apart(pool: db.Database) -> None:
    workspace, key = await ready(pool, cap=0, own=100)
    ledger = Ledger(pool, 60, True)
    hold = await reserve(ledger, workspace, key, 60, paid())
    with pytest.raises(OverOwnLimit):
        await reserve(ledger, workspace, key, 41, paid())
    with pytest.raises(OverCap):
        await reserve(ledger, workspace, key, 1)
    await ledger.settle(hold, Usage(cost_nanos=30), DONE)
    assert await totals(pool, workspace) == (0, 0, 0, 30)
    released = await reserve(ledger, workspace, key, 70, paid())
    await ledger.release(released, "NOT_SENT")
    assert await totals(pool, workspace) == (0, 0, 0, 30)
    balance = await ledger.own_balance(workspace)
    assert (balance.limit_nanos, balance.held_nanos, balance.spent_nanos) == (100, 0, 30)


async def test_no_own_limit_unless_set_and_the_key_limit_still_applies(
    pool: db.Database,
) -> None:
    workspace, key = await ready(pool, cap=0, limit=10**12)
    ledger = Ledger(pool, 60, True)
    await reserve(ledger, workspace, key, 10**11, paid())
    await pool.execute("UPDATE core.api_keys SET limit_nanos = 5 WHERE id = $1", key)
    with pytest.raises(OverKeyLimit):
        await reserve(ledger, workspace, key, 1, paid())
    await reserve(ledger, workspace, key, 1, paid("plan"))  # An open plan takes no money.


@pytest.mark.parametrize(
    ("by", "source", "counted"),
    [
        ("plan", "go", 0),
        ("plan", "go-plus", 0),
        ("plan", "free", 0),
        ("plan", "balance", 9),
        ("plan", "byok", 9),
        ("plan", "something new", 9),
        ("plan", None, 9),
        ("use", "go", 9),
    ],
)
async def test_only_a_call_the_plan_is_said_to_cover_stays_out_of_the_limit(
    pool: db.Database, by: str, source: str | None, counted: int
) -> None:
    workspace, key = await ready(pool, cap=0, own=100)
    ledger = Ledger(pool, 60, True)
    hold = await reserve(ledger, workspace, key, 40, paid(by))
    await ledger.settle(hold, Usage(cost_nanos=9, billing_source=source), DONE)
    assert await totals(pool, workspace) == (0, 0, 0, counted)
    found = await ledger.receipt(workspace, hold.request_id)
    assert found is not None
    (row,) = found["attempts"]
    assert row["cost_nanos"] == 9  # The record keeps the cost, covered or not.


async def test_a_plan_call_with_no_known_cost_is_counted_until_shown_covered(
    pool: db.Database,
) -> None:
    workspace, key = await ready(pool, cap=0, own=1000)
    ledger = Ledger(pool, 60, True)
    looked = await reserve(ledger, workspace, key, 40, paid("plan"))
    lookup = await unknown_with_lookup(pool, ledger, looked)
    assert await totals(pool, workspace) == (0, 0, 0, 40)
    await ledger.correct(lookup, Usage(cost_nanos=6))
    assert await totals(pool, workspace) == (0, 0, 0, 6)
    # The response arriving after all says the plan covered it.
    await ledger.settle(looked, Usage(cost_nanos=8, billing_source="go"), DONE)
    assert await totals(pool, workspace) == (0, 0, 0, 0)

    await reserve(ledger, workspace, key, 40, paid("plan"))
    await pool.execute("UPDATE core.attempts SET lease_expires_at = now() WHERE state = 'held'")
    assert await ledger.sweep() == 1
    assert await totals(pool, workspace) == (0, 0, 0, 40)


async def plan_connection(
    pool: db.Database, workspace: str, windows: list[dict[str, Any]] | None = None
) -> uuid.UUID:
    connection = uuid.uuid4()
    await pool.execute(
        "INSERT INTO core.connections (id, workspace_id, provider, label, credential, ending)"
        " VALUES ($1, $2, 'opencode-go', $3, 'ciphertext', '0001')",
        connection,
        workspace,
        str(connection),
    )
    if windows is not None:
        await pool.execute(
            "INSERT INTO core.plan_usage (connection_id, provider, windows)"
            " VALUES ($1, 'opencode-go', $2::jsonb)",
            connection,
            json.dumps(windows),
        )
    return connection


async def age(pool: db.Database, by: timedelta) -> None:
    await pool.execute(
        "UPDATE core.attempts SET created_at = created_at - $1::interval,"
        " finished_at = finished_at - $1::interval",
        by,
    )
    await pool.execute(
        "UPDATE core.plan_gates SET covered_from = covered_from - $1::interval,"
        " money_first = money_first - $1::interval, money_last = money_last - $1::interval",
        by,
    )


async def finish(ledger: Any, hold: Hold, source: str | None, cost: int = 9) -> None:
    await ledger.settle(hold, Usage(cost_nanos=cost, billing_source=source), DONE)


async def at_once(
    ledger: Any, workspace: str, key: uuid.UUID, connection: uuid.UUID, many: int = 20
) -> list[Hold]:
    results = await asyncio.gather(
        *(reserve(ledger, workspace, key, 40, paid("plan", connection)) for _ in range(many)),
        return_exceptions=True,
    )
    assert all(isinstance(r, Hold | OverOwnLimit) for r in results)
    return [r for r in results if isinstance(r, Hold)]


async def test_an_open_plan_takes_any_number_of_calls_past_every_money_limit(
    pool: db.Database,
) -> None:
    workspace, key = await ready(pool, cap=0, own=0, limit=0)
    ledger = Ledger(pool, 60, True)
    connection = await plan_connection(pool, workspace)
    first = await at_once(ledger, workspace, key, connection)
    assert len(first) == 20  # No result yet.
    for hold in first:
        await finish(ledger, hold, "go")
    again = await at_once(ledger, workspace, key, connection)
    assert len(again) == 20  # Covered calls counted nowhere, so nothing is used up.
    assert await totals(pool, workspace) == (0, 0, 800, 0)
    assert (await key_usage(pool, key) or {})["spent"] == "0.000000000"


async def test_a_switch_from_paid_to_an_open_plan_passes_the_limits(pool: db.Database) -> None:
    workspace, key = await ready(pool, cap=0, own=10, limit=10)
    ledger = Ledger(pool, 60, True)
    hold = await reserve(ledger, workspace, key, 5, paid())
    fresh = Hold(hold.request_id, uuid.uuid4(), key)
    await ledger.replace(hold, "m2", 500, {}, None, fresh=fresh, attribution=paid("plan"))
    assert await totals(pool, workspace) == (0, 0, 500, 0)


@pytest.mark.parametrize("source", ["balance", "byok", None])
async def test_once_money_is_taken_the_plan_is_tried_one_call_at_a_time_and_ever_less_often(
    pool: db.Database, source: str | None
) -> None:
    workspace, key = await ready(pool, cap=0, own=0, limit=0)
    ledger = Ledger(pool, 60, True)
    connection = await plan_connection(pool, workspace)  # Nothing is known of its renewal.

    async def pass_time(by: timedelta) -> None:
        await age(pool, by)

    async def probe() -> int:
        holds = await at_once(ledger, workspace, key, connection)
        for hold in holds:
            await finish(ledger, hold, source)
        return len(holds)

    (first,) = await at_once(ledger, workspace, key, connection, 1)
    await finish(ledger, first, source)
    assert await probe() == 1  # One try at once.
    assert await probe() == 0
    await pass_time(timedelta(minutes=20))
    assert await probe() == 1
    await pass_time(timedelta(minutes=16))  # Money has now been seen for over 20 minutes.
    assert await probe() == 0
    await pass_time(timedelta(minutes=5))
    assert await probe() == 1
    assert await totals(pool, workspace) == (0, 0, 0, 36)


async def test_a_probe_that_is_covered_opens_the_plan_again(pool: db.Database) -> None:
    workspace, key = await ready(pool, cap=0, own=0)
    ledger = Ledger(pool, 60, True)
    connection = await plan_connection(pool, workspace)
    (first,) = await at_once(ledger, workspace, key, connection, 1)
    await finish(ledger, first, None)
    (probe,) = await at_once(ledger, workspace, key, connection)
    await finish(ledger, probe, "go")
    assert len(await at_once(ledger, workspace, key, connection)) == 20


async def test_calls_that_were_all_running_count_as_one_time_money_was_seen(
    pool: db.Database,
) -> None:
    workspace, key = await ready(pool, cap=0, own=0)
    ledger = Ledger(pool, 60, True)
    connection = await plan_connection(pool, workspace)
    for hold in await at_once(ledger, workspace, key, connection):
        await finish(ledger, hold, "balance")
    assert len(await at_once(ledger, workspace, key, connection)) == 1


@pytest.mark.parametrize(("used_up", "due"), [(True, 2), (False, 30)])
async def test_after_the_renewal_the_plan_is_open_again(
    pool: db.Database, used_up: bool, due: int
) -> None:
    now = datetime.now(UTC)
    windows = [
        {"name": "5h", "renews_at": (now + timedelta(days=2)).isoformat(), "remaining": "0"},
        {"name": "monthly", "renews_at": (now + timedelta(days=30)).isoformat()},
    ]
    if not used_up:
        windows[0]["remaining"] = "50"
    workspace, key = await ready(pool, cap=0, own=0)
    ledger = Ledger(pool, 60, True)
    connection = await plan_connection(pool, workspace, windows)
    (probe,) = await at_once(ledger, workspace, key, connection, 1)
    await finish(ledger, probe, "balance")
    kept = await pool.fetchval(
        "SELECT resets_at FROM core.plan_gates WHERE connection_id = $1", connection
    )
    assert abs(kept - (now + timedelta(days=due))) < timedelta(seconds=1)
    (tried,) = await at_once(ledger, workspace, key, connection)  # The one try at once.
    await ledger.release(tried, "X")
    # As if the renewal had now passed.
    await pool.execute("UPDATE core.plan_gates SET resets_at = now()")
    opened = await at_once(ledger, workspace, key, connection)
    assert len(opened) == 20
    # Money again after the renewal starts the waits afresh, whatever came before it.
    await age(pool, timedelta(days=9))
    await pool.execute("UPDATE core.plan_gates SET resets_at = now() - interval '1 day'")
    for hold in opened:
        await finish(ledger, hold, "balance")
    assert len(await at_once(ledger, workspace, key, connection)) == 1


async def test_a_late_covered_reply_does_not_reopen_the_plan(pool: db.Database) -> None:
    workspace, key = await ready(pool, cap=0, own=1000)
    ledger = Ledger(pool, 60, True)
    connection = await plan_connection(pool, workspace)
    slow = await reserve(ledger, workspace, key, 40, paid("plan", connection))
    quick = await reserve(ledger, workspace, key, 40, paid("plan", connection))
    await pool.execute("UPDATE core.workspaces SET own_cap_nanos = 0 WHERE id = $1", workspace)
    await finish(ledger, quick, "balance")
    await finish(ledger, slow, "go")  # It started before the other had finished.
    assert len(await at_once(ledger, workspace, key, connection)) == 1


@pytest.mark.parametrize("commit", OLD_SERVERS)
async def test_a_call_an_old_server_settles_counts_as_money(pool: db.Database, commit: str) -> None:
    before = old_ledger(commit)
    workspace, key = await ready(pool, cap=0, own=0)
    ledger = Ledger(pool, 60, True)
    connection = await plan_connection(pool, workspace)
    (probe,) = await at_once(ledger, workspace, key, connection, 1)
    await before.Ledger(pool, 60).settle(
        probe, before.Usage(cost_nanos=9), before.Ending("succeeded")
    )
    assert len(await at_once(ledger, workspace, key, connection)) == 1
    assert await totals(pool, workspace) == (0, 0, 40, 9)


@pytest.mark.parametrize("then", ["settles", "reserves"])
async def test_0033_waits_for_a_running_call_without_a_deadlock(then: str) -> None:
    async with new_database() as database:
        pool = await db.connect(database.url)
        try:
            await _apply_through(pool, "0032_plan_usage_ran_out_at.sql")
            await pool.execute("INSERT INTO core.workspaces (id, cap_nanos) VALUES ('ws', 100)")
            request, attempt = uuid.uuid4(), uuid.uuid4()
            await pool.execute(
                "INSERT INTO core.requests (id, workspace_id, body_hash, requested_model, state)"
                " VALUES ($1, 'ws', 'h', 'm', 'running')",
                request,
            )
            await pool.execute(
                "INSERT INTO core.attempts (id, request_id, workspace_id, model, state,"
                " held_nanos, lease_expires_at) VALUES ($1, $2, 'ws', 'm', 'held', 10, now())",
                attempt,
                request,
            )
            lock = "SELECT 1 FROM core.attempts FOR UPDATE"
            touch = "UPDATE core.workspaces SET spent_nanos = spent_nanos + 1"
            first, second = (lock, touch) if then == "settles" else (touch, lock)
            async with pool.acquire() as conn:
                async with conn.transaction():
                    await conn.execute(first)
                    upgrade = asyncio.create_task(db.migrate(pool))
                    await asyncio.sleep(0.5)
                    await conn.execute(second)
            await upgrade
            assert await totals(pool, "ws") == (0, 1, 0, 0)
        finally:
            await pool.close()


async def test_a_switch_from_plan_to_paid_is_checked_and_counted(pool: db.Database) -> None:
    workspace, key = await ready(pool, cap=0, own=50)
    ledger = Ledger(pool, 60, True)
    hold = await reserve(ledger, workspace, key, 500, paid("plan"))
    fresh = Hold(hold.request_id, uuid.uuid4(), key)
    with pytest.raises(OverOwnLimit):
        await ledger.replace(hold, "m2", 51, {}, None, fresh=fresh, attribution=paid())
    assert await totals(pool, workspace) == (0, 0, 500, 0)  # Refused, so nothing moved.
    await ledger.replace(hold, "m2", 50, {}, None, fresh=fresh, attribution=paid())
    assert await totals(pool, workspace) == (0, 0, 50, 0)
    await ledger.settle(fresh, Usage(cost_nanos=20), DONE)
    assert await totals(pool, workspace) == (0, 0, 0, 20)
    # And back to the plan, over the limit, for a later request.
    later = await reserve(ledger, workspace, key, 500, paid("plan"))
    await ledger.settle(later, Usage(cost_nanos=400, billing_source="go"), DONE)
    assert await totals(pool, workspace) == (0, 0, 0, 20)
    with pytest.raises(OverOwnLimit):
        await reserve(ledger, workspace, key, 31, paid())


async def test_a_switch_to_the_operators_key_checks_the_cap_again(pool: db.Database) -> None:
    workspace, key = await ready(pool, cap=10)
    ledger = Ledger(pool, 60, True)
    hold = await reserve(ledger, workspace, key, 500, paid())
    fresh = Hold(hold.request_id, uuid.uuid4(), key)
    with pytest.raises(OverCap):
        await ledger.replace(hold, "m2", 11, {}, None, fresh=fresh)
    await ledger.replace(hold, "m2", 10, {}, None, fresh=fresh)
    assert await totals(pool, workspace) == (10, 0, 0, 0)


async def test_calls_at_the_same_moment_never_pass_the_own_limit(pool: db.Database) -> None:
    workspace, key = await ready(pool, cap=0, own=100)
    ledger = Ledger(pool, 60, True)
    results = await asyncio.gather(
        *(reserve(ledger, workspace, key, 30, paid()) for _ in range(12)), return_exceptions=True
    )
    assert sum(isinstance(r, Hold) for r in results) == 3
    assert all(isinstance(r, Hold | OverOwnLimit) for r in results)
    assert await totals(pool, workspace) == (0, 0, 90, 0)


async def test_only_owners_and_admins_set_the_limit_and_the_cap_stays(pool: db.Database) -> None:
    workspace, _ = await ready(pool, cap=77)
    access = Access(pool)
    people = {}
    for role in ("owner", "admin", "developer", "viewer"):
        account = uuid.uuid4()
        await pool.execute(
            "INSERT INTO core.accounts (id, issuer, subject, email) VALUES ($1, 'i', $2, $3)",
            account,
            str(account),
            f"{role}@example.com",
        )
        await pool.execute(
            "INSERT INTO core.members (workspace_id, account_id, role) VALUES ($1, $2, $3)",
            workspace,
            account,
            role,
        )
        people[role] = Person(account, f"{role}@example.com")
    for role in ("owner", "admin"):
        await access.set_own_limit(people[role], workspace, 5)
    for person in (people["developer"], people["viewer"], Person(uuid.uuid4(), "x@example.com")):
        with pytest.raises(ApiError):
            await access.set_own_limit(person, workspace, 1)
    row = await pool.fetchrow(
        "SELECT cap_nanos, own_cap_nanos FROM core.workspaces WHERE id = $1", workspace
    )
    assert row is not None and tuple(row) == (77, 5)


async def test_0033_only_adds_and_an_earlier_hold_stays_the_operators() -> None:
    async with new_database() as database:
        pool = await db.connect(database.url)
        try:
            await _apply_through(pool, "0030_plan_usage_ran_out.sql")
            await pool.execute(
                "INSERT INTO core.workspaces (id, cap_nanos, held_nanos, spent_nanos)"
                " VALUES ('ws', 100, 10, 5)"
            )
            request, attempt = uuid.uuid4(), uuid.uuid4()
            await pool.execute(
                "INSERT INTO core.requests (id, workspace_id, body_hash, requested_model, state)"
                " VALUES ($1, 'ws', 'h', 'm', 'running')",
                request,
            )
            await pool.execute(
                "INSERT INTO core.attempts (id, request_id, workspace_id, model, state,"
                " held_nanos, lease_expires_at) VALUES ($1, $2, 'ws', 'm', 'held', 10, now())",
                attempt,
                request,
            )
            [before] = [dict(r) for r in await pool.fetch("SELECT * FROM core.attempts")]

            await _apply_between(pool, "0030", "0033")

            [after] = [dict(r) for r in await pool.fetch("SELECT * FROM core.attempts")]
            new = {"own_key": False, "billing_source": None}
            assert after == {**before, **new}
            await Ledger(pool, 60, True).settle(Hold(request, attempt), Usage(cost_nanos=4), DONE)
            assert await totals(pool, "ws") == (0, 9, 0, 0)
        finally:
            await pool.close()


# --- Old and new servers on one database ---------------------------------------------------


def old_ledger(commit: str) -> ModuleType:
    """The ledger of an earlier server, straight from git."""
    name = f"heimdall_api._ledger_{commit}"
    if name in sys.modules:
        return sys.modules[name]
    source = subprocess.run(  # noqa: S603 - fixed arguments
        ["git", "show", f"{commit}:apps/api/src/heimdall_api/ledger.py"],  # noqa: S607
        cwd=Path(__file__).parent,
        capture_output=True,
        check=True,
        text=True,
    ).stdout
    spec = importlib.util.spec_from_loader(name, loader=None)
    assert spec is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    exec(compile(source, name, "exec"), module.__dict__)  # noqa: S102
    return module


async def check_totals(pool: db.Database, workspace: str, key: uuid.UUID) -> None:
    """Every running total equals what its attempts add up to."""
    held = "CASE WHEN state = 'held' THEN held_nanos ELSE 0 END"
    spent = "CASE state WHEN 'settled' THEN cost_nanos WHEN 'unknown' THEN held_nanos ELSE 0 END"
    covered = (
        "state = 'settled' AND connection_paid_by = 'plan'"
        " AND billing_source IN ('go', 'go-plus', 'free')"
    )
    want = await pool.fetchrow(
        f"SELECT coalesce(sum({held}), 0), coalesce(sum({spent}), 0),"  # noqa: S608
        f" coalesce(sum({held}) FILTER (WHERE own_key), 0),"
        f" coalesce(sum({spent}) FILTER (WHERE own_key), 0),"
        f" coalesce(sum({spent}) FILTER (WHERE own_key AND {covered}), 0)"
        " FROM core.attempts WHERE workspace_id = $1",
        workspace,
    )
    got = await pool.fetchrow(
        "SELECT held_nanos, spent_nanos, own_held_nanos, own_spent_nanos, own_covered_nanos"
        " FROM core.workspaces WHERE id = $1",
        workspace,
    )
    assert want is not None and got is not None
    assert list(got) == [int(v) for v in want]
    key_row = await pool.fetchrow(
        "SELECT held_nanos, spent_nanos FROM core.api_keys WHERE id = $1", key
    )
    assert key_row is not None
    # A covered call leaves the key's limit too.
    assert list(key_row) == [int(want[0]), int(want[1])]
    assert await pool.fetchval("SELECT core.covered_of_key($1)", key) == int(want[4])


@pytest.mark.parametrize("commit", OLD_SERVERS)
@pytest.mark.parametrize("on", [False, True])
async def test_an_old_server_can_finish_any_new_servers_call(
    pool: db.Database, commit: str, on: bool
) -> None:
    """With nothing else held, so that any total moved twice or not at all would show."""
    old = old_ledger(commit).Ledger(pool, 60)
    new = Ledger(pool, 60, on)

    async def release(hold: Hold) -> None:
        await old.release(hold, "X")

    async def replace(hold: Hold) -> None:
        fresh = Hold(hold.request_id, uuid.uuid4(), hold.api_key)
        await old.replace(hold, "m2", 20, {}, None, fresh=fresh)
        await check_totals(pool, workspace, key)
        await new.settle(fresh, Usage(cost_nanos=3), DONE)

    async def sweep(hold: Hold) -> None:
        await pool.execute("UPDATE core.attempts SET lease_expires_at = now() WHERE state = 'held'")
        assert await old.sweep() == 1

    async def late(hold: Hold) -> None:
        lookup = await unknown_with_lookup(pool, new, hold)
        await check_totals(pool, workspace, key)
        await old.correct(lookup, old_ledger(commit).Usage(cost_nanos=2))

    async def settle(hold: Hold) -> None:
        await old.settle(
            hold, old_ledger(commit).Usage(cost_nanos=4), old_ledger(commit).Ending("succeeded")
        )

    for finish in (release, replace, sweep, late, settle):
        workspace, key = await ready(pool, cap=10**6)
        hold = await reserve(new, workspace, key, 40, paid())
        await check_totals(pool, workspace, key)
        await finish(hold)
        await check_totals(pool, workspace, key)


@pytest.mark.parametrize("commit", OLD_SERVERS)
async def test_old_and_new_servers_together_never_put_a_total_wrong(
    pool: db.Database, commit: str
) -> None:
    before = old_ledger(commit)
    # Off and on at once too, as while the switch is being turned on.
    servers = [before.Ledger(pool, 60), Ledger(pool, 60), Ledger(pool, 60, True)]
    workspace, key = await ready(pool, cap=10**9, own=10**9)
    rng = random.Random(1)  # noqa: S311
    open_holds: list[Hold] = []
    lookups: list[Lookup] = []
    connections = [uuid.uuid4(), uuid.uuid4()]

    def someone() -> Any:
        server = rng.choice(servers)
        module = before if type(server) is before.Ledger else sys.modules[Ledger.__module__]
        return server, module

    def payer(module: ModuleType) -> Any:
        by = rng.choice(["use", "plan", None])
        if by is None:
            return None
        return module.Attribution(rng.choice(connections), "p", "r", by)

    for _ in range(250):
        server, module = someone()
        step = rng.choice(["reserve", "reserve", "settle", "release", "replace", "unknown",
                           "late", "sweep"])  # fmt: skip
        source = rng.choice(["go", "balance", None])
        extra = {} if module is before else {"billing_source": source}
        if step == "reserve":
            open_holds.append(
                await reserve(server, workspace, key, rng.randint(1, 50), payer(module))
            )
        elif step == "late" and lookups:
            lookup = lookups.pop()
            await server.correct(lookup, module.Usage(cost_nanos=rng.randint(0, 60)))
        elif step == "sweep" and open_holds:
            await pool.execute(
                "UPDATE core.attempts SET lease_expires_at = now() WHERE id = $1",
                open_holds.pop().attempt_id,
            )
            await server.sweep()
        elif open_holds:
            hold = open_holds.pop(rng.randrange(len(open_holds)))
            if step == "release":
                await server.release(hold, "X")
            elif step == "replace":
                fresh = Hold(hold.request_id, uuid.uuid4(), key)
                await server.replace(
                    hold, "m2", rng.randint(1, 50), {}, None, fresh=fresh,
                    attribution=payer(module),
                )  # fmt: skip
                open_holds.append(fresh)
            elif step == "unknown":
                lookups.append(await unknown_with_lookup(pool, server, hold))
            else:
                await server.settle(
                    hold,
                    module.Usage(cost_nanos=rng.randint(0, 60), **extra),
                    module.Ending("succeeded"),
                )
        await check_totals(pool, workspace, key)
    assert min(await totals(pool, workspace)) >= 0


# --- Through the running app ---------------------------------------------------------------

CHAT = {"model": MODEL, "max_tokens": 10, "messages": [{"role": "user", "content": "hi"}]}


@pytest.mark.parametrize("stream", [False, True])
async def test_through_the_app_a_covered_plan_call_is_free_and_the_paid_one_counts(
    tmp_path: Path, stream: bool
) -> None:
    async with new_database() as database:
        env = {"HEIMDALL_OWN_KEY_SPEND": "on", "HEIMDALL_CAP_USD": "0"}
        async with running_app(database.url, tmp_path, env=env) as world:
            source = ["go"]

            def respond(request: httpx.Request) -> httpx.Response:
                body = reply_for(request.url.path)
                if "opencode-go" in request.url.path:
                    body["usage"]["opencode"] = {"billing_source": source[0]}
                    body["usage"]["cost"] = 0
                if not json.loads(request.content).get("stream"):
                    return httpx.Response(200, json=body)
                chunk = {
                    **body,
                    "object": "chat.completion.chunk",
                    "choices": [{"index": 0, "delta": {"content": "x"}, "finish_reason": "stop"}],
                }
                return httpx.Response(
                    200,
                    content=f"data: {json.dumps(chunk)}\n\ndata: [DONE]\n\n".encode(),
                    headers={"content-type": "text/event-stream"},
                )

            world.upstream.respond = respond
            plan = await connect_both(world)
            await world.pool.execute(
                "UPDATE core.workspaces SET own_cap_nanos = 0 WHERE id = $1", world.workspace
            )
            body = {**CHAT, "stream": stream}

            covered = await world.client.post("/v1/chat/completions", json=body)
            assert covered.status_code == 200, covered.text
            await settled(world)
            assert await totals(world.pool, world.workspace) == (0, 0, 0, 0)
            await world.pool.execute(
                "UPDATE core.api_keys SET limit_nanos = 0 WHERE workspace_id = $1",
                world.workspace,
            )
            together = await asyncio.gather(
                *(world.client.post("/v1/chat/completions", json=body) for _ in range(8))
            )
            assert [r.status_code for r in together] == [200] * 8
            await settled(world)
            assert await totals(world.pool, world.workspace) == (0, 0, 0, 0)
            await world.pool.execute(
                "UPDATE core.api_keys SET limit_nanos = NULL WHERE workspace_id = $1",
                world.workspace,
            )

            await world.plan(
                plan,
                state=PlanState.EXHAUSTED,
                remaining=Decimal(0),
                renews_at=datetime.now(UTC) + timedelta(hours=2),
            )
            refused = await world.client.post("/v1/chat/completions", json=body)
            assert refused.status_code == 402, refused.text
            assert "your workspace's own spending limit" in refused.text

            await world.pool.execute(
                "UPDATE core.workspaces SET own_cap_nanos = NULL WHERE id = $1", world.workspace
            )
            paid_for = await world.client.post("/v1/chat/completions", json=body)
            assert paid_for.status_code == 200, paid_for.text
            await settled(world)
            held, spent, own_held, counted = await totals(world.pool, world.workspace)
            assert (held, spent, own_held) == (0, 0, 0) and counted > 0
            usage = (await world.client.get("/v1/usage")).json()
            assert (usage["spent"], usage["remaining"]) == ("0.000000000", "0.000000000")
            assert usage["own_key"]["limit"] is None
            assert Decimal(usage["own_key"]["spent"]) == Decimal(counted).scaleb(-9)


async def connect_both(world: Client) -> uuid.UUID:
    plan = await world.connect("opencode-go", KEYS["opencode-go"], offers=[offer("opencode-go")])
    await world.connect("openai", KEYS["openai"], offers=[offer("openai")])
    await world.plan(plan.id, renews_at=datetime.now(UTC) + timedelta(hours=2))
    return plan.id


async def settled(world: Client) -> None:
    for _ in range(100):
        if not await world.pool.fetchval("SELECT count(*) FROM core.attempts WHERE state = 'held'"):
            return
        await asyncio.sleep(0.05)
    pytest.fail("a hold was never settled")


async def test_through_the_app_switched_off_nothing_shows_and_the_cap_still_holds(
    tmp_path: Path,
) -> None:
    async with new_database() as database:
        env = {"HEIMDALL_CAP_USD": "0"}
        async with running_app(database.url, tmp_path, env=env) as world:
            await connect_both(world)
            refused = await world.client.post("/v1/chat/completions", json=CHAT)
            assert refused.status_code == 402, refused.text
            assert "own" not in refused.text
            assert "own_key" not in (await world.client.get("/v1/usage")).json()


async def test_an_older_servers_recount_of_a_key_does_not_add_covered_calls_back(
    pool: db.Database,
) -> None:
    workspace, key = await ready(pool, cap=0, limit=10**6)
    ledger = Ledger(pool, 60, True)
    for source, cost in (("go", 30), ("balance", 7)):
        hold = await reserve(ledger, workspace, key, 40, paid("plan"))
        await finish(ledger, hold, source, cost)
    async with pool.acquire() as conn:
        await _count_again(conn, key)  # The same statement older servers run.
    await pool.execute("UPDATE core.api_keys SET limit_nanos = 10 WHERE id = $1", key)
    await reserve(ledger, workspace, key, 3, paid())
    with pytest.raises(OverKeyLimit):
        await reserve(ledger, workspace, key, 1, paid())
    assert (await key_usage(pool, key) or {})["spent"] == "0.000000007"
    # A covered call of an earlier period takes nothing off this one.
    await pool.execute("UPDATE core.api_keys SET limit_period = 'day' WHERE id = $1", key)
    await pool.execute("UPDATE core.key_covered SET day = day - 2")
    assert await pool.fetchval("SELECT core.covered_of_key($1)", key) == 0


@pytest.mark.parametrize("source", ["free", "balance", None])
async def test_free_and_zero_cost_replies_neither_open_nor_close_a_plan(
    pool: db.Database, source: str | None
) -> None:
    workspace, key = await ready(pool, cap=0, own=0)
    ledger = Ledger(pool, 60, True)
    connection = await plan_connection(pool, workspace)
    cost = 9 if source == "free" else 0
    (first,) = await at_once(ledger, workspace, key, connection, 1)
    await finish(ledger, first, source, cost)
    assert len(await at_once(ledger, workspace, key, connection)) == 20  # Still open.
    await pool.execute("UPDATE core.attempts SET state = 'released' WHERE state = 'held'")
    (taken,) = await at_once(ledger, workspace, key, connection, 1)
    await finish(ledger, taken, "balance")
    for _ in range(3):
        tried = await at_once(ledger, workspace, key, connection)
        assert len(tried) <= 1
        for hold in tried:
            await finish(ledger, hold, source, cost)
    # The first try was at once; a neutral reply leaves it closed, never wide open.
    assert len(await at_once(ledger, workspace, key, connection)) <= 1


async def test_one_model_being_covered_does_not_open_another(pool: db.Database) -> None:
    workspace, key = await ready(pool, cap=0, own=0)
    ledger = Ledger(pool, 60, True)
    connection = await plan_connection(pool, workspace)

    async def of(model: str) -> Hold:
        hold = Hold(uuid.uuid4(), uuid.uuid4(), key)
        await ledger.reserve(
            workspace,
            model,
            40,
            b"h",
            None,
            "chat",
            model,
            {},
            None,
            hold=hold,
            attribution=paid("plan", connection),
        )
        return hold

    await finish(ledger, await of("billed"), "balance")
    await finish(ledger, await of("covered"), "go")
    await of("billed")
    with pytest.raises(OverOwnLimit):
        await of("billed")
    for _ in range(3):
        await of("covered")


async def test_looking_at_the_gate_does_not_read_a_connections_past_calls(
    pool: db.Database,
) -> None:
    workspace, key = await ready(pool, cap=0, own=0)
    connection = await plan_connection(pool, workspace)
    async with pool.acquire(timeout=10) as conn:
        await conn.execute(
            "WITH r AS (INSERT INTO core.requests"
            " (id, workspace_id, body_hash, requested_model, state)"
            " SELECT gen_random_uuid(), $1, 'h', 'm', 'succeeded'"
            " FROM generate_series(1, 100000) RETURNING id)"
            " INSERT INTO core.attempts (id, request_id, workspace_id, model, state, held_nanos,"
            "  cost_nanos, lease_expires_at, finished_at, own_key, connection_id,"
            "  connection_paid_by, billing_source)"
            " SELECT gen_random_uuid(), id, $1, 'm', 'settled', 0, 0, now(), now(), true, $2,"
            "  'plan', 'go' FROM r",
            workspace,
            connection,
            timeout=60,
        )
        await conn.execute("ANALYZE core.attempts", timeout=60)
    await pool.execute(
        "INSERT INTO core.plan_gates (workspace_id, connection_id, model, money_first,"
        " money_last) VALUES ($1, $2, 'm', now(), now())",
        workspace,
        connection,
    )
    times = []
    for _ in range(5):
        start = time.perf_counter()
        await pool.fetchval("SELECT core.plan_unchecked($1, $2, 'm')", workspace, connection)
        times.append(time.perf_counter() - start)
    assert min(times) < 0.02


@pytest.mark.parametrize("source", ["go", "go-plus"])
async def test_a_covered_reply_reporting_no_cost_opens_a_closed_plan(
    pool: db.Database, source: str
) -> None:
    workspace, key = await ready(pool, cap=0, own=0)
    ledger = Ledger(pool, 60, True)
    connection = await plan_connection(pool, workspace)
    (first,) = await at_once(ledger, workspace, key, connection, 1)
    await finish(ledger, first, "balance")
    (probe,) = await at_once(ledger, workspace, key, connection)
    await finish(ledger, probe, source, 0)  # What OpenCode Go really sends.
    assert len(await at_once(ledger, workspace, key, connection)) == 20


@pytest.mark.parametrize("by_lookup", [False, True])
async def test_a_late_reply_showing_an_unanswered_call_was_covered_reopens_the_plan(
    pool: db.Database, by_lookup: bool
) -> None:
    workspace, key = await ready(pool, cap=0, own=100)
    ledger = Ledger(pool, 60, True)
    connection = await plan_connection(pool, workspace)
    one = await reserve(ledger, workspace, key, 40, paid("plan", connection))
    two = await reserve(ledger, workspace, key, 40, paid("plan", connection))
    await pool.execute("UPDATE core.workspaces SET own_cap_nanos = 0 WHERE id = $1", workspace)
    lookup = await unknown_with_lookup(pool, ledger, one)
    await unknown_with_lookup(pool, ledger, two)
    if by_lookup:
        await ledger.correct(lookup, Usage(cost_nanos=6))  # Still money, not counted twice.
    await finish(ledger, one, "go", 0)
    # The other may still have taken money, so only one call may try.
    (probe,) = await at_once(ledger, workspace, key, connection)
    await ledger.release(probe, "X")
    await finish(ledger, two, "go", 0)
    assert len(await at_once(ledger, workspace, key, connection)) == 20
