"""Money, caps and limits: TL-084 to TL-101."""

import asyncio
import sys
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lib.harness import CHAT, OPERATOR_KEY, PATHS, Skip, Suite, run, text_stream

from heimdall_api.offer import Price, When

suite = Suite()
OP = {"Authorization": f"Bearer {OPERATOR_KEY}"}
GPT = "openai/gpt-5"
COST = "0.000100000"


def code(reply):
    return reply.status_code, reply.json()["error"].get("code")


def ok(reply):
    assert reply.status_code == 200, reply.text
    return reply


async def table(t, cap="1", env=None, **limits):
    await t.clear_model_lists()
    server = await t.start(pool_file=True, **(env or {}))
    return await t.workspace(server, cap=cap, **limits)


async def held_by_one(t, w):
    """How much one CHAT call holds: watched while the stand-in is slow."""
    t.standin.delay = 1
    running = asyncio.create_task(w.post(PATHS["chat"], CHAT))
    for _ in range(50):
        await asyncio.sleep(0.05)
        held = Decimal((await w.usage())["held"])
        if held:
            break
    ok(await running)
    t.standin.delay = 0
    assert held > 0, "nothing was held"
    return held


async def set_cap(w, cap):
    made = await w.server.client.patch(f"/v1/operator/workspaces/{w.id}", json={"cap_usd": cap}, headers=OP)
    assert made.status_code == 204, made.text


@suite.case("TL-084")
async def hold(t):
    w = await table(t)
    held = await held_by_one(t, w)
    after = await w.settled()
    assert after["spent"] == COST and held > Decimal(COST), (held, after)


@suite.case("TL-085")
async def cap(t):
    w = await table(t, cap="0.000001")
    reply = await w.post(PATHS["chat"], CHAT)
    assert code(reply) == (402, "BUDGET_EXCEEDED"), reply.text
    assert t.standin.calls == [] and (await w.usage())["spent"] == "0.000000000"


@suite.case("TL-086")
async def busy(t):
    w = await t.workspace()
    saved = await w.routing(models=[GPT, "openai/gpt-5-mini"])
    assert saved.status_code == 200, saved.text
    head = {"Heimdall-Session": "busy", "Heimdall-Task": "change-codebase"}
    asked = [{"role": "user", "content": "read the file"}]
    first = ok(await w.post(PATHS["chat"], {"model": "auto", "messages": asked}, headers=head))
    spent = Decimal((await w.settled())["spent"])
    t.standin.delay = 3
    running = asyncio.create_task(w.chat(GPT, max_tokens=8000))
    for _ in range(40):
        await asyncio.sleep(0.05)
        held = Decimal((await w.usage())["held"])
        if held:
            break
    assert held, "nothing was held"
    await set_cap(w, f"{spent + held + Decimal('0.000001'):.9f}")
    call = {"id": "c1", "type": "function", "function": {"name": "f", "arguments": "{}"}}
    asked += [{"role": "assistant", "content": None, "tool_calls": [call]},
              {"role": "tool", "tool_call_id": "c1", "content": "text"}]  # fmt: skip
    second = await w.post(PATHS["chat"], {"model": "auto", "max_tokens": 100, "messages": asked},
                          headers=head)  # fmt: skip
    assert code(second) == (429, "BUDGET_BUSY"), (first.headers["heimdall-model"], second.text)
    ok(await running)


async def race(t, w, key, expected, rounds, reset):
    """Two calls at the same instant with room for one, again and again."""
    bad = []
    for number in range(rounds):
        await reset()
        t.standin.delay = 0.1
        pair = await asyncio.gather(*(w.post(PATHS["chat"], CHAT, key=key) for _ in range(2)))
        got = sorted((r.status_code, "" if r.status_code == 200 else r.json()["error"]["code"]) for r in pair)
        if not (got[0][0] == 200 and got[1] in expected):
            bad.append((number, got))
        await w.settled()
    assert not bad, f"{len(bad)} of {rounds} rounds wrong, first {bad[:2]}"


@suite.case("TL-087", seconds=90)
async def cap_race(t):
    w = await table(t, env={"HEIMDALL_WORKERS": "2"})
    held = await held_by_one(t, w)

    async def reset():
        await t.sql("UPDATE core.workspaces SET spent_nanos = 0 WHERE id = $1", w.id)

    await reset()
    await set_cap(w, f"{held * Decimal('1.5'):.9f}")
    await race(t, w, None, [(402, "BUDGET_EXCEEDED"), (429, "BUDGET_BUSY")], 50, reset)


