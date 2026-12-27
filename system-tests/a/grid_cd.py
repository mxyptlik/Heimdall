"""Grid parts C and D: several real providers in one workspace.

C: all connected, model "auto" from a list with models of each, a free decision model, different
kinds of task; which provider and model was picked and answered is read from each receipt.
D: two connected; after an "auto" answer the connection that gave it is paused (our side), and the
next "auto" request must be answered by the other.

Dry run (the default; fake providers only, no key is read):

    /workspaces/b-oc/apps/api/.venv/bin/python system-tests/a/grid_cd.py --part c
    /workspaces/b-oc/apps/api/.venv/bin/python system-tests/a/grid_cd.py --part d

Real run, keys from the environment; writes real/grid_c.md or real/grid_d.md:

    /workspaces/b-oc/apps/api/.venv/bin/python system-tests/a/grid_cd.py --real --part d

--providers openrouter,go,google (C's default: all three; D's: openrouter,google).
Counts and caps as in grid_a.py, shared with it. No retry is made by this script; a provider that
refused or hit a limit is not asked again in that run (Heimdall may then use another one, which
the receipt shows).
"""

import asyncio
import json
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path

extra_args = {"--part": "c", "--providers": "", "--reader": "perplexity/pplx-decider-flash-v1.3:free"}
for flag in extra_args:
    if flag in sys.argv:
        at = sys.argv.index(flag)
        extra_args[flag] = sys.argv[at + 1]
        del sys.argv[at : at + 2]
PART, READER = extra_args["--part"], extra_args["--reader"]
NAMES = (extra_args["--providers"] or ("openrouter,go,google" if PART == "c" else "openrouter,google")).split(",")

sys.path.insert(0, str(Path(__file__).resolve().parent / "real"))
import gridlib  # noqa: E402 - takes the keys out of the environment
from lib.harness import Suite, run  # noqa: E402

suite = Suite()
if PART == "c":  # Models that answered for real in grid A, and one not yet tried.
    gridlib.OPENROUTER_MODELS[:] = ["liquid/lfm-3-1.7b:free", "recursive/flint-v1.1:free",
                                    "nvidia/nemotron-3.5-lightning:free",
                                    "nvidia/nemotron-3.5-super-vl:free"]  # fmt: skip
if PART == "d":  # Models that answered in grid A, not the one broken upstream.
    gridlib.OPENROUTER_MODELS[:] = ["nvidia/nemotron-3.5-lightning:free", "liquid/lfm-3-1.7b:free"]
MODELS = {name: [gridlib.WAYS[name].model] for name in NAMES}
if "openrouter" in MODELS:
    MODELS["openrouter"] = list(gridlib.OPENROUTER_MODELS)
WEATHER = {
    "type": "function",
    "function": {
        "name": "get_weather",
        "description": "Today's weather in a city",
        "parameters": {
            "type": "object",
            "properties": {"city": {"type": "string"}},
            "required": ["city"],
        },
    },
}
TASKS = (
    ("translate", "Translate into French: 'The bakery on Plum Street opens at seven.'"),
    ("code fix", "Give the fixed function only:\ndef add(a, b):\n    return a - b  # should add"),
    ("summarise", "Summarise in one sentence: The made-up town of Varnholt voted to plant 200 "
     "lime trees along its river. Volunteers will water them for two years."),
    ("maths", "A train goes 180 km in 2 hours 15 minutes. What is its speed in km/h?"),
    ("tool call", "What is the weather in Lisbon today? Use the get_weather tool."),
)  # fmt: skip


def fake(request: dict):
    """The dry run's lists, decision model and answers."""
    found = gridlib.fake_lists(request)
    body = request["body"] or {}
    if found or request["method"] != "POST":
        return found
    if "questions" in body:
        name = "translate" if "Translate" in body["state"] else "summarise"
        answers = {"task": {"type": "choice", "choice": name, "probabilities": {name: 0.9}},
                   "change": {"type": "choice", "choice": "new"}}  # fmt: skip
        return 200, {"model": body["model"], "answers": answers,
                     "usage": {"cost": 0, "input_tokens": 9}}, {}  # fmt: skip
    message = {"role": "assistant", "content": "A made-up answer."}
    if body.get("tools"):
        call = {"id": "c1", "type": "function",
                "function": {"name": "get_weather", "arguments": '{"city":"Lisbon"}'}}  # fmt: skip
        message = {"role": "assistant", "content": None, "tool_calls": [call]}
    usage = {"prompt_tokens": 9, "completion_tokens": 3, "total_tokens": 12, "cost": 0}
    choice = {"index": 0, "message": message, "finish_reason": "stop"}
    return 200, {"id": "gen-1", "object": "chat.completion", "model": body["model"],
                 "choices": [choice], "usage": usage}, {}  # fmt: skip


def stops(counts: dict[str, Path]) -> str:
    found = [f"{n}: {why}" for n, p in counts.items() if (why := gridlib.why_stopped(p))]
    for n, p in counts.items():
        refused = json.loads(p.read_text()).get("refused_models", {})
        found += [f"{n} {model}: {why}" for model, why in refused.items()]
    return "; ".join(found)


