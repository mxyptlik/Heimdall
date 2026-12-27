"""Migrations, rolling update and roll back: TL-152 to TL-154, TL-184, TL-245 to TL-247.

TL-248 is in keys.py.

The previous version is taken from git: OLD_REF, else origin/task/t3-integration."""

import asyncio
import hashlib
import uuid
from decimal import Decimal

import asyncpg

from _common import (
    API, GPT, PRICES, Suite, expect, fresh_database, old_code, rows, run, wait,
)

suite = Suite()
MIGRATIONS = sorted((API / "migrations").glob("*.sql"))


@suite.case("TL-152", 90)
async def migrations(t):
    async with fresh_database(t) as url:
        env = {"HEIMDALL_DATABASE_URL": url, "pool_file": True}
        await asyncio.gather(t.start(**env), t.start(**env))
        applied = await rows(url, "SELECT name FROM core.migrations")
        assert len(applied) == len(MIGRATIONS), (len(applied), len(MIGRATIONS))
        await rows(url, "UPDATE core.migrations SET sha256 = 'x' WHERE name = $1",
                   MIGRATIONS[0].name)
        said = await t.refuses_to_start(**env)
        assert "changed" in said, said[-300:]
    async with fresh_database(t) as url:
        env = {"HEIMDALL_DATABASE_URL": url, "pool_file": True}
        old = await t.start(PYTHONPATH=old_code(t), **env)
        expect(await old.client.post("/v1/chat/completions", json={
            "model": "test/model", "max_tokens": 100,
            "messages": [{"role": "user", "content": "hi"}]}), 200)
        await old.stop()
        before = await rows(url, "SELECT id, state FROM core.requests")
        await asyncio.gather(t.start(**env), t.start(**env))
        assert await rows(url, "SELECT id, state FROM core.requests") == before


@suite.case("TL-153", 90)
async def rolling(t):
    async with fresh_database(t) as url:
        env = {"HEIMDALL_DATABASE_URL": url, "pool_file": True}
        old = await t.start(PYTHONPATH=old_code(t), **env)
        new = await t.start(**env)
        w = await t.workspace(new, cap="0.05")
        stop, out = asyncio.Event(), []
        target = {"server": old}

        async def load():
            while not stop.is_set():
                w.server = target["server"]
                try:
                    out.append(await w.chat())
                except Exception:  # noqa: BLE001 - a server going away
                    await asyncio.sleep(0.05)

        workers = [asyncio.create_task(load()) for _ in range(8)]
        await asyncio.sleep(2)
        target["server"] = new
        await asyncio.sleep(1)
        await old.stop(15)
        await asyncio.sleep(1)
        stop.set()
        await asyncio.gather(*workers)
        assert out and not [r.text for r in out if r.status_code == 500]
        w.server = new
        usage = await w.settled()
        assert Decimal(usage["spent"]) <= Decimal("0.05"), usage


@suite.case("TL-154", 90)
async def roll_back(t):
    async with fresh_database(t) as url:
        env = {"HEIMDALL_DATABASE_URL": url, "pool_file": True}
        new = await t.start(**env)
        w = await t.workspace(new)
        expect(await w.chat(), 200)
        await new.stop(15)
        w.server = await t.start(PYTHONPATH=old_code(t), **env)
        expect(await w.chat(), 200)
        assert len(await rows(url, "SELECT 1 FROM core.requests")) == 2


