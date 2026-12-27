"""The judge, with a fake judge: TL-174 to TL-183 and TL-185 (stand-in part)."""

import asyncio
import statistics
import time
from decimal import Decimal

from _common import Suite, expect, person, run, wait

suite = Suite()
MODEL, HOST = "maker/judge-1", "goodhost"
ON = {
    "HEIMDALL_TASK_READER": "nobody/reader",
    "HEIMDALL_TASK_READER_USD_PER_MILLION": "0.01",
    "HEIMDALL_JUDGE": "on",
    "HEIMDALL_JUDGE_MODEL": MODEL,
    "HEIMDALL_JUDGE_USD_PER_MILLION": "0.1",
    "HEIMDALL_JUDGE_HOST": HOST,
    "HEIMDALL_JUDGE_PROVIDER_NAME": "GoodHost",
    "HEIMDALL_JUDGE_WORKSPACE_USD": "1",
    "HEIMDALL_JUDGE_SERVER_USD": "2",
    "HEIMDALL_JUDGE_SAMPLE": "1",
}
YES = {"type": "choice", "choice": "yes", "probabilities": {"yes": 0.9}}


class Fake:
    """Answers the reader and the judge. `sent` holds what the judge was given."""

    def __init__(self, t):
        self.sent, self.answer, self.status, self.cost = [], YES, 200, 0.000002
        t.standin.reply = self

    def __call__(self, request):
        body = request["body"] or {}
        if "questions" not in body:
            return None
        usage = {"input_tokens": 90} | ({} if self.cost is None else {"cost": self.cost})
        if "done" in body["questions"]:
            self.sent.append(request)
            return self.status, {"model": MODEL, "provider": "GoodHost",
                                 "answers": {"done": self.answer}, "usage": usage}, {}
        task = {"type": "choice", "choice": "translate", "probabilities": {"translate": 0.9}}
        return 200, {"model": body.get("model"), "answers": {"task": task}, "usage": usage}, {}


async def judged_workspace(t, server, on=True, cap="1"):
    w = await t.workspace(server, cap=cap)
    if on:
        expect(await turn(w, True), 200)
    return w


async def turn(w, on, who=None):
    body = {"on": on, "model": MODEL, "host": HOST} if on else {"on": False}
    return await (who or w.owner).put(w.url("/routing/judge"), json=body)


async def ask(w, text="Please translate made-up line into French", **kwargs):
    return expect(await w.chat("auto", text, **kwargs), 200)


async def verdicts(t, w):
    return await t.sql("SELECT * FROM core.judgements WHERE workspace_id = $1", w.id)


async def settle(fake, seconds=1.5):
    last = -1
    while last != len(fake.sent):
        last = len(fake.sent)
        await asyncio.sleep(seconds)


async def many(w, n, **kwargs):
    for start in range(0, n, 20):
        await asyncio.gather(*(ask(w, **kwargs) for _ in range(start, min(n, start + 20))))


@suite.case("TL-174", 90)
async def off(t):
    fake = Fake(t)
    for server, on in (
        (await t.start(**ON), False),
        (await t.start(**(ON | {"HEIMDALL_JUDGE_SERVER_USD": ""})), False),
        (await t.start(**(ON | {"HEIMDALL_JUDGE": "off"})), False),
    ):
        w = await judged_workspace(t, server, on)
        await many(w, 60)
        await settle(fake, 0.5)
        assert not fake.sent and not await verdicts(t, w)


@suite.case("TL-175")
async def consent(t):
    fake = Fake(t)
    server = await t.start(**ON)
    w = await judged_workspace(t, server, False)
    for role, status in (("developer", 403), ("viewer", 403), ("admin", 200)):
        who = (await person(t, w, role))[0]
        expect(await turn(w, True, who), status)
    saved = await t.sql("SELECT judge_by, judge_at FROM core.preferences WHERE workspace_id = $1",
                        w.id)
    assert saved[0]["judge_by"] and saved[0]["judge_at"], saved
    shown = expect(await w.owner.get(w.url("/routing/judge")), 200).text
    assert MODEL in shown and HOST in shown, shown
    expect(await turn(w, False), 200)
    expect(await w.owner.put(w.url("/routing/reader"), json={"choice": "default"}), 200)
    await ask(w)
    await asyncio.sleep(1)
    assert not fake.sent


