"""Concurrency and workspace isolation: TL-131 to TL-138, TL-219 to TL-222, TL-228 to TL-232."""

import asyncio
from decimal import Decimal

from _common import (
    CATALOG_MODEL, GPT, PRICES, Suite, code, expect, person, pw, run, wait,
)

suite = Suite()
SAME = {"Heimdall-Session": "same-name"}
CHEAP, PLAIN, STRONG = "openai/gpt-5-nano", "openai/gpt-5.1", "openai/gpt-5"


def clears_lists(case):
    """Later pool-file servers will not start while any workspace has a model list."""

    async def run_case(t):
        try:
            await case(t)
        finally:
            await t.sql("UPDATE core.preferences SET models = '{}', blocked = '{}',"
                        " pinned_model = NULL")

    return run_case


@suite.case("TL-131")
@clears_lists
async def settings_race(t):
    w = await t.workspace()
    expect(await w.routing(setting="balanced", models=[CATALOG_MODEL, CHEAP]), 200)
    admin = (await person(t, w, "admin"))[0]
    version = (await w.owner.get(w.url("/routing"))).json()["version"]
    replies = await asyncio.gather(
        w.owner.put(w.url("/routing"), json={"setting": "best", "version": version}),
        admin.put(w.url("/routing"), json={"setting": "save", "version": version}))
    assert sorted(r.status_code for r in replies) == [200, 409], [r.text for r in replies]
    assert "CHANGED_MEANWHILE" in "".join(r.text for r in replies)
    saved = (await w.owner.get(w.url("/routing"))).json()
    assert set(saved["models"]) == {CATALOG_MODEL, CHEAP}, saved


@suite.case("TL-132", 90)
async def shared_key(t):
    w = await pw(t)

    async def client(name):
        for _ in range(100):
            reply = expect(await w.chat("auto", text=name, headers={"Heimdall-Session": name}), 200)
            yield_ = reply.headers["heimdall-model"]
            seen[name].add(yield_)

    seen = {"a": set(), "b": set()}
    await asyncio.gather(client("a"), client("b"))
    assert all(len(v) == 1 for v in seen.values()), seen
    usage = await w.settled()
    total = (await t.sql("SELECT sum(cost_nanos) AS n FROM core.attempts WHERE workspace_id = $1",
                         w.id))[0]["n"]
    assert Decimal(usage["spent"]) == Decimal(total) / 10**9, (usage, total)


@suite.case("TL-133", 60)
async def several_people(t):
    w = await pw(t)
    people = [w.owner] + [(await person(t, w, r))[0] for r in ("admin", "developer", "viewer")]

    async def work(who):
        out = []
        for i in range(10):
            out.append(await who.post(w.url("/keys"), json={"name": f"k{i}"}))
            out.append(await who.put(w.url("/routing"), json={"setting": "balanced"}))
            out.append(await w.chat())
        return out

    replies = [r for each in await asyncio.gather(*map(work, people)) for r in each]
    assert not [r.text for r in replies if r.status_code >= 500]
    keys = (await w.owner.get(w.url("/keys"))).json()["keys"]
    assert len(keys) == 31, len(keys)


@suite.case("TL-134")
@clears_lists
async def side_by_side(t):
    one, two = await t.workspace(), await t.workspace()
    expect(await one.routing(models=[CATALOG_MODEL, CHEAP], setting="best"), 200)
    expect(await two.routing(models=[CHEAP, PLAIN], setting="save"), 200)
    a = [one.chat("auto", headers=SAME) for _ in range(30)]
    b = [two.chat("auto", headers=SAME) for _ in range(30)]
    replies = await asyncio.gather(*a, *b)
    for r in replies:
        expect(r, 200)
    assert {r.headers["heimdall-model"] for r in replies[:30]} <= {CATALOG_MODEL, CHEAP}
    assert {r.headers["heimdall-model"] for r in replies[30:]} <= {CHEAP, PLAIN}
    for w in (one, two):
        usage = await w.settled()
        assert Decimal(usage["spent"]) == Decimal("0.003"), usage


@suite.case("TL-135")
async def foreign_ids(t):
    one, two = await t.workspace(), await t.workspace()
    connection = await one.connect("openai", {CATALOG_MODEL: ("1", "2")})
    request = expect(await one.chat(), 200).headers["heimdall-request-id"]
    member = (await one.owner.get("/auth/me")).json()["id"]
    expect(await two.get(f"/v1/requests/{request}"), 404)
    for reply in (
        await two.owner.get(two.url(f"/requests/{request}")),
        await two.owner.delete(two.url(f"/keys/{one.key_id}")),
        await two.owner.delete(two.url(f"/members/{member}")),
        await two.owner.delete(two.url(f"/connections/{connection['id']}")),
        await two.owner.get(one.url("/requests")),
    ):
        expect(reply, 404)
        assert one.id not in reply.text
    expect(await two.chat(headers={"Heimdall-Connection": connection["id"]}), 403,
           "CONNECTION_NOT_ALLOWED")
    expect(await one.chat(), 200)


