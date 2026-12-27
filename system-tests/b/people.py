"""Sign-in, people and roles: TL-113 to TL-130, TL-226, TL-227, TL-234, TL-235, TL-263."""

import asyncio
import uuid

from _common import (
    CATALOG_MODEL, MODEL, Suite, expect, paused_stream, person, pooled, pw, run, stream,
)

suite = Suite()


def address(tag="p"):
    return f"{tag}-{uuid.uuid4().hex[:8]}@gmail.com"  # made up


async def attempt(t, server, email):
    """A sign-in that may fail: (browser, where it was sent)."""
    visitor = t.browser(server)
    begun = await visitor.get("/auth/sign-in", params={"return_to": "/"})
    state, code_ = t.standin.google.approve(begun.headers["location"], email)
    done_ = await visitor.get("/auth/callback", params={"state": state, "code": code_},
                              headers={"Accept": "text/html"})  # a browser
    return visitor, done_


async def invite(w, email, role="developer", who=None):
    return await (who or w.owner).post(w.url("/invitations"), json={"email": email, "role": role})


@suite.case("TL-113", 90)
async def on_and_off(t):
    on = await pooled(t)
    expect(await on.client.get("/auth/options"), 200)
    off = await t.start(pool_file=True, HEIMDALL_GOOGLE_CLIENT_ID="",
                        HEIMDALL_GOOGLE_CLIENT_SECRET="", HEIMDALL_PUBLIC_URL="",
                        HEIMDALL_SMTP_HOST="", HEIMDALL_MAIL_FROM="")
    assert expect(await off.client.get("/auth/options"), 200).text != (
        await on.client.get("/auth/options")).text
    await t.refuses_to_start(pool_file=True, HEIMDALL_GOOGLE_CLIENT_SECRET="")


@suite.case("TL-114")
async def invited(t):
    w = await pw(t)
    who, _, email = await person(t, w, "viewer")
    found = expect(await who.get(w.url("")), 200).json()
    assert found.get("role") == "viewer", found
    _, reply = await attempt(t, w.server, address())
    assert "NOT_INVITED" in reply.headers.get("location", ""), reply.headers
    visitor = t.browser(w.server)
    begun = await visitor.get("/auth/sign-in", params={"return_to": "/"})
    email = address()
    expect(await invite(w, email), 201)
    state, c = t.standin.google.approve(begun.headers["location"], email, email_verified=False)
    reply = await visitor.get("/auth/callback", params={"state": state, "code": c})
    assert "EMAIL_NOT_VERIFIED" in reply.headers.get("location", reply.text), reply.headers


@suite.case("TL-115", 90)
async def sign_up(t):
    _, reply = await attempt(t, await pooled(t), address())
    assert "NOT_INVITED" in reply.headers.get("location", ""), reply.headers
    server = await t.start(pool_file=True, HEIMDALL_SIGN_UP_CAP_USD="0.50")
    email = address("new")
    who, reply = await attempt(t, server, email)
    assert "problem" not in reply.headers["location"], reply.headers
    own = (await who.get("/auth/me")).json()["workspaces"]
    assert len(own) == 1, own
    _, reply = await attempt(t, server, f"x-{uuid.uuid4().hex[:6]}@not-google.example")
    assert "problem" in reply.headers["location"], reply.headers
    # A sole owner deletes their workspace before their account.
    mine = f"/v1/workspaces/{own[0]['id']}"
    named = (await who.get(mine)).json()["name"]
    expect(await who.post(mine + "/delete", json={"typed": named}), 204)
    expect(await who.post("/auth/delete-account", json={"typed": email}), 204)
    who, reply = await attempt(t, server, email)
    if "problem" not in reply.headers["location"]:
        assert not (await who.get("/auth/me")).json()["workspaces"], "second workspace in 30 days"


suite.skip("TL-115b", "101 sign-ups in a day: slow, covered by unit tests")


@suite.case("TL-116")
async def sessions(t):
    w = await pw(t)
    email = (await w.owner.get("/auth/me")).json()["email"]
    one, two = w.owner, await t.sign_in(w.server, email)
    expect(await one.post("/auth/sign-out", params={"everywhere": "true"}), 204)
    for who in (one, two):
        expect(await who.get("/auth/me"), 401)
    for column in ("used_at = now() - interval '3 hours'",
                   "expires_at = now() - interval '1 minute'"):
        fresh = await t.sign_in(w.server, email)
        await t.sql(f"UPDATE core.logins SET {column}")
        expect(await fresh.get("/auth/me"), 401)


