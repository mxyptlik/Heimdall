"""Connections and many providers: TL-047 to TL-083."""

import asyncio
import json
import sys
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lib.harness import OPERATOR_KEY, Skip, Suite, run

suite = Suite()
GPT = "openai/gpt-5"
CLAUDE = "anthropic/claude-sonnet-5"
PRICE = ("1", "2")
HOSTS = {
    "openrouter": "openrouter.ai", "openai": "api.openai.com", "anthropic": "api.anthropic.com",
    "google-ai-studio": "generativelanguage.googleapis.com", "opencode-go": "opencode.ai",
    "opencode-zen": "opencode.ai", "vercel": "ai-gateway.vercel.sh",
}  # fmt: skip
RAN_OUT = {"error": {"code": "usage_limit_reached", "message": "usage limit reached"}}


def in_an_hour():
    """x-ratelimit-reset is a time (ISO or epoch milliseconds), not a number of seconds."""
    return {"x-ratelimit-reset": (datetime.now(UTC) + timedelta(hours=1)).isoformat()}


def code(reply):
    return reply.status_code, reply.json()["error"].get("code")


def ok(reply):
    assert reply.status_code == 200, reply.text
    return reply


async def two(t, first="openai", second="openrouter", server=None):
    """A workspace whose model openai/gpt-5 is at two connections."""
    w = await t.workspace(server)
    a = await w.connect(first, {GPT: PRICE})
    b = await w.connect(second, {GPT: ("2", "4")})
    return w, a, b


def with_key(request, made):
    """Whether a model call was made with this connection's key."""
    sent = request["headers"]
    return made["secret"] in (sent.get("authorization", "") + sent.get("x-api-key", ""))


def refusing(made, status, body=None, headers=None):
    body = body or {"error": {"message": "refused"}}
    return lambda r: (status, body, headers or {}) if r["method"] == "POST" and with_key(r, made) else None


def used(t):
    return t.standin.calls[-1]


async def served_by(w, model=GPT, **kwargs):
    reply = ok(await w.chat(model, **kwargs))
    return (await w.receipt(reply))["attempts"][-1]["connection_id"]


async def every(w):
    return (await w.owner.get(w.url("/connections"))).json()


@suite.case("TL-047", seconds=60)
async def seven(t):
    w = await t.workspace()
    failed = []
    for provider, host in HOSTS.items():
        model = {"anthropic": CLAUDE, "google-ai-studio": "google/gemini-3.5-flash"}.get(provider, GPT)
        made = await w.connect(provider, {model: PRICE})
        shown = json.dumps(await every(w))
        assert made["secret"] not in shown and made["secret"][-4:] in shown, provider
        stored = await t.sql("SELECT c::text FROM core.connections c WHERE c.id = $1", uuid.UUID(made["id"]))
        assert made["secret"] not in stored[0][0], f"{provider}: key in clear"
        fmt = "messages" if provider == "anthropic" else "chat"
        reply = await w.chat(model, fmt=fmt, headers={"Heimdall-Connection": made["id"]})
        if reply.status_code != 200 or used(t)["host"] != host or not with_key(used(t), made):
            failed.append(f"{provider}: {reply.status_code} {used(t)['host']}")
    assert not failed, failed


@suite.case("TL-048")
async def no_secret(t):
    w = await t.workspace(await t.start(HEIMDALL_CONNECTION_SECRET=""))
    assert (await every(w))["available"] is False
    reply = await w.owner.post(w.url("/connections"), json={"provider": "openai", "api_key": "made-up-key-1"})
    assert code(reply) == (503, "CONNECTIONS_UNAVAILABLE"), reply.text
    assert not await t.sql("SELECT 1 FROM core.connections WHERE workspace_id = $1", w.id)


@suite.case("TL-049")
async def duplicate(t):
    w = await t.workspace()
    await w.connect("openai")
    again = await w.owner.post(w.url("/connections"), json={"provider": "openai", "api_key": "made-up-key-2"})
    assert code(again) == (409, "CONNECTION_EXISTS"), again.text
    short = await w.owner.post(w.url("/connections"), json={"provider": "vercel", "api_key": "1234567"})
    assert code(short) == (400, "INVALID_REQUEST"), short.text


