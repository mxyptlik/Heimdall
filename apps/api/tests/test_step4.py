"""Build step 4: keys, workspaces, sign-in and limits.

Each access fault found in the 2026-12-22 review has a test here.
"""

import asyncio
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Any

import asyncpg
import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from heimdall_api import db
from heimdall_api.access import Access, Limits
from heimdall_api.errors import ApiError
from heimdall_api.ledger import Ledger, Suspended

from .conftest import CHAT, KEY, OPERATOR_KEY, Database, Gateway, Google, Post, Start, Upstream

Json = dict[str, Any]
Browser = httpx.AsyncClient
OPERATOR = {"Authorization": f"Bearer {OPERATOR_KEY}"}


@pytest.fixture
async def gateway(start: Start, google: Google) -> AsyncIterator[Gateway]:
    google.sign = google.usual
    found: Gateway = await start()
    yield found


@pytest.fixture
async def browser(gateway: Gateway) -> AsyncIterator[Callable[[], Browser]]:
    opened: list[Browser] = []

    def new() -> Browser:
        site = str(gateway.client.base_url).rstrip("/")
        opened.append(httpx.AsyncClient(base_url=site, headers={"Origin": site}, timeout=30))
        return opened[-1]

    yield new
    for each in opened:
        await each.aclose()


async def try_sign_in(
    google: Google, visitor: Browser, email: str, return_to: str = "/", **claims: Any
) -> httpx.Response:
    begun = await visitor.get("/auth/sign-in", params={"return_to": return_to})
    assert begun.status_code == 303, begun.text
    state, code = google.approve(begun.headers["location"], email, **claims)
    return await visitor.get("/auth/callback", params={"state": state, "code": code})


type SignIn = Callable[..., Awaitable[tuple[Browser, str]]]


@pytest.fixture
def signed_in(google: Google, browser: Callable[[], Browser]) -> SignIn:
    async def go(email: str, **claims: Any) -> tuple[Browser, str]:
        visitor = browser()
        reply = await try_sign_in(google, visitor, email, **claims)
        assert reply.status_code == 303, reply.text
        return visitor, (await visitor.get("/auth/me")).json()["id"]

    return go


def address(name: str) -> str:
    return f"{name}-{uuid.uuid4().hex[:8]}@gmail.com"


async def new_workspace(gateway: Gateway, owner: str, **limits: Any) -> str:
    body = {"name": "Acme", "owner_email": owner, "cap_usd": "1", **limits}
    made = await gateway.client.post("/v1/operator/workspaces", json=body, headers=OPERATOR)
    assert made.status_code == 201, made.text
    return str(made.json()["id"])


async def new_key(owner: Browser, workspace: str) -> Json:
    made = await owner.post(f"/v1/workspaces/{workspace}/keys", json={"name": "app"})
    assert made.status_code == 201, made.text
    found: Json = made.json()
    return found


async def call(gateway: Gateway, key: str) -> httpx.Response:
    headers = {"Authorization": f"Bearer {key}"}
    return await gateway.client.post("/v1/chat/completions", json=CHAT, headers=headers)


def code_of(reply: httpx.Response) -> tuple[int, str]:
    return reply.status_code, reply.json()["error"]["code"]


# --- Signing in ------------------------------------------------------------------------------


async def test_an_account_needs_an_invitation_and_a_proven_address(
    gateway: Gateway, google: Google, browser: Callable[[], Browser], database: Database
) -> None:
    work = f"owner@{uuid.uuid4().hex[:8]}.example"
    workspace = await new_workspace(gateway, work)
    stranger = await try_sign_in(google, browser(), address("stranger"))
    unproven = await try_sign_in(google, browser(), work, sub="squatter", email_verified=False)
    # A Google account opened long ago with someone else's work address.
    outdated = await try_sign_in(google, browser(), work, sub="squatter")
    assert [code_of(r) for r in (stranger, unproven, outdated)] == [
        (403, "NOT_INVITED"),
        (403, "EMAIL_NOT_VERIFIED"),
        (403, "NOT_INVITED"),
    ]
    assert not await database.rows("SELECT 1 FROM core.accounts WHERE subject = 'squatter'")
    rightful = browser()
    assert (await try_sign_in(google, rightful, work, hd="acme.example")).status_code == 303
    me = (await rightful.get("/auth/me")).json()
    assert me["workspaces"] == [
        {"id": workspace, "name": "Acme", "status": "active", "role": "owner"}
    ]