suite.skip("TL-175b", "needs a browser: what the consent screen says")


@suite.case("TL-176")
async def private(t):
    fake = Fake(t)
    w = await judged_workspace(t, await t.start(**ON))
    reply = await ask(w)
    await wait(lambda: fake.sent)
    body = fake.sent[0]["body"]
    provider = body["provider"]
    assert provider.get("allow_fallbacks") is False, provider
    assert provider.get("data_collection") == "deny", provider
    assert HOST in str(provider), provider
    text = str(body)
    for hidden in (w.id, w.key_id, w.key, reply.headers["heimdall-model"]):
        assert hidden not in text, hidden


@suite.case("TL-177")
async def excluded(t):
    fake = Fake(t)
    w = await judged_workspace(t, await t.start(**ON))
    expect(await w.routing(connection_mode="only",
                           connection_targets=[{"kind": "provider", "id": "openai"}]), 200)
    await w.connect("openai", {"openai/gpt-5": ("1", "2")})
    await ask(w)
    await asyncio.sleep(1.5)
    assert not fake.sent
    skips = await t.sql("SELECT * FROM core.judge_skips WHERE workspace_id = $1", w.id)
    assert skips, "no skip reason counted"


@suite.case("TL-178", 60)
async def secrets(t):
    fake = Fake(t)
    server = await t.start(**ON)
    w = await judged_workspace(t, server)
    # Made up, and built from pieces so no scanner takes them for real.
    marks = ["sk" + "-proj-abcdefghijklmnop1234567890",
             "gh" + "p_abcdefghijklmnopqrstuvwxyz0123456789",
             "--" + "---BEGIN RSA PRIVATE KEY-----\nMIIEowIBAAKCAQEA\n-----END RSA PRIVATE KEY-----"]
    for status, mark in zip((200, 500, 200), marks, strict=True):
        fake.status = status
        await ask(w, f"translate PLAIN178 {mark} please")
    await settle(fake)
    assert not any(part in str(fake.sent) for part in ("abcdefghijklmnop", "MIIEow"))
    await server.stop(15)
    for text in (server.logs(), str(await verdicts(t, w))):
        assert "PLAIN178" not in text and "abcdefghijklmnop" not in text


@suite.case("TL-179", 60)
async def what(t):
    fake = Fake(t)
    w = await judged_workspace(t, await t.start(**ON))
    await ask(w)
    await wait(lambda: len(fake.sent) == 1)
    expect(await w.chat("openai/gpt-5-mini", "translate"), 200)
    await ask(w, headers={"Heimdall-Task": "translate"})
    await ask(w, "translate " + "long words " * 20000)
    t.standin.refuse = lambda r: (500, {"error": {}}, {}) if "questions" not in r["body"] else None
    await w.chat("auto", "translate")
    t.standin.refuse = None
    await settle(fake)
    assert len(fake.sent) == 1, len(fake.sent)


@suite.case("TL-180", 180)
async def sample(t):
    fake = Fake(t)
    env = ON | {"HEIMDALL_JUDGE_SAMPLE": "0.05", "HEIMDALL_JUDGE_CAP": "10"}
    w = await judged_workspace(t, await t.start(**env))
    await many(w, 600, headers={"Heimdall-Session": "one"})
    await settle(fake)
    assert 1 <= len(fake.sent) <= 10, len(fake.sent)
    other = await judged_workspace(t, w.server)
    keys = [(await other.new_key())["key"] for _ in range(20)]
    before = len(fake.sent)
    for start in range(0, 2000, 40):
        await asyncio.gather(*(ask(other, key=keys[i % 20], headers={
            "Heimdall-Session": f"s{i % 200}"}) for i in range(start, start + 40)))
    await settle(fake)
    assert 60 <= len(fake.sent) - before <= 140, len(fake.sent) - before