@suite.case("TL-088", seconds=90)
async def key_race(t):
    w = await table(t, env={"HEIMDALL_WORKERS": "2"})
    held = await held_by_one(t, w)
    limit = f"{held * Decimal('1.5'):.9f}"
    made: list[str] = []

    async def reset():
        made[:] = [(await w.new_key(limit_usd=limit))["key"]]

    bad = []
    for number in range(50):  # a fresh key each round, so its limit has room for one
        await reset()
        t.standin.delay = 0.1
        pair = await asyncio.gather(*(w.post(PATHS["chat"], CHAT, key=made[0]) for _ in range(2)))
        got = sorted((r.status_code, "" if r.status_code == 200 else r.json()["error"]["code"]) for r in pair)
        if got != [(200, ""), (402, "KEY_LIMIT_EXCEEDED")]:
            bad.append((number, got))
        await w.settled()
    assert not bad, f"{len(bad)} of 50 rounds wrong, first {bad[:2]}"


@suite.case("TL-089")
async def periods(t):
    w = await table(t)
    held = await held_by_one(t, w)
    for period, back in ((None, "40 days"), ("day", "2 days"), ("week", "8 days"), ("month", "40 days")):
        key = await w.new_key(limit_usd=f"{held + Decimal('0.00001'):.9f}", limit_period=period)
        ok(await w.post(PATHS["chat"], CHAT, key=key["key"]))
        await w.settled()
        full = await w.post(PATHS["chat"], CHAT, key=key["key"])
        assert code(full) == (402, "KEY_LIMIT_EXCEEDED"), f"{period}: {full.text}"
        columns = await t.sql(
            "SELECT column_name FROM information_schema.columns WHERE table_schema = 'core'"
            " AND table_name = 'api_keys' AND data_type LIKE '%timestamp%'"
            " AND column_name ~ 'period|since|start'")
        if not columns:
            raise Skip("limits fill; moving the clock is not possible from outside")
        for (name,) in columns:
            await t.sql(f"UPDATE core.api_keys SET {name} = {name} - interval '{back}' WHERE id::text = $1",
                        key["id"])
        again = await w.post(PATHS["chat"], CHAT, key=key["key"])
        assert again.status_code == (402 if period is None else 200), f"{period}: {again.text}"


@suite.case("TL-090", seconds=90)
async def per_minute(t):
    w = await table(t, requests_per_minute=5)
    other = await t.workspace(w.server)
    by_key = (await other.new_key(requests_per_minute=5))["key"]
    server_wide = await table(t, env={"HEIMDALL_REQUESTS_PER_MINUTE": "5"})
    cases = (("workspace", w, None), ("key", other, by_key), ("server", server_wide, None))
    for name, who, key in cases:
        replies = await asyncio.gather(*(who.post(PATHS["chat"], CHAT, key=key) for _ in range(10)))
        codes = sorted(r.status_code for r in replies)
        assert codes == [200] * 5 + [429] * 5, f"{name}: {codes}"
        refused = next(r for r in replies if r.status_code == 429)
        assert code(refused)[1] == "TOO_MANY_REQUESTS" and refused.headers.get("retry-after"), name
    await asyncio.sleep(61)
    ok(await w.post(PATHS["chat"], CHAT))


