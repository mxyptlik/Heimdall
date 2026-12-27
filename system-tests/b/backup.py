"""Backup and restore: TL-155, TL-156. Needs pg_dump and pg_restore."""

import shutil
import subprocess

from _common import (
    GPT, PRICES, Skip, Suite, expect, fresh_database, rows, run,
)

suite = Suite()
TABLES = ("workspaces", "requests", "attempts", "api_keys", "accounts", "members", "connections")


def tools():
    if not (shutil.which("pg_dump") and shutil.which("pg_restore")):
        raise Skip("pg_dump and pg_restore are not installed")


async def restored(t, url):
    dump = t.folder / "dump"
    subprocess.run(["pg_dump", "-Fc", "-f", str(dump), t.database_url], check=True)
    subprocess.run(["pg_restore", "--no-owner", "-d", url, str(dump)], check=True)


async def snapshot(url):
    return {name: sorted(r[0] for r in await rows(url, f"SELECT x::text FROM core.{name} x"))
            for name in TABLES}


async def made(t):
    server = await t.start()
    w = await t.workspace(server)
    await w.connect("openai", PRICES)
    expect(await w.chat(GPT), 200)
    await w.settled()
    await server.stop(15)
    return w


@suite.case("TL-155", 90)
async def same_after(t):
    tools()
    w = await made(t)
    async with fresh_database(t) as url:
        await restored(t, url)
        assert await snapshot(url) == await snapshot(t.database_url)
        w.server = await t.start(HEIMDALL_DATABASE_URL=url)
        expect(await w.chat(GPT), 200)


@suite.case("TL-156", 90)
async def wrong_secret(t):
    tools()
    w = await made(t)
    async with fresh_database(t) as url:
        await restored(t, url)
        w.server = await t.start(HEIMDALL_DATABASE_URL=url,
                                 HEIMDALL_CONNECTION_SECRET="another-made-up-secret-000000000000")
        t.standin.calls.clear()
        reply = await w.chat(GPT)
        assert reply.status_code >= 400 and reply.status_code != 500, reply.text
        assert not t.standin.calls
        cipher = await rows(url, "SELECT * FROM core.connections")
        for row in cipher:
            for value in row.values():
                if isinstance(value, bytes):
                    assert value.hex() not in reply.text
        assert w.server.process.poll() is None


run(suite)