async def test_people_are_known_by_google_id_not_by_address(
    gateway: Gateway, google: Google, browser: Callable[[], Browser], signed_in: SignIn
) -> None:
    email = address("owner")
    await new_workspace(gateway, email)
    _, first = await signed_in(email, sub="person-1" + email)
    _, moved = await signed_in(address("renamed"), sub="person-1" + email)
    assert moved == first
    other = await try_sign_in(google, browser(), email, sub="person-2" + email)
    assert code_of(other) == (403, "NOT_INVITED")


FORGERIES: dict[str, Json] = {
    "nonce": {"nonce": "other"},
    "audience": {"aud": "another-app"},
    "issuer": {"iss": "https://evil.example"},
    "expired": {"exp": 1},
    "party": {"azp": "another-app"},
}


@pytest.mark.parametrize("fault", [*FORGERIES, "key", "unsigned", "shared-secret"])
async def test_forged_sign_ins_are_refused(
    gateway: Gateway, google: Google, browser: Callable[[], Browser], fault: str
) -> None:
    email = address("owner")
    await new_workspace(gateway, email)
    if fault == "key":
        wrong = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        google.sign = lambda c: jwt.encode(c, wrong, algorithm="RS256", headers={"kid": "1"})
    elif fault == "unsigned":
        google.sign = lambda c: jwt.encode(c, "", algorithm="none", headers={"kid": "1"})
    elif fault == "shared-secret":
        google.sign = lambda c: jwt.encode(c, "s" * 32, algorithm="HS256", headers={"kid": "1"})
    visitor = browser()
    reply = await try_sign_in(google, visitor, email, **FORGERIES.get(fault, {}))
    assert code_of(reply) == (401, "SIGN_IN_FAILED")
    assert (await visitor.get("/auth/me")).status_code == 401


async def test_a_sign_in_belongs_to_the_browser_that_began_it(
    gateway: Gateway, google: Google, browser: Callable[[], Browser]
) -> None:
    email = address("owner")
    await new_workspace(gateway, email)
    attacker, victim = browser(), browser()
    begun = await attacker.get("/auth/sign-in")
    state, code = google.approve(begun.headers["location"], email)
    reply = {"state": state, "code": code}
    assert (await victim.get("/auth/callback", params=reply)).status_code == 400
    await victim.get("/auth/sign-in")  # now the victim has a sign-in of their own under way
    assert (await victim.get("/auth/callback", params=reply)).status_code == 400
    assert (await attacker.get("/auth/callback", params=reply)).status_code == 303
    assert (await attacker.get("/auth/callback", params=reply)).status_code == 400  # used once


@pytest.mark.parametrize(
    ("wanted", "given"),
    [
        ("/console?tab=keys", "/console?tab=keys"),
        ("/\\evil.example", "/"),
        ("//evil.example", "/"),
        ("/\t/evil.example", "/"),
        ("https://evil.example", "/"),
        ("javascript:alert(1)", "/"),
        ("/ok\r\nSet-Cookie: a=b", "/"),
    ],
)
async def test_signing_in_never_leads_to_another_site(
    gateway: Gateway, google: Google, browser: Callable[[], Browser], wanted: str, given: str
) -> None:
    email = address("owner")
    await new_workspace(gateway, email)
    reply = await try_sign_in(google, browser(), email, return_to=wanted)
    assert (reply.status_code, reply.headers["location"]) == (303, given)
    cookie = next(c for c in reply.headers.get_list("set-cookie") if c.startswith("heimdall="))
    assert "HttpOnly" in cookie and "SameSite=lax" in cookie


