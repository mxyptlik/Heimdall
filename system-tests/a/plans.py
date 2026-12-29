"""Plan renewal checks: TL-244."""

import asyncio
import os
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lib.harness import Suite, run

suite = Suite()
GPT = "openai/gpt-5"
FINE = {"usage": {"rolling": {"status": "ok", "percent": 1}}}
# Each pair is one press by each of two admins. PRESSES=10 shows the finding on many at once.
PRESSES = int(os.environ.get("PRESSES", "2"))
STILL = {"usage": {"rolling": {"status": "rate-limited", "percent": 100}}}


@suite.case("TL-244", seconds=180)
async def try_now_races(t):
    quiet = await t.start()
    w = await t.workspace(quiet)
    go = await w.connect("opencode-go", {GPT: ("1", "2")})
    ran_out = {"error": {"code": "usage_limit_reached", "message": "usage limit reached"}}
    t.standin.refuse = lambda r: (429, ran_out, {}) if r["method"] == "POST" else None
    await w.chat(GPT)
    t.standin.refuse = None
    admin_email = f"admin-{w.id[-8:]}@gmail.com"  # made up
    await w.owner.post(w.url("/invitations"), json={"email": admin_email, "role": "admin"})

    async def plan(client):
        found = (await client.get(w.url("/connections/usage"))).json()["connections"]
        return next(c for c in found if c["id"] == go["id"])

    async def row():
        return (await t.sql("SELECT state, limit_reached, attempts FROM core.plan_usage"
                            " WHERE connection_id::text = $1", go["id"]))[0]  # fmt: skip

    before = await row()
    assert before["limit_reached"], dict(before)
    path = w.url(f"/connections/{go['id']}/try-now")

    for answer in (STILL, FINE):
        release, asked = asyncio.Event(), []

        async def hold(request, release=release, asked=asked):
            if request["method"] == "GET" and request["path"].endswith("/usage"):
                asked.append(request)
                await asyncio.wait_for(release.wait(), 20)

        t.standin.hold = hold
        t.standin.reply = lambda r, a=answer: (
            (200, a, {}) if r["method"] == "GET" and r["path"].endswith("/usage") else None
        )
        tried = await w.owner.post(path)  # due now, so the new server's first check takes it
        assert tried.status_code == 200, tried.text
        server = await t.start(HEIMDALL_OFFER_INTERVAL_S="60", HEIMDALL_WORKERS="4")
        owner = t.browser(server)
        owner.cookies = w.owner.cookies
        admin = await t.sign_in(server, admin_email)
        for _ in range(200):
            if asked:
                break
            await asyncio.sleep(0.1)
        assert asked, "the scheduled check never ran"
        attempts = (await row())["attempts"]
        pressed = await asyncio.gather(*(who.post(path) for who in [owner, admin] * PRESSES))
        assert {r.status_code for r in pressed} <= {200, 409}, sorted({(r.status_code, r.text[:120]) for r in pressed if r.status_code != 200})
        await asyncio.sleep(2)
        assert len(asked) == 1, f"a burst of probes: {len(asked)}"
        assert (await row())["attempts"] == attempts, "try-now changed the attempts"
        release.set()
        await asyncio.sleep(3)
        assert len(asked) == 1, f"probed again at once: {len(asked)}"
        # A press during a check makes its result be dropped; the next minute's check reads again.
        for _ in range(750):
            after = await row()
            if answer is STILL or not after["limit_reached"]:
                break
            await asyncio.sleep(0.1)
        print("usage checks made:", len(asked), flush=True)
        assert len(asked) <= 2, f"a burst of probes: {len(asked)}"
        if answer is STILL:
            assert after["limit_reached"] and after["attempts"] >= attempts >= 1, dict(after)
        else:
            assert not after["limit_reached"] and after["state"] == "ok", dict(after)
            shown = await plan(owner)
            assert not shown["limit_reached"], shown
        await server.stop()
        w.owner = quiet_owner = t.browser(quiet)
        quiet_owner.cookies = admin.cookies
    assert not (await row())["limit_reached"], "the old limit came back"


run(suite)
