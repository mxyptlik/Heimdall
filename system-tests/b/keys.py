"""Keys: TL-102 to TL-112, TL-218, TL-233, TL-248, TL-253, TL-258."""

import asyncio
import uuid

from _common import (
    CATALOG_MODEL, MODEL, Suite, code, expect, paused_stream, person, pooled, pw, run, stream, wait,
)

suite = Suite()


def auth(secret):
    return {"Authorization": f"Bearer {secret}"}


@suite.case("TL-102")
async def created(t):
    w = await pw(t)
    key = await w.new_key()
    assert key["key"].startswith("hdk_"), key
    assert key["access"] == "call", key
    stored = await t.sql("SELECT k::text AS row FROM core.api_keys k")
    assert not any(key["key"] in r["row"] for r in stored), "the secret is stored"
    days = await t.sql(
        "SELECT extract(epoch FROM expires_at - created_at) / 86400 AS d"
        " FROM core.api_keys WHERE id = $1", uuid.UUID(key["id"]),
    )
    assert 89 < days[0]["d"] < 91, days
    expect(await w.chat(key=key["key"]), 200)


@suite.case("TL-103")
async def bad_keys(t):
    w = await pw(t)
    revoked, expired = await w.new_key(), await w.new_key()
    expect(await w.owner.delete(w.url(f"/keys/{revoked['id']}")), 204)
    await t.sql(
        "UPDATE core.api_keys SET expires_at = now() - interval '1 hour' WHERE id = $1",
        uuid.UUID(expired["id"]),
    )
    before = (await t.sql("SELECT count(*) AS n FROM core.requests"))[0]["n"]
    for secret in ("hdk_mistyped", "hdk_" + "a" * 40, revoked["key"], expired["key"]):
        expect(await w.chat(key=secret), 401, "UNAUTHENTICATED")
    assert (await t.sql("SELECT count(*) AS n FROM core.requests"))[0]["n"] == before


@suite.case("TL-104")
async def access_levels(t):
    w = await pw(t)
    other = await w.new_key()
    theirs = expect(await w.chat(key=other["key"]), 200).headers["heimdall-request-id"]
    mine = expect(await w.chat(), 200).headers["heimdall-request-id"]
    seen = [r["request_id"] for r in (await w.get("/v1/requests")).json()["requests"]]
    assert seen == [mine], seen
    expect(await w.get(f"/v1/requests/{theirs}"), 404)
    reads, full = await w.new_key(access="read"), await w.new_key(access="full")
    expect(await w.chat(key=reads["key"]), 403, "KEY_ONLY_READS")
    for secret in (reads["key"], full["key"]):
        assert len((await w.get("/v1/requests", key=secret)).json()["requests"]) == 2
        expect(await w.get("/v1/usage/history", key=secret), 200)
    expect(await w.chat(key=full["key"]), 200)


@suite.case("TL-105")
async def pause(t):
    w = await pw(t)
    expect(await w.owner.patch(w.url(f"/keys/{w.key_id}"), json={"paused": True}), 200)
    expect(await w.chat(), 403, "KEY_PAUSED")
    expect(await w.owner.patch(w.url(f"/keys/{w.key_id}"), json={"paused": False}), 200)
    expect(await w.chat(), 200)


@suite.case("TL-106")
async def model_list(t):
    w = await t.workspace()  # routing choices need the built-in catalog
    one, two, outside = CATALOG_MODEL, "openai/gpt-5", "openai/gpt-5-nano"
    expect(await w.routing(models=[one, two]), 200)
    key = await w.new_key(models=[one, two])
    expect(await w.chat(one, key=key["key"]), 200)
    expect(await w.chat(outside, key=key["key"]), 403, "MODEL_NOT_ALLOWED")
    four = [one, two, outside, "openai/gpt-5.1"]  # two must stay usable
    expect(await w.routing(models=four, blocked=[one, two]), 200)
    try:
        expect(await w.chat("auto", key=key["key"]), 403, "KEY_HAS_NO_MODEL")
    finally:  # later pool-file servers will not start while any workspace has a list
        expect(await w.routing(models=[], blocked=[]), 200)


