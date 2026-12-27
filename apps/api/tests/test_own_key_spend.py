"""A workspace's own provider keys are counted apart from the operator's cap."""

import asyncio
import importlib.util
import json
import random
import subprocess
import sys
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
from heimdall_api.connection_policy import ConnectionTarget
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
from heimdall_api.preferences import _WITH_BALANCE, Preferences
from heimdall_api.workspace_lists import WorkspaceLists

from .conftest import new_database
from .test_integration_e2e import (
    KEYS,
    MODEL,
    Client,
    custom_catalog,
    offer,
    reply_for,
    running_app,
)
from .test_migrations import _apply_between, _apply_through
from .test_offer_catalog import make_card

DONE = Ending("succeeded")
# The servers a rolling update may run beside this one.
OLD_SERVERS = ("de52c4e", "479c758", "d961f70")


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
    await reserve(ledger, workspace, key, 1, paid("plan"))  # No money limit stops a plan.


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


async def plan_connection(pool: db.Database, workspace: str) -> uuid.UUID:
    connection = uuid.uuid4()
    await pool.execute(
        "INSERT INTO core.connections (id, workspace_id, provider, label, credential, ending)"
        " VALUES ($1, $2, 'opencode-go', $3, 'ciphertext', '0001')",
        connection,
        workspace,
        str(connection),
    )
    return connection


async def finish(ledger: Any, hold: Hold, source: str | None, cost: int = 9) -> None:
    await ledger.settle(hold, Usage(cost_nanos=cost, billing_source=source), DONE)


async def at_once(
    ledger: Any, workspace: str, key: uuid.UUID, connection: uuid.UUID, many: int = 20
) -> list[Hold]:
    """Plan calls started at the same moment. None of them may be refused."""
    return list(
        await asyncio.gather(
            *(reserve(ledger, workspace, key, 40, paid("plan", connection)) for _ in range(many))
        )
    )


@pytest.mark.parametrize("source", ["go", "go-plus", "free", "balance", "byok", None])
async def test_no_money_limit_ever_refuses_a_plan_call(
    pool: db.Database, source: str | None
) -> None:
    workspace, key = await ready(pool, cap=0, own=0, limit=0)
    ledger = Ledger(pool, 60, True)
    connection = await plan_connection(pool, workspace)
    for _ in range(3):
        holds = await at_once(ledger, workspace, key, connection)
        assert len(holds) == 20
        for hold in holds:
            await finish(ledger, hold, source)
    counted = 0 if source in ("go", "go-plus", "free") else 540
    assert await totals(pool, workspace) == (0, 0, 0, counted)
    assert (await ledger.own_balance(workspace)).spent_nanos == counted
    assert (await key_usage(pool, key) or {})["spent"] == f"{counted / 1e9:.9f}"


async def test_plan_calls_with_unknown_results_and_retries_are_never_refused(
    pool: db.Database,
) -> None:
    workspace, key = await ready(pool, cap=0, own=0, limit=0)
    ledger = Ledger(pool, 60, True)
    connection = await plan_connection(pool, workspace)
    lost, swept, retried = await at_once(ledger, workspace, key, connection, 3)
    await unknown_with_lookup(pool, ledger, lost)
    await pool.execute(
        "UPDATE core.attempts SET lease_expires_at = now() WHERE id = $1", swept.attempt_id
    )
    assert await ledger.sweep() == 1
    fresh = Hold(retried.request_id, uuid.uuid4(), key)
    await ledger.replace(
        retried, "m2", 500, {}, None, fresh=fresh, attribution=paid("plan", connection)
    )
    assert await totals(pool, workspace) == (0, 0, 500, 80)
    assert len(await at_once(ledger, workspace, key, connection)) == 20


@pytest.mark.parametrize("source", ["balance", None])
async def test_what_a_plan_billed_stops_pay_as_you_go_calls_at_the_limit(
    pool: db.Database, source: str | None
) -> None:
    workspace, key = await ready(pool, cap=0, own=100)
    ledger = Ledger(pool, 60, True)
    hold = await reserve(ledger, workspace, key, 40, paid("plan"))
    await finish(ledger, hold, source, 101)
    assert await totals(pool, workspace) == (0, 0, 0, 101)
    with pytest.raises(OverOwnLimit):
        await reserve(ledger, workspace, key, 1, paid())
    await reserve(ledger, workspace, key, 1, paid("plan"))


