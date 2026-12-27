"""Log, receipts, outcomes and usage: TL-160 to TL-167, TL-250 to TL-252, TL-254, TL-256."""

import asyncio
import csv
import io
from decimal import Decimal

from _common import (
    OPERATOR_KEY, Suite, expect, person, pooled, pw, run, text_stream,
)

suite = Suite()
OP = {"Authorization": f"Bearer {OPERATOR_KEY}"}


def rid(reply):
    return reply.headers["heimdall-request-id"]


@suite.case("TL-160")
async def filters(t):
    w = await pw(t)
    a = rid(expect(await w.chat(text="MARKER-160"), 200))
    b = rid(expect(await w.chat("test/cheap"), 200))
    reply = expect(await w.get("/v1/requests"), 200)
    assert "MARKER-160" not in reply.text and "hello" not in reply.text
    assert [r["request_id"] for r in reply.json()["requests"]] == [b, a]

    async def ids(**params):
        reply = await w.server.client.get(  # `key` here is a filter, not the caller
            "/v1/requests", params=params, headers={"Authorization": f"Bearer {w.key}"})
        found = expect(reply, 200).json()
        return [r["request_id"] for r in found["requests"]]

    assert await ids(model="test/cheap") == [b]
    assert await ids(state="succeeded", key=w.key_id) == [b, a]
    assert await ids(limit=1) == [b]
    assert await ids(limit=1, before=b) == [a]
    assert await ids(since="2999-01-01T00:00:00Z") == []


@suite.case("TL-161")
async def receipt(t):
    w = await pw(t)
    head = {"traceparent": "00-" + "a" * 32 + "-" + "b" * 16 + "-01",
            "User-Agent": "made-up-agent/1.0"}
    reply = expect(await w.chat("auto", headers=head), 200)
    found = await w.receipt(reply)
    assert found["decision"]["model"] == reply.headers["heimdall-model"], found
    assert found["decision"]["reason"] and found["attempts"] and found["cost"], found
    assert "made-up-agent" in str(found), "the agent label is not shown"


@suite.case("TL-162")
async def signs(t):
    w = await pw(t)
    head = {"Heimdall-Session": "signs"}
    t.standin.refuse = lambda r: (200, {
        "id": "g", "model": "test/model", "object": "chat.completion",
        "choices": [{"index": 0, "finish_reason": "length",
                     "message": {"role": "assistant", "content": ""}}],
        "usage": {"prompt_tokens": 9, "completion_tokens": 0, "cost": 0.0001}}, {})
    reply = expect(await w.chat("auto", headers=head), 200)
    found = (await w.receipt(reply))["signs"] or []
    assert "empty" in found, found
    assert "no_trouble_seen" not in found


suite.skip("TL-162b", "stuck, repeating, bad_call, complaint signs: scripted in apps/api tests")


@suite.case("TL-163")
async def task_log(t):
    w = await pw(t)
    head = {"Heimdall-Session": "tasks"}
    expect(await w.chat("auto", "MARKER-163", headers=head), 200)
    reply = expect(await w.chat("auto", "and again", headers=head), 200)
    found = expect(await w.get(f"/v1/requests/{rid(reply)}/tasks"), 200)
    assert "MARKER-163" not in found.text
    assert found.json()["tasks"] and found.json()["tasks"][0]["models"], found.text


@suite.case("TL-164")
async def outcomes(t):
    w, other = await pw(t), await pw(t)
    url = f"/v1/requests/{rid(expect(await w.chat(), 200))}/outcome"
    for source in ("tests", "user", "judge"):
        expect(await w.post(url, {"source": source, "result": "success"}), 204)
    expect(await w.post(url, {"source": "guess", "result": "success"}), 400)
    expect(await other.post(url, {"source": "tests", "result": "success"}), 404)


@suite.case("TL-165", 60)
async def totals(t):
    w = await pw(t)
    for model in ("test/model", "test/cheap", "test/model"):
        expect(await w.chat(model), 200)
    await w.settled()
    for period in ("day", "week", "month", "year"):
        for by in ("model", "key", "task", "connection", "person"):
            found = expect(await w.owner.get(
                w.url("/usage"), params={"period": period, "by": by}), 200).json()
            assert found["total"]["requests"] == 3, (period, by, found["total"])
            assert Decimal(found["total"]["cost"]) == Decimal("0.0003"), found["total"]
    assert (await w.get("/v1/usage/history", by="person")).status_code == 400
    other = await w.new_key()
    seen = (await w.get("/v1/usage/history", key=other["key"])).json()
    assert seen["total"]["requests"] == 0, seen


@suite.case("TL-166")
async def export(t):
    w = await pw(t)
    name = '=HYPERLINK("x"),a'
    key = await w.owner.post(w.url("/keys"), json={"name": name})
    expect(key, 201)
    expect(await w.chat(key=key.json()["key"]), 200)
    reply = expect(await w.owner.get(w.url("/requests/csv")), 200)
    cells = [c for row in csv.reader(io.StringIO(reply.text)) for c in row]
    assert not [c for c in cells if c[:1] in "=+@" and c], "a formula would run"
    assert any("HYPERLINK" in c for c in cells), reply.text[:500]