@suite.case("TL-136")
async def same_idempotency(t):
    one, two = await pw(t), await pw(t)
    head = {"Idempotency-Key": "same-value"}
    a = expect(await one.chat(headers=head), 200)
    b = expect(await two.chat(headers=head), 200)
    assert a.headers["heimdall-request-id"] != b.headers["heimdall-request-id"]
    assert len(t.standin.calls) == 2


async def load(w, stop, out, **kwargs):
    while not stop.is_set():
        out.append(await w.chat(**kwargs))
        await asyncio.sleep(0.02)


@suite.case("TL-137", 60)
async def connections_change(t):
    w = await t.workspace()
    c = await w.connect("openai", PRICES)
    await w.connect("openrouter", PRICES)
    t.standin.delay = 0.2
    stop, out = asyncio.Event(), []
    workers = [asyncio.create_task(load(w, stop, out, model=GPT)) for _ in range(5)]
    url = w.url(f"/connections/{c['id']}")
    for change in (
        w.owner.patch(url, json={"enabled": False}), w.owner.patch(url, json={"enabled": True}),
        w.owner.put(url + "/models-off", json={"model": GPT, "off": True}),
        w.owner.delete(url),
    ):
        await asyncio.sleep(0.5)
        assert (await change).status_code < 300
    await asyncio.sleep(0.5)
    stop.set()
    await asyncio.gather(*workers)
    assert out and not [r.text for r in out if r.status_code >= 500]
    await w.settled()


@suite.case("TL-138")
@clears_lists
async def rules_change(t):
    w = await t.workspace()
    stop, out = asyncio.Event(), []
    workers = [asyncio.create_task(load(w, stop, out, model="auto", headers=SAME))]
    try:
        await wait(lambda: len(out) > 3)
        used = out[-1].headers["heimdall-model"]
        expect(await w.routing(blocked=[used]), 200)
        after = await w.chat("auto", headers=SAME)
        assert after.headers["heimdall-model"] != used, used
        pin = STRONG if used != STRONG else CATALOG_MODEL
        expect(await w.routing(blocked=[], pinned_model=pin), 200)
        assert (await w.chat("auto", headers=SAME)).headers["heimdall-model"] == pin
    finally:
        stop.set()
        await asyncio.gather(*workers)
    assert not [r.text for r in out if r.status_code >= 500]


@suite.case("TL-219", 60)
async def identical_at_once(t):
    server = await t.start(pool_file=True, HEIMDALL_WORKERS="4")
    w = await t.workspace(server)
    t.standin.delay = 1
    head = {"Idempotency-Key": "one-of-fifty"}
    replies = await asyncio.gather(*(w.chat(headers=head) for _ in range(50)))
    assert len(t.standin.calls) == 1, len(t.standin.calls)
    for r in replies:
        assert r.status_code == 200 or code(r) == "REQUEST_IN_PROGRESS", r.text


@suite.case("TL-220", 90)
async def uncertain_billing(t):
    w = await pw(t)
    t.standin.refuse = lambda r: (500, {"error": {"message": "lost"}}, {}) if r["body"] else None
    head = {"Idempotency-Key": "uncertain-1"}
    first = await w.chat(headers=head)
    assert first.status_code >= 500, first.text
    calls = len(t.standin.calls)
    server = await t.start(pool_file=True)
    w.server, t.standin.refuse = server, None
    again = expect(await w.chat(headers=head), 409, "OUTCOME_UNKNOWN")
    assert again.headers["x-should-retry"] == "false", again.headers
    assert len(t.standin.calls) == calls


@suite.case("TL-221", 60)
async def own_key_limit(t):
    server = await t.start(HEIMDALL_OWN_KEY_SPEND="on")
    w = await t.workspace(server)
    await w.connect("openai", PRICES)
    await w.connect("openrouter", PRICES)
    other = (await w.new_key())["key"]
    probe = expect(await w.chat(GPT), 200)
    held = (await t.sql("SELECT held_nanos FROM core.attempts WHERE request_id = $1::uuid",
                        probe.headers["heimdall-request-id"]))[0]["held_nanos"]
    await w.settled()
    used = Decimal((await w.usage())["own_key"]["spent"])
    limit = used + Decimal(held) * Decimal("1.5") / 10**9
    expect(await w.owner.put(w.url("/own-key-limit"), json={"limit_usd": f"{limit:.9f}"}), 204)
    cap = (await w.usage())["spent"]
    t.standin.delay = 1
    replies = await asyncio.gather(w.chat(GPT), w.chat(GPT, key=other))
    assert sorted(r.status_code == 200 for r in replies) == [False, True], [r.text for r in replies]
    await wait(lambda: len(t.standin.calls) >= 2)
    assert (await w.usage())["spent"] == cap, "the operator part of the cap moved"