@suite.case("TL-091", seconds=120)
async def at_once(t):
    w = await table(t, concurrent_requests=2)
    t.standin.delay = 1.5
    replies = await asyncio.gather(*(w.post(PATHS["chat"], CHAT) for _ in range(3)))
    assert sorted(r.status_code for r in replies) == [200, 200, 429], [r.text[:80] for r in replies]
    refused = next(r for r in replies if r.status_code == 429)
    assert code(refused)[1] == "TOO_MANY_RUNNING" and refused.headers.get("retry-after")
    t.standin.delay = 3
    left = [asyncio.create_task(w.post(PATHS["chat"], CHAT)) for _ in range(2)]
    await asyncio.sleep(0.8)
    for each in left:
        each.cancel()
    # A call that is not streamed runs to its end for the bill, and holds its slot until then.
    assert code(await w.post(PATHS["chat"], CHAT))[1] == "TOO_MANY_RUNNING"
    await asyncio.sleep(3)
    t.standin.delay = 0
    ok(await w.post(PATHS["chat"], CHAT))
    # A cancelled stream frees its slot at once.
    await set_running(w, 1)
    never = asyncio.Event()
    t.standin.script = lambda path, body: [text_stream("chat")[0], never]
    async with w.server.client.stream(
        "POST", PATHS["chat"], json={**CHAT, "stream": True},
        headers={"Authorization": f"Bearer {w.key}"},
    ) as live:
        assert live.status_code == 200
        chunks = live.aiter_bytes()  # kept: dropping the iterator would close the stream
        await anext(chunks)
        assert code(await w.post(PATHS["chat"], CHAT))[1] == "TOO_MANY_RUNNING"
    t.standin.script = None
    await w.settled()
    ok(await w.post(PATHS["chat"], CHAT))
    # A crashed server's slot: the lease runs out and the next server frees it.
    t.standin.delay = 30
    lost = asyncio.create_task(w.post(PATHS["chat"], CHAT))
    before = len(t.standin.calls)
    while len(t.standin.calls) == before:
        await asyncio.sleep(0.05)
    await w.server.stop()
    await asyncio.gather(lost, return_exceptions=True)
    t.standin.delay = 0
    w.server = await t.start(pool_file=True)
    early = await w.post(PATHS["chat"], CHAT)
    assert code(early)[1] == "TOO_MANY_RUNNING", early.text
    await t.sql("UPDATE core.attempts SET lease_expires_at = now() WHERE state = 'held'")
    await w.settled()
    ok(await w.post(PATHS["chat"], CHAT))


async def set_running(w, number):
    made = await w.server.client.patch(
        f"/v1/operator/workspaces/{w.id}", json={"concurrent_requests": number}, headers=OP
    )
    assert made.status_code == 204, made.text


def silent(t, generation=None):
    """Make the stand-in answer with no usage, so the cost stays unknown."""
    said = {k: v for k, v in t.standin.usual("/chat/completions", {}).items() if k != "usage"}
    said["id"] = generation
    if generation is None:
        del said["id"]
    head = {"x-generation-id": generation} if generation else {}
    t.standin.reply = lambda r: (200, said, head) if r["method"] == "POST" else None


def asked(t, generation):
    return [r for r in t.standin.seen if r["method"] == "GET" and r["query"] == f"id={generation}"]


async def until(check, seconds=30):
    for _ in range(int(seconds * 10)):
        if await check():
            return
        await asyncio.sleep(0.1)
    raise AssertionError("not reached in time")


async def spent_is(w, amount):
    async def check():
        return Decimal((await w.usage())["spent"]) == Decimal(amount)

    await until(check)


@suite.case("TL-092", seconds=150)
async def unknown_cost(t):
    w = await table(t)
    held = await held_by_one(t, w)
    price = {"total_cost": 0.000321}

    async def fresh(generation):
        await t.sql("UPDATE core.workspaces SET spent_nanos = 0 WHERE id = $1", w.id)
        silent(t, generation)
        ok(await w.post(PATHS["chat"], CHAT))
        await spent_is(w, held)

    # The lookup answers later: the hold is corrected.
    await fresh("gen-late")

    async def tried():
        return bool(asked(t, "gen-late"))

    await until(tried)
    assert Decimal((await w.usage())["spent"]) == held
    t.standin.lookups["gen-late"] = price
    await spent_is(w, "0.000321")
    # No provider request id: nothing to ask about, the hold stays.
    await fresh(None)
    # The lookup answers only after 24 h: the hold stays.
    await fresh("gen-old")
    await t.sql("UPDATE core.attempts SET finished_at = now() - interval '25 hours'"
                " WHERE provider_request_id = 'gen-old'")
    t.standin.lookups["gen-old"] = price
    await asyncio.sleep(8)
    assert Decimal((await w.usage())["spent"]) == held
    # A provider that cannot be asked (a direct connection): the hold stays.
    other = await t.workspace()
    await other.connect("openai", {GPT: ("1", "2")})
    silent(t, "gen-direct")
    t.standin.lookups["gen-direct"] = price
    ok(await other.chat(GPT))
    first = (await other.settled())["spent"]
    await asyncio.sleep(8)
    assert not asked(t, "gen-direct") and (await other.usage())["spent"] == first != "0.000321000"


