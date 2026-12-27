"""Grid part A: each provider on its own, through Heimdall.

For OpenRouter (a ":free" model), OpenCode Go and Google: connect, list models, a plain reply, a
streamed reply and a tool call, each reply checked against its receipt for tokens and cost.

Dry run (the default; fake providers only, no key is read):

    /workspaces/b-oc/apps/api/.venv/bin/python system-tests/a/grid_a.py

Real run. Keys come from the environment; writes real/grid_a_<provider>.md:

    /workspaces/b-oc/apps/api/.venv/bin/python system-tests/a/grid_a.py --real --provider openrouter

--provider openrouter|go|google|all. --server PATH (default /workspaces/b-oc).
--openrouter-model ID: the ":free" model asked first.

OpenRouter's free models are often busy, so its cells walk through several, of different makers:
ONE call to each, the next cell still to be proven, until all three have worked. A model that
refused is not asked again; a refusal about the account ends the column.

Every provider call is listed in the result file: what was sent, and a refusal as it came.

Caps, in ~/.heimdall-grid-*.json and shared with the other grid scripts: OpenRouter 45 calls a
UTC day, Google 10 requests (its model list reads too), Go 15 (plan only). Nothing is retried.
A limit or a busy provider is "not proven yet", and ends that provider's cells only.
"""

import json
import os
import subprocess
import sys
import tempfile
import urllib.request
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

# Free models that take tools, one maker after another; a maker's second model comes last.
FREE = (
    "z-ai/glm-5.3:free",
    "google/gemma-4-31b-it:free",
    "prime-intellect/intellect-4:free",
    "liquid/lfm-3-1.7b:free",
    "particle-ai/particle-1:free",
    "recursive/flint-v1.1:free",
    "scaledown/toolcall:free",
    "nvidia/nemotron-3.5-lightning:free",
    "nvidia/nemotron-3.5-super-vl:free",
    "google/gemma-4-26b-a4b-it:free",
)


def public_free() -> set[str] | None:
    """The models with price 0 and tools in OpenRouter's public list. No key is sent."""
    if "--real" not in sys.argv:
        return None
    with urllib.request.urlopen("https://openrouter.ai/api/v1/models", timeout=30) as reply:
        listed = json.load(reply)["data"]
    return {
        m["id"] for m in listed
        if "tools" in m.get("supported_parameters", []) and m.get("pricing")
        and all(float(v) == 0 for k, v in m["pricing"].items() if k != "discount" and v is not None)
    }  # fmt: skip


# Asked before the harness, which the next import loads, closes this process to other hosts.
PUBLIC_FREE = public_free()
sys.path.insert(0, str(Path(__file__).resolve().parent / "real"))
import gridlib  # noqa: E402 - takes the keys out of the environment
from lib.harness import Suite, run  # noqa: E402

from tests.test_step2 import sse  # noqa: E402

suite = Suite()
CELLS = ("connect", "list models", "plain reply", "streamed reply", "tool call")
FIRST = gridlib.args.openrouter_model
gridlib.OPENROUTER_MODELS[:] = [
    m for m in dict.fromkeys((FIRST, *FREE))
    if m.endswith(":free") and (PUBLIC_FREE is None or m in PUBLIC_FREE)
]  # fmt: skip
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


def fake_chat(request: dict):
    """The dry run's replies, with a tool call when tools are offered."""
    found = gridlib.fake_lists(request)
    body = request["body"] or {}
    if found or request["method"] != "POST" or body.get("stream"):
        return found
    message = {"role": "assistant", "content": "A made-up answer."}
    if body.get("tools"):
        call = {"id": "c1", "type": "function",
                "function": {"name": "get_weather", "arguments": '{"city":"Lisbon"}'}}  # fmt: skip
        message = {"role": "assistant", "content": None, "tool_calls": [call]}
    usage = {"prompt_tokens": 9, "completion_tokens": 3, "total_tokens": 12, "cost": 0}
    choice = {"index": 0, "message": message, "finish_reason": "stop"}
    return 200, {"id": "gen-1", "object": "chat.completion", "model": body["model"],
                 "choices": [choice], "usage": usage}, {}  # fmt: skip