async def test_other_sites_cannot_act_and_signing_out_works(
    gateway: Gateway, signed_in: SignIn
) -> None:
    email = address("owner")
    workspace = await new_workspace(gateway, email)
    first, _ = await signed_in(email)
    second, _ = await signed_in(email)
    keys = f"/v1/workspaces/{workspace}/keys"
    for origin in ("https://evil.example", "null", ""):
        forged = await first.post(keys, json={"name": "x"}, headers={"Origin": origin})
        assert code_of(forged) == (403, "WRONG_ORIGIN")
    copied = dict(first.cookies)
    assert (await first.post("/auth/sign-out")).status_code == 204
    first.cookies.update(copied)  # a stolen copy of the cookie is dead too
    assert (await first.get("/auth/me")).status_code == 401
    assert (await second.get("/auth/me")).status_code == 200
    third, _ = await signed_in(email)
    await third.post("/auth/sign-out", params={"everywhere": True})
    assert (await second.get("/auth/me")).status_code == 401


# --- Keys and workspaces ---------------------------------------------------------------------


async def test_a_key_works_until_revoked_or_expired(
    gateway: Gateway, upstream: Upstream, signed_in: SignIn, database: Database
) -> None:
    email = address("owner")
    workspace = await new_workspace(gateway, email)
    owner, _ = await signed_in(email)
    made, short = await new_key(owner, workspace), await new_key(owner, workspace)
    assert (await call(gateway, made["key"])).status_code == 200
    listed = await owner.get(f"/v1/workspaces/{workspace}/keys")
    assert made["key"] not in listed.text and listed.json()["keys"][0]["last_used_at"]
    stored = await database.rows("SELECT k::text AS all FROM core.api_keys k")
    assert not any(made["key"] in row["all"] for row in stored)
    await database.rows(
        f"UPDATE core.api_keys SET expires_at = now() WHERE id = '{short['id']}'"  # noqa: S608
    )
    gone = await owner.delete(f"/v1/workspaces/{workspace}/keys/{made['id']}")
    assert gone.status_code == 204
    for key in (made["key"], short["key"], "x", "hd_guess", OPERATOR_KEY):
        assert code_of(await call(gateway, key)) == (401, "UNAUTHENTICATED")
    assert len(upstream.calls) == 1


async def test_a_suspended_workspace_cannot_spend(
    gateway: Gateway, upstream: Upstream, signed_in: SignIn
) -> None:
    email = address("owner")
    workspace = await new_workspace(gateway, email)
    owner, _ = await signed_in(email)
    key = (await new_key(owner, workspace))["key"]
    path = f"/v1/operator/workspaces/{workspace}"

    async def set_status(status: str) -> None:
        done = await gateway.client.patch(path, json={"status": status}, headers=OPERATOR)
        assert done.status_code == 204

    await set_status("suspended")
    assert code_of(await call(gateway, key)) == (403, "WORKSPACE_SUSPENDED")
    usage = await gateway.client.get("/v1/usage", headers={"Authorization": f"Bearer {key}"})
    assert code_of(usage) == (403, "WORKSPACE_SUSPENDED")
    refused = await owner.post(f"/v1/workspaces/{workspace}/keys", json={"name": "x"})
    assert code_of(refused) == (403, "WORKSPACE_SUSPENDED")
    assert upstream.calls == []
    await set_status("active")
    assert (await call(gateway, key)).status_code == 200


async def test_workspaces_cannot_see_each_other(
    gateway: Gateway, upstream: Upstream, signed_in: SignIn
) -> None:
    emails = address("one"), address("two")
    ours, theirs = [await new_workspace(gateway, e) for e in emails]
    me, _ = await signed_in(emails[0])
    them, their_id = await signed_in(emails[1])
    my_key, their_key = await new_key(me, ours), await new_key(them, theirs)
    base = f"/v1/workspaces/{theirs}"
    attempts = [
        me.get(base),
        me.get(f"{base}/keys"),
        me.post(f"{base}/keys", json={"name": "x"}),
        me.delete(f"{base}/keys/{their_key['id']}"),
        me.delete(f"/v1/workspaces/{ours}/keys/{their_key['id']}"),
        me.get(f"{base}/members"),
        me.patch(f"{base}/members/{their_id}", json={"role": "viewer"}),
        me.delete(f"{base}/members/{their_id}"),
        me.post(f"{base}/invitations", json={"email": address("x")}),
        me.delete(f"{base}/invitations/a@b.example"),
    ]
    assert {r.status_code for r in await asyncio.gather(*attempts)} == {404}
    reply = await call(gateway, their_key["key"])
    path = f"/v1/requests/{reply.headers['heimdall-request-id']}"
    mine = {"Authorization": f"Bearer {my_key['key']}"}
    assert (await gateway.client.get(path, headers=mine)).status_code == 404
    outcome = {"source": "user", "result": "success"}
    done = await gateway.client.post(f"{path}/outcome", json=outcome, headers=mine)
    assert done.status_code == 404
    assert (await gateway.client.get("/v1/usage", headers=mine)).json()["spent"] == "0.000000000"
    assert (await them.get(base)).json()["spent"] == "0.000100000"
    # A key is for programs. It cannot manage people or keys.
    assert (await gateway.client.get(f"/v1/workspaces/{ours}", headers=mine)).status_code == 401