@suite.case("TL-050")
async def several(t):
    w = await t.workspace()
    cheap = await w.connect("openai", {GPT: PRICE})
    await w.connect("openrouter", {GPT: ("9", "9")})
    plan = await w.connect("opencode-go", {GPT: PRICE})
    names = [m["id"] for m in (await w.get("/v1/models")).json()["data"]]
    assert names.count(GPT) == 1
    assert await served_by(w) == plan["id"], "the plan should be first"
    await w.owner.delete(w.url(f"/connections/{plan['id']}"))
    assert await served_by(w) == cheap["id"], "then the cheapest paid one"
    # Two plans by renewal date cannot be made through the API (one plan provider):
    # apps/api/tests/test_choosing_connections.py::test_plan_prefers_earliest_renewal_...


@suite.case("TL-051")
async def header(t):
    w, a, b = await two(t)
    for made in (a, b):
        assert await served_by(w, headers={"Heimdall-Connection": made["id"]}) == made["id"]
    other = await t.workspace()
    theirs = await other.connect("openai")
    before = len(t.standin.calls)
    reply = await w.chat(GPT, headers={"Heimdall-Connection": theirs["id"]})
    assert reply.status_code >= 400 and len(t.standin.calls) == before, reply.text


async def plan_and_paid(t, headers=None):
    w = await t.workspace()
    plan = await w.connect("opencode-go", {GPT: PRICE})
    paid = await w.connect("openrouter", {GPT: PRICE})
    t.standin.refuse = refusing(plan, 429, RAN_OUT, headers)
    return w, plan, paid


async def plan_of(w, made):
    found = (await w.owner.get(w.url("/connections/usage"))).json()["connections"]
    return next(c for c in found if c["id"] == made["id"])


@suite.case("TL-052")
async def used_up_known(t):
    w, plan, paid = await plan_and_paid(t, in_an_hour())
    reply = ok(await w.chat(GPT))
    found = await w.receipt(reply)
    assert found["attempts"][-1]["connection_id"] == paid["id"]
    assert any(a["fallback_why"] and "plan" in a["fallback_why"] for a in found["attempts"]), found["attempts"]
    assert (await w.settled())["spent"] == "0.000100000", "charged more than once"
    before = len(t.standin.calls)
    assert await served_by(w) == paid["id"]
    assert len(t.standin.calls) == before + 1, "the used-up plan was tried again"


@suite.case("TL-053")
async def used_up_unknown(t):
    w, plan, _ = await plan_and_paid(t)
    ok(await w.chat(GPT))
    shown = await plan_of(w, plan)
    assert shown.get("renews_at") is None, shown
    tried = await w.owner.post(w.url(f"/connections/{plan['id']}/try-now"))
    assert tried.status_code < 300, tried.text
    # The doubling waits: apps/api/tests/test_plan_usage*.py (moved clock).


@suite.case("TL-054")
async def try_refused(t):
    w, plan, paid = await plan_and_paid(t, in_an_hour())
    free = await w.owner.post(w.url(f"/connections/{plan['id']}/try-now"))
    assert code(free) == (409, "NOT_LIMITED"), free.text
    ok(await w.chat(GPT))
    known = await w.owner.post(w.url(f"/connections/{plan['id']}/try-now"))
    assert code(known) == (409, "KNOWN_RESET_TIME"), known.text


@suite.case("TL-055")
async def retry_after_hint(t):
    w = await t.workspace()
    only = await w.connect("opencode-go", {GPT: PRICE})
    t.standin.refuse = refusing(only, 429, headers={"Retry-After": "120"})
    reply = await w.chat(GPT)
    assert reply.status_code == 429, reply.text
    shown = await plan_of(w, only)
    assert shown.get("renews_at") is None, f"Retry-After taken as a renewal time: {shown}"


@suite.case("TL-056", seconds=90)
async def renews(t):
    soon = (datetime.now(UTC) + timedelta(seconds=5)).isoformat()
    w, plan, paid = await plan_and_paid(t, {"x-ratelimit-reset": soon})
    head = {"Heimdall-Session": "renew"}
    assert await served_by(w, headers=head) == paid["id"]
    t.standin.refuse = None
    await asyncio.sleep(32)  # past the stored renewal and the server's own 30 s rest
    assert await served_by(w) == plan["id"], "a new conversation should use the renewed plan"
    assert await served_by(w, headers=head) == plan["id"], "should move back between turns"
    # Inside a tool loop: test_integration_e2e.py (moves back only between tool calls).


