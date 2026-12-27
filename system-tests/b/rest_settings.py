"""TL-258, 259 and 260."""

import asyncio
import os
import sys
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import Suite, expect, run  # noqa: E402
from rest_choosing import GPT, MINI, TASK, pick, score_file, wait_until_picks  # noqa: E402

suite = Suite()
PRICE = ("1", "2")


@suite.case("TL-258", 90)
async def key_limits(t):
    w = await t.workspace()
    for days in (None, 365):
        made = await w.owner.post(w.url("/keys"), json={"name": "a", "expires_in_days": days})
        expect(made, 201)
        assert (made.json().get("expires_at") is None) == (days is None), made.text
    for days in (366, 0):
        expect(await w.owner.post(w.url("/keys"), json={"name": "b", "expires_in_days": days}), 400)
    one = expect(await w.owner.post(w.url("/keys"), json={"name": "c"}), 201).json()
    for hours, status in ((169, 400), (-1, 400), (168, 201)):
        got = await w.owner.post(w.url(f"/keys/{one['id']}/replace"), json={"grace_hours": hours})
        assert got.status_code == status or (status == 201 and got.status_code == 200), (
            f"grace {hours}: {got.status_code} {got.text[:200]}"
        )
    # The environment key belongs to the server's own workspace, which has no site member,
    # so the owner above is made its owner directly.
    await t.sql(
        "INSERT INTO core.members (workspace_id, account_id, role)"
        " SELECT 'env', account_id, 'owner' FROM core.members WHERE workspace_id = $1", w.id)  # fmt: skip
    keys = expect(await w.owner.get("/v1/workspaces/env/keys"), 200).json()["keys"]
    (env_key,) = [k for k in keys if k["environment"]]
    path = f"/v1/workspaces/env/keys/{env_key['id']}"
    for reply in (
        await w.owner.patch(path, json={"name": "x"}),
        await w.owner.post(f"{path}/replace", json={}),
        await w.owner.delete(path),
    ):
        expect(reply, 409, "SET_BY_ENVIRONMENT")


async def plan_row(t, connection):
    rows = await t.sql(
        "SELECT state, attempts, extract(epoch FROM next_check_at - now())::float AS wait"
        " FROM core.plan_usage WHERE connection_id = $1", connection)  # fmt: skip
    return dict(rows[0]) if rows else None


@suite.case("TL-259", 120)
async def back_off(t):
    for name, value in (
        ("START_S", "0"), ("START_S", "soon"), ("CAP_S", "-1"), ("CAP_S", "inf"),
        ("FACTOR", "0"), ("FACTOR", "1.5"), ("FACTOR", "101"),
    ):  # fmt: skip
        log = await t.refuses_to_start(**{f"HEIMDALL_PLAN_BACKOFF_{name}": value})
        assert f"HEIMDALL_PLAN_BACKOFF_{name}" in log, f"{name}={value}: {log[-300:]}"
    env = {"HEIMDALL_PLAN_BACKOFF_START_S": "100", "HEIMDALL_PLAN_BACKOFF_FACTOR": "3",
           "HEIMDALL_PLAN_BACKOFF_CAP_S": "250"}  # fmt: skip
    server = await t.start(**env)
    w = await t.workspace(server)
    plan = await w.connect("opencode-go", {GPT: PRICE})
    await w.connect("openrouter", {GPT: PRICE})
    ran_out = {"error": {"code": "usage_limit_reached", "message": "usage limit reached"}}
    t.standin.refuse = lambda r: (429, ran_out, {}) if (
        r["method"] == "POST" and plan["secret"] in str(r["headers"])) else None  # fmt: skip

    async def refused(expected, what):
        expect(await w.chat(GPT), 200)  # the paid connection answers
        row = await plan_row(t, plan["id"])
        assert row and row["wait"] is not None and expected - 20 < row["wait"] <= expected, (
            f"{what}: {row}, wanted a wait of about {expected} s"
        )

    async def due():
        await t.sql("UPDATE core.plan_usage SET next_check_at = now() - interval '1 second'"
                    " WHERE connection_id = $1", plan["id"])  # fmt: skip

    await refused(100, "first")
    before = await plan_row(t, plan["id"])
    await server.stop()
    w.server = await t.start(**env)
    after = await plan_row(t, plan["id"])
    assert after["attempts"] == before["attempts"] and abs(after["wait"] - before["wait"]) < 20, (
        f"restart changed the wait: {before} then {after}"
    )
    await due()
    await asyncio.sleep(1)
    await refused(250, "second, 100 x 3 held to the cap")


@suite.case("TL-260", 120)
async def score_cache(t):
    url = {"HEIMDALL_SCORES_URL": "https://scores.example.test/s.json"}
    for path in ("relative/scores.json", str(t.folder)):
        log = await t.refuses_to_start(**url, HEIMDALL_SCORES_FILE=path)
        assert "HEIMDALL_SCORES_FILE" in log, log[-300:]
    first = await t.start()
    w = await t.workspace(first)
    expect(await w.routing(models=[GPT, MINI], setting="best"), 200)
    plain = await pick(t, w)
    high, low = (MINI, GPT) if plain == GPT else (GPT, MINI)
    t.standin.lists["scores.example.test"] = score_file(high, low)
    await first.stop()
    # Unwritable: the parent of the path is a file.
    blocker = t.folder / "a-file"
    blocker.write_text("x")
    w.server = await t.start(**url, HEIMDALL_SCORES_FILE=str(blocker / "scores.json"))
    await wait_until_picks(t, w, high)
    await w.server.stop()
    # A custom path is written, and used when the source is down after a restart.
    kept = t.folder / "custom" / "my-scores.json"
    w.server = await t.start(**url, HEIMDALL_SCORES_FILE=str(kept))
    await wait_until_picks(t, w, high)
    assert kept.is_file(), "the custom path was not written"
    await w.server.stop()
    del t.standin.lists["scores.example.test"]
    t.standin.seen.clear()
    w.server = await t.start(**url, HEIMDALL_SCORES_FILE=str(kept))
    await wait_until_picks(t, w, high)
    assert [r for r in t.standin.seen if r["host"] == "scores.example.test"], "source not asked"


run(suite)