@suite.case("TL-181", 60)
async def money(t):
    fake = Fake(t)
    w = await judged_workspace(t, await t.start(**(ON | {"HEIMDALL_JUDGE_SAMPLE": "1"})))
    await ask(w)
    await wait(lambda: fake.sent)
    await settle(fake)
    spent = Decimal((await w.settled())["spent"])
    cost = await t.sql("SELECT sum(cost_nanos) AS n FROM core.attempts WHERE workspace_id = $1",
                       w.id)
    assert spent == Decimal(cost[0]["n"]) / 10**9, (spent, cost)
    for status, price in ((500, 0.000002), (200, None)):
        fake.status, fake.cost = status, price
        await ask(w)
    await settle(fake)
    budget = await t.sql("SELECT * FROM core.judge_budget WHERE workspace_id = $1", w.id)
    assert budget[0]["held_nanos"] == 0 and budget[0]["spent_nanos"] > 0, dict(budget[0])
    fake.status, fake.cost = 200, 0.000002
    await t.sql("UPDATE core.judge_budget SET spent_nanos = 10000000000 WHERE workspace_id = $1",
                w.id)
    before = len(fake.sent)
    await ask(w)
    await settle(fake)
    assert len(fake.sent) == before, "sent over budget"
    await t.sql("UPDATE core.judge_budget SET month = month - interval '1 month'"
                " WHERE workspace_id = $1", w.id)
    await ask(w)
    await wait(lambda: len(fake.sent) == before + 1, what="budget resets monthly")


@suite.case("TL-182", 90)
async def never_delays(t):
    Fake(t)
    server = await t.start(**ON)
    plain, judged = await judged_workspace(t, server, False), await judged_workspace(t, server)
    gate = asyncio.Event()
    original = t.standin._serve

    async def slow(request, send):
        if "done" in ((request["body"] or {}).get("questions") or {}):
            await gate.wait()
        await original(request, send)

    t.standin._serve = slow
    try:
        async def measure(w):
            times, picks = [], set()
            for _ in range(30):
                began = time.monotonic()
                reply = await ask(w)
                times.append(time.monotonic() - began)
                picks.add(reply.headers["heimdall-model"])
            return statistics.median(times), picks

        off_, on_ = await measure(plain), await measure(judged)
    finally:
        gate.set()
        t.standin._serve = original
    assert on_[1] == off_[1], (off_, on_)
    assert on_[0] < off_[0] * 1.5 + 0.1, (off_[0], on_[0])


@suite.case("TL-183", 90)
async def report(t):
    fake = Fake(t)
    w = await judged_workspace(t, await t.start(**ON))
    cases = [
        ("pass", YES),
        ("fail", {"type": "choice", "choice": "no", "probabilities": {"no": 0.9}}),
        ("unsure", {"type": "choice", "choice": "cannot_tell",
                    "probabilities": {"cannot_tell": 0.9}}),
        ("unsure", {"type": "choice", "choice": "yes", "probabilities": {"yes": 0.69}}),
        ("unsure", {"type": "refusal"}),
    ]
    for n, (_, answer) in enumerate(cases, 1):
        fake.answer = answer
        reply = await ask(w)

        async def recorded():
            return len([v for v in await verdicts(t, w) if v["verdict"]]) == n

        await wait(recorded, what=f"verdict {n}")
        receipt = await w.receipt(reply)
        assert receipt["judge"]["host"] == HOST and receipt["judge"]["model"] == MODEL, receipt
    got = sorted(v["verdict"] for v in await verdicts(t, w))
    assert got == sorted(c[0] for c in cases), got
    found = expect(await w.owner.get(w.url("/evidence")), 200).json()
    assert Decimal(found["judge_spend"]["month_spent"]) > 0, found["judge_spend"]
    assert any(m["judge"] for k in found["kinds"] for m in k["models"]), found


suite.skip("TL-185", "the real judge is live; the stand-in part is TL-176 and TL-183")

run(suite)
