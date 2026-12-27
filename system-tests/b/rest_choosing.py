"""Parts of TL-025, 026, 029, 030 and 038 that no other test covers."""

import json
import sys
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import API, PATHS, Suite, code, expect, run  # noqa: E402

suite = Suite()
GPT, MINI = "openai/gpt-5", "openai/gpt-5-mini"
TASK = {"Heimdall-Task": "change-codebase"}
PNG = "data:image/png;base64,iVBORw0KGgo="


@suite.case("TL-025")
async def only_text_models(t):
    w = await t.workspace()
    text_only = ["google/gemma-2-27b-it", "meta-llama/llama-3.3-70b-instruct"]
    expect(await w.routing(models=text_only), 200)
    content = [{"type": "image_url", "image_url": {"url": PNG}}]
    t.standin.calls.clear()
    reply = await w.post(
        PATHS["chat"], {"model": "auto", "messages": [{"role": "user", "content": content}]}
    )
    expect(reply, 400)
    said = reply.json()["error"]["message"].lower()
    assert "read" in said or "image" in said, f"does not say why: {reply.text}"
    assert t.standin.calls == [], "a provider was called"
    assert float((await w.usage())["held"]) == 0
    assert not await t.sql(
        "SELECT 1 FROM core.attempts a JOIN core.requests r ON r.id = a.request_id"
        " WHERE r.workspace_id = $1", w.id)  # fmt: skip
    print(f"# TL-025 {code(reply)}: {reply.json()['error']['message']}", file=sys.stderr)


@suite.case("TL-026")
async def budget(t):
    w = await t.workspace()
    model = "anthropic/claude-sonnet-4.5"
    body = {"model": model, "max_tokens": 4000, "messages": [{"role": "user", "content": "hi"}],
            "thinking": {"type": "enabled", "budget_tokens": 100_000}}  # fmt: skip
    reply = await w.post(PATHS["messages"], body)
    expect(reply, 200)
    sent = t.standin.calls[-1]["body"]
    budget = (sent.get("thinking") or {}).get("budget_tokens")
    assert budget is not None and budget < sent["max_tokens"], sent


# Both rank well enough for coding work, so that price decides between them.
ASTRA, OPUS = "openai/gpt-6.3-astra", "anthropic/claude-opus-5.6"


async def two_priced(t):
    """A workspace with one connection selling two models, and a way to change their prices."""
    w = await t.workspace(cap="20")
    expect(await w.routing(models=[ASTRA, OPUS], setting="save"), 200)
    await t.offers("openai", {ASTRA: ("1", "2"), OPUS: ("8", "16")})
    await w.connect("openai")

    async def flip():
        await t.offers("openai", {ASTRA: ("30", "90"), OPUS: ("0.05", "0.1")})

    return w, flip


@suite.case("TL-029")
async def moves_after_an_hour_idle(t):
    w, flip = await two_priced(t)
    head = TASK | {"Heimdall-Session": "idle"}
    turns = [{"role": "user", "content": "made up work " * 50}]
    ask = lambda head: w.post(PATHS["chat"], {"model": "auto", "messages": turns}, headers=head)
    first = expect(await ask(head), 200).headers["heimdall-model"]
    await flip()
    fresh = expect(await ask(TASK | {"Heimdall-Session": "new"}), 200).headers["heimdall-model"]
    assert fresh != first, f"the price change did not change the best model ({first})"
    await t.sql("UPDATE core.sessions SET used_at = now() - interval '2 hours'")
    turns += [{"role": "assistant", "content": "hello"}, {"role": "user", "content": "and now"}]
    reply = expect(await ask(head), 200)
    found = (await w.receipt(reply))["decision"]
    assert reply.headers["heimdall-model"] == fresh, f"did not move: {found}"
    assert found.get("reason"), found