@suite.case("TL-184", 90)
async def old_delete(t):
    async with fresh_database(t) as url:
        env = {"HEIMDALL_DATABASE_URL": url, "pool_file": True}
        new = await t.start(**env)
        w = await t.workspace(new)
        reply = expect(await w.chat(), 200)
        columns = await rows(url, "SELECT column_name FROM information_schema.columns WHERE"
                             " table_name = 'judgements' AND is_nullable = 'NO'"
                             " AND column_default IS NULL")
        names = {r["column_name"] for r in columns}
        values = {"request_id": uuid.UUID(reply.headers["heimdall-request-id"]),
                  "workspace_id": w.id, "judge": "maker/judge-1", "host": "goodhost",
                  "task": "translate", "sample": 1.0, "questions": "1"}
        assert names <= set(values), f"add values for new judge columns: {names - set(values)}"
        cols = sorted(names)
        await rows(url, f"INSERT INTO core.judgements ({', '.join(cols)}) VALUES"
                   f" ({', '.join(f'${i}' for i in range(1, len(cols) + 1))})",
                   *(values[c] for c in cols))
        email = (await w.owner.get("/auth/me")).json()["email"]
        await new.stop(15)
        old = await t.start(PYTHONPATH=old_code(t), **env)
        owner = await t.sign_in(old, email)
        expect(await owner.post(f"/v1/workspaces/{w.id}/delete", json={"typed": "Acme"}), 204)
        # Rows are erased 5 minutes after deletion, by the loop a server runs from its start.
        await rows(url, "UPDATE core.workspaces SET deleted_at = now() - interval '10 minutes'"
                   " WHERE id = $1", w.id)
        await old.stop(15)
        await t.start(PYTHONPATH=old_code(t), **env)

        async def erased():
            return not await rows(url, "SELECT 1 FROM core.judgements WHERE workspace_id = $1",
                                  w.id)

        await wait(erased, 30, "judge rows erased")


@suite.case("TL-245", 90)
async def sticky_across(t):
    async with fresh_database(t) as url:
        env = {"HEIMDALL_DATABASE_URL": url}
        old = await t.start(PYTHONPATH=old_code(t), **env)
        new = await t.start(**env)
        previous, t.database_url = t.database_url, url
        try:
            w = await t.workspace(new)
            a = await w.connect("openai", PRICES)
            b = await w.connect("openrouter", PRICES)
        finally:
            t.database_url = previous
        head = {"Heimdall-Session": "mixed"}

        history = []  # later turns carry history: only an ongoing conversation is sticky

        async def turn(server, **more):
            w.server = server
            said = {"messages": history + [{"role": "user", "content": "go on"}]}
            reply = expect(await w.chat(GPT, headers=head | more, **said), 200)
            history.extend([said["messages"][-1], {"role": "assistant", "content": "hello"}])
            return (await w.receipt(reply))["attempts"][-1]

        await turn(new, **{"Heimdall-Connection": a["id"]})
        moved = await turn(old, **{"Heimdall-Connection": b["id"]})
        then = await turn(new)
        key = "connection_id" if "connection_id" in moved else "connection"
        assert then[key] == moved[key], {"moved": moved["connection"], "then": then["connection"]}


suite.skip("TL-246", "needs a plan provider's usage stand-in; covered by apps/api tests")


@suite.case("TL-247", 120)
async def busy_ledger(t):
    async with fresh_database(t) as url:
        conn = await asyncpg.connect(url)
        try:
            await conn.execute("CREATE SCHEMA core")
            await conn.execute("CREATE TABLE core.migrations (name text PRIMARY KEY,"
                               " sha256 text NOT NULL, applied_at timestamptz DEFAULT now())")
            for file in MIGRATIONS:
                if file.name >= "0033":
                    break
                sql = file.read_text(encoding="utf-8")
                await conn.execute(sql)
                await conn.execute("INSERT INTO core.migrations (name, sha256) VALUES ($1, $2)",
                                   file.name, hashlib.sha256(sql.encode()).hexdigest())
            env = {"HEIMDALL_DATABASE_URL": url, "pool_file": True}
            async with conn.transaction():
                await conn.execute("LOCK TABLE core.workspaces, core.requests, core.attempts"
                                   " IN ROW EXCLUSIVE MODE")
                said = await t.refuses_to_start(**env)
            assert "stayed busy" in said or "lock" in said.lower(), said[-400:]
            assert not await conn.fetchval(
                "SELECT 1 FROM core.migrations WHERE name LIKE '0033%'")
        finally:
            await conn.close()
        await t.start(**env)
        assert len(await rows(url, "SELECT 1 FROM core.migrations")) == len(MIGRATIONS)


run(suite)
