"""A fallback to money waits for running plan calls, and never passes a limit (TL-222)."""

import asyncio
import random
import uuid
from typing import Any

import pytest

from heimdall_api import db
from heimdall_api.ledger import Hold, Ledger, OverCap, Usage

from .test_own_key_spend import DONE, paid, pool, ready, reserve

__all__ = ["pool"]

# Which limit is under test, and whether own keys are counted apart.
LIMITS = [(False, "key"), (False, "cap"), (True, "key"), (True, "own")]


async def limited(pool: db.Database, which: str, limit: int) -> tuple[str, uuid.UUID]:
    return await ready(
        pool,
        cap=limit if which == "cap" else 10**9,
        own=limit if which == "own" else None,
        limit=limit if which == "key" else None,
    )


async def money(pool: db.Database, workspace: str, key: uuid.UUID, which: str) -> int:
    """Held and spent, as the limit under test counts them."""
    sql = {
        "key": "SELECT held_nanos + spent_nanos - core.covered_of_key(id)"
        " FROM core.api_keys WHERE id = $1",
        "cap": "SELECT held_nanos - own_held_nanos + spent_nanos - own_spent_nanos"
        " FROM core.workspaces WHERE id = $1",
        "own": "SELECT own_held_nanos + own_spent_nanos - own_covered_nanos"
        " FROM core.workspaces WHERE id = $1",
    }[which]
    return int(await pool.fetchval(sql, key if which == "key" else workspace))


async def nap(seconds: float) -> bool:
    await asyncio.sleep(seconds)
    return False


async def pay(
    ledger: Ledger, hold: Hold, nanos: int, wait: Any = nap, until: float | None = None
) -> Hold | None:
    fresh = Hold(hold.request_id, uuid.uuid4(), hold.api_key)
    try:
        await ledger.replace(
            hold,
            "m2",
            nanos,
            {},
            None,
            fresh=fresh,
            attribution=paid(),
            wait=wait,
            until=until,
        )
    except OverCap:
        return None
    return fresh


@pytest.mark.parametrize(("flag", "which"), LIMITS)
async def test_a_plan_call_still_running_is_never_left_out_of_a_limit(
    pool: db.Database, flag: bool, which: str
) -> None:
    workspace, key = await limited(pool, which, 200)
    ledger = Ledger(pool, 60, flag)
    first = await reserve(ledger, workspace, key, 100, paid("plan"))
    second = await reserve(ledger, workspace, key, 100, paid("plan"))
    until = asyncio.get_running_loop().time() + 0.2
    fresh = await pay(ledger, first, 200, until=until)
    assert fresh is None
    await ledger.settle(second, Usage(100), DONE)
    assert await money(pool, workspace, key, which) <= 200


@pytest.mark.parametrize(("flag", "which"), LIMITS)
async def test_many_calls_at_once_never_pass_a_limit(
    pool: db.Database, flag: bool, which: str
) -> None:
    workspace, key = await limited(pool, which, 200)
    ledger = Ledger(pool, 60, flag)
    chance = random.Random(7)  # noqa: S311
    holds = [await reserve(ledger, workspace, key, 20, paid("plan")) for _ in range(10)]

    async def one(hold: Hold, roll: float) -> None:
        await asyncio.sleep(roll / 10)
        if roll < 0.2:  # The plan served it and said so.
            await ledger.settle(hold, Usage(20, billing_source="go"), DONE)
        elif roll < 0.3:  # Nobody knows, so it stays spent.
            await ledger.settle_unknown(hold, DONE)
        elif fresh := await pay(ledger, hold, 50):
            assert await money(pool, workspace, key, which) <= 200
            await ledger.settle(fresh, Usage(50), DONE)
        else:
            await ledger.release(hold, "PROVIDER_REFUSED")

    await asyncio.gather(*(one(hold, chance.random()) for hold in holds))
    assert await money(pool, workspace, key, which) <= 200


@pytest.mark.parametrize("which", ["key", "own"])
@pytest.mark.parametrize(("limit", "served"), [(200, 2), (150, 1)])
async def test_two_plan_calls_that_run_out_together_take_turns(
    pool: db.Database, which: str, limit: int, served: int
) -> None:
    workspace, key = await limited(pool, which, limit)
    ledger = Ledger(pool, 60, True)
    holds = [await reserve(ledger, workspace, key, 100, paid("plan")) for _ in range(2)]
    paid_holds = await asyncio.gather(*(pay(ledger, hold, 100) for hold in holds))
    assert sum(hold is not None for hold in paid_holds) == served
    assert await money(pool, workspace, key, which) <= limit


@pytest.mark.parametrize(("flag", "which"), LIMITS)
async def test_a_paid_call_waits_for_the_plan_call_to_end(
    pool: db.Database, flag: bool, which: str
) -> None:
    workspace, key = await limited(pool, which, 200)
    ledger = Ledger(pool, 60, flag)
    first = await reserve(ledger, workspace, key, 50, paid("plan"))
    running = await reserve(ledger, workspace, key, 100, paid("plan"))

    async def ends(seconds: float) -> bool:
        # No database connection is held while waiting.
        assert pool._pool.get_idle_size() == pool._pool.get_size()  # noqa: SLF001
        await ledger.settle(running, Usage(10, billing_source="go"), DONE)
        return False

    assert await pay(ledger, first, 150, wait=ends) is not None


@pytest.mark.parametrize("gone", [False, True])
async def test_the_wait_is_bounded_and_ends_when_the_caller_leaves(
    pool: db.Database, gone: bool
) -> None:
    workspace, key = await limited(pool, "key", 200)
    ledger = Ledger(pool, 60, True)
    first = await reserve(ledger, workspace, key, 50, paid("plan"))
    await reserve(ledger, workspace, key, 100, paid("plan"))
    waits: list[float] = []

    async def wait(seconds: float) -> bool:
        waits.append(seconds)
        await asyncio.sleep(seconds)
        return gone

    until = asyncio.get_running_loop().time() + 0.3
    assert await pay(ledger, first, 150, wait=wait, until=until) is None
    assert len(waits) == 1 if gone else sum(waits) <= 0.31
    await ledger.release(first, "PROVIDER_REFUSED")
    assert await money(pool, workspace, key, "key") == 100


@pytest.mark.parametrize(("flag", "which"), LIMITS)
async def test_a_refusal_plan_calls_did_not_cause_is_answered_at_once(
    pool: db.Database, flag: bool, which: str
) -> None:
    workspace, key = await limited(pool, which, 200)
    ledger = Ledger(pool, 60, flag)
    await reserve(ledger, workspace, key, 100, paid())
    first = await reserve(ledger, workspace, key, 10, paid("plan"))

    async def never(seconds: float) -> bool:
        raise AssertionError("waited")

    assert await pay(ledger, first, 101, wait=never) is None