@suite.case("TL-057")
async def auto_switch(t):
    w, plan, paid = await plan_and_paid(t, in_an_hour())
    path = w.url(f"/connections/{paid['id']}")
    assert (await w.owner.patch(path, json={"auto_switch": False})).status_code == 200
    off = await w.chat(GPT)
    assert off.status_code >= 400, f"switched to paid though off: {off.text[:200]}"
    assert await served_by(w, headers={"Heimdall-Connection": paid["id"]}) == paid["id"]
    await w.owner.patch(path, json={"auto_switch": True})
    assert await served_by(w) == paid["id"]


@suite.case("TL-058")
async def disabled(t):
    w, a, b = await two(t)
    head = {"Heimdall-Session": "off"}
    assert await served_by(w, headers=head) == a["id"]
    path = w.url(f"/connections/{a['id']}")
    await w.owner.patch(path, json={"enabled": False})
    assert await served_by(w, headers=head) == b["id"]
    assert await served_by(w) == b["id"]
    await w.owner.patch(path, json={"enabled": True})
    assert await served_by(w) == a["id"]


async def turn(w, made, off, model=GPT):
    path = w.url(f"/connections/{made['id']}/models-off")
    return await w.owner.put(path, json={"model": model, "off": off})


@suite.case("TL-059")
async def model_off(t):
    w, a, b = await two(t)
    ok(await turn(w, a, True))
    assert await served_by(w) == b["id"]
    ok(await turn(w, b, True))
    named = await w.chat(GPT)
    assert code(named) == (503, "NO_SUITABLE_CONNECTION"), named.text
    unknown = await turn(w, a, True, "made/up")
    assert code(unknown) == (404, "MODEL_NOT_FOUND"), unknown.text
    ok(await turn(w, a, False))
    assert await served_by(w) == a["id"]


async def ordered(w):
    return [c["id"] for c in (await every(w))["connections"]]


async def reorder(w, ids, **params):
    return await w.owner.put(w.url("/connections/order"), json={"connection_ids": ids}, params=params)


@suite.case("TL-060")
async def order(t):
    w, a, b = await two(t)
    c = await w.connect("vercel", {GPT: PRICE})
    new = [c["id"], b["id"], a["id"]]
    ok(await reorder(w, new))
    assert await ordered(w) == new
    assert await served_by(w) == c["id"], "a tie on price should follow the order"
    for ids, status in ((new[:2], 400), ([*new[:2], new[0]], 400), ([*new[:2], str(uuid.uuid4())], 404)):
        reply = await reorder(w, ids)
        assert reply.status_code == status, f"{ids}: {reply.status_code} {reply.text}"
    assert await ordered(w) == new


@suite.case("TL-061")
async def outdated(t):
    w, a, b = await two(t)
    seen = await ordered(w)
    ok(await reorder(w, seen[::-1], seen=seen))
    second = await reorder(w, seen, seen=seen)
    assert code(second) == (409, "CONNECTION_ORDER_CHANGED"), second.text


@suite.case("TL-062")
async def policy(t):
    w = await t.workspace()
    router = await w.connect("openrouter", {GPT: PRICE})
    go = await w.connect("opencode-go", {GPT: PRICE})
    await w.connect("opencode-zen", {GPT: PRICE})
    target = [{"kind": "provider", "id": "openrouter"}]
    saved = await w.routing(connection_mode="only", connection_targets=target)
    assert saved.status_code == 200, saved.text
    assert await served_by(w) == router["id"]
    t.standin.refuse = refusing(router, 503)
    assert (await w.chat(GPT)).status_code >= 400, "`only` used another provider"
    t.standin.refuse = None
    bad = await w.routing(connection_mode="any", connection_targets=target)
    assert bad.status_code == 400, bad.text
    cleared = await w.routing(connection_mode="any", connection_targets=[])
    assert cleared.status_code == 200, cleared.text
    assert await served_by(w) == go["id"]
    other, first, second = await two(t)
    wanted = [{"kind": "provider", "id": "openrouter"}]
    preferred = await other.routing(connection_mode="prefer", connection_targets=wanted)
    assert preferred.status_code == 200, preferred.text
    assert await served_by(other) == second["id"], "`prefer` did not go first"
    t.standin.refuse = refusing(second, 503)
    assert await served_by(other) == first["id"], "`prefer` gave no other"
    t.standin.refuse = None
    group = [{"kind": "provider_group", "id": "opencode"}]
    saved = await w.routing(connection_mode="only", connection_targets=group)
    assert saved.status_code == 200, saved.text
    assert await served_by(w) == go["id"]