@suite.case("TL-093")
async def calculated(t):
    w = await t.workspace()
    model = "anthropic/claude-sonnet-5"
    await w.connect("anthropic")
    long = When(above_tokens=1000)
    prices = tuple(
        Price(what=what, usd=Decimal(usd), when=when)
        for what, usd, when in (
            ("input", "3", When()), ("output", "15", When()),
            ("cache_read", "0.3000001", When()), ("cache_write", "3.750001", When()),
            ("input", "6", long), ("output", "30", long),
            ("cache_read", "0.6", long), ("cache_write", "7.5", long),
        )
    )  # fmt: skip
    await t.offers("anthropic", {model: ("3", "15")}, prices=prices)
    for fresh, expected in ((600, "0.002370002"), (601, "0.004746000")):
        usage = {"input_tokens": fresh, "cache_read_input_tokens": 300,
                 "cache_creation_input_tokens": 100, "output_tokens": 7}  # fmt: skip
        said = {**t.standin.usual("/messages", {"model": model}), "usage": usage}
        t.standin.reply = lambda r, said=said: (200, said, {}) if r["method"] == "POST" else None
        reply = ok(await w.chat(model, fmt="messages"))
        attempt = (await w.receipt(reply))["attempts"][-1]
        assert attempt["cost_source"] == "calculated", attempt
        assert attempt["cost"] == expected, f"{fresh}: {attempt['cost']}"


@suite.case("TL-094")
async def over_hold(t):
    w = await table(t)
    t.standin.cost = "0.5"
    reply = ok(await w.post(PATHS["chat"], CHAT))
    assert (await w.settled())["spent"] == "0.500000000"
    assert (await w.receipt(reply))["cost"] == "0.500000000"
    logs = w.server.logs()
    assert "hold" in logs.lower() or "over" in logs.lower(), "nothing logged"


async def own(t, spend, plan="openai"):
    """A catalog server with own-key spending on or off, and one own connection."""
    env = {"HEIMDALL_OWN_KEY_SPEND": spend} if spend else {}
    w = await t.workspace(await t.start(**env))
    await w.connect(plan, {GPT: ("1", "2")})
    return w


async def own_limit(w, amount):
    return await w.owner.put(w.url("/own-key-limit"), json={"limit_usd": amount})


@suite.case("TL-095")
async def own_off(t):
    w = await own(t, "")
    ok(await w.chat(GPT))
    after = await w.settled()
    assert Decimal(after["spent"]) > 0 and "own_key" not in after, after


def paid_calls(t):
    return [r["host"] for r in t.standin.calls if r["host"] == "openrouter.ai"]


@suite.case("TL-096", seconds=90)
async def own_on(t):
    w = await own(t, "on")
    assert (await own_limit(w, "1")).status_code == 204
    await set_cap(w, "0")  # The cap is not what pays for these.
    ok(await w.chat(GPT))
    after = await w.settled()
    assert after["spent"] == "0.000000000" and Decimal(after["own_key"]["spent"]) > 0, after
    assert (await own_limit(w, "0")).status_code == 204
    full = await w.chat(GPT)
    assert full.status_code == 402, full.text
    assert (await own_limit(w, "1")).status_code == 204
    key = (await w.new_key(limit_usd="0"))["key"]
    assert code(await w.chat(GPT, key=key)) == (402, "KEY_LIMIT_EXCEEDED")

    # After a plan switch, and as the backup of a paid connection that fails.
    for first, status, body in (
        ("opencode-go", 429, {"error": {"code": "usage_limit_reached", "message": "limit"}}),
        ("openai", 503, {"error": {"message": "down"}}),
    ):
        w = await own(t, "on", plan=first)
        await w.connect("openrouter", {GPT: ("2", "4")})
        await set_cap(w, "0")
        host = "opencode.ai" if first == "opencode-go" else "api.openai.com"
        later = (datetime.now(UTC) + timedelta(hours=1)).isoformat()
        t.standin.refuse = lambda r, host=host, status=status, body=body, later=later: (
            (status, body, {"x-ratelimit-reset": later})
            if r["method"] == "POST" and r["host"] == host
            else None
        )
        assert (await own_limit(w, "1")).status_code == 204
        before = len(paid_calls(t))
        ok(await w.chat(GPT))
        after = await w.settled()
        assert len(paid_calls(t)) == before + 1, f"{first}: the other connection was not used"
        assert after["spent"] == "0.000000000" and Decimal(after["own_key"]["spent"]) > 0, after
        limited = (await w.new_key(limit_usd="0"))["key"]
        refused = await w.chat(GPT, key=limited)
        assert code(refused) == (402, "KEY_LIMIT_EXCEEDED"), f"{first}: {refused.text}"
        assert (await own_limit(w, "0")).status_code == 204
        refused = await w.chat(GPT)
        assert refused.status_code == 402, f"{first}: {refused.status_code} {refused.text}"
        assert len(paid_calls(t)) == before + 1, f"{first}: paid past the limit"
        t.standin.refuse = None


