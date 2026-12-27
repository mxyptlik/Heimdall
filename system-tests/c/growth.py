"""Storage, memory and processor use. TL-208 to TL-210. Run alone.

STORAGE_REQUESTS (2000; the case asks for 100000) and SOAK_SECONDS (60; the case asks for 7200)
set the size. Both are capped, and everything stops with under 5 GB free.
"""

import asyncio
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from _perf import client, cpu_seconds, load, record, resident_mb, room, teams  # noqa: E402
from lib.harness import CHAT, Suite, run  # noqa: E402

suite = Suite()
REQUESTS = min(int(os.environ.get("STORAGE_REQUESTS", "2000")), 200_000)
SOAK = min(int(os.environ.get("SOAK_SECONDS", "60")), 4 * 3600)
SIZES = (
    "SELECT c.relname AS name, pg_total_relation_size(c.oid) AS bytes, c.reltuples AS rows"
    " FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace"
    " WHERE n.nspname = 'core' AND c.relkind = 'r'"
)


@suite.case("TL-208", 3600)
async def storage(t):
    server = await t.start(pool_file=True)
    (w,) = await teams(t, server, 1)
    before = {r["name"]: r["bytes"] for r in await t.sql(SIZES)}
    async with client(server) as http:
        done = 0
        number = 0
        while done < REQUESTS:
            # A new conversation and a stored reply each time, the dearest usual case.
            batch = min(16, REQUESTS - done)

            async def one(n: int) -> int:
                body = {**CHAT, "messages": [{"role": "user", "content": f"made up {n}"}]}
                headers = {"Authorization": f"Bearer {w.key}", "Idempotency-Key": f"grow-{n}"}
                reply = await http.post("/v1/chat/completions", json=body, headers=headers)
                return reply.status_code

            codes = await asyncio.gather(*(one(number + i) for i in range(batch)))
            assert set(codes) == {200}, codes
            done += batch
            number += batch
            if done % 1000 < 16:
                room(t.folder)
                t.standin.calls.clear()
                t.standin.seen.clear()
    after = {r["name"]: r["bytes"] for r in await t.sql(SIZES)}
    grown = {k: v - before.get(k, 0) for k, v in after.items() if v > before.get(k, 0)}
    each = sum(grown.values()) / REQUESTS
    record("TL-208", requests=REQUESTS, bytes_per_request=round(each),
           gb_per_million=round(each * 1e6 / 1024**3, 2), by_table=grown)  # fmt: skip
    # A day later: age the stored replies and wait for the server to clear them.
    await t.sql("UPDATE core.requests SET response_expires_at = now() - interval '1 hour'"
                " WHERE response IS NOT NULL")  # fmt: skip
    await server.stop()
    await t.start(pool_file=True)
    for _ in range(120):
        (left,) = await t.sql("SELECT count(*) AS n FROM core.requests WHERE response IS NOT NULL")
        if not left["n"]:
            break
        await asyncio.sleep(1)
    (sessions,) = await t.sql("SELECT count(*) AS n FROM core.sessions")
    record("TL-208", replies_left=left["n"], sessions=sessions["n"])
    assert not left["n"], f"{left['n']} stored replies are still there"


@suite.case("TL-209", SOAK + 300)
async def memory(t):
    server = await t.start(pool_file=True)
    ws = await teams(t, server, 4)
    keys = [w.key for w in ws]
    pid = server.process.pid
    async with client(server) as http:
        await load(t, http, keys, CHAT, 16, total=500)
        start = resident_mb(pid)
        samples = []
        for part in range(6):
            result = await load(t, http, keys, CHAT, 16, seconds=SOAK / 6)
            assert set(result.codes) == {"200"}, result.codes
            (open_,) = await t.sql(
                "SELECT count(*) AS n FROM pg_stat_activity WHERE datname = current_database()"
            )
            files = len(os.listdir(f"/proc/{pid}/fd"))
            samples.append(resident_mb(pid))
            record("TL-209", part=part, mb=samples[-1], database=open_["n"], open_files=files)
        await asyncio.sleep(20)
    idle = resident_mb(pid)
    record("TL-209", start_mb=start, idle_mb=idle, seconds=SOAK)
    assert samples[-1] - samples[2] < max(30, samples[2] * 0.15), f"still growing: {samples}"


@suite.case("TL-210", 600)
async def processor(t):
    server = await t.start(pool_file=True)
    ws = await teams(t, server, 4)
    pid = server.process.pid
    await asyncio.sleep(5)
    before = cpu_seconds(pid)
    await asyncio.sleep(20)
    idle = (cpu_seconds(pid) - before) / 20
    record("TL-210", at_once=0, cpu_share=round(idle, 3))
    async with client(server) as http:
        for at_once in (10, 50, 200):
            before = cpu_seconds(pid)
            result = await load(t, http, [w.key for w in ws], CHAT, at_once, seconds=15)
            used = cpu_seconds(pid) - before
            record("TL-210", at_once=at_once, per_s=result.rate,
                   cpu_share=round(used / result.whole, 2),
                   cpu_ms_each=round(used / len(result.took) * 1000, 2))  # fmt: skip
    assert idle < 0.03, f"busy while idle: {idle:.3f} of a core"


run(suite)