async def sent(w, stream):
    """One call by name in a new conversation."""
    return await w.chat(GPT, stream=stream)


@suite.case("TL-063", seconds=120)
async def provider_down(t):
    # 503 is certainly uncharged: the other connection serves, and the failing one rests.
    for stream in (False, True):
        w, a, b = await two(t)
        t.standin.refuse = refusing(a, 503)
        reply = ok(await sent(w, stream))
        assert (await w.receipt(reply))["attempts"][-1]["connection_id"] == b["id"]
        before = len(t.standin.calls)
        assert await served_by(w) == b["id"]
        assert len(t.standin.calls) == before + 1, "the failing connection was not rested"
    t.standin.refuse = None
    # A refused socket is uncharged too.
    closed = await t.start(STANDIN_CLOSED="api.openai.com")
    for stream in (False, True):
        w, a, b = await two(t, server=closed)
        reply = ok(await sent(w, stream))
        assert (await w.receipt(reply))["attempts"][-1]["connection_id"] == b["id"]
        assert (await w.settled())["spent"] == "0.000100000"
    # A 500 and a time-out may have been billed: not tried elsewhere, the hold counts, then rests.
    slow = await t.start(HEIMDALL_PROVIDER_TIMEOUT_S="3")
    for kind in ("500", "timeout"):
        for stream in (False, True):
            w, a, b = await two(t, server=slow)
            if kind == "500":
                t.standin.refuse = refusing(a, 500)
            else:

                async def hold(request, a=a):
                    if request["method"] == "POST" and with_key(request, a):
                        await asyncio.sleep(8)

                t.standin.hold = hold
            before = len(t.standin.calls)
            reply = await sent(w, stream)
            label = f"{kind} stream={stream}"
            assert reply.status_code >= 500, f"{label}: {reply.status_code} {reply.text[:200]}"
            assert len(t.standin.calls) == before + 1, f"{label}: retried"
            usage = await w.settled()
            assert float(usage["spent"]) > 0, f"{label}: hold not counted {usage}"
            assert await served_by(w) == b["id"], f"{label}: the failing connection was not rested"
            t.standin.refuse = t.standin.hold = None


@suite.case("TL-064")
async def all_limited(t):
    for given, most in (("30", 30), (None, None), ("soon", None), ("Wed, 01 Jan 2020 00:00:00 GMT", None),
                        ("99999", 600)):
        w, a, b = await two(t)
        headers = {} if given is None else {"Retry-After": given}
        t.standin.refuse = lambda r, h=headers: (429, {"error": {"message": "slow down"}}, h) \
            if r["method"] == "POST" else None
        reply = await w.chat(GPT)
        assert code(reply) == (429, "PROVIDER_BUSY"), f"{given}: {reply.text}"
        wait = reply.headers.get("retry-after")
        if wait is not None:
            assert 0 <= int(wait) <= 600, f"{given}: {wait}"
        if most:
            assert wait is not None and int(wait) <= most, f"{given}: {wait}"


@suite.case("TL-065")
async def bad_key(t):
    w, a, b = await two(t)
    body = {"error": {"message": "PROVIDER-RAW-TEXT invalid key"}}
    t.standin.refuse = refusing(a, 401, body)
    assert await served_by(w) == b["id"]
    one = await t.workspace()
    only = await one.connect("openai", {GPT: PRICE})
    t.standin.refuse = refusing(only, 401, body)
    reply = await one.chat(GPT)
    assert reply.status_code >= 400 and "PROVIDER-RAW-TEXT" not in reply.text, reply.text
    logs = w.server.logs()
    assert a["secret"] not in logs and only["secret"] not in logs, "a key is in the log"


@suite.case("TL-066")
async def no_money(t):
    w, a, b = await two(t)
    t.standin.refuse = refusing(a, 402, {"error": {"message": "insufficient credits"}})
    assert await served_by(w) == b["id"]
    one = await t.workspace()
    only = await one.connect("openai", {GPT: PRICE})
    t.standin.refuse = refusing(only, 402, {"error": {"message": "insufficient credits"}})
    reply = await one.chat(GPT)
    assert reply.status_code >= 400 and reply.status_code != 400, reply.text


async def not_offered(w, made):
    found = (await every(w))["connections"]
    return [m["model"] for c in found if c["id"] == made["id"] for m in c["not_offered"]]