@suite.case("TL-225", seconds=90)
async def two_lookups(t):
    server = await t.start(HEIMDALL_OWN_KEY_SPEND="on", HEIMDALL_WORKERS="2")
    w = await t.workspace(server)
    await w.connect("openrouter", {GPT: ("1", "2")})
    assert (await own_limit(w, "1")).status_code == 204
    key = await w.new_key(limit_usd="1")
    both, waiting = asyncio.Event(), []

    async def hold(request):
        if request["method"] == "GET" and request["path"].endswith("/generation"):
            waiting.append(request)
            if len(waiting) >= 2:
                both.set()
            await asyncio.wait_for(both.wait(), 20)

    t.standin.hold = hold
    t.standin.lookups["gen-two"] = {"total_cost": 0.000321}
    silent(t, "gen-two")
    ok(await w.chat(GPT, key=key["key"]))

    async def met():
        return both.is_set()

    await until(met, 40)
    await asyncio.sleep(3)  # Both workers have written what they were told.
    usage = await w.usage()
    assert (usage["spent"], usage["held"]) == ("0.000000000", "0.000000000"), usage
    assert usage["own_key"]["spent"] == "0.000321000", usage
    listed = (await w.owner.get(w.url("/keys"))).json()
    keys = listed["keys"] if "keys" in listed else listed["data"]
    assert next(k for k in keys if k["id"] == key["id"])["spent"] == "0.000321000", keys


@suite.case("TL-097")
async def own_plan(t):
    w = await own(t, "on", plan="opencode-go")
    await set_cap(w, "0")
    assert (await own_limit(w, "0")).status_code == 204
    ok(await w.chat(GPT))
    after = await w.settled()
    assert after["spent"] == "0.000000000", after
    # Which billing words are covered: apps/api/tests/test_own_key_spend.py.


@suite.case("TL-098")
async def plan_stopped(t):
    w = await own(t, "on", plan="opencode-go")
    ok(await w.chat(GPT))
    for change, status in (({"paused": True}, 403), ({"paused": False}, 200)):
        await w.owner.patch(w.url(f"/keys/{w.key_id}"), json=change)
        assert (await w.chat(GPT)).status_code == status, change
    slow = await w.new_key(requests_per_minute=1)
    ok(await w.chat(GPT, key=slow["key"]))
    assert (await w.chat(GPT, key=slow["key"])).status_code == 429
    path = f"/v1/operator/workspaces/{w.id}"
    await w.server.client.patch(path, json={"status": "suspended"}, headers=OP)
    assert code(await w.chat(GPT)) == (403, "WORKSPACE_SUSPENDED")
    await w.server.client.patch(path, json={"status": "active"}, headers=OP)
    assert (await w.owner.delete(w.url(f"/keys/{w.key_id}"))).status_code == 204
    assert (await w.chat(GPT)).status_code == 401
    old = await w.new_key()
    ok(await w.chat(GPT, key=old["key"]))
    await t.sql("UPDATE core.api_keys SET expires_at = now() - interval '1 minute' WHERE id = $1::uuid",
                old["id"])
    assert (await w.chat(GPT, key=old["key"])).status_code == 401, "expired key served"
    await w.server.client.patch(path, json={"concurrent_requests": 1}, headers=OP)
    spare = (await w.new_key())["key"]  # the first key is revoked by now
    before, t.standin.delay = len(t.standin.calls), 2
    running = asyncio.create_task(w.chat(GPT, key=spare))
    while len(t.standin.calls) == before:
        await asyncio.sleep(0.05)
    assert (await w.chat(GPT, key=spare)).status_code == 429, "running limit not applied"
    ok(await running)


@suite.case("TL-099")
async def switched_off(t):
    w = await own(t, "on")
    ok(await w.chat(GPT))
    apart = (await w.settled())["own_key"]["spent"]
    await w.server.stop()
    w.server = await t.start()
    ok(await w.chat(GPT))
    after = await w.settled()
    assert Decimal(after["spent"]) > 0, after
    rows = await t.sql("SELECT * FROM core.workspaces WHERE id = $1", w.id)
    kept = [v for k, v in dict(rows[0]).items() if "own" in k and "spent" in k]
    assert kept and Decimal(kept[0]) / 10**9 == Decimal(apart), (kept, apart)


