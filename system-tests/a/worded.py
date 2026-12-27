"""TL-107 and TL-232 as the library now words them.

system-tests/b/keys.py and isolation.py still assert the earlier wording.
"""

import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lib.harness import PATHS, Suite, body_for, run

suite = Suite()
GPT, STRONG = "openai/gpt-5", "openai/gpt-5"
HISTORY = [{"role": "user", "content": "hi"}, {"role": "assistant", "content": "hello"},
           {"role": "user", "content": "and again"}]  # fmt: skip


def code(reply):
    return reply.status_code, reply.json()["error"].get("code")


@suite.case("TL-107")
async def targets(t):
    w = await t.workspace()
    openai = await w.connect("openai", {GPT: ("1", "2")})
    await w.connect("openrouter", {GPT: ("1", "2")})
    refused = await w.owner.post(w.url("/keys"), json={"name": "p", "connection_mode": "prefer"})
    assert refused.status_code == 400, refused.text
    only = [{"kind": "provider", "id": "openai"}]
    key = (await w.new_key(connection_mode="only", connection_targets=only))["key"]
    for _ in range(2):
        reply = await w.chat(GPT, key=key)
        assert reply.status_code == 200, reply.text
        assert t.standin.calls[-1]["host"] == "api.openai.com"
    others = [{"kind": "provider", "id": "openrouter"}]
    saved = await w.routing(connection_mode="only", connection_targets=others)
    assert saved.status_code == 200, saved.text
    before = len(t.standin.calls)
    reply = await w.chat(GPT, key=key)
    assert code(reply) == (403, "KEY_HAS_NO_CONNECTION"), reply.text
    await w.routing(connection_mode="any", connection_targets=[])
    gone = await w.owner.delete(w.url(f"/connections/{openai['id']}"))
    assert gone.status_code == 204, gone.text
    reply = await w.chat(GPT, key=key)
    assert code(reply) == (503, "NO_SUITABLE_CONNECTION"), reply.text
    assert len(t.standin.calls) == before


@suite.case("TL-232", seconds=120)
async def older_succeeds_newer_fails(t):
    async def turn(w, session, **extra):
        return await w.chat("auto", headers={"Heimdall-Session": session}, messages=HISTORY, **extra)

    async def pin(w, model):
        saved = await w.routing(pinned_model=model)
        assert saved.status_code == 200, saved.text

    async def running():
        return (await t.sql("SELECT count(*) FROM core.requests WHERE state = 'running'"))[0][0]

    async def calls_reach(number):
        while len(t.standin.calls) < number:
            await asyncio.sleep(0.05)

    server = await t.start()
    w = await t.workspace(server)
    assert (await w.routing(setting="save")).status_code == 200
    seen = {}
    for how in ("refusal", "500", "cancel", "crash"):
        await pin(w, None)
        t.standin.refuse = t.standin.hold = t.standin.script = None
        first = (await turn(w, how)).headers["heimdall-model"]
        assert first != STRONG, "the case needs a pin that differs from the usual choice"
        release = asyncio.Event()

        async def hold(request, release=release):
            body = request["body"] or {}
            if request["method"] == "POST" and not body.get("model", "").endswith("gpt-5"):
                await asyncio.wait_for(release.wait(), 30)

        t.standin.hold = hold
        before = len(t.standin.calls)
        older = asyncio.create_task(turn(w, how))
        await calls_reach(before + 1)
        await pin(w, STRONG)
        if how == "refusal":
            t.standin.refuse = lambda r: (
                (400, {"error": {"message": "bad request"}}, {})
                if r["method"] == "POST" and r["body"]["model"].endswith("gpt-5")
                else None
            )
            assert (await turn(w, how)).status_code == 400
        elif how == "500":
            t.standin.refuse = lambda r: (
                (500, {"error": {}}, {})
                if r["method"] == "POST" and r["body"]["model"].endswith("gpt-5")
                else None
            )
            assert (await turn(w, how)).status_code >= 500
        else:
            t.standin.script = lambda path, body: [b": wait\n\n", asyncio.Event()]
            body = {**body_for("chat", "auto"), "messages": HISTORY, "stream": True}
            headers = {"Authorization": f"Bearer {w.key}", "Heimdall-Session": how}
            if how == "cancel":
                async with w.server.client.stream(
                    "POST", PATHS["chat"], content=json.dumps(body), headers=headers
                ) as live:
                    assert live.status_code == 200
                    await calls_reach(before + 2)
        release.set()
        assert (await older).status_code == 200
        if how == "crash":
            lost = asyncio.create_task(
                w.server.client.post(PATHS["chat"], content=json.dumps(body), headers=headers)
            )
            await calls_reach(before + 2)
            await w.server.stop()
            await asyncio.gather(lost, return_exceptions=True)
            await t.sql("UPDATE core.attempts SET lease_expires_at = now() WHERE state = 'held'")
            server = await t.start()
            w.server = server
            w.owner, cookies = t.browser(server), w.owner.cookies
            w.owner.cookies = cookies
        t.standin.refuse = t.standin.hold = t.standin.script = None
        for _ in range(100):
            if not await running():
                break
            await asyncio.sleep(0.1)
        assert not await running(), f"{how}: a pending writer remains"
        await pin(w, None)
        seen[how] = first, (await turn(w, how)).headers["heimdall-model"]
    print("TL-232 (usual choice, after):", seen, flush=True)
    for how in ("refusal", "crash"):
        assert seen[how][1] == seen[how][0], f"{how}: {seen}"
    assert seen["500"][1] == STRONG, f"an uncertain failure's choice was not kept: {seen}"
    assert seen["cancel"][1] in (seen["cancel"][0], STRONG), seen


run(suite)
