"""Workspace model lists: TL-070 (off switches), TL-071 and TL-237."""

import asyncio
import json
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lib.harness import Suite, run

suite = Suite()
HOST = "api.openai.com"
ON = {"HEIMDALL_OFFER_INTERVAL_S": "60"}


def listing(*names):
    return {"object": "list", "data": [{"id": n, "object": "model", "created": 1} for n in names]}


def reads(t, secret):
    """The model list reads made with one connection's key."""
    return [
        r for r in t.standin.seen
        if r["method"] == "GET" and r["host"] == HOST and secret in r["headers"].get("authorization", "")
    ]  # fmt: skip


def answering(t, by_secret):
    """Answer the list read of each key with (status, body)."""

    def reply(r):
        if r["method"] != "GET" or r["host"] != HOST:
            return None
        for secret, (status, body) in by_secret.items():
            if secret in r["headers"].get("authorization", ""):
                return status, body, {}
        return None

    t.standin.reply = reply


async def state(client, w, made):
    found = (await client.get(w.url("/connections"))).json()["connections"]
    return next(c for c in found if c["id"] == made["id"])["model_list"]


async def until_read(w, client, made, seconds=30):
    for _ in range(seconds * 10):
        found = await state(client, w, made)
        if found and (found["last_read"] or found["error"]):
            return found
        await asyncio.sleep(0.1)
    raise AssertionError(f"the list was never read: {await state(client, w, made)}")


async def moved(t, w, server):
    """The same workspace and signed-in owner on another server."""
    owner = t.browser(server)
    owner.cookies = w.owner.cookies
    w.server, w.owner = server, owner


@suite.case("TL-070", seconds=90)
async def off(t):
    # "On" (own-only models by name, pin or list, that workspace only, never by auto) is proven by
    # apps/api/tests/test_workspace_serving.py and test_workspace_own_lists.py.
    quiet = await t.start()
    w = await t.workspace(quiet)
    made = await w.connect("openai")
    answering(t, {made["secret"]: (200, listing("gpt-zz-own"))})
    for env, expected in (
        ({"HEIMDALL_WORKSPACE_LISTS": "0", **ON}, False),
        ({"HEIMDALL_WORKSPACE_LISTS": "1", "HEIMDALL_OFFER_INTERVAL_S": "0"}, False),
        ({"HEIMDALL_WORKSPACE_LISTS": "1", **ON}, True),
    ):
        await t.sql("DELETE FROM core.connection_model_lists")
        t.standin.seen.clear()
        server = await t.start(**env)
        await asyncio.sleep(8)
        assert bool(reads(t, made["secret"])) is expected, f"{env}: {len(reads(t, made['secret']))}"
        await server.stop()


