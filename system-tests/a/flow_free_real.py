"""The whole flow for $0: a workspace of ":free" models only, model "auto", a free decision model.

Dry run (the default; fake provider only, no key is read):

    /workspaces/b-oc/apps/api/.venv/bin/python system-tests/a/flow_free_real.py

Real run. It reads OPENROUTER_API_KEY from the environment and writes real/flow_free_result.md:

    /workspaces/b-oc/apps/api/.venv/bin/python system-tests/a/flow_free_real.py --real

--server PATH: the checkout whose server runs (default /workspaces/b-oc).
--reader ID: another decision model, which must be free.

Before any call every model is checked to have price 0 in OpenRouter's public lists. At most
45 OpenRouter calls a UTC day, decisions and answers together, under 20 a minute, counted in a
file shared with the grid scripts (~/.heimdall-grid-openrouter-DATE.json). Nothing is retried.
The first refusal or limit stops all further calls of that run. The prompts are made up.
"""

import argparse
import asyncio
import json
import os
import sys
import tempfile
import urllib.request
from datetime import UTC, datetime
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument("--real", action="store_true")
parser.add_argument("--server", default="/workspaces/b-oc")
parser.add_argument("--reader", default="perplexity/pplx-decider-flash-v1.3:free")
args, cases = parser.parse_known_args()
sys.argv = [sys.argv[0], *cases]
REAL, READER = args.real, args.reader
SERVER = Path(args.server).resolve()
# Taken out before anything else runs, and never put back.
_found = {name: os.environ.pop(name, "") for name in
          ("OPENCODE_API_KEY", "OPENROUTER_API_KEY", "GOOGLE_API_KEY", "GEMINI_API_KEY")}  # fmt: skip
KEY = _found["OPENROUTER_API_KEY"] if REAL else "dry-run-made-up-openrouter-key"

HERE = Path(__file__).resolve().parent / "real"
RESULT = HERE / "flow_free_result.md"
# Free, take tools, answer chat completions, and have published test scores in the scorecard.
ALLOWED = (
    "nvidia/nemotron-3-ultra-550b-a55b:free",
    "nvidia/nemotron-3.5-super-vl:free",
    "nvidia/nemotron-3.5-lightning:free",
    "z-ai/glm-5.3:free",
    "google/gemma-4-31b-it:free",
)
MOST = 30
PUBLIC = "https://openrouter.ai/api/v1/models"


def not_free(listed: list[dict], wanted: list[str]) -> list[str]:
    """Why any of `wanted` may not be used: not listed, or a price that is not 0."""
    by_id = {m["id"]: m for m in listed}
    wrong = []
    for name in wanted:
        prices = by_id.get(name, {}).get("pricing")
        if not name.endswith(":free") or not prices:
            wrong.append(f"{name}: not listed as a free model")
        elif any(float(v) != 0 for k, v in prices.items() if k != "discount" and v is not None):
            wrong.append(f"{name}: has a price above 0: {prices}")
    return wrong


def public_list() -> list[dict]:
    """OpenRouter's public lists. No key is sent."""
    found = []
    for url in (PUBLIC, f"{PUBLIC}?output_modalities=decisions"):
        with urllib.request.urlopen(url, timeout=30) as reply:
            found += json.load(reply)["data"]
    return found


def write_result(text: str) -> None:
    if KEY and KEY in text:
        raise SystemExit("the key would have been written; nothing saved")
    print(text)
    if REAL:
        RESULT.write_text(text)


if REAL:
    if not KEY:
        raise SystemExit("OPENROUTER_API_KEY is not set")
    # Read before the harness closes this process to other hosts.
    _wrong = not_free(public_list(), [*ALLOWED, READER])
    if _wrong:
        write_result("# $0 flow: REFUSED TO RUN, no call was made\n\n" + "\n".join(_wrong) + "\n")
        raise SystemExit(1)

os.environ["SYSTEM_TEST_SERVER_ROOT"] = str(SERVER)
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import httpx  # noqa: E402
from lib.harness import API, PATCH, Suite, run  # noqa: E402

import heimdall_api  # noqa: E402
from tests.test_sources import MODELS_DEV  # noqa: E402