@suite.case("TL-100")
async def limit_page(t):
    w = await own(t, "on")
    for amount in ("1", "2", None):
        assert (await own_limit(w, amount)).status_code == 204, amount
    email = f"dev-{w.id[-8:]}@gmail.com"
    await w.owner.post(w.url("/invitations"), json={"email": email, "role": "developer"})
    member = await t.sign_in(w.server, email)
    refused = await member.put(w.url("/own-key-limit"), json={"limit_usd": "1"})
    assert refused.status_code == 403, refused.status_code
    off = await own(t, "")
    assert (await own_limit(off, "1")).status_code == 404
    raise Skip("API behaviour passed; what the page shows needs a browser")


@suite.case("TL-101")
async def operator(t):
    server = await t.start(pool_file=True)
    w = await t.workspace(server)
    path = f"/v1/operator/workspaces/{w.id}"
    wrong = {"Authorization": "Bearer not-the-operator-key-000000000"}
    for headers in (wrong, {"Authorization": f"Bearer {w.key}"}):
        refused = await server.client.patch(path, json={"cap_usd": "9"}, headers=headers)
        assert refused.status_code in (401, 403), refused.status_code
    await set_cap(w, "2")
    assert (await w.usage())["cap"] == "2.000000000"
    for change in ({"cap_usd": "5"}, {"requests_per_minute": 5}, {"concurrent_requests": 5}):
        env = await server.client.patch("/v1/operator/workspaces/env", json=change, headers=OP)
        assert code(env) == (409, "SET_BY_ENVIRONMENT"), env.text
    for status in ("suspended", "active"):
        env = await server.client.patch("/v1/operator/workspaces/env", json={"status": status}, headers=OP)
        assert env.status_code == 204, env.text
    bare = await t.start(pool_file=True, HEIMDALL_OPERATOR_KEY="")
    gone = await bare.client.get("/v1/operator/workspaces", headers=OP)
    assert gone.status_code == 404, gone.status_code


@suite.case("TL-222", seconds=90)
async def plans_run_out_together(t):
    # One workspace can have only one plan connection, so "two plans" is two calls that are both
    # on the plan when it runs out, with money for one pay-as-you-go fallback.
    w = await own(t, "on", plan="opencode-go")
    await w.connect("openrouter", {GPT: ("1", "2")})
    assert (await own_limit(w, "1")).status_code == 204
    both, on_plan, release = asyncio.Event(), [], asyncio.Event()

    async def hold(request):
        if request["method"] != "POST":
            return
        if request["host"] == "opencode.ai":
            on_plan.append(request)
            if len(on_plan) >= 2:
                both.set()
            await asyncio.wait_for(both.wait(), 20)
        else:
            await asyncio.wait_for(release.wait(), 20)

    later = (datetime.now(UTC) + timedelta(hours=1)).isoformat()
    ran_out = {"error": {"code": "usage_limit_reached", "message": "usage limit reached"}}
    t.standin.refuse = lambda r: (
        (429, ran_out, {"x-ratelimit-reset": later}) if r["host"] == "opencode.ai" else None
    )
    # Room for one fallback's hold only: measured on a call that goes straight to it.
    one = await own(t, "on", plan="openrouter")
    assert (await own_limit(one, "1")).status_code == 204
    t.standin.delay = 1
    probe = asyncio.create_task(one.chat(GPT))
    held = Decimal(0)
    while not held:
        await asyncio.sleep(0.05)
        held = Decimal((await one.usage())["own_key"]["held"])
    ok(await probe)
    t.standin.delay = 0
    assert (await own_limit(w, f"{held * Decimal('1.5'):.9f}")).status_code == 204
    t.standin.hold = hold
    calls = [asyncio.create_task(w.chat(GPT)) for _ in range(2)]
    done, _ = await asyncio.wait(calls, timeout=15, return_when=asyncio.FIRST_COMPLETED)
    assert done, "neither call was turned away while the other was running"
    release.set()
    replies = await asyncio.gather(*calls)
    got = sorted(r.status_code for r in replies)
    assert got[0] == 200 and got[1] in (402, 429), [(r.status_code, r.text[:160]) for r in replies]
    assert len(on_plan) == 2 and len(paid_calls(t)) == 2, (len(on_plan), len(paid_calls(t)))
    after = await w.settled()
    assert after["own_key"]["held"] == "0.000000000" and after["held"] == "0.000000000", after


run(suite)