@suite.case("TL-071", seconds=120)
async def failures(t):
    quiet = await t.start()
    cases = {
        "key_refused": (401, {"error": {"message": "PROVIDER-RAW-TEXT bad key"}}),
        "unreachable": (503, {"error": {"message": "PROVIDER-RAW-TEXT down"}}),
        "bad_reply": (200, b"PROVIDER-RAW-TEXT not json"),
        "too_large": (200, b" " * (4 * 1024 * 1024 + 1)),
        "key_unreadable": (200, listing("gpt-zz-own")),
        None: (200, listing("gpt-zz-own")),
    }
    made = {}
    for expected in cases:
        w = await t.workspace(quiet)
        made[expected] = w, await w.connect("openai")
    await t.sql("UPDATE core.connections SET credential = 'garbage' WHERE id = $1",
                uuid.UUID(made["key_unreadable"][1]["id"]))  # fmt: skip
    answering(t, {made[e][1]["secret"]: said for e, said in cases.items()})
    server = await t.start(**ON)
    for expected, (w, connection) in made.items():
        await moved(t, w, server)
        found = await until_read(w, w.owner, connection, 60)
        assert found["error"] == expected, f"{expected}: {found}"
        assert bool(found["last_read"]) is (expected is None), f"{expected}: {found}"
        assert found["out_of_date"] is False, f"{expected}: {found}"
    # Over seven days old.
    w, connection = made[None]
    await t.sql("UPDATE core.connection_model_lists SET last_success = now() - interval '8 days',"
                " next_due = now() + interval '1 hour' WHERE connection_id = $1",
                uuid.UUID(connection["id"]))  # fmt: skip
    readers = [w.owner]
    for role in ("admin", "developer", "viewer"):
        email = f"{role}-{uuid.uuid4().hex[:8]}@gmail.com"  # made up
        sent = await w.owner.post(w.url("/invitations"), json={"email": email, "role": role})
        assert sent.status_code == 201, sent.text
        readers.append(await t.sign_in(server, email))
    for reader in readers:
        shown = await reader.get(w.url("/connections"))
        assert shown.status_code == 200, shown.text
        assert shown.json()["connections"][0]["model_list"]["out_of_date"] is True, shown.text
        for other, connection_of in made.values():
            if other is w:
                continue
            assert (await reader.get(other.url("/connections"))).status_code == 404
    for expected in ("key_refused", "unreachable", "bad_reply", "too_large", "key_unreadable"):
        other, _ = made[expected]
        text = (await other.owner.get(other.url("/connections"))).text
        assert "PROVIDER-RAW-TEXT" not in text and json.loads(text), f"{expected}: {text[:300]}"


@suite.case("TL-237", seconds=90)
async def late_reads(t):
    quiet = await t.start()
    w = await t.workspace(quiet)
    old_list = await w.connect("openai")
    old_plan = await w.connect("opencode-go")
    release, held = asyncio.Event(), set()
    spent = {"usage": {"rolling": {"status": "rate-limited", "percent": 100}}}
    fine = {"usage": {"rolling": {"status": "ok", "percent": 1}}}

    async def hold(request):
        sent = request["headers"].get("authorization", "")
        for name, connection in (("list", old_list), ("plan", old_plan)):
            if request["method"] == "GET" and connection["secret"] in sent:
                held.add(name)
                await asyncio.wait_for(release.wait(), 15)

    def reply(r):
        if r["method"] != "GET":
            return None
        sent = r["headers"].get("authorization", "")
        if r["host"] == HOST:
            return (401, {}, {}) if old_list["secret"] in sent else (200, listing("gpt-zz-new"), {})
        if r["host"] == "opencode.ai" and r["path"].endswith("/usage"):
            return 200, spent if old_plan["secret"] in sent else fine, {}
        return None

    t.standin.hold, t.standin.reply = hold, reply
    server = await t.start(**ON)
    await moved(t, w, server)
    for _ in range(200):
        if held == {"list", "plan"}:
            break
        await asyncio.sleep(0.1)
    assert held == {"list", "plan"}, held
    for old in (old_list, old_plan):
        gone = await w.owner.delete(w.url(f"/connections/{old['id']}"))
        assert gone.status_code == 204, gone.text
    new_list = await w.connect("openai")
    new_plan = await w.connect("opencode-go")
    release.set()
    await asyncio.sleep(4)
    shown = await state(w.owner, w, new_list)
    assert not shown or (shown["error"] is None and shown["last_read"] is None), shown
    stored = await t.sql("SELECT 1 FROM core.connection_model_lists WHERE connection_id = $1",
                         uuid.UUID(old_list["id"]))  # fmt: skip
    assert not stored
    usage = (await w.owner.get(w.url("/connections/usage"))).json()["connections"]
    plan = next(c for c in usage if c["id"] == new_plan["id"])
    assert plan.get("limit_reached") in (None, False) and plan.get("state") != "limited", plan
    assert not await t.sql("SELECT 1 FROM core.plan_usage WHERE connection_id = $1",
                           uuid.UUID(old_plan["id"]))  # fmt: skip


run(suite)