def sent(counts: dict[str, Path]) -> list[dict]:
    return [each for path in counts.values() for each in gridlib.calls(path)]


def verdict(good: bool, new: list[dict], counts: dict[str, Path]) -> str:
    """Busy, rate limited or never called is "not proven"; a plain refusal is "fails"."""
    if good:
        return "works"
    busy = any(each["status"] in (None, 429, 503, 529) for each in new)
    if busy or (not new and gridlib.is_limit(stops(counts) or "limit")):
        return "not proven"
    return "fails"


async def auto(w, text: str, tool: bool) -> dict:
    body = {"model": "auto", "max_tokens": 2000, "messages": [{"role": "user", "content": text}]}
    if tool:
        body["tools"] = [WEATHER]
    reply = await w.server.client.post(
        "/v1/chat/completions", json=body, headers={"Authorization": f"Bearer {w.key}"}, timeout=200
    )
    found = {"status": reply.status_code, "said": "", "attempts": [], "receipt": {}}
    if request_id := reply.headers.get("heimdall-request-id"):
        await w.settled()
        found["receipt"] = (await w.get(f"/v1/requests/{request_id}")).json()
        found["attempts"] = found["receipt"]["attempts"]
    if reply.status_code == 200:
        message = reply.json()["choices"][0]["message"]
        calls = message.get("tool_calls")
        found["said"] = (f"tool call {calls[0]['function']['name']}" if calls
                         else (message.get("content") or "").strip()[:80])  # fmt: skip
    else:
        found["said"] = reply.text[:200]
    good = reply.status_code == 200 and found["said"] and found["receipt"].get("state") == "succeeded"
    found["good"] = bool(good) and (not tool or found["said"].startswith("tool call"))
    return found


def describe(found: dict) -> str:
    decision = found["receipt"].get("decision") or {}
    reader = decision.get("reader")
    said = f"{reader['task']} (share {reader['share']})" if isinstance(reader, dict) else str(reader)
    tried = ", ".join(
        f"{a['connection_provider']}/{a['model']} {a['state']} cost {a['cost']} "
        f"tokens {a['input_tokens']}/{a['output_tokens']}"
        for a in found["attempts"]
    )
    return (f"decision model: {said}; picked {decision.get('model')} ({decision.get('reason')}); "
            f"attempts: {tried or 'none'}; HTTP {found['status']}; {found['said']!r}")  # fmt: skip


async def setup(t, folder: Path | None, rows: list, head: list):
    """One workspace with every provider whose key is there."""
    counts, ways = {}, {}
    for name in NAMES:
        if not gridlib.WAYS[name].key:
            rows.append((f"{name}: connect", "not proven", "its key is not in the environment"))
            continue
        counts[name] = gridlib.count_file(name, folder, PART if name == "go" else "")
        ways[name] = (MODELS[name], counts[name])
    assert len(ways) >= (1 if extra_args["--providers"] and PART == "c" else 2), "fewer than two providers have a key"
    reader = PART == "c" and "openrouter" in ways
    extra = {}
    if reader:
        ways["openrouter"] = (MODELS["openrouter"], counts["openrouter"])
        extra = {"REAL_READER": READER, "HEIMDALL_TASK_READER": READER,
                 "HEIMDALL_TASK_READER_USD_PER_MILLION": "0",
                 "OPENROUTER_API_KEY": gridlib.WAYS["openrouter"].key}  # fmt: skip
        head.append(f"- Decision model: {READER}")
    else:
        head.append("- Decision model: none")
    if not gridlib.REAL:
        t.standin.reply = fake
    if "google" in ways:
        # Without this "auto" never chooses a model offered only by the workspace's own Google
        # list (seen in the dry run): Google's offers must be read with a server key.
        extra["GOOGLE_API_KEY"] = gridlib.WAYS["google"].key
        head.append('- The server also has the Google key (GOOGLE_API_KEY): without it "auto" '
                    "does not use a Google connection at all")  # fmt: skip
    extra["REAL_PER_MODEL"] = "1"  # One busy model does not stop its provider's others.
    server = await gridlib.guarded_many(t, ways, **extra)
    w = await t.workspace(server, cap="0")
    limit = await w.owner.put(w.url("/own-key-limit"), json={"limit_usd": "0.25"})
    assert limit.status_code == 204, f"own-key limit: {limit.status_code}"
    connected = {}
    for name in ways:
        way = gridlib.WAYS[name]
        body = {"provider": way.connection, "api_key": way.key}
        made = await w.owner.post(w.url("/connections"), json=body, timeout=120)
        ok = made.status_code == 201
        rows.append((f"{name}: connect", "works" if ok else "fails", f"HTTP {made.status_code}"))
        if ok:
            connected[name] = made.json()["id"]
    wanted = {m for name in connected for m in MODELS[name]}
    listed: list[str] = []
    for _ in range(720):
        listed = await gridlib.listed(w)
        if wanted <= set(listed):
            break
        await asyncio.sleep(0.25)
    for name in connected:
        missing = [m for m in MODELS[name] if m not in listed]
        state = "works" if not missing else "not proven" if gridlib.is_limit(stops(counts)) else "fails"
        rows.append((f"{name}: list models", state, f"missing {missing}" if missing else ", ".join(MODELS[name])))
    offered = sorted(wanted & set(listed))
    saved = await w.routing(models=offered)
    assert saved.status_code == 200, f"the model list was not saved: {saved.text[:200]}"
    head.append(f"- Workspace list (auto chooses from these): {', '.join(offered)}")
    return server, w, counts, connected