async def test_what_a_plan_billed_stops_the_keys_pay_as_you_go_calls(pool: db.Database) -> None:
    workspace, key = await ready(pool, cap=0, limit=100)
    ledger = Ledger(pool, 60, True)
    hold = await reserve(ledger, workspace, key, 40, paid("plan"))
    await finish(ledger, hold, "balance", 101)
    with pytest.raises(OverKeyLimit):
        await reserve(ledger, workspace, key, 1, paid())
    await reserve(ledger, workspace, key, 1, paid("plan"))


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


@pytest.mark.parametrize(("own", "limit"), [(150, None), (None, 150)])
async def test_two_plan_calls_that_run_out_together_leave_room_for_one_paid_call(
    pool: db.Database, own: int | None, limit: int | None
) -> None:
    """A plan's hold is no money, so it must not refuse another call's paid fallback."""
    workspace, key = await ready(pool, cap=0, own=own, limit=limit)
    ledger = Ledger(pool, 60, True)
    holds = [await reserve(ledger, workspace, key, 100, paid("plan")) for _ in range(2)]
    fresh = [Hold(hold.request_id, uuid.uuid4(), key) for hold in holds]
    await ledger.replace(holds[0], "m2", 100, {}, None, fresh=fresh[0], attribution=paid())
    with pytest.raises(OverOwnLimit if own else OverKeyLimit):
        await ledger.replace(holds[1], "m2", 100, {}, None, fresh=fresh[1], attribution=paid())
    assert (await totals(pool, workspace))[2] == 200  # One paid hold and the plan's.


async def test_no_gate_is_left_in_the_database(pool: db.Database) -> None:
    assert await pool.fetchval("SELECT to_regclass('core.plan_gates')") is None
    for name in ("plan_unchecked", "plan_reset", "plan_money", "note_plan_gate"):
        assert not await pool.fetchval("SELECT count(*) FROM pg_proc WHERE proname = $1", name)


@pytest.mark.parametrize("commit", OLD_SERVERS)
async def test_a_plan_call_an_old_server_settles_counts_as_money(
    pool: db.Database, commit: str
) -> None:
    before = old_ledger(commit)
    workspace, key = await ready(pool, cap=0, own=0)
    ledger = Ledger(pool, 60, True)
    hold = await reserve(ledger, workspace, key, 40, paid("plan"))
    await before.Ledger(pool, 60).settle(
        hold, before.Usage(cost_nanos=9), before.Ending("succeeded")
    )
    assert await totals(pool, workspace) == (0, 0, 0, 9)
    with pytest.raises(OverOwnLimit):
        await reserve(ledger, workspace, key, 1, paid())
    await reserve(ledger, workspace, key, 40, paid("plan"))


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


