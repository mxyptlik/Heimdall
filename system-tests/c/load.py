"""Load to breaking, a crowd with failures, many workers, a small soak, the report under load.
TL-211 to TL-214, TL-249. Run alone. Stand-in only.

LOAD_MOST (1600) is the most callers at once; LOAD_SECONDS (10) is one step. Bounded: the
doubling stops at LOAD_MOST or at the first step with errors.
"""

import asyncio
import os
import random
import sys
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from _perf import client, load, record, resident_mb, teams  # noqa: E402
from lib.harness import CHAT, Skip, Suite, run  # noqa: E402

suite = Suite()
MOST = min(int(os.environ.get("LOAD_MOST", "1600")), 3200)
STEP = min(float(os.environ.get("LOAD_SECONDS", "10")), 60)


async def money_adds_up(t, ws) -> None:
    for w in ws:
        usage = await w.settled(60)
        assert Decimal(usage["spent"]) <= Decimal(usage["cap"]), f"over the cap: {usage}"
    (held,) = await t.sql("SELECT count(*) AS n FROM core.attempts WHERE state = 'held'")
    assert not held["n"], f"{held['n']} holds never settled"
    drift = await t.sql(
        "SELECT w.id, w.spent_nanos, coalesce(sum(a.cost_nanos), 0) AS counted"
        " FROM core.workspaces w LEFT JOIN core.attempts a ON a.workspace_id = w.id"
        " GROUP BY w.id HAVING w.spent_nanos < coalesce(sum(a.cost_nanos), 0)"
    )
    assert not drift, f"spending is less than its calls: {drift}"


@suite.case("TL-211", 1800)
async def breaking_point(t):
    for workers in (1, 4):
        server = await t.start(pool_file=True, HEIMDALL_WORKERS=str(workers))
        ws = await teams(t, server, 8)
        keys = [w.key for w in ws]
        t.standin.delay = 0.05
        broke = None
        at_once = 25
        async with client(server) as http:
            while at_once <= MOST:
                result = await load(t, http, keys, CHAT, at_once, seconds=STEP)
                record("TL-211", workers=workers, at_once=at_once, per_s=result.rate,
                       p95_ms=result.p(0.95), mb=resident_mb(server.process.pid),
                       codes=result.codes)  # fmt: skip
                if set(result.codes) - {"200"}:
                    broke = (at_once, result.codes)
                    break
                at_once *= 2
            await asyncio.sleep(10)
            after = await load(t, http, keys, CHAT, 10, total=50)
        record("TL-211", workers=workers, broke_at=broke[0] if broke else f"over {MOST}")
        if broke:
            bad = [c for c in broke[1] if c != "200" and not c.startswith(("429", "503"))]
            assert not bad, f"{workers} workers at {broke[0]}: {bad}"
        assert set(after.codes) == {"200"}, f"did not recover: {after.codes}"
        await money_adds_up(t, ws)
        await server.stop()


@suite.case("TL-212", 900)
async def crowd_with_failures(t):
    server = await t.start(pool_file=True)
    ws = await teams(t, server, 10, cap="5")
    chance = random.Random(1)
    down: set[str] = set()

    def refuse(request):
        body = request["body"] or {}
        if request["method"] == "POST" and body.get("model") in down:
            status = chance.choice([429, 500, 502, 503])
            return status, {"error": {"message": "made-up failure"}}, {}
        return None

    t.standin.refuse = refuse
    models = ["test/model", "test/strong", "test/cheap", "test/plain"]

    async def flap() -> None:
        while True:
            down.clear()
            down.update(chance.sample(models, chance.randint(0, 3)))
            await asyncio.sleep(1)

    flapping = asyncio.create_task(flap())
    try:
        async with client(server) as http:
            result = await load(
                t, http, [w.key for w in ws], {**CHAT, "model": "auto"}, 200, seconds=STEP * 4
            )
    finally:
        flapping.cancel()
        t.standin.refuse = None
    record("TL-212", requests=len(result.took), codes=result.codes, p95_ms=result.p(0.95))
    unclear = [c for c in result.codes if c != "200" and (" " not in c or c.endswith(" "))]
    assert not unclear, f"ended without a clear error: {unclear}"
    assert not any("INTERNAL" in c for c in result.codes), result.codes
    await money_adds_up(t, ws)