suite.skip("TL-222", "needs two plan providers with usage stand-ins; see apps/api tests")


@suite.case("TL-228", 60)
async def stopped_before_sending(t):
    server = await t.start(HEIMDALL_TASK_READER="maker/reader-1",
                           HEIMDALL_TASK_READER_USD_PER_MILLION="0.01")
    for change in ("pause", "revoke"):
        w = await t.workspace(server)
        t.standin.calls.clear()

        t.standin.delay = 2
        t.standin.decide = lambda _: {"task": {
            "type": "choice", "choice": "translate", "probabilities": {"translate": 0.9}}}
        running = asyncio.create_task(w.chat("auto", text="translate this made-up line"))
        await wait(lambda: any("questions" in (c["body"] or {}) for c in t.standin.calls))
        url = w.url(f"/keys/{w.key_id}")
        if change == "pause":
            expect(await w.owner.patch(url, json={"paused": True}), 200)
        else:
            expect(await w.owner.delete(url), 204)
        reply = await running
        sent = [c for c in t.standin.calls if "questions" not in (c["body"] or {})]
        assert reply.status_code in (401, 403) and not sent, (reply.text, len(sent))


@suite.case("TL-229")
async def refusals_stay_own(t):
    one, two = await t.workspace(), await t.workspace()
    for w in (one, two):
        await w.connect("openai", PRICES, secret=f"sk-made-up-{w.id}")
    t.standin.refuse = lambda r: (
        (429, {"error": {"message": "quota", "code": "insufficient_quota"}}, {})
        if one.id in r["headers"].get("authorization", "") else None)
    assert (await one.chat(GPT)).status_code != 200
    expect(await two.chat(GPT), 200)
    found = (await two.owner.get(two.url("/connections"))).text
    assert "insufficient" not in found and "quota" not in found.lower().replace("quotas", ""), found


@suite.case("TL-230")
@clears_lists
async def restricted_key(t):
    w = await t.workspace()
    expect(await w.routing(models=[CATALOG_MODEL, STRONG, CHEAP], setting="best"), 200)
    narrow = (await w.new_key(models=[CHEAP]))["key"]
    first = expect(await w.chat("auto", headers=SAME), 200)
    second = expect(await w.chat("auto", key=narrow, headers=SAME), 200)
    assert second.headers["heimdall-model"] == CHEAP, (first.headers, second.headers)


HISTORY = [{"role": "user", "content": "hi"}, {"role": "assistant", "content": "hello"},
           {"role": "user", "content": "and again"}]  # an ongoing conversation is sticky


async def turn(w):
    return await w.chat("auto", headers=SAME, messages=HISTORY)


@suite.case("TL-231")
@clears_lists
async def older_finishes_last(t):
    w = await t.workspace()
    expect(await w.routing(setting="save"), 200)
    t.standin.delay = 1.5
    older = asyncio.create_task(turn(w))
    await wait(lambda: len(t.standin.calls) == 1)
    t.standin.delay = 0
    expect(await w.routing(pinned_model=STRONG), 200)
    expect(await turn(w), 200)
    expect(await older, 200)
    expect(await w.routing(pinned_model=None), 200)
    found = expect(await turn(w), 200).headers["heimdall-model"]
    assert found == STRONG, f"the older turn overwrote the newer state: {found}"


@suite.case("TL-232")
@clears_lists
async def failed_newer_not_sticky(t):
    w = await t.workspace()
    expect(await w.routing(setting="save"), 200)
    first = expect(await turn(w), 200).headers["heimdall-model"]
    # A refusal bills nothing, so the failed choice is dropped; a 500 may have billed, so kept.
    for status, expected in ((400, first), (500, STRONG)):
        expect(await w.routing(pinned_model=STRONG), 200)
        t.standin.refuse = lambda r, status=status: (status, {"error": {}}, {})
        assert (await turn(w)).status_code >= 400
        t.standin.refuse = None
        expect(await w.routing(pinned_model=None), 200)
        after = expect(await turn(w), 200).headers["heimdall-model"]
        assert after == expected, (status, first, after)
    pending = await t.sql("SELECT count(*) AS n FROM core.requests WHERE state = 'running'")
    assert pending[0]["n"] == 0, pending


run(suite)