@pytest.mark.parametrize("stream", [False, True])
async def test_through_the_app_a_billing_plan_is_never_stopped_and_paying_is(
    tmp_path: Path, stream: bool
) -> None:
    async with new_database() as database:
        env = {"HEIMDALL_OWN_KEY_SPEND": "on", "HEIMDALL_CAP_USD": "0"}
        async with running_app(database.url, tmp_path, env=env) as world:
            plan_status = [200]
            sent: list[str] = []

            def respond(request: httpx.Request) -> httpx.Response:
                body = reply_for(request.url.path)
                through_plan = "opencode-go" in request.url.path
                sent.append("plan" if through_plan else "use")
                if through_plan:
                    if plan_status[0] != 200:
                        return httpx.Response(plan_status[0], json={"error": {"message": "busy"}})
                    body["usage"]["opencode"] = {"billing_source": "balance"}
                    body["usage"]["cost"] = 0.5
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
            await world.pool.execute(
                "UPDATE core.api_keys SET limit_nanos = 0 WHERE workspace_id = $1",
                world.workspace,
            )
            body = {**CHAT, "stream": stream}

            for _ in range(2):
                together = await asyncio.gather(
                    *(world.client.post("/v1/chat/completions", json=body) for _ in range(4))
                )
                assert [r.status_code for r in together] == [200] * 4
                await settled(world)
            assert set(sent) == {"plan"}
            billed = (await totals(world.pool, world.workspace))[3]
            assert billed == 8 * 500_000_000
            usage = (await world.client.get("/v1/usage")).json()
            assert Decimal(usage["own_key"]["spent"]) == 4

            # The plan's call fails and the backup would be paid for: the limit holds.
            sent.clear()
            plan_status[0] = 429
            failed = await world.client.post("/v1/chat/completions", json=body)
            assert failed.status_code == 429, failed.text
            assert sent == ["plan"]  # Without a limit the same failover goes on to "use".
            await settled(world)

            # The conversation's plan runs out: the switch to paying is stopped too.
            await world.plan(
                plan,
                state=PlanState.EXHAUSTED,
                remaining=Decimal(0),
                renews_at=datetime.now(UTC) + timedelta(hours=2),
            )
            sent.clear()
            longer = {
                **body,
                "messages": [
                    {"role": "user", "content": "hi"},
                    {"role": "assistant", "content": "hello"},
                    {"role": "user", "content": "more"},
                ],
            }
            refused = await world.client.post("/v1/chat/completions", json=longer)
            assert refused.status_code == 402, refused.text
            assert not sent
            assert (await totals(world.pool, world.workspace))[2] == 0


# Automatic choice would take DEAR: the others are marked as previews.
DEAR, CHEAP, OTHER = "maker/dear", "maker/cheap-preview", "maker/other-preview"


def priced_catalog() -> Any:
    return custom_catalog(
        make_card(DEAR, provider="maker", input_price=1, output_price=1_000_000),
        make_card(CHEAP, provider="maker", input_price=1, output_price=1),
        make_card(OTHER, provider="maker", input_price=1, output_price=1),
    )


def selling(provider: str, *models: str) -> list[Any]:
    return [
        offer(
            provider,
            model=name,
            maker="maker",
            usd_in="1",
            usd_out="1000000" if name == DEAR else "1",
        )
        for name in models
    ]


@pytest.mark.parametrize("barred", ["the key", "the workspace", "used up", "no such model"])
async def test_a_plan_that_cannot_serve_the_request_lifts_no_money_filter(
    tmp_path: Path, barred: str
) -> None:
    async with new_database() as database:
        env = {"HEIMDALL_OWN_KEY_SPEND": "on"}
        async with running_app(
            database.url, tmp_path, env=env, pool_file=False, catalog=priced_catalog()
        ) as world:
            sold = OTHER if barred == "no such model" else DEAR
            plan = await world.connect(
                "opencode-go", KEYS["opencode-go"], offers=selling("opencode-go", sold)
            )
            await world.connect("openai", KEYS["openai"], offers=selling("openai", DEAR, CHEAP))
            if barred == "used up":
                await world.plan(plan.id, state=PlanState.EXHAUSTED, remaining=Decimal(0))
            if barred == "the key":
                await world.pool.execute(
                    "UPDATE core.api_keys SET connection_targets = $2::jsonb"
                    " WHERE workspace_id = $1",
                    world.workspace,
                    json.dumps([{"kind": "provider", "id": "openai"}]),
                )
            if barred == "the workspace":
                await world.app.state.preferences.save(
                    world.workspace,
                    Preferences(
                        connection_mode="only",
                        connection_targets=(ConnectionTarget("provider", "openai"),),
                    ),
                )
            await world.pool.execute(
                "UPDATE core.workspaces SET own_cap_nanos = 100000000 WHERE id = $1",
                world.workspace,
            )
            answer = await world.client.post("/v1/chat/completions", json={**CHAT, "model": "auto"})
            assert answer.status_code == 200, answer.text
            assert world.upstream.bodies[-1]["model"] != DEAR