@suite.case("TL-213", 900)
async def many_workers(t):
    (limit,) = await t.sql("SELECT current_setting('max_connections')::int AS n")
    peak = 0

    async def count() -> None:
        nonlocal peak
        while True:
            try:
                (now,) = await t.sql(
                    "SELECT count(*) AS n FROM pg_stat_activity"
                    " WHERE datname = current_database()"
                )
                peak = max(peak, now["n"] - 1)
            except Exception:  # noqa: BLE001 - PostgreSQL full is one of the outcomes
                pass
            await asyncio.sleep(0.2)

    counting = asyncio.create_task(count())
    try:
        try:
            server = await t.start(pool_file=True, HEIMDALL_WORKERS="64")
        except AssertionError as exc:
            assert "connection" in str(exc).lower(), f"not a clear failure: {str(exc)[-400:]}"
            record("TL-213", started=False, max_connections=limit["n"])
            return
        ws = await teams(t, server, 4)
        async with client(server) as http:
            result = await load(t, http, [w.key for w in ws], CHAT, 400, seconds=STEP * 2)
    finally:
        counting.cancel()
    record("TL-213", peak=peak, max_connections=limit["n"], codes=result.codes)
    assert peak <= 640, f"more than 10 per process: {peak}"
    if 640 < limit["n"] - 10:
        assert not any(c.startswith("500") for c in result.codes), result.codes
    else:
        log = server.logs().lower()
        assert set(result.codes) == {"200"} or "too many" in log, "over the limit, nothing says so"


@suite.case("TL-214", 600)
async def small_soak(t):
    server = await t.start(pool_file=True)
    (w,) = await teams(t, server, 1, cap="0.5")
    t.standin.delay = 0.3
    async with client(server) as http:
        result = await load(t, http, [w.key], CHAT, 8, total=100)
    record("TL-214", codes=result.codes, p50_added_ms=round(result.p(0.5) - 300, 1),
           p95_added_ms=round(result.p(0.95) - 300, 1))  # fmt: skip
    assert set(result.codes) == {"200"}, result.codes
    (stored,) = await t.sql(f"SELECT count(*) AS n FROM core.requests WHERE workspace_id = '{w.id}'")
    assert stored["n"] == 100, stored["n"]
    await money_adds_up(t, [w])


@suite.case("TL-249", 900)
async def report_under_load(t):
    server = await t.start(pool_file=True, HEIMDALL_WORKERS="1")
    big, quiet = await teams(t, server, 2)
    async with client(server) as http:
        await load(t, http, [big.key], CHAT, 16, total=500)
        # Copy the rows many times over, so that the report has something to read.
        await t.sql(
            "INSERT INTO core.requests SELECT (jsonb_populate_record(r, jsonb_build_object("
            "'id', gen_random_uuid(), 'idempotency_key', null))).*"
            f" FROM core.requests r, generate_series(1, 400) WHERE r.workspace_id = '{big.id}'"
        )
        route = big.url("/evidence")
        first = await big.owner.get(route)
        if first.status_code == 404:
            raise Skip("no evidence report route at " + route)
        before = await load(t, http, [quiet.key], CHAT, 4, total=100)
        asked = [asyncio.create_task(big.owner.get(route)) for _ in range(2)]
        await asyncio.sleep(0.01)
        other = await big.owner.get(route, params={"period": "week"})
        asked[1].cancel()
        during = await load(t, http, [quiet.key], CHAT, 4, total=100)
        same = (await asyncio.gather(*asked, return_exceptions=True))[0]
        after = await load(t, http, [quiet.key], CHAT, 4, total=100)
    record("TL-249", same=same.status_code, other=other.status_code,
           before_p95=before.p(0.95), during_p95=during.p(0.95), after_p95=after.p(0.95))  # fmt: skip
    assert same.status_code == 200, same.text[:200]
    assert other.status_code in (200, 429), other.text[:200]
    if other.status_code == 429:
        assert "REPORT_BUSY" in other.text and "retry-after" in other.headers
    else:
        print("  TL-249 note: the second period was not refused; the report may have been too quick")
    for result in (before, during, after):
        assert set(result.codes) == {"200"}, result.codes


run(suite)