@suite.case("TL-117")
async def cross_site(t):
    w = await pw(t)
    reply = await w.owner.patch(w.url(""), json={"name": "Evil"},
                                headers={"Origin": "https://evil.example"})
    expect(reply, 403, "WRONG_ORIGIN")
    assert (await w.owner.get(w.url(""))).json()["name"] == "Acme"


@suite.case("TL-118", 60)
async def matrix(t):
    w = await t.workspace()  # /routing needs the built-in catalog
    who = {"owner": w.owner}
    for role in ("admin", "developer", "viewer"):
        who[role] = (await person(t, w, role))[0]
    outsider = (await t.workspace()).owner
    manage, keys = {"owner", "admin"}, {"owner", "admin", "developer"}
    checks = [
        ("GET", "", None, set(who), 200),
        ("GET", "/members", None, set(who), 200),
        ("GET", "/requests", None, set(who), 200),
        ("GET", "/usage", None, set(who), 200),
        ("GET", "/evidence", None, set(who), 200),
        ("POST", "/keys", lambda: {"name": "m"}, keys, 201),
        ("GET", "/key-events", None, manage, 200),
        ("PATCH", "", lambda: {"name": "Acme"}, manage, 204),
        ("PUT", "/routing", lambda: {"setting": "balanced"}, manage, 200),
        ("POST", "/invitations", lambda: {"email": address(), "role": "viewer"}, manage, 201),
        ("POST", "/connections",
         lambda: {"provider": "openai", "api_key": "sk-made-up-123456"}, manage, None),
    ]
    wrong = []
    for method, path, body, allowed, ok in checks:
        for role, client in [*who.items(), ("outsider", outsider)]:
            reply = await client.request(method, w.url(path), json=body() if body else None)
            want = 404 if role == "outsider" else 403 if role not in allowed else ok
            good = reply.status_code == want if want else reply.status_code in (201, 409)
            if not good:
                wrong.append(f"{method} {path} {role}: {reply.status_code} want {want}")
        reply = await w.server.client.request(
            method, w.url(path), json=body() if body else None,
            headers={"Authorization": f"Bearer {w.key}", "Origin": w.server.url})
        if reply.status_code != 401:
            wrong.append(f"{method} {path} program key: {reply.status_code} want 401")
    other = (await who["developer"].post(w.url("/keys"), json={"name": "d"})).status_code
    assert other == 201
    reply = await who["developer"].delete(w.url(f"/keys/{w.key_id}"))
    if reply.status_code != 404:
        wrong.append(f"developer on another's key: {reply.status_code}")
    assert not wrong, wrong


@suite.case("TL-119")
async def owner_rules(t):
    w = await pw(t)
    me = (await w.owner.get("/auth/me")).json()["id"]
    admin, _, _ = await person(t, w, "admin")
    expect(await invite(w, address(), "owner", admin), 403)
    expect(await admin.patch(w.url(f"/members/{me}"), json={"role": "viewer"}), 403)
    expect(await w.owner.patch(w.url(f"/members/{me}"), json={"role": "viewer"}), 409,
           "LAST_OWNER")
    expect(await w.owner.delete(w.url(f"/members/{me}")), 409, "LAST_OWNER")


@suite.case("TL-120", 90)
async def demote_each_other(t):
    w = await pw(t)
    first = (w.owner, (await w.owner.get("/auth/me")).json()["id"])
    second = (await person(t, w, "owner"))[:2]
    for _ in range(50):
        replies = await asyncio.gather(
            first[0].patch(w.url(f"/members/{second[1]}"), json={"role": "admin"}),
            second[0].patch(w.url(f"/members/{first[1]}"), json={"role": "admin"}))
        assert all(r.status_code < 500 for r in replies), [r.text for r in replies]
        owners = await t.sql(
            "SELECT account_id FROM core.members WHERE workspace_id = $1 AND role = 'owner'", w.id)
        assert owners, "no owner left"
        await t.sql("UPDATE core.members SET role = 'owner' WHERE workspace_id = $1", w.id)


@suite.case("TL-121", 90)
async def invitations(t):
    w = await pw(t)
    sent = len(t.post.sent)
    email = address()
    # The stand-in mail server is on 127.0.0.1, where mail may go without TLS.
    assert expect(await invite(w, email), 201).json()["emailed"] is True
    assert len(t.post.sent) == sent + 1, t.post.sent[sent:]
    expect(await w.owner.delete(w.url(f"/invitations/{email}")), 204)
    replies = [await invite(w, address()) for _ in range(51)]
    assert replies[-1].status_code == 429, replies[-1].text
    assert replies[-1].json()["error"]["code"] == "TOO_MANY_INVITATIONS"
    server = await t.start(pool_file=True, HEIMDALL_SMTP_HOST="", HEIMDALL_MAIL_FROM="")
    other = await t.workspace(server)
    assert expect(await invite(other, address()), 201).json()["emailed"] is False