async def test_roles_limit_what_people_can_do(gateway: Gateway, signed_in: SignIn) -> None:
    emails = {role: address(role) for role in ("owner", "admin", "developer", "viewer")}
    workspace = await new_workspace(gateway, emails["owner"])
    base = f"/v1/workspaces/{workspace}"
    owner, owner_id = await signed_in(emails["owner"])
    people = {"owner": owner}
    ids = {"owner": owner_id}
    for role in ("admin", "developer", "viewer"):
        invited = {"email": emails[role].upper(), "role": role}
        assert (await owner.post(f"{base}/invitations", json=invited)).status_code == 201
        people[role], ids[role] = await signed_in(emails[role])

    async def status(role: str, method: str, path: str, body: Json | None = None) -> int:
        return (await people[role].request(method, base + path, json=body)).status_code

    new = {"name": "k"}
    guest = {"email": address("guest"), "role": "viewer"}
    for role, keys, invites in (("viewer", 403, 403), ("developer", 201, 403), ("admin", 201, 201)):
        assert await status(role, "GET", "") == 200
        assert await status(role, "POST", "/keys", new) == keys
        assert await status(role, "POST", "/invitations", guest) == invites
    for role in ("admin", "developer", "viewer"):  # nobody can make themselves or a friend owner
        assert await status(role, "PATCH", f"/members/{ids[role]}", {"role": "owner"}) == 403
        assert await status(role, "POST", "/invitations", {**guest, "role": "owner"}) == 403
        assert await status(role, "DELETE", f"/members/{ids['owner']}") == 403
    assert await status("owner", "DELETE", f"/members/{ids['owner']}") == 409
    assert await status("viewer", "DELETE", f"/members/{ids['viewer']}") == 200  # may leave
    assert await status("viewer", "GET", "") == 404


async def test_removal_is_immediate_and_leaves_no_way_back(
    gateway: Gateway, google: Google, browser: Callable[[], Browser], signed_in: SignIn
) -> None:
    owner_email, admin_email, friend = address("owner"), address("admin"), address("friend")
    workspace = await new_workspace(gateway, owner_email)
    base = f"/v1/workspaces/{workspace}"
    owner, _ = await signed_in(owner_email)
    await owner.post(f"{base}/invitations", json={"email": admin_email, "role": "admin"})
    elsewhere = await new_workspace(gateway, admin_email)
    admin, admin_id = await signed_in(admin_email)
    key = await new_key(admin, workspace)
    kept = [await new_key(owner, workspace), await new_key(admin, elsewhere)]
    assert (await call(gateway, key["key"])).status_code == 200
    for email in (friend, admin_email):  # a friend, and a spare way in for later
        await admin.post(f"{base}/invitations", json={"email": email, "role": "admin"})
    removed = await owner.delete(f"{base}/members/{admin_id}")
    assert removed.json() == {"keys_revoked": ["app"]}
    assert code_of(await call(gateway, key["key"])) == (401, "UNAUTHENTICATED")
    assert [(await call(gateway, k["key"])).status_code for k in kept] == [200, 200]
    assert (await admin.get(base)).status_code == 404
    assert (await try_sign_in(google, browser(), friend)).status_code == 403
    again, _ = await signed_in(admin_email)
    assert (await again.get(base)).status_code == 404