suite = Suite()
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
    ("translate", "Translate into French: 'The bakery on Plum Street opens at seven.'", None),
    ("code fix", "This Python function should add two numbers but is wrong. Give the fixed "
     "function only:\ndef add(a, b):\n    return a - b", None),
    ("summarise", "Summarise in one sentence: The made-up town of Varnholt voted to plant 200 "
     "lime trees along its river. Work starts in spring and volunteers will water them for two "
     "years. Some shop owners asked that parking spaces be kept.", None),
    ("maths", "A train goes 180 km in 2 hours 15 minutes. What is its speed in km/h? Show one "
     "line of working.", None),
    ("tool call", "What is the weather in Lisbon today? Use the get_weather tool.", [WEATHER]),
)  # fmt: skip


def fake(request: dict):
    """The dry run's lists, decision model and answers."""
    host, path, body = request["host"], request["path"], request["body"] or {}
    if request["method"] == "GET":
        if host == "openrouter.ai" and path == "/api/v1/credits":
            return 200, {"data": {"total_credits": 0, "total_usage": 0}}, {}
        if host == "openrouter.ai" and path == "/api/v1/models":
            return 200, {"data": [listed_model(m) for m in ALLOWED]}, {}
        if host == "models.dev":
            return 200, json.loads(json.dumps(MODELS_DEV, default=float)), {}
        return None
    if "questions" in body:
        text = body["state"]
        name = next((task for part, task in (
            ("Translate", "translate"), ("Summarise", "summarise"), ("Python", "write-code"),
            ("weather", "use-tools")) if part in text), "answer-question")  # fmt: skip
        answers = {"task": {"type": "choice", "choice": name, "probabilities": {name: 0.9}},
                   "change": {"type": "choice", "choice": "new"}}  # fmt: skip
        usage = {"cost": 0, "input_tokens": 9}
        return 200, {"model": body["model"], "answers": answers, "usage": usage}, {}
    if path.endswith("/chat/completions"):
        message = {"role": "assistant", "content": "A made-up answer."}
        if body.get("tools"):
            call = {"id": "c1", "type": "function",
                    "function": {"name": "get_weather", "arguments": '{"city":"Lisbon"}'}}  # fmt: skip
            message = {"role": "assistant", "content": None, "tool_calls": [call]}
        usage = {"prompt_tokens": 9, "completion_tokens": 3, "total_tokens": 12, "cost": 0}
        choice = {"index": 0, "message": message, "finish_reason": "stop"}
        return 200, {"id": "gen-1", "object": "chat.completion", "model": body["model"],
                     "choices": [choice], "usage": usage}, {}  # fmt: skip
    return None


def listed_model(name: str) -> dict:
    return {
        "id": name, "canonical_slug": name.removesuffix(":free"), "name": "A free model",
        "created": 1780551208, "context_length": 200000,
        "architecture": {"input_modalities": ["text"], "output_modalities": ["text"]},
        "pricing": {"prompt": "0", "completion": "0"},
        "top_provider": {"context_length": 200000, "max_completion_tokens": 65536},
        "supported_parameters": ["max_tokens", "tool_choice", "tools", "reasoning"],
        "endpoints": ["/api/v1/chat/completions", "/api/v1/messages", "/api/v1/responses"],
    }  # fmt: skip


def gridlib_evidence(counts: Path) -> list[str]:
    """Every call the server made: what was sent, and a refusal as it came (ids removed)."""
    path = counts.with_name(counts.name + ".calls.jsonl")
    lines = ["## Every provider call of this run (no headers; ids removed)", ""]
    for each in json.loads(counts.read_text()).get("blocked", []):
        lines.append(f"- {each['path']} {each['model']}: NOT SENT, the script's guard: {each['why']}")
    for line in path.read_text().splitlines() if path.exists() else []:
        each = json.loads(line)
        lines.append(f"- {each['path']} model {each['model']}: HTTP {each['status']}")
        lines.append(f"  - sent: `{each['sent']}`")
        if "reply" in each:
            lines.append(f"  - reply: `{' '.join(each['reply'].split())}`")
    return lines


def count_file(path: Path, most: int = MOST) -> Path:
    """Made only if it is not there: a shared count is never reset by the script."""
    if not path.exists():
        path.write_text(json.dumps({"left": most, "made": 0, "stop": None, "times": []}))
    return path