@suite.case("TL-167", 60)
async def no_text(t):
    server = await t.start()  # catalog, so the stored connection serves the calls
    w = await t.workspace(server)
    secret = "sk-made-up-SECRET167MARK"
    await w.connect("openai", {"openai/gpt-5-mini": ("1", "2")}, secret=secret)
    events = text_stream("chat")
    t.standin.script = lambda *_: [e.replace(b"hello", b"ANSWER167") for e in events]
    expect(await w.chat(text="PROMPT167", stream=True), 200)
    t.standin.refuse = lambda r: (400, {"error": {"message": "PROMPT167 rejected"}}, {})
    await w.chat(text="PROMPT167")
    t.standin.refuse = lambda r: (500, {"error": {"message": "ANSWER167"}}, {})
    await w.chat(text="PROMPT167")
    tables = await t.sql("SELECT table_name FROM information_schema.tables"
                         " WHERE table_schema = 'core'")
    found = []
    for mark in ("PROMPT167", "ANSWER167", "SECRET167MARK"):
        if mark in server.logs():
            found.append(f"{mark} in the log")
        for row in tables:
            table = row["table_name"]
            hit = await t.sql(f"SELECT 1 FROM core.{table} x WHERE x::text LIKE $1"
                              " OR x::text LIKE $2 LIMIT 1",
                              f"%{mark}%", f"%{mark.encode().hex()}%")
            if hit:
                found.append(f"{mark} in {table}")
    assert not found, found


@suite.case("TL-250")
async def usage(t):
    w = await pw(t)
    expect(await w.chat(), 200)
    found = await w.settled()
    assert {"currency", "cap", "held", "spent", "remaining", "key"} <= set(found), found
    assert "own_key" not in found
    assert Decimal(found["cap"]) - Decimal(found["spent"]) == Decimal(found["remaining"])
    server = await t.start(pool_file=True, HEIMDALL_OWN_KEY_SPEND="on")
    assert "own_key" in await (await t.workspace(server)).usage()


@suite.case("TL-251")
async def operator(t):
    w, other = await t.workspace(), await t.workspace()  # routing needs the catalog
    client = w.server.client
    base = f"/v1/operator/workspaces/{w.id}"
    for headers in (None, {"Authorization": f"Bearer {w.key}"}):
        assert (await client.get("/v1/operator/workspaces", headers=headers)).status_code == 401
    listed = expect(await client.get("/v1/operator/workspaces", headers=OP), 200).text
    assert w.id in listed and other.id in listed
    expect(await client.put(base + "/routing", json={"setting": "save"}, headers=OP), 200)
    expect(await client.put(base + "/routing/reader", json={"choice": "off"}, headers=OP), 200)
    assert (await other.owner.get(other.url("/routing"))).json()["setting"] != "save"
    assert (await w.owner.get(w.url("/routing"))).json()["setting"] == "save"


@suite.case("TL-252")
async def aliases(t):
    w = await t.workspace()
    await w.connect("openai", {"openai/gpt-5": ("1", "2")})
    expect(await w.routing(models=["openai/gpt-5", "openai/gpt-5-mini"]), 200)
    for name in ("gpt-5", "openai/gpt-5"):
        reply = expect(await w.chat(name), 200)
        assert reply.headers["heimdall-model"] == "openai/gpt-5", reply.headers
    expect(await w.routing(blocked=["openai/gpt-5"],
                           models=["openai/gpt-5-mini", "openai/gpt-5-nano"]), 200)
    for name in ("gpt-5", "openai/gpt-5"):
        assert (await w.chat(name)).status_code >= 400, name
    assert (await w.chat("gpt5")).status_code >= 400


@suite.case("TL-254")
async def change_outcome(t):
    w = await pw(t)
    reply = expect(await w.chat(), 200)
    url = f"/v1/requests/{rid(reply)}/outcome"
    reads = await w.new_key(access="read")
    full = await w.new_key(access="full")
    another = await w.new_key()
    expect(await w.post(url, {"source": "user", "result": "success"}), 204)
    replies = await asyncio.gather(*(
        w.post(url, {"source": "tests", "result": r}) for r in ("success", "failure")))
    assert [r.status_code for r in replies] == [204, 204]
    expect(await w.post(url, {"source": "tests", "result": "failure"}), 204)
    found = {o["source"]: o["result"] for o in (await w.receipt(reply))["outcomes"]}
    assert found == {"tests": "failure", "user": "success"}, found
    body = {"source": "tests", "result": "success"}
    expect(await w.post(url, body, key=reads["key"]), 403)
    expect(await w.post(url, body, key=another["key"]), 404)
    expect(await w.post(url, body, key=full["key"]), 204)


@suite.case("TL-256", 60)
async def many_groups(t):
    w = await pw(t)
    reply = expect(await w.chat(), 200)
    await w.settled()
    for i in range(105):
        key = (await t.sql(
            "INSERT INTO core.api_keys (workspace_id, name, digest, ending) VALUES"
            " ($1, $2, sha256($2::text::bytea), 'abcd') RETURNING id", w.id, f"g{i}-{w.id}"))[0]["id"]
        await t.sql(
            "WITH r AS (INSERT INTO core.requests (id, workspace_id, body_hash, requested_model,"
            " state, api_key_id) VALUES (gen_random_uuid(), $1, '\\x00', 'auto', 'succeeded', $2)"
            " RETURNING id) INSERT INTO core.attempts (id, request_id, workspace_id, model, state,"
            " held_nanos, cost_nanos, lease_expires_at) SELECT gen_random_uuid(), id, $1,"
            " 'test/model', 'settled', 1, 1, now() FROM r", w.id, key)
    assert reply.status_code == 200
    found = (await w.owner.get(w.url("/usage"), params={"by": "key"})).json()
    assert len(found["groups"]) == 100 and found["groups_left_out"] == 6, found["groups_left_out"]
    person_id = (await w.owner.get("/auth/me")).json()["id"]
    one = (await w.owner.get(w.url("/usage"),
                             params={"key": w.key_id, "person": person_id})).json()
    assert one["total"]["requests"] == 1, one["total"]
    viewer = (await person(t, w, "viewer"))[0]
    expect(await viewer.get(w.url("/usage"), params={"by": "person"}), 200)


run(suite)