@suite.case("TL-067")
async def model_refused(t):
    server = await t.start()
    w = await t.workspace(server)
    only = await w.connect("openai", {GPT: PRICE})
    body = {"error": {"code": "model_not_found", "type": "invalid_request_error",
                      "message": "The model `gpt-5` does not exist or you do not have access to it."}}
    t.standin.refuse = refusing(only, 404, body)
    for _ in range(2):
        assert (await w.chat(GPT)).status_code >= 400
    assert GPT in await not_offered(w, only), await every(w)
    await server.stop()
    w.server = await t.start()
    w.owner = await t.sign_in(w.server, (await t.sql(
        "SELECT a.email FROM core.accounts a JOIN core.members m ON m.account_id = a.id"
        " WHERE m.workspace_id = $1", w.id))[0][0])
    assert GPT in await not_offered(w, only), "forgotten after a restart"


@suite.case("TL-068")
async def unclear(t):
    w = await t.workspace()
    only = await w.connect("openai", {GPT: PRICE})
    t.standin.refuse = refusing(only, 403, {"error": {"message": "forbidden"}})
    assert (await w.chat(GPT)).status_code >= 400
    assert await not_offered(w, only) == []


@suite.case("TL-069")
async def no_backup(t):
    w = await t.workspace()
    plan = await w.connect("opencode-go", {GPT: PRICE})
    saved = await w.routing(pinned_model=GPT)
    assert saved.status_code == 200, saved.text
    t.standin.refuse = refusing(plan, 429, RAN_OUT, in_an_hour())
    await w.chat("auto")
    shown = await w.owner.get(w.url("/routing"))
    assert "NO_BACKUP_NOW" in shown.text, shown.text[:400]


suite.skip("TL-072", "not scripted: three list reads are an hour apart at the shortest setting")


@suite.case("TL-073")
async def refresh(t):
    on = await t.start(HEIMDALL_OFFER_INTERVAL_S="60")
    for _ in range(100):
        if any(r["method"] == "GET" and r["host"] == "openrouter.ai" for r in t.standin.seen):
            break
        await asyncio.sleep(0.1)
    assert any(r["host"] == "openrouter.ai" for r in t.standin.seen), "nothing was refreshed"
    await on.stop()
    t.standin.seen.clear()
    await t.start(HEIMDALL_OFFER_INTERVAL_S="0")
    await asyncio.sleep(3)
    lists = [r for r in t.standin.seen if r["method"] == "GET" and r["host"] != "provider"]
    assert not lists, [r["host"] for r in lists]
    log = await t.refuses_to_start(HEIMDALL_OFFER_INTERVAL_S="30")
    assert "HEIMDALL_OFFER_INTERVAL_S" in log


@suite.case("TL-074")
async def maker_keys(t):
    keys = {"OPENAI_API_KEY": "sk-made-up-openai-list", "ANTHROPIC_API_KEY": "sk-made-up-ant-list",
            "GEMINI_API_KEY": "sk-made-up-google-list"}
    hosts = {"api.openai.com", "api.anthropic.com", "generativelanguage.googleapis.com"}
    if (await t.sql("SELECT to_regclass('core.offer_readings')"))[0][0]:
        # Earlier cases read or stored these lists, so none would be due again yet.
        await t.sql("UPDATE core.offer_readings SET next_due = NULL, lease_until = NULL, lease_token = NULL")
    server = await t.start(HEIMDALL_OFFER_INTERVAL_S="60", **keys)
    await asyncio.sleep(8)
    read = {r["host"] for r in t.standin.seen}
    assert hosts <= read, f"keyed lists not read: {hosts - read}"
    assert not any(k in server.logs() for k in keys.values()), "a key is in the log"
    await server.stop()
    # Earlier cases' connections read their own lists with their own keys, which is allowed.
    await t.sql("DELETE FROM core.connections")
    t.standin.seen.clear()
    await t.start(HEIMDALL_OFFER_INTERVAL_S="60")
    await asyncio.sleep(8)
    assert not hosts & {r["host"] for r in t.standin.seen}, "read without a key"
    raise Skip("set and unset passed; a cross-host redirect is not scripted")


@suite.case("TL-075")
async def legacy(t):
    w = await t.workspace()
    ok(await w.chat(GPT))
    assert used(t)["host"] == "provider" and used(t)["headers"]["authorization"] == "Bearer stand-in"


