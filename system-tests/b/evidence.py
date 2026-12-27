"""Evidence report: TL-168 to TL-173, TL-249, TL-255. Rows are written straight to the database."""

import asyncio
import statistics
import time
from datetime import timedelta

from _common import Suite, expect, person, pw, run

import asyncpg
from tests.test_evidence import Seed

suite = Suite()


async def seeded(t):
    w = await pw(t)
    return w, Seed(await asyncpg.connect(t.database_url), w.id)


async def report(w, who=None, **params):
    return expect(await (who or w.owner).get(w.url("/evidence"), params=params), 200).json()


def models(found, part="kinds"):
    return {m["model"]: m for k in found[part] for m in k["models"]}


@suite.case("TL-168")
async def contents(t):
    w, seed = await seeded(t)
    await seed.reported(40, 30, model="test/a")
    await seed.request(reports={"judge": "success"}, signs=["stuck"], model="test/a")
    await seed.request(model="test/a")  # no report and no trouble: unknown
    await seed.conn.close()
    for period in ("week", "month", "quarter"):
        a = models(await report(w, period=period))["test/a"]
        assert (a["reports"], a["successes"], a["pass_rate"]) == (40, 30, 0.75), a
        assert a["judge_reports"] == 1 and a["unknown"] >= 1, a
        assert a["interval"][0] < 0.75 < a["interval"][1] and a["cost_per_success"], a
        assert {"trouble_rate", "complaint_rate"} <= set(a)


@suite.case("TL-169")
async def minimum(t):
    w, seed = await seeded(t)
    await seed.reported(29, 29, model="test/a")
    a = models(await report(w))["test/a"]
    assert not a["enough_data"] and a["pass_rate"] is a["interval"] is a["cost_per_success"] is None
    await seed.request(await seed.key(), reports={"tests": "success"}, model="test/a")
    await seed.conn.close()
    a = models(await report(w))["test/a"]
    assert a["enough_data"] and a["pass_rate"] == 1, a


@suite.case("TL-170")
async def caps(t):
    w, seed = await seeded(t)
    key, work = await seed.key(), await seed.work()
    for _ in range(100):
        await seed.request(key, model="test/key", reports={"tests": "success"})
        await seed.request(await seed.key(), model="test/talk", work=work,
                           reports={"tests": "success"})
    await seed.conn.close()
    found = models(await report(w))
    assert found["test/key"]["reports"] <= 10 and found["test/talk"]["reports"] <= 10, found


@suite.case("TL-171")
async def named_apart(t):
    w, seed = await seeded(t)
    work = await seed.work()
    await seed.request(work=work, model="test/named", task_from="caller", age=timedelta(hours=1))
    await seed.request(work=work, model="test/named", task_from="earlier")
    await seed.conn.close()
    found = await report(w)
    assert "test/named" not in models(found), found
    assert models(found, "caller_named")["test/named"]["requests"] == 2, found


@suite.case("TL-172")
async def isolation(t):
    w, seed = await seeded(t)
    other, theirs = await seeded(t)
    await seed.request(model="test/mine")
    await theirs.request(model="test/theirs")
    await seed.conn.close()
    await theirs.conn.close()
    for role in ("admin", "developer", "viewer"):
        who = (await person(t, w, role))[0]
        assert set(models(await report(w, who))) == {"test/mine"}
    expect(await other.owner.get(w.url("/evidence")), 404)
    reply = await w.server.client.get(
        w.url("/evidence"), headers={"Authorization": f"Bearer {w.key}"})
    expect(reply, 401)


async def big(t, w, n):
    """`n` finished requests of one workspace, made inside the database."""
    await t.sql(
        "WITH r AS (INSERT INTO core.requests (id, workspace_id, body_hash, requested_model,"
        " state, decision, created_at) SELECT gen_random_uuid(), $1, '\\x00', 'auto', 'succeeded',"
        " '{\"model\":\"test/a\",\"effort\":\"low\",\"task\":\"code\",\"task_from\":\"reader\"}'"
        "::jsonb, now() - i * interval '1 second' FROM generate_series(1, $2) i RETURNING id)"
        " INSERT INTO core.attempts (id, request_id, workspace_id, model, state, held_nanos,"
        " cost_nanos, lease_expires_at) SELECT gen_random_uuid(), id, $1, 'test/a', 'settled',"
        " 1, 1, now() FROM r", w.id, n)


@suite.case("TL-173", 180)
async def big_tables(t):
    w = await pw(t)
    other = await pw(t)
    await big(t, w, 1_000_000)
    await t.sql("ANALYZE")

    async def timed(call):
        began = time.monotonic()
        result = await call
        return time.monotonic() - began, result

    reading = asyncio.create_task(timed(report(w)))
    calls = [(await timed(other.chat()))[0] for _ in range(20)]
    took, found = await reading
    print(f"# TL-173 report {took:.2f} s, chat median {statistics.median(calls):.3f} s")
    assert found["truncated"] and found["requests"] == 20000, found["requests"]
    assert took < 2, took


@suite.case("TL-249", 90)
async def under_load(t):
    w, other = await pw(t), await pw(t)
    await big(t, w, 100_000)
    await big(t, other, 100_000)
    third = await pw(t)

    def ask(who, period="month"):
        return who.owner.get(who.url("/evidence"), params={"period": period})

    replies = await asyncio.gather(ask(w), ask(w), ask(w, "week"), ask(other), ask(third))
    assert replies[0].status_code == replies[1].status_code == 200, [r.text[:200] for r in replies]
    busy = [r for r in replies if r.status_code == 429]
    assert busy and all("REPORT_BUSY" in r.text and r.headers["retry-after"] for r in busy), [
        r.status_code for r in replies]
    assert replies[2].status_code == 429, "a second period for one workspace"
    expect(await third.chat(), 200)


@suite.case("TL-255")
async def calculation(t):
    w, seed = await seeded(t)
    for i in range(30):
        if i % 10 == 0:
            key = await seed.key()
        await seed.request(key, model="test/a", reports={"tests": "failure", "user": "success"},
                           signs=["stuck"])
    await seed.request(model="test/week", age=timedelta(days=6))
    await seed.request(model="test/month", age=timedelta(days=29))
    await seed.request(model="test/quarter", age=timedelta(days=89))
    await seed.request(model="test/never", age=timedelta(days=91))
    for i in range(105):
        await seed.request(task=f"named-{i}", task_from="caller", model="test/n")
    await seed.conn.close()
    found = await report(w)
    a = models(found)["test/a"]
    assert (a["reports"], a["successes"], a["followed"]) == (30, 0, 30), a
    assert found["caller_named_left_out"] == 5, found["caller_named_left_out"]
    for period, shown in (("week", {"week"}), ("month", {"week", "month"}),
                          ("quarter", {"week", "month", "quarter"})):
        got = {m.split("/")[1] for m in models(await report(w, period=period))} - {"a"}
        assert got == shown, (period, got)


run(suite)