async def test_two_owners_cannot_remove_each_other_at_once(
    gateway: Gateway, signed_in: SignIn
) -> None:
    emails = address("one"), address("two")
    workspace = await new_workspace(gateway, emails[0])
    base = f"/v1/workspaces/{workspace}"
    one, one_id = await signed_in(emails[0])
    await one.post(f"{base}/invitations", json={"email": emails[1], "role": "owner"})
    two, two_id = await signed_in(emails[1])
    demote = {"role": "viewer"}
    replies = await asyncio.gather(
        one.patch(f"{base}/members/{two_id}", json=demote),
        two.patch(f"{base}/members/{one_id}", json=demote),
    )
    assert sorted(r.status_code for r in replies) == [204, 403]


async def test_an_invitation_is_emailed_and_says_if_it_was_not(
    gateway: Gateway, post: Post, signed_in: SignIn, database: Database
) -> None:
    post.sent.clear()
    email, friend = address("owner"), address("friend")
    workspace = await new_workspace(gateway, email)
    owner, _ = await signed_in(email)
    path = f"/v1/workspaces/{workspace}/invitations"
    made = await owner.post(path, json={"email": friend, "role": "admin"})
    assert (made.status_code, made.json()) == (201, {"emailed": True})
    assert [to for to, _ in post.sent] == [email, friend]
    text = post.sent[1][1]
    assert f'{email} has invited you to join the workspace "Acme" as an admin' in text
    assert f"{gateway.client.base_url}/workspaces".replace("//work", "/work") in text
    post.refuse = True
    unsent = await owner.post(path, json={"email": address("other")})
    post.refuse = False
    assert (unsent.status_code, unsent.json()) == (201, {"emailed": False})
    for bad in ("a@b.example\r\nBcc: x@y.example", "nobody", "a b@c.example"):
        assert (await owner.post(path, json={"email": bad})).status_code == 400
    await database.rows("UPDATE core.workspaces SET invites_sent = 49 WHERE invites_sent = 2")
    replies = await asyncio.gather(
        *(owner.post(path, json={"email": address("many")}) for _ in range(4))
    )
    assert sorted(r.status_code for r in replies) == [201, 429, 429, 429]


async def test_people_see_a_page_when_signing_in_fails(
    gateway: Gateway, google: Google, browser: Callable[[], Browser]
) -> None:
    visitor = browser()
    visitor.headers["Accept"] = "text/html,*/*"
    reply = await try_sign_in(google, visitor, address("stranger"))
    assert reply.status_code == 303
    assert reply.headers["location"] == "/workspaces?problem=NOT_INVITED"


# --- Limits ------------------------------------------------------------------------------------


async def limited_key(gateway: Gateway, signed_in: SignIn, **limits: int) -> str:
    email = address("owner")
    workspace = await new_workspace(gateway, email, **limits)
    owner, _ = await signed_in(email)
    return str((await new_key(owner, workspace))["key"])


async def test_the_minute_limit_is_exact_and_per_workspace(
    gateway: Gateway, upstream: Upstream, signed_in: SignIn, database: Database
) -> None:
    limited = await limited_key(gateway, signed_in, requests_per_minute=5)
    other = await limited_key(gateway, signed_in, requests_per_minute=5)
    (row,) = await database.rows("SELECT extract(second FROM now())::float AS second")
    if row["second"] > 45:  # keep the whole burst inside one clock minute
        await asyncio.sleep(60.5 - row["second"])
    replies = await asyncio.gather(*(call(gateway, limited) for _ in range(30)))
    assert sorted(r.status_code for r in replies) == [200] * 5 + [429] * 25
    refused = next(r for r in replies if r.status_code == 429)
    assert code_of(refused) == (429, "TOO_MANY_REQUESTS")
    assert 1 <= int(refused.headers["retry-after"]) <= 60
    assert len(upstream.calls) == 5
    assert (await call(gateway, other)).status_code == 200
    await database.rows(
        "UPDATE core.workspaces SET minute_start = minute_start - interval '1 minute'"
    )
    assert (await call(gateway, limited)).status_code == 200


async def test_the_running_limit_is_exact_and_frees_up(
    gateway: Gateway, upstream: Upstream, signed_in: SignIn
) -> None:
    key = await limited_key(gateway, signed_in, concurrent_requests=3)
    upstream.delay = 3
    replies = await asyncio.gather(*(call(gateway, key) for _ in range(12)))
    assert sorted(r.status_code for r in replies) == [200] * 3 + [429] * 9
    refused = next(r for r in replies if r.status_code == 429)
    assert code_of(refused) == (429, "TOO_MANY_RUNNING")
    upstream.delay = 0
    assert (await call(gateway, key)).status_code == 200