async def guarded_server(t, counts: Path, **extra: str):
    """A server whose only way out is OpenRouter's free models, counted."""
    env = {
        "PYTHONPATH": os.pathsep.join([str(HERE), str(PATCH), str(API / "src")]),
        "REAL_PROVIDER": "openrouter",
        "REAL_MODEL": ",".join(ALLOWED),
        "REAL_READER": READER,
        "REAL_CALLS_FILE": str(counts),
        "REAL_SPACING_S": "3.5" if REAL else "0.1",
        "REAL_DB_HOST": httpx.URL(t.database_url).host,
        "OPENROUTER_API_KEY": KEY,  # The server's own key is what asks the decision model.
        "HEIMDALL_TASK_READER": READER,
        "HEIMDALL_TASK_READER_USD_PER_MILLION": "0",
        "HEIMDALL_PROVIDER_URL": "",
        "HEIMDALL_PROVIDER_TIMEOUT_S": "180",
        "HEIMDALL_OFFER_INTERVAL_S": "3600",
        "HEIMDALL_OWN_KEY_SPEND": "on",
    }
    if not REAL:
        env["REAL_STANDIN_PORT"] = t.standin.url.rsplit(":", 1)[1]
    return await t.start(**(env | extra))


async def free_workspace(t, server):
    """No money, one OpenRouter connection, only the free models. Returns it and what it lists."""
    w = await t.workspace(server, cap="0")
    limit = await w.owner.put(w.url("/own-key-limit"), json={"limit_usd": "0"})
    assert limit.status_code == 204, f"own-key limit: {limit.status_code}"
    made = await w.owner.post(w.url("/connections"), json={"provider": "openrouter", "api_key": KEY})
    assert made.status_code == 201, f"the connection was not added: {made.status_code}"
    listed: list[str] = []
    for _ in range(600):
        listed = [m["id"] for m in (await w.get("/v1/models")).json().get("data", [])]
        if set(ALLOWED) <= set(listed):
            break
        await asyncio.sleep(0.1)
    offered = [m for m in ALLOWED if m in listed]
    assert len(offered) >= 2, f"fewer than two of the free models are offered; listed {listed[:30]}"
    saved = await w.routing(models=offered)
    assert saved.status_code == 200, f"the model list was not saved: {saved.text}"
    found = await t.sql(
        "SELECT id, offer::text AS offer FROM core.offers WHERE connection = 'openrouter'"
        " AND id = ANY($1::text[])",
        offered,
    )
    prices = [float(p["usd"]) for row in found for p in json.loads(row["offer"])["prices"]]
    assert prices and not any(prices), f"a stored offer is not at price 0: {prices}"
    listed = [m["id"] for m in (await w.get("/v1/models")).json()["data"]]
    others = [m for m in listed if not m.startswith("auto") and m not in ALLOWED]
    assert not others, f"the workspace lists a model that is not allowed: {others}"
    return w, offered, listed


