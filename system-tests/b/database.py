"""Database loss: TL-148 to TL-151."""

import asyncio
import contextlib
import time
from decimal import Decimal
from urllib.parse import urlsplit

import asyncpg
import os

from _common import Suite, code, expect, pooled, pw, run, wait

suite = Suite()


@contextlib.asynccontextmanager
async def outage(t):
    """Only this file's database is taken away."""
    name = urlsplit(t.database_url).path[1:]
    admin = await asyncpg.connect(os.environ["TEST_DATABASE_URL"])

    async def cut():
        await admin.execute(f'ALTER DATABASE "{name}" ALLOW_CONNECTIONS false')
        await admin.execute("SELECT pg_terminate_backend(pid) FROM pg_stat_activity"
                            " WHERE datname = $1", name)

    async def restore():
        await admin.execute(f'ALTER DATABASE "{name}" ALLOW_CONNECTIONS true')

    try:
        yield cut, restore
    finally:
        await restore()
        await admin.close()


async def recovers(w):
    async def ok():
        return (await w.chat()).status_code == 200

    await wait(ok, 30, "recovery without a restart")


@suite.case("TL-148")
async def down_before(t):
    w = await pw(t)
    expect(await w.chat(), 200)
    async with outage(t) as (cut, restore):
        await cut()
        calls = len(t.standin.calls)
        reply = await w.chat()
        assert reply.status_code == 503, reply.text
        assert code(reply) in ("LEDGER_UNAVAILABLE", "DATABASE_UNAVAILABLE"), reply.text
        assert len(t.standin.calls) == calls, "something was sent to the provider"
        await restore()
        await recovers(w)


@suite.case("TL-149", 120)
async def lost_mid_call(t):
    server = await t.start(pool_file=True, HEIMDALL_PROVIDER_TIMEOUT_S="1")
    w = await t.workspace(server, cap="0.02")
    t.standin.delay = 0.8
    running = asyncio.create_task(w.chat())
    await wait(lambda: t.standin.calls)
    async with outage(t) as (cut, restore):
        await cut()
        await asyncio.sleep(2)
        await restore()
        await asyncio.gather(running, return_exceptions=True)

    async def closed():
        try:
            usage = await w.usage()
        except AssertionError:
            return False
        return Decimal(usage["held"]) == 0 and 0 < Decimal(usage["spent"]) <= Decimal("0.02")

    await wait(closed, 90, "the hold settled or counted spent")


@suite.case("TL-150", 90)
async def locked(t):
    w = await pw(t)
    holder = await asyncpg.connect(t.database_url)
    try:
        async with holder.transaction():
            await holder.execute("LOCK TABLE core.workspaces IN ACCESS EXCLUSIVE MODE")
            began = time.monotonic()
            replies = await asyncio.gather(*(w.chat() for _ in range(30)))
            assert time.monotonic() - began < 45, "hung"
            assert {r.status_code for r in replies} == {503}, [r.text for r in replies][:3]
            assert not t.standin.calls
    finally:
        await holder.close()
    await recovers(w)


suite.skip("TL-151", "needs a database on a small volume of its own")

run(suite)