suite.skip("TL-121b", "mail over TLS on 587 and 465: the stand-in mail server has no TLS")


async def stream_of(w, key, gate, model=MODEL):
    async with stream(w, key=key, model=model) as reply:
        assert reply.status_code == 200
        return (await reply.aread()).decode()


@suite.case("TL-122")
async def removed_while_calling(t):
    w = await pw(t)
    dev, member, _ = await person(t, w, "developer")
    key = (await dev.post(w.url("/keys"), json={"name": "theirs"})).json()["key"]
    gate = asyncio.Event()
    t.standin.script = paused_stream(gate)
    running = asyncio.create_task(stream_of(w, key, gate))
    while not t.standin.calls:
        await asyncio.sleep(0.05)
    reply = expect(await w.owner.delete(w.url(f"/members/{member}")), 200)
    assert reply.json()["keys_revoked"] == ["theirs"], reply.text
    expect(await w.chat(key=key), 401)
    expect(await dev.get(w.url("")), 404)
    gate.set()
    assert "[DONE]" in await running
    await w.settled()


@suite.case("TL-123")
async def demoted(t):
    w = await pw(t)
    admin, member, _ = await person(t, w, "admin")
    key = (await admin.post(w.url("/keys"), json={"name": "a"})).json()["key"]
    email = address()
    expect(await invite(w, email, "developer", admin), 201)
    expect(await w.owner.patch(w.url(f"/members/{member}"), json={"role": "viewer"}), 204)
    expect(await admin.patch(w.url(""), json={"name": "Late"}), 403)
    expect(await w.chat(key=key), 200)
    invited = (await w.owner.get(w.url("/members"))).json()["invited"]
    assert email not in [i["email"] for i in invited], invited


@suite.case("TL-124")
async def leave(t):
    w = await pw(t)
    dev, member, _ = await person(t, w, "developer")
    key = (await dev.post(w.url("/keys"), json={"name": "a"})).json()["key"]
    expect(await w.chat(key=key), 200)
    expect(await dev.delete(w.url(f"/members/{member}")), 200)
    expect(await w.chat(key=key), 401)
    expect(await dev.get(w.url("")), 404)
    assert len((await w.owner.get(w.url("/requests"))).json()["requests"]) == 1


@suite.case("TL-125")
async def delete_account(t):
    w = await pw(t)
    email = (await w.owner.get("/auth/me")).json()["email"]
    reply = expect(await w.owner.post("/auth/delete-account", json={"typed": email}), 409,
                   "LAST_OWNER")
    assert "Acme" in reply.text, reply.text
    other, _, _ = await person(t, w, "owner")
    expect(await w.chat(), 200)
    expect(await w.owner.post("/auth/delete-account", json={"typed": email}), 204)
    expect(await w.chat(), 401)
    assert len((await other.get(w.url("/requests"))).json()["requests"]) == 1


@suite.case("TL-126")
async def delete_workspace(t):
    w = await pw(t)
    expect(await w.chat(), 200)
    gate = asyncio.Event()
    t.standin.script = paused_stream(gate)
    running = asyncio.create_task(stream_of(w, w.key, gate))
    while len(t.standin.calls) < 2:
        await asyncio.sleep(0.05)
    await w.connect("openai")  # after the calls: a stored connection has no test/model
    expect(await w.owner.post(w.url("/delete"), json={"typed": "wrong"}), 400)
    expect(await w.owner.post(w.url("/delete"), json={"typed": "Acme"}), 204)
    expect(await w.chat(), 401)
    expect(await w.owner.get(w.url("")), 404)
    gate.set()
    await running


suite.skip("TL-126b", "rows erased after 5 minutes: longer than a case may run")