async def one_task(w, name: str, text: str, tools) -> tuple[bool, str]:
    body = {"model": "auto", "max_tokens": 3000, "messages": [{"role": "user", "content": text}]}
    if tools:
        body["tools"] = tools
    reply = await w.server.client.post(
        "/v1/chat/completions", json=body, headers={"Authorization": f"Bearer {w.key}"}, timeout=200
    )
    lines = [f"## {name}", "", f"Asked (made up): {text[:160]!r}", f"HTTP {reply.status_code}"]
    request_id = reply.headers.get("heimdall-request-id")
    if not request_id:
        return False, "\n".join([*lines, f"No receipt. Reply: {reply.text[:300]}", ""])
    await w.settled()
    receipt = (await w.get(f"/v1/requests/{request_id}")).json()
    decision = receipt.get("decision") or {}
    reader = decision.get("reader")
    considered = ", ".join(f"{c['model']} ({c.get('strength')})" for c in decision.get("considered", []))
    said, served = "", False
    if reply.status_code == 200:
        message = reply.json()["choices"][0]["message"]
        calls = message.get("tool_calls")
        said = (
            f"tool call {calls[0]['function']['name']}({calls[0]['function']['arguments'][:100]})"
            if calls else (message.get("content") or "").strip()[:200]
        )  # fmt: skip
    attempts = receipt.get("attempts", [])
    for a in attempts:
        served |= a["state"] == "settled" and bool(a["served_model"])
    lines += [
        f"- Decision model said: {json.dumps(reader) if reader else 'nothing recorded'}",
        f"- Task used for the choice: {decision.get('task')} (from {decision.get('task_from')})",
        f"- Considered (model, cautious strength): {considered or 'none recorded'}",
        f"- Counts: {json.dumps(decision.get('counts'))}",
        f"- Picked: {decision.get('model')}, because {decision.get('reason')}",
        *[
            f"- Attempt: {a['model']} -> served by {a['served_model']}, {a['state']}, "
            f"cost {a['cost']}, connection {a['connection_provider']}"
            for a in attempts
        ],
        f"- Answer: {said!r}" if said else f"- No answer: {reply.text[:300]}",
    ]
    proven = (
        served and bool(said) and isinstance(reader, dict) and receipt.get("state") == "succeeded"
        and all(float(a["cost"] or 0) == 0 for a in attempts)
        and decision.get("model") in ALLOWED and (not tools or said.startswith("tool call"))
    )  # fmt: skip
    lines += [f"- Proven (decision model answered, picked model answered, cost 0): {proven}", ""]
    return proven, "\n".join(lines)


async def flow(t, counts: Path) -> None:
    if not REAL:
        t.standin.reply = fake
    head = [
        f"# $0 flow, {'REAL' if REAL else 'DRY RUN with a fake provider, proves nothing real'}",
        "",
        f"- Run at {datetime.now(UTC):%Y-%m-%d %H:%M} UTC; server code {heimdall_api.__file__}",
        f"- Decision model: {READER} (price 0, set as HEIMDALL_TASK_READER)",
    ]
    parts, proven, server, problem = [], 0, None, ""
    try:
        state = json.loads(count_file(counts).read_text())
        assert not state["stop"] and state["left"] >= 2, f"the shared count forbids a run: {state['stop']}"
        # A refused model is not asked again, and does not stop the others.
        server = await guarded_server(t, counts, REAL_PER_MODEL="1")
        w, offered, listed = await free_workspace(t, server)
        head += [f"- Workspace list (offered): {', '.join(offered)}", f"- /v1/models lists: {', '.join(listed)}"]
        for at, (name, text, tools) in enumerate(TASKS):
            state = json.loads(counts.read_text())
            if state["stop"] or state["left"] < 2:
                problem = f"stopped before '{name}': {state['stop'] or 'no calls left'}"
                break
            if at and REAL:
                await asyncio.sleep(10)
            before = state["made"]
            good, part = await one_task(w, name, text, tools)
            if not good and json.loads(counts.read_text())["made"] == before:
                # No provider call was made (Heimdall may be resting the connection): a new
                # workspace asks once. That repeats no provider call.
                parts.append(part + "\nNo provider call was made; asked once from a new workspace.\n")
                w, _, _ = await free_workspace(t, server)
                good, part = await one_task(w, name, text, tools)
            proven += good
            parts.append(part)
    except Exception as exc:  # The result file must say what happened.
        problem = f"{type(exc).__name__}: {str(exc)[:600]}"
    finally:
        state = json.loads(counts.read_text())
        leaked = server is not None and KEY in server.logs()
        head += [
            f"- Proven: {proven} of {len(TASKS)} tasks",
            f"- Provider calls counted (decisions and answers, all runs sharing this count): {state['made']}, {state['left']} left",
            f"- Stop: {state['stop'] or 'none'}; refused by the script's guard: {state.get('refused_here') or 'none'}",
            f"- Key found in the server log: {'YES' if leaked else 'no'}",
        ]
        if problem:
            head.append(f"- Problem: {problem}")
        if server is not None:
            found = [line for line in server.logs().splitlines() if "task not read" in line]
            head += [f"- Server log: {line[-160:]}" for line in found[:5]]
        refused = state.get("refused_models", {})
        head.append(f"- Models refused in this run: {refused or 'none'}")
        parts += gridlib_evidence(counts)
        write_result("\n".join([*head, "", *parts]).rstrip() + "\n")
    assert not problem and proven == len(TASKS) and not leaked, problem or f"{proven} proven"