@suite.case("TL-107")
async def connection_targets(t):
    w = await t.workspace()
    await w.connect("openai", {"openai/gpt-5": ("1", "2")})
    await w.connect("openrouter", {"openai/gpt-5": ("1", "2")})
    refused = await w.owner.post(
        w.url("/keys"), json={"name": "p", "connection_mode": "prefer"}
    )
    expect(refused, 400)
    key = await w.new_key(
        connection_mode="only",
        connection_targets=[{"kind": "provider", "id": "openai"}],
    )
    t.standin.calls.clear()
    expect(await w.chat("openai/gpt-5", key=key["key"]), 200)
    assert t.standin.calls[-1]["host"] == "api.openai.com", t.standin.calls[-1]["host"]
    others = [{"kind": "provider", "id": "openrouter"}]
    expect(await w.routing(connection_mode="only", connection_targets=others), 200)
    expect(await w.chat("openai/gpt-5", key=key["key"]), 403, "KEY_HAS_NO_CONNECTION")
    expect(await w.routing(connection_mode="any", connection_targets=[]), 200)
    found = (await w.owner.get(w.url("/connections"))).json()
    listed = found["connections"] if isinstance(found, dict) else found
    openai = next(each for each in listed if each["provider"] == "openai")
    expect(await w.owner.delete(w.url(f"/connections/{openai['id']}")), 204)
    expect(await w.chat("openai/gpt-5", key=key["key"]), 503, "NO_SUITABLE_CONNECTION")


@suite.case("TL-108")
async def replace(t):
    w = await pw(t)
    expect(await w.chat(), 200)
    for grace, old_status in ((24, 200), (0, 401)):
        key = await w.new_key(limit_usd="0.5")
        expect(await w.chat(key=key["key"]), 200)
        new = expect(await w.owner.post(
            w.url(f"/keys/{key['id']}/replace"), json={"grace_hours": grace}), 200).json()
        assert new["id"] == key["id"] and new["key"] != key["key"], new
        assert new["limit"] is not None and new["limit"] == key["limit"], new
        expect(await w.chat(key=key["key"]), old_status)
        expect(await w.chat(key=new["key"]), 200)
        seen = (await w.get("/v1/requests", key=new["key"])).json()["requests"]
        assert len(seen) >= 2, seen


@suite.case("TL-109")
async def revoke_mid_stream(t):
    w = await pw(t)
    gate = asyncio.Event()
    t.standin.script = paused_stream(gate)
    async with stream(w) as reply:
        assert reply.status_code == 200
        chunks = reply.aiter_bytes()
        await anext(chunks)
        expect(await w.owner.delete(w.url(f"/keys/{w.key_id}")), 204)
        gate.set()
        rest = b"".join([c async for c in chunks])
    assert b"[DONE]" in rest, rest[-200:]
    expect(await w.chat(), 401, "UNAUTHENTICATED")
    expect(await w.owner.patch(w.url(f"/keys/{w.key_id}"), json={"paused": True}), 409,
           "KEY_REVOKED")
    spent = (await w.owner.get(f"/v1/workspaces/{w.id}/requests")).json()["requests"]
    assert spent[0]["state"] == "succeeded", spent[0]


@suite.case("TL-110")
async def change_while_running(t):
    w = await pw(t)
    t.standin.delay = 1.5
    running = [asyncio.create_task(w.chat()) for _ in range(10)]
    await wait(lambda: len(t.standin.calls) == 10, what="ten calls at the provider")
    expect(await w.owner.patch(w.url(f"/keys/{w.key_id}"),
                               json={"limit_usd": "0.000001", "requests_per_minute": 1}), 200)
    for reply in await asyncio.gather(*running):
        expect(reply, 200)
    later = await w.chat()
    assert later.status_code in (402, 429), later.text
    await w.settled()


@suite.case("TL-111", 90)
async def environment_key(t):
    # One key per workspace in the file's database: not the shared server's key.
    old_key = "system-test-server-key-tl111-000001"
    first = await t.start(pool_file=True, HEIMDALL_WORKSPACE_ID="env111", HEIMDALL_API_KEY=old_key)
    expect(await first.client.get("/v1/usage"), 200)
    await first.stop()
    new = "system-test-server-key-rotated-000002"
    second = await t.start(pool_file=True, HEIMDALL_WORKSPACE_ID="env111", HEIMDALL_API_KEY=new)
    expect(await second.client.get("/v1/usage", headers=auth(old_key)), 401)
    expect(await second.client.get("/v1/usage"), 200)
    op = auth("system-test-operator-key-00000001")
    expect(await second.client.patch(
        "/v1/operator/workspaces/env111", json={"status": "suspended"}, headers=op), 204)
    await second.stop()
    third = await t.start(pool_file=True, HEIMDALL_WORKSPACE_ID="env111", HEIMDALL_API_KEY=new)
    expect(await third.client.post("/v1/chat/completions", json={
        "model": MODEL, "messages": [{"role": "user", "content": "hi"}]}), 403,
        "WORKSPACE_SUSPENDED")


suite.skip("TL-111b", "deleting the environment workspace from the site: it has no site member")