def fake_stream(path: str, body: dict) -> list[bytes]:
    base = {"id": "gen-2", "object": "chat.completion.chunk", "model": body["model"]}
    usage = {"prompt_tokens": 9, "completion_tokens": 3, "total_tokens": 12, "cost": 0}
    chunks = [
        {**base, "choices": [{"index": 0, "delta": {"content": "hello"}, "finish_reason": None}]},
        {**base, "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]},
        {**base, "choices": [], "usage": usage},
    ]
    return [sse(c) for c in chunks] + [b"data: [DONE]\n\n"]


def refusals(request: dict):
    body = request["body"] or {}
    if request["method"] != "POST" or body.get("model") not in gridlib.OPENROUTER_MODELS[:2]:
        return None
    status = 404 if body["model"] == gridlib.OPENROUTER_MODELS[0] else 429
    said = {"error": {"code": status, "message": f"made up: {status}",
                      "metadata": {"raw": "x"}}, "user_id": "user_abcdefgh12345"}  # fmt: skip
    return status, said, {}


async def call(w, way, kind: str):
    """One call. Returns (status, request id, text or tool call, usage, raw reply)."""
    body = {"model": way.model, "max_tokens": 2000,
            "messages": [{"role": "user", "content": "Say hello in one short sentence."}]}  # fmt: skip
    if kind == "streamed reply":
        body |= {"stream": True, "stream_options": {"include_usage": True}}
    if kind == "tool call":
        body["messages"][0]["content"] = "What is the weather in Lisbon? Use the get_weather tool."
        body["tools"] = [WEATHER]
    reply = await w.server.client.post(
        "/v1/chat/completions", json=body, headers={"Authorization": f"Bearer {w.key}"}, timeout=200
    )
    said, usage = "", {}
    if reply.status_code == 200 and kind == "streamed reply":
        for line in reply.text.splitlines():
            if not line.startswith("data: ") or line == "data: [DONE]":
                continue
            part = json.loads(line[6:])
            usage = part.get("usage") or usage
            for choice in part.get("choices") or []:
                said += choice.get("delta", {}).get("content") or ""
    elif reply.status_code == 200:
        found = reply.json()
        usage = found.get("usage") or {}
        message = found["choices"][0]["message"]
        if calls := message.get("tool_calls"):
            said = f"tool call {calls[0]['function']['name']}({calls[0]['function']['arguments'][:80]})"
        else:
            said = message.get("content") or ""
    return reply.status_code, reply.headers.get("heimdall-request-id"), said.strip(), usage, reply.text


async def check(t, w, way, name: str, kind: str, connection_id: str) -> tuple[bool, str]:
    status, request_id, said, usage, raw = await call(w, way, kind)
    if status != 200:
        return False, f"HTTP {status}: {raw[:250]}"
    await w.settled()
    receipt = (await w.get(f"/v1/requests/{request_id}")).json()
    attempt = receipt["attempts"][-1]
    rows = await t.sql(
        "SELECT offer::text AS offer FROM core.offers WHERE connection = $1 AND id = $2",
        way.connection, way.model.split("/")[-1] if name != "openrouter" else way.model,
    )  # fmt: skip
    billing = await t.sql(
        "SELECT a.billing_source FROM core.attempts a WHERE a.request_id = $1::uuid", request_id
    )
    cost = None if receipt["cost"] is None else Decimal(receipt["cost"])
    wrong = []
    if not said or (kind == "tool call" and not said.startswith("tool call get_weather")):
        wrong.append(f"the reply has no {'tool call' if kind == 'tool call' else 'text'}: {said[:100]!r}")
    if receipt["state"] != "succeeded" or attempt["state"] != "settled":
        wrong.append(f"state {receipt['state']}/{attempt['state']}")
    if attempt["connection_id"] != connection_id or attempt["connection_provider"] != way.connection:
        wrong.append(f"receipt names connection {attempt['connection_provider']}")
    tokens = (attempt["input_tokens"], attempt["output_tokens"])
    said_tokens = (usage.get("prompt_tokens"), usage.get("completion_tokens"))
    if None in tokens or tokens != said_tokens:
        wrong.append(f"receipt tokens {tokens}, reply usage {said_tokens}")
    if any(r["billing_source"] == "balance" for r in billing):
        wrong.append("billed to the paid balance")
    expected = None
    if name == "openrouter":
        expected = "price 0"
        if cost != 0:
            wrong.append(f"cost {cost}, expected 0")
    else:
        # Built-in price list, or the offer: base prices only, per million tokens.
        usd = {"input": None, "output": None}
        for row in rows:
            for price in json.loads(row["offer"])["prices"]:
                when = price.get("when") or {}
                if price["what"] in usd and not (when.get("hours") or when.get("above_tokens") or when.get("batch")):
                    usd[price["what"]] = Decimal(price["usd"])
        if name == "google":  # Its offer comes from the model-prices list.
            found = await t.sql(
                "SELECT offer::text AS offer FROM core.offers WHERE connection = 'model-prices' AND id = $1",
                way.model,
            )
            for row in found:
                for price in json.loads(row["offer"])["prices"]:
                    if price["what"] in usd and not price["when"].get("above_tokens"):
                        usd[price["what"]] = Decimal(price["usd"])
        if cost is None:
            wrong.append("no cost on the receipt")
        elif None not in usd.values() and None not in tokens:
            expected = (tokens[0] * usd["input"] + tokens[1] * usd["output"]) / 1_000_000
            # A provider's own cost figure wins; Go may double its price in its busy hours.
            if cost > expected * 2 + Decimal("0.000000002") and gridlib.REAL:
                wrong.append(f"cost {cost}, list price gives {expected}")
    detail = (
        f"{said[:100]!r}; served {attempt['served_model']}; tokens in/out {tokens[0]}/{tokens[1]}; "
        f"cost {receipt['cost']} ({attempt['cost_source']}; expected {expected}); "
        f"billing {sorted({str(r['billing_source']) for r in billing})}"
    )
    return not wrong, detail if not wrong else f"{'; '.join(wrong)}; {detail}"


def outcome(entry: dict | None, good: bool) -> str:
    if good:
        return "works"
    if entry is None or entry["status"] in (None, 429, 503, 529):
        return "not proven"
    return "fails"


async def rotate(t, server, w, way, connection_id: str, listed: list, counts, cells, extra) -> None:
    """One call to each model, for the first cell not yet proven, until all three are."""
    extra.append("Models tried, one call each:")
    worst = dict.fromkeys(CELLS[2:], "not proven")
    notes = {kind: [] for kind in CELLS[2:]}
    for model in gridlib.OPENROUTER_MODELS:
        left = [kind for kind in CELLS[2:] if cells[kind][0] != "works"]
        if not left or json.loads(counts.read_text())["stop"]:
            break
        if model not in listed:
            extra.append(f"  {model}: not listed by Heimdall")
            continue
        kind = left[0]
        asked = way._replace(model=model)
        before = len(gridlib.calls(counts))
        good, detail = await check(t, w, asked, "openrouter", kind, connection_id)
        if len(gridlib.calls(counts)) == before and not good:
            # Heimdall made no call (it may rest the connection): ask from a new workspace.
            extra.append(f"  {model}: Heimdall made no provider call: {' '.join(detail.split())[:200]}")
            w, made = await gridlib.connect(t, server, "openrouter")
            connection_id = made.json()["id"]
            await gridlib.wait_listed(w, model, 60)
            good, detail = await check(t, w, asked, "openrouter", kind, connection_id)
        new = gridlib.calls(counts)[before:]
        entry = new[-1] if new else None
        state = outcome(entry, good)
        status = entry["status"] if entry else "no call"
        extra.append(f"  {model}: {kind}: {state} (provider HTTP {status})")
        notes[kind].append(f"{model}: {detail}")
        if state == "works":
            cells[kind] = ("works", f"{model}: {detail}")
            continue
        if state == "fails":
            worst[kind] = "fails"
        cells[kind] = (worst[kind], "; ".join(notes[kind]))
        if why := json.loads(counts.read_text()).get("refused_here"):
            extra.append(f"  the script's guard refused: {why}")
            break
    stop = json.loads(counts.read_text())["stop"]
    for kind in CELLS[2:]:
        if cells[kind][1] == "not reached":
            cells[kind] = ("not proven", stop or "no model left to try")


async def provider(t, name: str, folder: Path | None) -> None:
    way = gridlib.WAYS[name]
    cells = {cell: ("not proven", "not reached") for cell in CELLS}
    extra: list[str] = []
    await fill(t, name, way, folder, cells, extra)
    bad = [c for c, (state, _) in cells.items() if state != "works"]
    assert not bad, f"not working or not proven: {', '.join(bad)}"


async def fill(t, name, way, folder, cells: dict, extra: list) -> None:
    counts = None
    server = None
    try:
        if not way.key:
            cells.update({cell: ("not proven", "its key is not in the environment") for cell in CELLS})
            return
        counts = gridlib.count_file(name, folder, "a" if name == "go" else "")
        if json.loads(counts.read_text())["left"] <= 0:
            cells.update({cell: ("not proven", "its call limit is used up") for cell in CELLS})
            return
        if not gridlib.REAL:
            t.standin.reply = fake_chat
            t.standin.script = fake_stream
            if name == "openrouter":  # The first is refused and the second busy.
                t.standin.refuse = refusals
        more = {}
        if name == "openrouter":
            more = {"REAL_PER_MODEL": "1", "REAL_MODEL": ",".join(gridlib.OPENROUTER_MODELS)}
        server = await gridlib.guarded_server(t, name, counts, **more)
        w, made = await gridlib.connect(t, server, name)
        if made.status_code != 201:
            cells["connect"] = ("fails", f"HTTP {made.status_code}: {made.text[:200]}")
            return
        cells["connect"] = ("works", "HTTP 201")
        # Google's own list is read by a background task, which can take over a minute.
        listed = await gridlib.wait_listed(w, way.model, 180 if name == "google" else 60)
        models = [m for m in listed if not m.startswith("auto")]
        stored = await t.sql("SELECT id FROM core.offers WHERE connection = $1", way.connection)
        if way.model not in listed and name != "openrouter":
            why = gridlib.why_stopped(counts)
            state = "not proven" if gridlib.is_limit(why) else "fails"
            cells["list models"] = (state, f"{way.model} is not listed; listed {models[:20]}; {why}")
            return
        cells["list models"] = ("works", f"{len(models)} listed, {way.model} among them")
        if name == "go":
            extra.append(
                f"Go: {len(stored)} models in the plan's list were read, {len(models)} are listed by "
                f"Heimdall; deepseek/deepseek-v4.1-flash listed: "
                f"{'deepseek/deepseek-v4.1-flash' in listed}"
            )
        if name == "openrouter":
            await rotate(t, server, w, way, made.json()["id"], listed, counts, cells, extra)
            return
        for kind in CELLS[2:]:
            good, detail = await check(t, w, way, name, kind, made.json()["id"])
            why = gridlib.why_stopped(counts)
            if good:
                cells[kind] = ("works", detail)
            elif gridlib.is_limit(why):
                cells[kind] = ("not proven", f"{why}; {detail}")
            else:
                cells[kind] = ("fails", f"{why + '; ' if why else ''}{detail}")
            if why:
                for rest in CELLS[CELLS.index(kind) + 1 :]:
                    cells[rest] = ("not proven", f"not asked after: {why}")
                break
    except Exception as exc:  # The result file must say what happened.
        why = gridlib.why_stopped(counts) if counts else ""
        for cell, (state, detail) in cells.items():
            if detail == "not reached":
                cells[cell] = (
                    "not proven" if gridlib.is_limit(why) else "fails",
                    f"{type(exc).__name__}: {str(exc)[:300]} {why}",
                )
                break
    finally:
        write(t, name, way, cells, extra, counts, server)


def write(t, name, way, cells, extra, counts, server) -> None:
    used = "none"
    if counts:
        state = json.loads(counts.read_text())
        used = f"{state['made']} used, {state['left']} left; stop: {state['stop'] or 'none'}"
    log = server.logs() if server else ""
    lines = [
        f"# Grid A, {name}, {'REAL' if gridlib.REAL else 'DRY RUN with a fake provider, proves nothing real'}",
        "",
        f"- Run at {datetime.now(UTC):%Y-%m-%d %H:%M} UTC; server code {gridlib.API}",
        f"- Connection {way.connection}, model {way.model}",
        f"- Provider requests counted: {used}",
        *[f"- {line}" for line in extra],
        "",
        "| Cell | Result | Detail |",
        "| --- | --- | --- |",
    ]
    for cell, (state, detail) in cells.items():
        safe = " ".join(detail.split()).replace("|", "/")
        lines.append(f"| {cell} | {state} | {safe} |")
    lines += [""] + [f"| {who} | {why} |" for who, why in gridlib.REFUSED_CELLS]
    lines += gridlib.evidence({name: counts}) if counts else []
    text = "\n".join(lines) + "\n"
    if (way.key and way.key in text) or (way.key and way.key in log):
        raise SystemExit("the key appears in the result or the server log; nothing saved")
    print(text)
    if gridlib.REAL:
        (gridlib.HERE / f"grid_a_{name}.md").write_text(text)


def add(name: str) -> None:
    async def one(t):
        if gridlib.REAL:
            await provider(t, name, None)
        else:
            with tempfile.TemporaryDirectory() as folder:
                await provider(t, name, Path(folder))

    suite.case(f"A-{name}", 600)(one)


if gridlib.args.provider == "all":  # Each in its own process, so with its own database.
    codes = []
    for each in ("openrouter", "go", "google"):
        keys = {"OPENROUTER_API_KEY": "openrouter", "OPENCODE_API_KEY": "go", "GOOGLE_API_KEY": "google"}
        env = os.environ | {n: gridlib.WAYS[w].key for n, w in keys.items() if gridlib.REAL}
        command = [sys.executable, __file__, "--provider", each, "--server", str(gridlib.SERVER),
                   "--openrouter-model", gridlib.args.openrouter_model]  # fmt: skip
        codes.append(subprocess.run(command + ["--real"] * gridlib.REAL, env=env).returncode)
    raise SystemExit(max(codes))
add(gridlib.args.provider)
run(suite)