# --- The operator ------------------------------------------------------------------------------


async def test_only_the_operator_key_opens_operator_routes(
    gateway: Gateway, signed_in: SignIn
) -> None:
    email = address("owner")
    workspace = await new_workspace(gateway, email)
    owner, _ = await signed_in(email)
    path = f"/v1/operator/workspaces/{workspace}"
    raise_cap = {"cap_usd": "999"}
    for client, headers in ((owner, {}), (gateway.client, {"Authorization": f"Bearer {KEY}"})):
        reply = await client.patch(path, json=raise_cap, headers=headers)
        assert code_of(reply) == (401, "UNAUTHENTICATED")
    for bad in ({"cap_usd": "-1"}, {"cap_usd": "lots"}, {"requests_per_minute": 0}, {"x": 1}):
        reply = await gateway.client.patch(path, json=bad, headers=OPERATOR)
        assert reply.status_code == 400
    assert (await owner.get(f"/v1/workspaces/{workspace}")).json()["cap"] == "1.000000000"
    assert (await gateway.client.patch(path, json=raise_cap, headers=OPERATOR)).status_code == 204
    assert (await owner.get(f"/v1/workspaces/{workspace}")).json()["cap"] == "999.000000000"
    fixed = "/v1/operator/workspaces/shared"
    reply = await gateway.client.patch(fixed, json=raise_cap, headers=OPERATOR)
    assert code_of(reply) == (409, "SET_BY_ENVIRONMENT")


@pytest.fixture
async def pool() -> AsyncIterator[db.Database]:
    from .conftest import new_database

    async with new_database() as found:
        pool = await db.connect(found.url)
        await db.migrate(pool)
        yield pool
        await pool.close()


async def test_a_restart_replaces_the_key_but_keeps_a_suspension(pool: db.Database) -> None:
    access = Access(pool)
    limits = Limits(10, 5, 5)
    await access.set_environment("w", limits, "old" * 10)
    assert await access.workspace_for("old" * 10) == "w"
    await access.set_environment("w", limits, "new" * 10)
    assert await access.workspace_for("new" * 10) == "w"
    with pytest.raises(ApiError, match="valid API key"):
        await access.workspace_for("old" * 10)
    # Another server on the same database keeps its own key, and cannot take this one.
    await access.set_environment("v", limits, "two" * 10)
    assert await access.workspace_for("new" * 10) == "w"
    with pytest.raises(RuntimeError, match="another workspace"):
        await access.set_environment("v", limits, "new" * 10)
    assert await access.workspace_for("two" * 10) == "v"
    await access.change_workspace("w", "suspended", None, None, None)
    await access.set_environment("w", limits, "new" * 10)
    with pytest.raises(ApiError, match="suspended"):
        await access.workspace_for("new" * 10)
    # A call let in just before the suspension still cannot reserve money.
    with pytest.raises(Suspended):
        await Ledger(pool, 60).reserve("w", "m", 1, b"h", "key", "chat", "m", {}, None)
    assert await pool.fetchval("SELECT count(*) FROM core.requests") == 0


async def test_an_old_setting_cannot_bring_back_a_replaced_key(pool: db.Database) -> None:
    access = Access(pool)
    await access.set_environment("w", Limits(10, 5, 5), "old" * 10)
    await access.set_environment("w", Limits(7, 3, 3), "new" * 10)
    # A server still holding the old setting restarts.
    with pytest.raises(asyncpg.PostgresError, match="was replaced"):
        await access.set_environment("w", Limits(10, 5, 5), "old" * 10)
    assert await access.workspace_for("new" * 10) == "w"
    with pytest.raises(ApiError, match="valid API key"):
        await access.workspace_for("old" * 10)
    row = await pool.fetchrow(
        "SELECT cap_nanos, requests_per_minute FROM core.workspaces WHERE id = 'w'"
    )
    assert row is not None and tuple(row) == (7, 3)
    # The current setting still starts.
    await access.set_environment("w", Limits(8, 3, 3), "new" * 10)