@suite.case("TL-076")
async def openrouter(t):
    w = await t.workspace()
    made = await w.connect("openrouter", {GPT: PRICE})
    for extra in ({}, {"stream": True}, {"tools": [{"type": "function", "function": {
            "name": "f", "parameters": {"type": "object"}}}]}):
        reply = ok(await w.chat(GPT, **extra))
        await w.settled()
        attempt = (await w.receipt(reply))["attempts"][-1]
        assert attempt["connection_id"] == made["id"] and attempt["cost"] is not None, attempt
        if not extra.get("stream"):
            assert attempt["cost"] == "0.000100000", attempt
    raise Skip("stand-in part passed; the live OpenRouter call is not run")


@suite.case("TL-077")
async def direct(t):
    w = await t.workspace()
    for provider, model, formats in (
        ("openai", GPT, ("chat", "responses")),
        ("anthropic", CLAUDE, ("messages",)),
        ("vercel", "openai/gpt-5-mini", ("chat", "responses")),
    ):
        made = await w.connect(provider, {model: PRICE})
        for fmt in formats:
            reply = ok(await w.chat(model, fmt=fmt, headers={"Heimdall-Connection": made["id"]}))
            attempt = (await w.receipt(reply))["attempts"][-1]
            assert attempt["cost"] is not None, f"{provider} {fmt}: {attempt}"
    raise Skip("stand-in part passed; the live Vercel call is not run")


@suite.case("TL-078")
async def failover(t):
    w, a, b = await two(t)
    assert await served_by(w) == a["id"]
    ok(await turn(w, a, True))
    assert await served_by(w) == b["id"]


@suite.case("TL-145", seconds=90)
async def restart(t):
    server = await t.start()
    # A refused model and a used-up plan.
    w, plan, paid = await plan_and_paid(t)
    w.server = server
    refused = await t.workspace(server)
    only = await refused.connect("openai", {GPT: PRICE})
    body = {"error": {"code": "model_not_found", "type": "invalid_request_error",
                      "message": "The model `gpt-5` does not exist or you do not have access to it."}}
    plan_w = await t.workspace(server)
    go = await plan_w.connect("opencode-go", {GPT: PRICE})
    await plan_w.connect("openrouter", {GPT: PRICE})
    t.standin.refuse = lambda r: (
        (404, body, {}) if r["method"] == "POST" and with_key(r, only)
        else (429, RAN_OUT, in_an_hour()) if r["method"] == "POST" and with_key(r, go)
        else None
    )  # fmt: skip
    for _ in range(2):
        assert (await refused.chat(GPT)).status_code >= 400
    ok(await plan_w.chat(GPT))
    limited = await plan_of(plan_w, go)
    assert limited["renews_at"], limited
    # A suspended workspace.
    stopped = await t.workspace(server)
    path = f"/v1/operator/workspaces/{stopped.id}"
    operator = {"Authorization": f"Bearer {OPERATOR_KEY}"}
    made = await server.client.patch(path, json={"status": "suspended"}, headers=operator)
    assert made.status_code == 204, made.text
    # A conversation, and a short rest (503).
    resting, first, second = await two(t, server=server)
    head = {"Heimdall-Session": "kept"}
    assert await served_by(resting, headers=head) == first["id"]
    t.standin.refuse = refusing(first, 503)
    assert await served_by(resting) == second["id"]
    t.standin.refuse = None
    assert await served_by(resting) == second["id"], "not resting before the restart"

    await server.stop()
    again = await t.start()
    for each in (refused, plan_w, stopped, resting):
        each.server = again
        owner = t.browser(again)  # the same signed-in session
        owner.cookies = each.owner.cookies
        each.owner = owner
    assert GPT in await not_offered(refused, only), "the refused model was forgotten"
    assert (await plan_of(plan_w, go))["renews_at"] == limited["renews_at"]
    before = len(t.standin.calls)
    assert await served_by(plan_w) != go["id"]
    assert len(t.standin.calls) == before + 1, "the used-up plan was tried again"
    reply = await stopped.chat(GPT)
    assert code(reply) == (403, "WORKSPACE_SUSPENDED"), reply.text
    assert await served_by(resting) == first["id"], "the short rest was kept"


for number in ("TL-079", "TL-080", "TL-081"):
    suite.skip(number, "live (Google): no live calls in this run")
for number in ("TL-082", "TL-083"):
    suite.skip(number, "live OpenCode: no live calls in this run")

run(suite)