@pytest.mark.parametrize("limited", ["workspace", "key"])
async def test_a_model_the_plan_serves_is_never_filtered_for_money(
    tmp_path: Path, limited: str
) -> None:
    async with new_database() as database:
        env = {"HEIMDALL_OWN_KEY_SPEND": "on"}
        async with running_app(
            database.url, tmp_path, env=env, pool_file=False, catalog=priced_catalog()
        ) as world:
            await world.connect(
                "opencode-go", KEYS["opencode-go"], offers=selling("opencode-go", DEAR)
            )
            table = "core.workspaces SET own_cap_nanos = 0 WHERE id"
            if limited == "key":
                table = "core.api_keys SET limit_nanos = 0 WHERE workspace_id"
            await world.pool.execute(f"UPDATE {table} = $1", world.workspace)
            answer = await world.client.post("/v1/chat/completions", json={**CHAT, "model": "auto"})
            assert answer.status_code == 200, answer.text
            assert world.upstream.bodies[-1]["model"] == DEAR


async def test_a_resting_plan_model_is_busy_not_over_the_limit(tmp_path: Path) -> None:
    async with new_database() as database:
        env = {"HEIMDALL_OWN_KEY_SPEND": "on"}
        async with running_app(
            database.url, tmp_path, env=env, pool_file=False, catalog=priced_catalog()
        ) as world:
            plan = await world.connect(
                "opencode-go", KEYS["opencode-go"], offers=selling("opencode-go", DEAR)
            )
            await world.pool.execute(
                "UPDATE core.workspaces SET own_cap_nanos = 0 WHERE id = $1", world.workspace
            )
            world.app.state.connection_service.rest_connection(
                plan.id, for_s=600, rate_limited=True
            )
            answer = await world.client.post("/v1/chat/completions", json={**CHAT, "model": "auto"})
            assert answer.status_code == 429, answer.text
            assert not world.upstream.requests


@pytest.mark.parametrize("limited", ["workspace", "key"])
@pytest.mark.parametrize("asked", ["auto", "named", "pinned"])
@pytest.mark.parametrize("rest", ["rate", "refusal"])
async def test_every_way_of_asking_for_a_resting_plan_model_says_busy(
    tmp_path: Path, rest: str, asked: str, limited: str
) -> None:
    async with new_database() as database:
        env = {"HEIMDALL_OWN_KEY_SPEND": "on"}
        async with running_app(
            database.url, tmp_path, env=env, pool_file=False, catalog=priced_catalog()
        ) as world:
            plan = await world.connect(
                "opencode-go", KEYS["opencode-go"], offers=selling("opencode-go", DEAR)
            )
            table = "core.workspaces SET own_cap_nanos = 0 WHERE id"
            if limited == "key":
                table = "core.api_keys SET limit_nanos = 0 WHERE workspace_id"
            await world.pool.execute(f"UPDATE {table} = $1", world.workspace)  # noqa: S608
            if asked == "pinned":
                await world.app.state.preferences.save(
                    world.workspace, Preferences(pinned_model=DEAR)
                )
            service = world.app.state.connection_service
            if rest == "rate":
                service.rest_connection(plan.id, for_s=20, rate_limited=True)
            else:
                service.rest_model(plan.id, DEAR)
            model = DEAR if asked == "named" else "auto"
            answer = await world.client.post("/v1/chat/completions", json={**CHAT, "model": model})
            assert answer.status_code == 429, answer.text


async def test_a_conversation_that_would_move_back_to_a_resting_plan_is_told_to_wait(
    tmp_path: Path,
) -> None:
    async with new_database() as database:
        env = {"HEIMDALL_OWN_KEY_SPEND": "on"}
        async with running_app(
            database.url, tmp_path, env=env, pool_file=False, catalog=priced_catalog()
        ) as world:
            plan = await world.connect(
                "opencode-go", KEYS["opencode-go"], offers=selling("opencode-go", DEAR)
            )
            await world.connect("openai", KEYS["openai"], offers=selling("openai", DEAR))
            world.app.state.connection_service.rest_connection(
                plan.id, for_s=600, rate_limited=True
            )
            session = {"Heimdall-Session": "moves-back"}
            body = {**CHAT, "model": DEAR}
            first = await world.client.post("/v1/chat/completions", json=body, headers=session)
            assert first.status_code == 200, first.text  # Paid for, so the conversation is there.
            await settled(world)
            await world.pool.execute(
                "UPDATE core.workspaces SET own_cap_nanos = 0 WHERE id = $1", world.workspace
            )
            hi = {"role": "user", "content": "hi"}
            more = [hi, {"role": "assistant", "content": "x"}, hi]
            answer = await world.client.post(
                "/v1/chat/completions", json={**body, "messages": more}, headers=session
            )
            assert answer.status_code == 429, answer.text