@suite.case("TL-127")
async def suspended(t):
    w = await t.workspace()  # /routing needs the built-in catalog
    dev, _, _ = await person(t, w, "developer")
    gate = asyncio.Event()
    t.standin.script = paused_stream(gate)
    running = asyncio.create_task(stream_of(w, w.key, gate, CATALOG_MODEL))
    while not t.standin.calls:
        await asyncio.sleep(0.05)
    op = {"Authorization": "Bearer system-test-operator-key-00000001"}
    expect(await w.server.client.patch(f"/v1/operator/workspaces/{w.id}",
                                       json={"status": "suspended"}, headers=op), 204)
    expect(await w.chat(), 403, "WORKSPACE_SUSPENDED")
    for reply in (
        await w.owner.post(w.url("/connections"),
                           json={"provider": "openai", "api_key": "sk-made-up-123456"}),
        await w.owner.post(w.url("/keys"), json={"name": "n"}),
        await w.owner.post(w.url(f"/keys/{w.key_id}/replace"), json={}),
        await invite(w, address()),
    ):
        expect(reply, 403, "WORKSPACE_SUSPENDED")
    expect(await w.owner.patch(w.url(""), json={"name": "Still"}), 204)
    expect(await w.owner.put(w.url("/routing/reader"), json={"choice": "off"}), 200)
    gate.set()
    assert "[DONE]" in await running


suite.skip("TL-127b", "own-key limit while suspended: needs own-key spending on; see money cases")


@suite.case("TL-128")
async def rename(t):
    w = await pw(t)
    admin = (await person(t, w, "admin"))[0]
    viewer = (await person(t, w, "viewer"))[0]
    expect(await admin.patch(w.url(""), json={"name": "Renamed"}), 204)
    expect(await viewer.patch(w.url(""), json={"name": "No"}), 403)
    assert (await viewer.get(w.url(""))).json()["name"] == "Renamed"


suite.skip("TL-129", "needs owner: a real Google OAuth client")
suite.skip("TL-130", "needs owner: a real mail service")


@suite.case("TL-226")
async def developers_keys(t):
    w = await pw(t)
    one, two = (await person(t, w, "developer"))[0], (await person(t, w, "developer"))[0]
    admin = (await person(t, w, "admin"))[0]
    key = (await one.post(w.url("/keys"), json={"name": "one"})).json()["id"]
    url = w.url(f"/keys/{key}")
    for reply in (await two.patch(url, json={"paused": True}),
                  await two.post(url + "/replace", json={}), await two.delete(url)):
        expect(reply, 404)
    expect(await one.patch(url, json={"paused": True}), 200)
    expect(await admin.post(url + "/replace", json={}), 200)
    expect(await w.owner.delete(url), 204)


@suite.case("TL-227", 90)
async def key_while_removed(t):
    w = await pw(t)
    for i in range(10):
        dev, member, _ = await person(t, w, "developer")
        make = lambda: dev.post(w.url("/keys"), json={"name": "race"})  # noqa: E731
        drop = lambda: w.owner.delete(w.url(f"/members/{member}"))  # noqa: E731
        calls = (make, drop) if i % 2 else (drop, make)
        replies = await asyncio.gather(calls[0](), calls[1]())
        made = replies[0 if i % 2 else 1]
        assert all(r.status_code < 500 for r in replies), [r.text for r in replies]
        if made.status_code == 201:
            expect(await w.chat(key=made.json()["key"]), 401)


@suite.case("TL-234")
async def two_workspaces(t):
    for cancelled in (False, True):
        one, two = await pw(t), await pw(t)
        email = address("both")
        for w in (one, two):
            expect(await invite(w, email), 201)
        if cancelled:
            expect(await two.owner.delete(two.url(f"/invitations/{email}")), 204)
        results = await asyncio.gather(*(attempt(t, one.server, email) for _ in range(2)))
        assert all(r.status_code == 303 for _, r in results), [r.text for _, r in results]
        mine = (await results[0][0].get("/auth/me")).json()["workspaces"]
        assert len(mine) == (1 if cancelled else 2), mine
        accounts = await t.sql("SELECT id FROM core.accounts WHERE email = $1", email)
        assert len(accounts) == 1, accounts


@suite.case("TL-235")
async def already_member(t):
    w = await pw(t)
    who, _, email = await person(t, w, "viewer")
    await invite(w, email, "admin")
    again = await t.sign_in(w.server, email)
    assert (await again.get(w.url(""))).json()["role"] == "viewer"
    late = address()
    expect(await invite(w, late), 201)
    await t.sql("UPDATE core.invitations SET expires_at = now() - interval '1 day'"
                " WHERE email = $1", late)
    _, reply = await attempt(t, w.server, late)
    assert "NOT_INVITED" in reply.headers["location"], reply.headers


suite.skip("TL-263", "needs a browser: messages on the /workspaces page")

run(suite)
