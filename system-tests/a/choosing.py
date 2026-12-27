"""Choosing a model and staying on it: TL-019 to TL-038."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lib.harness import PATHS, Skip, Suite, run

suite = Suite()
GPT = "openai/gpt-5"
MINI = "openai/gpt-5-mini"
TASK = {"Heimdall-Task": "change-codebase"}


def code(reply):
    return reply.status_code, reply.json()["error"].get("code")


def ok(reply):
    assert reply.status_code == 200, reply.text
    return reply.headers.get("heimdall-model")



async def listed(w, *models, **extra):
    made = await w.routing(models=list(models), **extra)
    assert made.status_code == 200, made.text
    return made.json()



@suite.case("TL-019")
async def settings(t):
    w = await t.workspace()
    picked = {}
    for setting in ("best", "balanced", "cheapest"):
        made = await w.routing(setting=setting)
        if made.status_code != 200 and setting == "cheapest":
            made = await w.routing(setting="save")
        assert made.status_code == 200, made.text
        reply = await w.chat("auto", headers=TASK)
        picked[setting] = ok(reply)
        assert (await w.receipt(reply))["decision"], "the receipt says nothing about why"
    assert len(set(picked.values())) > 1, f"every setting picked the same: {picked}"


@suite.case("TL-020")
async def auto_names(t):
    w = await t.workspace()
    assert (await w.routing(setting="balanced")).status_code == 200
    plain = ok(await w.chat("auto", headers=TASK))
    best = ok(await w.chat("auto:best", headers=TASK))
    save = ok(await w.chat("auto:save", headers=TASK))
    assert best != save, f"best and save both picked {best}"
    assert ok(await w.chat("auto", headers=TASK)) == plain, "the override stayed"


@suite.case("TL-021")
async def task_header(t):
    w = await t.workspace(await t.start(
        HEIMDALL_TASK_READER="maker/decider-1", HEIMDALL_TASK_READER_USD_PER_MILLION="0.1"))
    ok(await w.chat("auto", headers=TASK))
    assert not [c for c in t.standin.calls if "questions" in c["body"]], "reader was called"
    bad = await w.chat("auto", headers={"Heimdall-Task": "Bad Name!"})
    assert code(bad) == (400, "INVALID_REQUEST"), bad.text


@suite.case("TL-022")
async def risk(t):
    w = await t.workspace()
    normal = ok(await w.chat("auto", headers=TASK))
    high = await w.chat("auto", headers=TASK | {"Heimdall-Risk": "high"})
    ok(high)
    print(f"# TL-022 normal={normal} high={high.headers.get('heimdall-model')}", file=sys.stderr)
    low = await w.chat("auto", headers={"Heimdall-Risk": "low"})
    assert code(low) == (400, "INVALID_REQUEST"), low.text


@suite.case("TL-023")
async def named_fails(t):
    w = await t.workspace()
    t.standin.refuse = lambda r: (500, {"error": {"message": "no"}}, {}) if r["method"] == "POST" else None
    reply = await w.chat(GPT)
    assert reply.status_code >= 400, reply.text
    assert {c["body"]["model"] for c in t.standin.calls} <= {GPT, "gpt-5"}, "model was swapped"


@suite.case("TL-024")
async def weak_list(t):
    w = await t.workspace()
    await listed(w, "openai/gpt-4o-mini", "openai/gpt-4.1-nano")
    got = ok(await w.chat("auto", "prove a hard theorem", headers=TASK))
    assert got in ("openai/gpt-4o-mini", "openai/gpt-4.1-nano"), got


@suite.case("TL-025")
async def cannot_take(t):
    await t.clear_model_lists()
    w = await t.workspace(await t.start(pool_file=True))
    png = "data:image/png;base64,aGVsbG8="
    content = [{"type": "image_url", "image_url": {"url": png}}]
    t.standin.reset()
    body = {"model": "test/cheap", "messages": [{"role": "user", "content": content}]}
    reply = await w.post(PATHS["chat"], body)
    assert reply.status_code == 400 and t.standin.calls == [], reply.text
    assert (await w.usage())["held"] == "0.000000000"
    raise Skip("named text-only model refused; `auto` with only text models not scripted")


@suite.case("TL-026")
async def effort(t):
    w = await t.workspace()
    await listed(w, GPT, MINI)
    for level in ("low", "medium", "high"):
        ok(await w.chat("auto", headers=TASK, reasoning_effort=level, max_tokens=10_000))
        sent = json.dumps(t.standin.calls[-1]["body"])
        assert f'"{level}"' in sent, f"{level} not kept: {sent[:300]}"
    ok(await w.chat("auto", headers=TASK, max_tokens=2000))
    sent = t.standin.calls[-1]["body"]
    asked = sent.get("reasoning_effort") or (sent.get("reasoning") or {}).get("effort")
    assert asked not in ("high", "xhigh", "max"), f"long thinking under 8000: {asked}"
    raise Skip("effort kept and lowered; lowering a thinking budget not scripted")


@suite.case("TL-027")
async def sticky(t):
    w = await t.workspace()
    seen = set()
    messages = []
    for turn in range(10):
        messages.append({"role": "user", "content": f"step {turn} of the same change"})
        reply = await w.post(PATHS["chat"], {"model": "auto", "messages": messages},
                             headers=TASK | {"Heimdall-Session": "one"})
        seen.add((ok(reply), (await w.receipt(reply))["attempts"][0]["connection_id"]))
        messages.append({"role": "assistant", "content": "hello"})
    assert len(seen) == 1, seen


suite.skip("TL-028", "not scripted: needs scripted reader answers per turn and a priced saving; "
           "covered in part by apps/api/tests/test_live.py")


@suite.case("TL-029")
async def idle(t):
    w = await t.workspace()
    await listed(w, GPT, MINI)
    head = TASK | {"Heimdall-Session": "idle"}
    first = ok(await w.chat("auto", headers=head))
    await t.sql("UPDATE core.sessions SET used_at = now() - interval '2 hours'")
    await listed(w, *[m for m in (GPT, MINI, "openai/gpt-5-nano") if m != first])
    second = await w.chat("auto", headers=head)
    assert ok(second) != first, "stayed on a model no longer listed"
    assert (await w.receipt(second))["decision"].get("reason"), "no reason on the receipt"
    raise Skip("moved after being removed; a price change after an idle hour is not scripted")


suite.skip("TL-030", "not scripted: needs a way to change prices mid tool loop")


@suite.case("TL-031")
async def unnamed(t):
    w = await t.workspace()
    for name in ("alpha-conversation", "beta-conversation"):
        for extra in ({"prompt_cache_key": name}, {"metadata": {"session_id": name}}):
            ok(await w.chat("auto", "the same opening", **extra))
        for head in ({"x-session-id": name}, {"baggage": f"session.id={name}"}):
            ok(await w.chat("auto", "the same opening", headers=head))
    stored = [str(dict(r)) for r in await t.sql("SELECT * FROM core.sessions")]
    assert len(stored) >= 2, "conversations were not kept apart"
    assert not any("alpha-conversation" in s for s in stored), "an identifier is stored in clear"


@suite.case("TL-032")
async def backups(t):
    w = await t.workspace()
    t.standin.refuse = lambda r: (503, {"error": {"message": "no"}}, {}) if (
        r["method"] == "POST" and len(t.standin.calls) == 1) else None
    reply = await w.chat("auto", headers=TASK)
    used = ok(reply)
    found = await w.receipt(reply)
    assert len(t.standin.calls) == 2, len(t.standin.calls)
    assert "backup" in json.dumps(found) and "instead_of" in json.dumps(found), found["decision"]
    charged = [a for a in found["attempts"] if a["cost"] not in (None, "0.000000000")]
    assert [a["model"] for a in charged] == [used], found["attempts"]
    t.standin.reset()
    t.standin.refuse = lambda r: (503, {"error": {"message": "no"}}, {}) if r["method"] == "POST" else None
    w = await t.workspace()
    assert (await w.chat("auto", headers=TASK)).status_code >= 400
    assert len(t.standin.calls) <= 4, f"tried {len(t.standin.calls)}"
    t.standin.calls.clear()
    w = await t.workspace()
    assert (await w.routing(no_training=True)).status_code == 200
    assert (await w.chat("auto", headers=TASK)).status_code >= 400
    assert len(t.standin.calls) <= 11, f"tried {len(t.standin.calls)}"


@suite.case("TL-033")
async def pin(t):
    w = await t.workspace()
    assert (await w.routing(pinned_model=MINI)).status_code == 200
    reply = await w.chat("auto", headers=TASK)
    assert ok(reply) == MINI
    assert "pinned" in json.dumps(await w.receipt(reply))
    t.standin.refuse = lambda r: (503, {"error": {"message": "no"}}, {}) if r["method"] == "POST" else None
    t.standin.calls.clear()
    assert (await w.chat("auto", headers=TASK)).status_code >= 400
    assert all(c["body"]["model"].endswith("gpt-5-mini") for c in t.standin.calls), "backup used"
    t.standin.refuse = None
    assert (await w.routing(pinned_model=None)).status_code == 200
    w2 = await t.workspace()
    assert (await w2.receipt(await w2.chat("auto")))["decision"].get("model_mode") != "pinned"


@suite.case("TL-034")
async def my_models(t):
    w = await t.workspace()
    await listed(w, GPT, MINI, "openai/gpt-5-nano", blocked=["openai/gpt-5-nano"])
    for _ in range(3):
        assert ok(await w.chat("auto", headers=TASK)) in (GPT, MINI)
    for name in ("openai/gpt-5-nano", "openai/gpt-4o"):
        named = await w.chat(name)
        assert code(named) == (403, "MODEL_NOT_ALLOWED"), named.text
    few = await w.routing(models=[GPT])
    assert few.status_code == 400, f"a list of one was saved: {few.status_code} {few.text[:200]}"


@suite.case("TL-035")
async def warnings(t):
    w = await t.workspace()
    for models, warning in (
        (["openai/gpt-5", "openai/gpt-5-mini"], "ONE_COMPANY"),
        (["openai/gpt-5", "openai/gpt-5.1"], "SIMILAR_PRICES"),
        (["google/gemma-2-27b-it", "meta-llama/llama-3.3-70b-instruct"], "NO_IMAGES"),
    ):
        made = await w.routing(models=models)
        assert made.status_code == 200 and warning in made.text, f"{warning}: {made.text[:300]}"
    raise Skip("one company, similar prices and no image model passed; NO_TOOLS not scripted")


@suite.case("TL-036")
async def training(t):
    w = await t.workspace()
    ok(await w.chat("auto", headers=TASK))
    assert t.standin.calls[-1]["body"]["provider"]["data_collection"] == "allow"
    assert (await w.routing(no_training=True)).status_code == 200
    ok(await w.chat("auto", headers=TASK))
    assert t.standin.calls[-1]["body"]["provider"]["data_collection"] == "deny"
    t.standin.refuse = lambda r: (404, {"error": {"message": "No endpoints found matching your data policy"}}, {}
                                  ) if r["method"] == "POST" else None
    named = await w.chat(GPT)
    assert code(named)[1] == "NO_PRIVATE_HOST", named.text
    assert (await w.routing(no_training=False)).status_code == 200


@suite.case("TL-037")
async def table_file(t):
    await t.clear_model_lists()
    server = await t.start(pool_file=True)
    w = await t.workspace(server)
    reply = await w.chat("auto", headers={"Heimdall-Task": "classify"})
    # The table's rule is the cheapest listed for the task, which is test/plain.
    assert ok(reply) == "test/plain", (await w.receipt(reply))["decision"]
    catalog = await t.workspace(await t.server())
    await listed(catalog, GPT, MINI)
    log = await t.refuses_to_start(HEIMDALL_POOL_FILE=server.env["HEIMDALL_POOL_FILE"])
    assert "HEIMDALL_POOL_FILE" in log, log[-300:]
    await t.sql("DELETE FROM core.preferences")


suite.skip("TL-038", "not scripted: needs a signed or well-formed score file served to the server")

run(suite)