@pytest.mark.parametrize("turns", [1, 2])
@pytest.mark.parametrize("asked", ["auto", "named", "pinned"])
@pytest.mark.parametrize("rest", ["rate", "refusal", "provider"])
async def test_a_resting_plan_is_waited_for_when_paying_would_pass_the_limit(
    tmp_path: Path, rest: str, asked: str, turns: int
) -> None:
    async with new_database() as database:
        env = {"HEIMDALL_OWN_KEY_SPEND": "on"}
        async with running_app(
            database.url, tmp_path, env=env, pool_file=False, catalog=priced_catalog()
        ) as world:
            plan = await world.connect(
                "opencode-go", KEYS["opencode-go"], offers=selling("opencode-go", DEAR)
            )
            await world.connect("openai", KEYS["openai"], offers=selling("openai", DEAR))
            if asked == "pinned":
                await world.app.state.preferences.save(
                    world.workspace, Preferences(pinned_model=DEAR)
                )
            service = world.app.state.connection_service
            headers = {"Heimdall-Session": "waits"} if turns == 2 else {}
            if rest == "rate":
                service.rest_connection(plan.id, for_s=20, rate_limited=True)
            elif rest == "refusal":
                service.rest_model(plan.id, DEAR)
            else:  # The provider itself answers 429 to a first call.

                def respond(request: httpx.Request) -> httpx.Response:
                    if "opencode-go" in request.url.path:
                        return httpx.Response(429, headers={"retry-after": "20"}, json={})
                    return httpx.Response(200, json=reply_for(request.url.path))

                world.upstream.respond = respond
                await world.pool.execute(
                    "UPDATE core.workspaces SET own_cap_nanos = 0 WHERE id = $1", world.workspace
                )
                first = await world.client.post(
                    "/v1/chat/completions", json={**CHAT, "model": DEAR}
                )
                assert first.status_code == 429, first.text
                world.upstream.requests.clear()
            hi = {"role": "user", "content": "hi"}
            messages = [hi] if turns == 1 else [hi, {"role": "assistant", "content": "x"}, hi]
            body = {**CHAT, "model": DEAR if asked == "named" else "auto", "messages": messages}

            for own in (0, 10_000):
                await world.pool.execute(
                    "UPDATE core.workspaces SET own_cap_nanos = $2 WHERE id = $1",
                    world.workspace,
                    own,
                )
                answer = await world.client.post("/v1/chat/completions", json=body, headers=headers)
                assert answer.status_code == 429, answer.text
                assert 0 < int(answer.headers["retry-after"]) <= 60
                assert not world.upstream.requests

            # Within the limit, the paid connection serves as before.
            await world.pool.execute(
                "UPDATE core.workspaces SET own_cap_nanos = NULL WHERE id = $1", world.workspace
            )
            answer = await world.client.post("/v1/chat/completions", json=body, headers=headers)
            assert answer.status_code == 200, answer.text
            assert len(world.upstream.requests) == 1