async def real_flow(t) -> None:
    # OpenRouter's one count for the UTC day, shared with the grid scripts (real/gridlib.py).
    day = datetime.now(UTC).date().isoformat()
    path = Path.home() / f".heimdall-grid-openrouter-{day}.json"
    if path.exists():
        state = json.loads(path.read_text())
        state["stop"] = None
        state.pop("refused_here", None)
        state.pop("refused_models", None)
        state.pop("blocked", None)
        path.with_name(path.name + ".calls.jsonl").unlink(missing_ok=True)
        path.write_text(json.dumps(state))
    else:
        used = 2 if day == "2026-12-27" else 0
        count_file(path, 45 - used)
    await flow(t, path)


async def dry_flow(t) -> None:
    with tempfile.TemporaryDirectory() as folder:
        await flow(t, Path(folder) / "count.json")


async def caps(t) -> None:
    """The count, the rate, the stop and the model check hold however Heimdall is asked."""
    listed = [listed_model(m) for m in ALLOWED]
    paid = {**listed[0], "pricing": {"prompt": "0.0000001", "completion": "0"}}
    assert not not_free(listed, list(ALLOWED))
    assert not_free([paid], [ALLOWED[0]]) and not_free(listed, ["maker/unlisted:free"])
    assert not_free(listed, ["maker/paid"])
    print("  price check: a price above 0, an unlisted model and a paid name are refused")
    t.standin.reply = fake

    def reached() -> list[str]:
        return [r["path"] for r in t.standin.seen if r["host"] == "openrouter.ai" and r["method"] == "POST"]

    async def ask(w, times: int) -> None:
        for n in range(times):
            await w.chat(model="auto", text=f"Translate into French: number {n}", max_tokens=50)

    with tempfile.TemporaryDirectory() as folder:
        file = count_file(Path(folder) / "rate.json")
        server = await guarded_server(t, file, REAL_SPACING_S="0")
        w, _, _ = await free_workspace(t, server)
        await ask(w, 16)
        state = json.loads(file.read_text())
        print(f"  rate: 16 auto requests, {len(reached())} calls reached the provider in one window; "
              f"refused: {state.get('refused_here')}")  # fmt: skip
        assert len(reached()) == state["made"] == 19
        await server.stop()

        t.standin.seen.clear()
        file = count_file(Path(folder) / "cap.json")
        server = await guarded_server(t, file, REAL_SPACING_S="0", REAL_WINDOW_S="0")
        w, _, _ = await free_workspace(t, server)
        await ask(w, 22)
        paths = reached()
        decisions = sum(p.endswith("/decisions") for p in paths)
        print(f"  cap: 22 auto requests, {len(paths)} calls reached ({decisions} decisions, "
              f"{len(paths) - decisions} answers)")  # fmt: skip
        assert len(paths) == MOST and decisions
        await server.stop()
        server = await guarded_server(t, file, REAL_SPACING_S="0", REAL_WINDOW_S="0")
        w, _, _ = await free_workspace(t, server)
        await ask(w, 2)
        print(f"  after a restart with the same count: {len(reached()) - MOST} more reached")
        assert len(reached()) == MOST
        await server.stop()

        for name, hit in (("answer", "/chat/completions"), ("decision", "/decisions")):
            t.standin.seen.clear()
            limited = {"error": {"code": 429, "message": "rate limit"}}
            t.standin.refuse = lambda r, hit=hit: (
                (429, limited, {}) if r["method"] == "POST" and r["path"].endswith(hit) else None
            )
            file = count_file(Path(folder) / f"{name}.json")
            server = await guarded_server(t, file, REAL_SPACING_S="0")
            w, _, _ = await free_workspace(t, server)
            await ask(w, 3)
            state = json.loads(file.read_text())
            print(f"  429 on the {name}: calls reached {reached()}; stop: {state['stop']}")
            assert state["stop"] and reached()[-1].endswith(hit)
            assert sum(p.endswith(hit) for p in reached()) == 1
            await server.stop()


if REAL:
    suite.case("FLOW-free-real", 600)(real_flow)
else:
    suite.case("FLOW-free-dry", 200)(dry_flow)
    suite.case("FLOW-free-caps", 300)(caps)
run(suite)