@suite.case("TL-112")
async def history(t):
    w = await pw(t)
    key = await w.new_key()
    expect(await w.owner.patch(w.url(f"/keys/{key['id']}"), json={"paused": True}), 200)
    expect(await w.owner.post(w.url(f"/keys/{key['id']}/replace"), json={}), 200)
    expect(await w.owner.delete(w.url(f"/keys/{key['id']}")), 204)
    events = expect(await w.owner.get(w.url("/key-events")), 200).json()["events"]
    assert len(events) >= 5, events  # two made, changed, replaced, revoked
    dev, _, _ = await person(t, w, "developer")
    expect(await dev.get(w.url("/key-events")), 403)


@suite.case("TL-218")
async def idempotency_per_key(t):
    w = await pw(t)
    a, _, _ = await person(t, w, "developer")
    b, _, _ = await person(t, w, "developer")
    k1 = (await a.post(w.url("/keys"), json={"name": "a"})).json()["key"]
    k2 = (await b.post(w.url("/keys"), json={"name": "b"})).json()["key"]
    head = {"Idempotency-Key": "shared-idem-1"}
    first = expect(await w.chat(key=k1, headers=head), 200)
    again = await w.chat(key=k2, headers=head)
    assert again.status_code != 200 or again.headers["heimdall-request-id"] != (
        first.headers["heimdall-request-id"]), "K2 received K1's stored answer"
    expect(again, 422, "IDEMPOTENCY_KEY_REUSED")


@suite.case("TL-233")
async def old_and_new_secret(t):
    w = await pw(t)
    key = await w.new_key(requests_per_minute=2)
    url = w.url(f"/keys/{key['id']}/replace")
    two = expect(await w.owner.post(url, json={"grace_hours": 168}), 200).json()["key"]
    expect(await w.chat(key=key["key"]), 200)
    expect(await w.chat(key=two), 200)
    expect(await w.chat(key=key["key"]), 429, "TOO_MANY_REQUESTS")
    three = expect(await w.owner.post(url, json={"grace_hours": 168}), 200).json()["key"]
    expect(await w.chat(key=key["key"]), 401)
    for secret in (two, three):
        expect(await w.chat(key=secret), 429, "TOO_MANY_REQUESTS")


@suite.case("TL-248", 90)
async def old_setting_restart(t):
    old_key = "system-test-server-key-tl248-000001"
    env = {"HEIMDALL_WORKSPACE_ID": "env248", "HEIMDALL_API_KEY": old_key}
    new = "system-test-server-key-rotated-000003"
    old = await t.start(pool_file=True, **env)
    fresh = await t.start(pool_file=True, HEIMDALL_CAP_USD="0.5",
                          **{**env, "HEIMDALL_API_KEY": new})
    await old.stop()
    said = await t.refuses_to_start(pool_file=True, **env)
    assert "was replaced and stays revoked" in said, said[-600:]
    expect(await fresh.client.get("/v1/usage", headers=auth(old_key)), 401)
    found = expect(await fresh.client.get("/v1/usage", headers=auth(new)), 200).json()
    assert float(found["cap"]) == 0.5, f"old limits came back: {found}"


@suite.case("TL-253")
async def headers(t):
    w = await pw(t)
    other = await w.new_key(limit_usd="0.25")  # only this key has a limit to show
    server = await pooled(t)
    for h in ({"x-api-key": w.key}, {"Authorization": f"bEaReR {w.key}"}):
        expect(await server.client.get("/v1/usage", headers={"Authorization": "", **h}), 200)
    both = await server.client.get(
        "/v1/usage", headers={"x-api-key": other["key"], **auth(w.key)})
    assert (expect(both, 200).json()["key"] or {}).get("limit") == other["limit"], both.text
    bad = await server.client.get("/v1/usage", headers={"x-api-key": "hdk_bad", **auth(w.key)})
    expect(bad, 401)


@suite.case("TL-258")
async def expiry_and_grace(t):
    w = await pw(t)
    for body, status in (({"expires_in_days": None}, 201), ({"expires_in_days": 365}, 201),
                         ({"expires_in_days": 366}, 400)):
        reply = await w.owner.post(w.url("/keys"), json={"name": "x", **body})
        assert reply.status_code == status, f"{body}: {reply.status_code} {code(reply)}"
    url = w.url(f"/keys/{w.key_id}/replace")
    expect(await w.owner.post(url, json={"grace_hours": 169}), 400)
    expect(await w.owner.post(url, json={"grace_hours": 168}), 200)


suite.skip("TL-258b", "editing the environment key: it belongs to a workspace with no site member")

run(suite)