@suite.case("TL-030")
async def stays_between_call_and_result(t):
    w, flip = await two_priced(t)
    head = TASK | {"Heimdall-Session": "open-call"}
    call = {"id": "c1", "type": "function", "function": {"name": "f", "arguments": "{}"}}
    turns = [{"role": "user", "content": "made up work " * 50}]
    ask = lambda head, turns: w.post(
        PATHS["chat"], {"model": "auto", "messages": turns}, headers=head
    )
    first = expect(await ask(head, turns), 200).headers["heimdall-model"]
    await flip()
    other = expect(await ask(TASK | {"Heimdall-Session": "new"}, turns), 200)
    assert other.headers["heimdall-model"] != first, "the price change did nothing"
    # An hour idle would normally allow a move; an open tool call still must not.
    await t.sql("UPDATE core.sessions SET used_at = now() - interval '2 hours'")
    turns += [{"role": "assistant", "content": None, "tool_calls": [call]},
              {"role": "tool", "tool_call_id": "c1", "content": "42"}]  # fmt: skip
    reply = expect(await ask(head, turns), 200)
    found = (await w.receipt(reply))["decision"]
    assert reply.headers["heimdall-model"] == first, f"moved in an open tool call: {found}"


def score_file(high=MINI, low=GPT):
    """Scores under the shipped tests' names that put `high` far above `low`."""
    cards = json.loads((API / "src" / "heimdall_api" / "scorecard.json").read_text())["models"]
    found = {}
    for card in cards:
        if card["model_id"] not in (high, low) or card.get("variant"):
            continue
        for s in card["scores"]:
            for name, value in ((high, 100000), (low, 1)):
                key = (name, s["area"], s["source"], s.get("test"), s.get("framework"))
                found[key] = {"model_id": name, "area": s["area"], "source": s["source"],
                              "test": s.get("test"), "framework": s.get("framework"),
                              "effort": None, "value": value}  # fmt: skip
    day = datetime.now(UTC).date().isoformat()
    return {"version": 1, "date": day, "scores": list(found.values())}


async def pick(t, w):
    reply = expect(await w.chat("auto", "made up", headers=TASK), 200)
    return reply.headers["heimdall-model"]


def asked_for_scores(t):
    return [r for r in t.standin.seen if r["host"] == "scores.example.test"]


@suite.case("TL-038", 120)
async def score_file_off_on_broken(t):
    off = await t.start()
    w = await t.workspace(off)
    expect(await w.routing(models=[GPT, MINI], setting="best"), 200)
    plain = await pick(t, w)
    assert not asked_for_scores(t), "fetched with no address set"
    await off.stop()
    high, low = (MINI, GPT) if plain == GPT else (GPT, MINI)
    where = {"HEIMDALL_SCORES_URL": "https://scores.example.test/s.json",
             "HEIMDALL_SCORES_FILE": str(t.folder / "kept" / "scores.json")}  # fmt: skip
    t.standin.lists["scores.example.test"] = score_file(high, low)
    server = await t.start(**where)
    w.server = server
    await wait_for(lambda: Path(where["HEIMDALL_SCORES_FILE"]).exists(), "file kept")
    await wait_until_picks(t, w, high)
    await server.stop()
    t.standin.lists["scores.example.test"] = {"version": 1, "nonsense": True}
    w.server = await t.start(**where)
    await wait_for(lambda: "score file was not taken" in w.server.logs(), "broken file refused")
    # The kept file is loaded just after start-up, so give it a moment.
    await wait_until_picks(t, w, high)


async def wait_for(check, what, seconds=15):
    import asyncio

    for _ in range(seconds * 10):
        if check():
            return
        await asyncio.sleep(0.1)
    raise AssertionError(f"never happened: {what}")


async def wait_until_picks(t, w, model, seconds=15):
    import asyncio

    for _ in range(seconds * 2):
        got = await pick(t, w)
        if got == model:
            return
        await asyncio.sleep(0.5)
    raise AssertionError(f"the good file was not applied: still {got}, wanted {model}")


if __name__ == "__main__":
    run(suite)