async def test_0033_applies_after_the_migrations_already_on_a_database(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    late = "0033_own_key_spend.sql"
    directory = db._PACKAGED if db._PACKAGED.is_dir() else db._SOURCE
    for file in directory.glob("*.sql"):
        if file.name != late:
            (tmp_path / file.name).write_bytes(file.read_bytes())
    async with new_database() as database:
        pool = await db.connect(database.url)
        try:
            with monkeypatch.context() as patch:
                patch.setattr(db, "_PACKAGED", tmp_path)
                await db.migrate(pool)
            await db.migrate(pool)
            last = await pool.fetchval(
                "SELECT name FROM core.migrations ORDER BY applied_at DESC, name DESC LIMIT 1"
            )
            assert last == late
        finally:
            await pool.close()


@pytest.mark.parametrize("on", [False, True])
async def test_switched_off_no_billing_word_is_written_and_connections_are_not_read(
    pool: db.Database, on: bool
) -> None:
    workspace, key = await ready(pool, cap=100)
    ledger = Ledger(pool, 60, on)
    hold = await reserve(ledger, workspace, key, 10, paid("plan"))
    await ledger.settle(hold, Usage(cost_nanos=1, billing_source="go"), DONE)
    assert await pool.fetchval("SELECT billing_source FROM core.attempts") == ("go" if on else None)
    found = await pool.fetch(
        "EXPLAIN (ANALYZE, COSTS OFF) " + _WITH_BALANCE, workspace, key, [], on
    )
    reads = [r[0] for r in found if "connections" in r[0] and "never executed" not in r[0]]
    assert bool(reads) == on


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


@pytest.mark.parametrize("turns", [1, 2])
@pytest.mark.parametrize("asked", ["auto", "named"])
@pytest.mark.parametrize("rest", ["rate", "refusal", "provider"])
async def test_with_a_pool_file_a_resting_plan_is_waited_for(
    tmp_path: Path, rest: str, asked: str, turns: int
) -> None:
    async with new_database() as database:
        env = {"HEIMDALL_OWN_KEY_SPEND": "on"}
        async with running_app(database.url, tmp_path, env=env) as world:
            plan = await connect_both(world)
            headers = {"Heimdall-Session": "waits"} if turns == 2 else {}
            hi = {"role": "user", "content": "hi"}
            messages = [hi] if turns == 1 else [hi, {"role": "assistant", "content": "x"}, hi]
            body = {**CHAT, "model": MODEL if asked == "named" else "auto", "messages": messages}
            service = world.app.state.connection_service
            if rest == "rate":
                service.rest_connection(plan, for_s=20, rate_limited=True)
            elif rest == "refusal":
                service.rest_model(plan, MODEL)
            else:

                def respond(request: httpx.Request) -> httpx.Response:
                    if "opencode-go" in request.url.path:
                        return httpx.Response(429, headers={"retry-after": "20"}, json={})
                    return httpx.Response(200, json=reply_for(request.url.path))

                world.upstream.respond = respond
            for own in (0, 1):
                await world.pool.execute(
                    "UPDATE core.workspaces SET own_cap_nanos = $2 WHERE id = $1",
                    world.workspace,
                    own,
                )
                if rest == "provider" and own == 0:
                    await world.client.post("/v1/chat/completions", json=body, headers=headers)
                world.upstream.requests.clear()
                answer = await world.client.post("/v1/chat/completions", json=body, headers=headers)
                assert answer.status_code == 429, answer.text
                assert 0 < int(answer.headers["retry-after"]) <= 60
                assert not world.upstream.requests

            await world.pool.execute(
                "UPDATE core.workspaces SET own_cap_nanos = NULL WHERE id = $1", world.workspace
            )
            # Paying was never tried, so the plan's 429 keeps "auto" off nothing either.
            answer = await world.client.post("/v1/chat/completions", json=body, headers=headers)
            assert answer.status_code == 200, answer.text
            assert len(world.upstream.requests) == 1


async def test_with_a_pool_file_no_wait_for_a_plan_whose_own_list_lacks_the_model(
    tmp_path: Path,
) -> None:
    async with new_database() as database:
        env = {"HEIMDALL_OWN_KEY_SPEND": "on"}
        async with running_app(database.url, tmp_path, env=env) as world:
            plan = await connect_both(world)
            # The plan's own key lists other models only, so it can never serve this one.
            await world.pool.execute(
                "INSERT INTO core.connection_model_lists"
                " (connection_id, offers, last_success, derived_from)"
                " VALUES ($1, '[]'::jsonb, now(), now())",
                plan,
            )
            service = world.app.state.connection_service
            service._lists = WorkspaceLists(world.pool)  # The test app has offer refresh off.
            service.rest_connection(plan, for_s=20, rate_limited=True)
            await world.pool.execute(
                "UPDATE core.workspaces SET own_cap_nanos = 0 WHERE id = $1", world.workspace
            )
            answer = await world.client.post("/v1/chat/completions", json={**CHAT, "model": MODEL})
            assert answer.status_code == 402, answer.text
            assert not world.upstream.requests


@pytest.mark.parametrize("on", [False, True])
async def test_a_model_still_rests_after_a_plan_429_when_money_is_not_the_only_reason(
    tmp_path: Path, on: bool
) -> None:
    """Here the paid connection is tried and fails too, with the switch on or off."""
    async with new_database() as database:
        env = {"HEIMDALL_OWN_KEY_SPEND": "on"} if on else {}
        async with running_app(database.url, tmp_path, env=env) as world:
            await connect_both(world)
            sent: list[str] = []

            def respond(request: httpx.Request) -> httpx.Response:
                sent.append(json.loads(request.content)["model"])
                return httpx.Response(429, headers={"retry-after": "20"}, json={})

            world.upstream.respond = respond
            body = {**CHAT, "model": "auto"}
            first = await world.client.post("/v1/chat/completions", json=body)
            assert first.status_code != 200, first.text
            assert len(sent) >= 2
            sent.clear()
            again = await world.client.post("/v1/chat/completions", json=body)
            assert again.status_code == 503, again.text
            assert not sent


@pytest.mark.parametrize("asked", ["auto", "named"])
@pytest.mark.parametrize("status", [400, 422])
async def test_a_request_the_plan_faults_is_not_tried_on_a_backup_at_the_limit(
    tmp_path: Path, status: int, asked: str
) -> None:
    async with new_database() as database:
        env = {"HEIMDALL_OWN_KEY_SPEND": "on"}
        async with running_app(
            database.url, tmp_path, env=env, pool_file=False, catalog=priced_catalog()
        ) as world:
            await world.connect(
                "opencode-go", KEYS["opencode-go"], offers=selling("opencode-go", DEAR, CHEAP)
            )
            await world.connect("openai", KEYS["openai"], offers=selling("openai", DEAR))
            await world.pool.execute(
                "UPDATE core.workspaces SET own_cap_nanos = 0 WHERE id = $1", world.workspace
            )
            sent: list[str] = []

            def respond(request: httpx.Request) -> httpx.Response:
                sent.append(json.loads(request.content)["model"])
                if len(sent) == 1:
                    return httpx.Response(status, json={"error": {"message": "bad request"}})
                return httpx.Response(200, json=reply_for(request.url.path))

            world.upstream.respond = respond
            body = {**CHAT, "model": DEAR if asked == "named" else "auto"}
            answer = await world.client.post("/v1/chat/completions", json=body)
            assert answer.status_code == 400, answer.text  # A 422 is passed on as 400.
            assert len(sent) == 1


async def test_no_model_rests_after_a_plan_402_when_money_alone_kept_paying_untried(
    tmp_path: Path,
) -> None:
    async with new_database() as database:
        env = {"HEIMDALL_OWN_KEY_SPEND": "on"}
        async with running_app(database.url, tmp_path, env=env) as world:
            await connect_both(world)
            await world.pool.execute(
                "UPDATE core.workspaces SET own_cap_nanos = 0 WHERE id = $1", world.workspace
            )

            def respond(request: httpx.Request) -> httpx.Response:
                if "opencode-go" in request.url.path:
                    return httpx.Response(402, json={})
                return httpx.Response(200, json=reply_for(request.url.path))

            world.upstream.respond = respond
            body = {**CHAT, "model": "auto"}
            first = await world.client.post("/v1/chat/completions", json=body)
            assert first.status_code != 200, first.text
            await world.pool.execute(
                "UPDATE core.workspaces SET own_cap_nanos = NULL WHERE id = $1", world.workspace
            )
            world.upstream.requests.clear()
            again = await world.client.post("/v1/chat/completions", json=body)
            assert again.status_code == 200, again.text
            assert len(world.upstream.requests) == 1
