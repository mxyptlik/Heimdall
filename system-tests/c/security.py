"""API security: headers and cookies, hostile input, wrong keys. TL-215 to TL-217."""

import asyncio
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lib.harness import MODEL, OPERATOR_KEY, Suite, run  # noqa: E402

suite = Suite()
INSIDE = ["http://127.0.0.1:1/x", "http://169.254.169.254/latest", "http://10.0.0.1/",
          "http://[::1]:1/", "file:///etc/hostname"]  # fmt: skip


@suite.case("TL-215")
async def headers_and_cookie(t):
    w = await t.workspace()
    replies = {
        "health": await w.server.client.get("/healthz"),
        "catalog": await w.server.client.get("/v1/catalog"),
        "chat": await w.chat(model="auto"),
        "usage": await w.get("/v1/usage"),
        "wrong key": await w.get("/v1/usage", key="made-up-wrong-key"),
        "missing": await w.server.client.get("/no-such-made-up"),
        "workspace": await w.owner.get(w.url("")),
        "bad body": await w.post("/v1/chat/completions", b"{"),
    }
    wrong = []
    for name, reply in replies.items():
        if reply.headers.get("x-content-type-options") != "nosniff":
            wrong.append(f"{name}: no nosniff")
        want = "public, max-age=300" if name == "catalog" else "no-store"
        if reply.headers.get("cache-control") != want:
            wrong.append(f"{name}: cache-control {reply.headers.get('cache-control')!r}")
    begun = await t.browser(w.server).get("/auth/sign-in")
    cookie = begun.headers.get("set-cookie", "").lower()
    if "httponly" not in cookie or "samesite=lax" not in cookie:
        wrong.append(f"cookie: {cookie[:80]}")
    assert not wrong, "; ".join(wrong)


@suite.case("TL-216", 120)
async def injection_and_fetch(t):
    w = await t.workspace()
    other = await t.workspace()
    hostile = ["' OR 1=1 --", "1;DROP TABLE core.requests", "%00", "../../etc", "x" * 5000]
    bad = []

    def check(what, reply):
        if reply.status_code >= 500:
            bad.append(f"{what}: {reply.status_code}")

    for value in hostile:
        check("receipt id", await w.get(f"/v1/requests/{value[:200]}"))
        for name in ("model", "state", "before", "key", "person", "since"):
            check(
                f"filter {name}",
                await w.owner.get(w.url("/requests"), params={name: value}),
            )
        for name in ("period", "by", "key"):
            check(f"usage {name}", await w.owner.get(w.url("/usage"), params={name: value}))
        check("search", await w.server.client.get("/v1/catalog", params={"q": value}))
        check("model", await w.chat(model=value))
        check("idempotency", await w.chat(model="auto", headers={"Idempotency-Key": value[:200]}))
        check("member", await w.owner.delete(w.url(f"/members/{value[:100]}")))
    nul = {"model": "auto", "messages": [{"role": "user", "content": "made\u0000up"}]}
    check("nul text", await w.post("/v1/chat/completions", nul))
    for address in INSIDE:
        part = [{"type": "image_url", "image_url": {"url": address}}]
        body = {"model": "auto", "messages": [{"role": "user", "content": part}]}
        check(f"image {address}", await w.post("/v1/chat/completions", body))
    # Heimdall itself fetches nothing named by a caller, and the key goes to no one else.
    fetched = [r for r in t.standin.seen if r["method"] == "GET" and r["host"] in
               ("169.254.169.254", "10.0.0.1")]  # fmt: skip
    assert not fetched, f"fetched an internal address: {fetched[:2]}"
    for request in t.standin.seen:
        assert w.key not in str(request["headers"]), f"the caller's key went to {request['host']}"
    assert (await other.get("/v1/usage")).status_code == 200
    assert not bad, "; ".join(bad[:8])
    log = w.server.logs()
    assert "syntax error" not in log.lower(), "an SQL error in the server log"


@suite.case("TL-217", 240)
async def guessing_and_abuse(t):
    server = await t.start(pool_file=True)
    w = await t.workspace(server)
    codes: dict[int, int] = {}
    for n in range(45):
        reply = await w.get("/v1/usage", key=f"made-up-guess-{n:04d}-padding-padding")
        codes[reply.status_code] = codes.get(reply.status_code, 0) + 1
    # The server slows one address after 30 wrong keys a minute (429); the case list says 401.
    assert set(codes) <= {401, 429} and codes.get(401, 0) >= 30, codes
    print(f"  TL-217 note: replies to 45 wrong keys: {codes}")
    began = time.monotonic()
    valid, *_ = await asyncio.gather(
        w.chat(model=MODEL),
        *(w.get("/v1/usage", key=f"made-up-more-{n:04d}-padding") for n in range(200)),
    )
    assert valid.status_code == 200, f"a good key was held back: {valid.text[:200]}"
    assert time.monotonic() - began < 30
    visitor = t.browser(server)
    for params in ({}, {"state": "a"}, {"code": "b"}, {"state": "a", "code": "b"}):
        reply = await visitor.get("/auth/callback", params=params)
        assert reply.status_code in (400, 401), f"{params}: {reply.status_code} {reply.text[:120]}"
        page = await visitor.get("/auth/callback", params=params, headers={"Accept": "text/html"})
        assert page.status_code == 303 and "problem=" in page.headers["location"], page.status_code
    begun = await visitor.get("/auth/sign-in")
    state, _ = t.standin.google.approve(begun.headers["location"], "made-up@gmail.com")
    forged = await visitor.get("/auth/callback", params={"state": state, "code": "forged"})
    assert forged.status_code == 401, f"forged code: {forged.status_code}"
    operator = await server.client.get(
        "/v1/operator/workspaces", headers={"Authorization": f"Bearer {OPERATOR_KEY}x"}
    )
    assert operator.status_code in (401, 429), operator.status_code
    assert (await server.client.get("/healthz")).status_code == 200


run(suite)