async def part_c(t, w, counts, connected, rows: list) -> None:
    answered = set()
    for name, text in TASKS:
        if gridlib.REAL:
            await asyncio.sleep(21)  # The free decision model has a token limit.
        before = len(sent(counts))
        found = await auto(w, text, name == "tool call")
        if found["good"]:
            answered.add(found["attempts"][-1]["connection_provider"])
        # Counted by provider, so the new entries are those past the old number of each.
        new = sent(counts)
        state = verdict(found["good"], new if len(new) > before else [], counts)
        rows.append((f"auto: {name}", state, describe(found) + (f"; stopped: {stops(counts)}" if stops(counts) else "")))
    for name in connected:
        picked = gridlib.WAYS[name].connection in answered
        rows.append((f"{name}: picked by auto and answered", "works" if picked else "not proven",
                     "" if picked else f"auto did not get an answer from it; {stops(counts)}"))  # fmt: skip


async def part_d(t, w, counts, connected, rows: list) -> None:
    before = await auto(w, TASKS[0][1], False)
    state = "works" if before["good"] else "not proven" if gridlib.is_limit(stops(counts)) else "fails"
    rows.append(("before the block", state, describe(before)))
    if not before["good"]:
        rows.append(("switch-over", "not proven", f"no first answer; {stops(counts)}"))
        return
    first = before["attempts"][-1]["connection_provider"]
    name = next(n for n in connected if gridlib.WAYS[n].connection == first)
    paused = await w.owner.patch(w.url(f"/connections/{connected[name]}"), json={"enabled": False})
    assert paused.status_code == 200, f"could not pause: {paused.status_code}"
    used = json.loads(counts[name].read_text())["made"]
    after = await auto(w, TASKS[2][1], False)
    second = after["attempts"][-1]["connection_provider"] if after["attempts"] else None
    untouched = json.loads(counts[name].read_text())["made"] == used
    good = after["good"] and second != first and untouched
    state = "works" if good else "not proven" if gridlib.is_limit(stops(counts)) else "fails"
    rows.append(("switch-over", state,
                 f"{first} paused; then {second} answered; the paused one was asked again: "
                 f"{not untouched}; {describe(after)} {stops(counts)}"))  # fmt: skip


async def grid(t, folder: Path | None) -> None:
    rows: list[tuple[str, str, str]] = []
    head = [
        f"# Grid {PART.upper()}, {'REAL' if gridlib.REAL else 'DRY RUN with fake providers, proves nothing real'}",
        "",
        f"- Run at {datetime.now(UTC):%Y-%m-%d %H:%M} UTC; server code {gridlib.API}",
    ]
    server, counts = None, {}
    try:
        server, w, counts, connected = await setup(t, folder, rows, head)
        await (part_c if PART == "c" else part_d)(t, w, counts, connected, rows)
    except Exception as exc:  # The result file must say what happened.
        state = "not proven" if gridlib.is_limit(stops(counts)) else "fails"
        rows.append(("the run", state, f"{type(exc).__name__}: {str(exc)[:300]}"))
    finally:
        for name, path in counts.items():
            found = json.loads(path.read_text())
            head.append(f"- {name} requests counted: {found['made']} used, {found['left']} left")
        lines = [*head, f"- Stopped: {stops(counts) or 'nothing'}", "",
                 "| Cell | Result | Detail |", "| --- | --- | --- |"]  # fmt: skip
        for cell, state, detail in rows:
            safe = " ".join(detail.split()).replace("|", "/")
            lines.append(f"| {cell} | {state} | {safe} |")
        lines += [""] + [f"| {who} | {why} |" for who, why in gridlib.REFUSED_CELLS]
        lines += gridlib.evidence(counts)
        text = "\n".join(lines) + "\n"
        log = server.logs() if server else ""
        if any(way.key and (way.key in text or way.key in log) for way in gridlib.WAYS.values()):
            raise SystemExit("a key appears in the result or the server log; nothing saved")
        print(text)
        if gridlib.REAL:
            (gridlib.HERE / f"grid_{PART}.md").write_text(text)
    bad = [cell for cell, state, _ in rows if state != "works"]
    assert not bad, f"not working or not proven: {', '.join(bad)}"


async def one(t):
    if gridlib.REAL:
        await grid(t, None)
    else:
        with tempfile.TemporaryDirectory() as folder:
            await grid(t, Path(folder))


suite.case(f"GRID-{PART.upper()}", 900)(one)
run(suite)
