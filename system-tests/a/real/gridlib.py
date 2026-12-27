"""Shared by the grid scripts: the three providers, their call counts and a guarded server.

Import this before anything else from the harness. It takes every provider key out of the
environment. Counts are kept in the home folder, so every script and run shares them.
"""

import argparse
import asyncio
import copy
import hashlib
import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import NamedTuple

HERE = Path(__file__).resolve().parent
_found = {name: os.environ.pop(name, "") for name in
          ("OPENCODE_API_KEY", "OPENROUTER_API_KEY", "GOOGLE_API_KEY", "GEMINI_API_KEY")}  # fmt: skip

parser = argparse.ArgumentParser()
parser.add_argument("--real", action="store_true")
parser.add_argument("--server", default="/workspaces/b-oc")
parser.add_argument("--provider", default="all", choices=("all", "openrouter", "go", "google"))
parser.add_argument("--openrouter-model", default="nvidia/nemotron-3-ultra-550b-a55b:free")
args, cases = parser.parse_known_args()
sys.argv = [sys.argv[0], *cases]
REAL = args.real
SERVER = Path(args.server).resolve()
os.environ["SYSTEM_TEST_SERVER_ROOT"] = str(SERVER)
sys.path.insert(0, str(HERE.parents[1]))

import httpx  # noqa: E402
from lib.harness import API, PATCH  # noqa: E402

from tests.test_sources import MODELS_DEV, OPENCODE_GO  # noqa: E402


class Way(NamedTuple):
    connection: str
    model: str
    key: str
    most: int
    spacing: float
    own_limit: str


WAYS = {
    "openrouter": Way("openrouter", args.openrouter_model, _found["OPENROUTER_API_KEY"], 45, 3.5, "0"),
    # The plan only: the own-key limit is 0 and a reply billed to the balance stops everything.
    # The cheapest chat model with tools in the Go list that Heimdall offers and that does not
    # train on what it is sent (0.07 in, 0.281 out). deepseek-v4.1-flash is not offered: two
    # cards match it.
    "go": Way("opencode-go", "tencent/hy4-flash", _found["OPENCODE_API_KEY"], 15, 0, "0"),
    # Every request to Google counts, list reads too. Its free tier charges nothing; Heimdall
    # still counts the list price against this limit.
    "google": Way("google-ai-studio", "google/gemini-3.1-flash-lite",
                  _found["GOOGLE_API_KEY"] or _found["GEMINI_API_KEY"], 10, 15, "0.25"),
}  # fmt: skip
if not REAL:
    WAYS = {
        name: way._replace(key=f"dry-run-made-up-key-{name}", spacing=min(way.spacing, 0.2))
        for name, way in WAYS.items()
    }
OPENROUTER_MODELS = [args.openrouter_model]  # A script may add more ":free" ones.
REFUSED_CELLS = (("Vercel", "refused: no card"), ("OpenCode Zen", "refused: no credit"))


def count_file(name: str, folder: Path | None = None, part: str = "") -> Path:
    """The shared count of one provider (in `folder` for a dry run). Never reset here.

    OpenRouter's is for one UTC day (2 calls were used on 2026-12-27 before it existed), Go's for
    one agent or group of cells (`part`). A new run lifts an earlier stop but keeps the count.
    """
    stem = name
    left = WAYS[name].most
    if name == "openrouter":
        day = datetime.now(UTC).date().isoformat()
        stem = f"{name}-{day}"
        if REAL and day == "2026-12-27":
            left -= 2
    if part:
        stem += f"-{part}"
    path = (folder or Path.home()) / f".heimdall-grid-{stem}.json"
    if path.exists():
        state = json.loads(path.read_text())
        state["stop"] = None
        state.pop("refused_here", None)
        state.pop("refused_models", None)
        state.pop("blocked", None)
    else:
        state = {"left": left, "made": WAYS[name].most - left, "stop": None, "times": []}
    path.write_text(json.dumps(state))
    notes(path).unlink(missing_ok=True)  # The evidence is of this run only.
    return path


def notes(counts: Path) -> Path:
    return counts.with_name(counts.name + ".calls.jsonl")


def calls(counts: Path) -> list[dict]:
    """What the server sent in this run, and what was refused."""
    path = notes(counts)
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


def evidence(counts: dict[str, Path]) -> list[str]:
    lines = ["", "## Every provider call of this run (no headers; ids removed)", ""]
    for name, path in counts.items():
        for each in json.loads(path.read_text()).get("blocked", []):
            lines.append(f"- {name} {each['path']} model {each['model']}: NOT SENT, the script's "
                         f"guard: {each['why']}")  # fmt: skip
        for each in calls(path):
            lines.append(f"- {name} {each['path']} model {each['model']}: HTTP {each['status']}")
            lines.append(f"  - sent: `{each['sent']}`")
            if "reply" in each:
                lines.append(f"  - reply: `{' '.join(each['reply'].split())}`")
    return lines


def why_stopped(counts: Path) -> str:
    state = json.loads(counts.read_text())
    return state["stop"] or state.get("refused_here") or ""


def is_limit(why: str) -> bool:
    """A limit or a busy provider: the cell is 'not proven', not a failure."""
    signs = ("429", "503", "529", "limit", "too many calls", "call failed")
    return any(sign in why for sign in signs)


async def guarded_server(t, name: str, counts: Path, **extra: str):
    """A server whose only way out is one provider, counted in `counts`."""
    way = WAYS[name]
    env = {
        "PYTHONPATH": os.pathsep.join([str(HERE), str(PATCH), str(API / "src")]),
        "REAL_PROVIDER": name,
        "REAL_MODEL": way.model,
        "REAL_CALLS_FILE": str(counts),
        "REAL_SPACING_S": str(way.spacing),
        "REAL_DB_HOST": httpx.URL(t.database_url).host,
        "HEIMDALL_PROVIDER_URL": "",
        "HEIMDALL_PROVIDER_TIMEOUT_S": "180",
        "HEIMDALL_OFFER_INTERVAL_S": "3600",
        "HEIMDALL_OWN_KEY_SPEND": "on",
    }
    if not REAL:
        env["REAL_STANDIN_PORT"] = t.standin.url.rsplit(":", 1)[1]
    return await t.start(**(env | extra))


async def guarded_many(t, ways: dict[str, tuple[list[str], Path]], **extra: str):
    """A server whose only ways out are these providers: {name: (models, count file)}."""
    env = {
        "PYTHONPATH": os.pathsep.join([str(HERE), str(PATCH), str(API / "src")]),
        "REAL_PROVIDER": ",".join(ways),
        "REAL_DB_HOST": httpx.URL(t.database_url).host,
        "HEIMDALL_PROVIDER_URL": "",
        "HEIMDALL_PROVIDER_TIMEOUT_S": "180",
        "HEIMDALL_OFFER_INTERVAL_S": "3600",
        "HEIMDALL_OWN_KEY_SPEND": "on",
    }
    for name, (models, counts) in ways.items():
        env[f"REAL_MODEL_{name.upper()}"] = ",".join(models)
        env[f"REAL_CALLS_FILE_{name.upper()}"] = str(counts)
        env[f"REAL_SPACING_S_{name.upper()}"] = str(WAYS[name].spacing)
    if not REAL:
        env["REAL_STANDIN_PORT"] = t.standin.url.rsplit(":", 1)[1]
    return await t.start(**(env | extra))


async def listed(w) -> list[str]:
    return [m["id"] for m in (await w.get("/v1/models")).json().get("data", [])]


async def connect(t, server, name: str):
    """A workspace with no server money and one connection, and the connect call's status."""
    way = WAYS[name]
    w = await t.workspace(server, cap="0")
    limit = await w.owner.put(w.url("/own-key-limit"), json={"limit_usd": way.own_limit})
    assert limit.status_code == 204, f"own-key limit: {limit.status_code}"
    body = {"provider": way.connection, "api_key": way.key}
    made = await w.owner.post(w.url("/connections"), json=body, timeout=120)
    return w, made


async def wait_listed(w, model: str, seconds: float = 90) -> list[str]:
    for _ in range(int(seconds * 4)):
        found = await listed(w)
        if model in found:
            return found
        await asyncio.sleep(0.25)
    return found


def fake_lists(request: dict):
    """The dry run's answers to every list Heimdall reads."""
    if request["method"] != "GET":
        return None
    host, path = request["host"], request["path"]
    google_name = "gemini-3.1-flash-lite"
    if host == "raw.githubusercontent.com":  # model-prices: the latest name, then the list.
        def period(usd_in: float, usd_out: float) -> dict:
            rates = {"input": usd_in, "output": usd_out}
            return {"standard": [{"start": "2026-01-01T00:00:00Z", "rates": rates}]}

        snapshot = {"schema": 2, "prices": {
            "google": {google_name: period(0.25, 1.5)},
            "openai": {"gpt-5-mini": period(0.25, 2.0)},
            "anthropic": {"claude-haiku-5-5": period(0.1, 0.5)},
        }}  # fmt: skip
        if path.endswith("latest.json"):
            digest = hashlib.sha256(json.dumps(snapshot).encode()).hexdigest()
            now = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
            return 200, {"sha256": digest, "published_at": now}, {}
        return 200, snapshot, {}
    if host == "opencode.ai" and path.endswith("/openai/v1/models"):
        go = json.loads(json.dumps(OPENCODE_GO, default=float))
        cheap = copy.deepcopy(go["data"][0]) | {"id": "hy4-flash", "name": "Hy4 Flash",
                                                "canonical_id": "tencent/hy4-flash"}  # fmt: skip
        go["data"].append(cheap)
        return 200, go, {}
    if host == "openrouter.ai" and path == "/api/v1/credits":
        return 200, {"data": {"total_credits": 0, "total_usage": 0}}, {}
    if host == "openrouter.ai" and path.startswith("/api/v1/models"):
        models = [{
            "id": name, "canonical_slug": name.removesuffix(":free"), "name": "A free model",
            "created": 1780551208, "context_length": 1000000,
            "architecture": {"input_modalities": ["text"], "output_modalities": ["text"]},
            "pricing": {"prompt": "0", "completion": "0"},
            "top_provider": {"context_length": 1000000, "max_completion_tokens": 65536},
            "supported_parameters": ["max_tokens", "tool_choice", "tools", "reasoning"],
            "endpoints": ["/api/v1/chat/completions", "/api/v1/messages", "/api/v1/responses"],
        } for name in OPENROUTER_MODELS]  # fmt: skip
        return 200, {"data": models}, {}
    if host == "generativelanguage.googleapis.com":
        model = {"name": f"models/{google_name}", "version": "3.1", "displayName": google_name,
                 "inputTokenLimit": 1_000_000, "outputTokenLimit": 65_536,
                 "supportedGenerationMethods": ["generateContent", "countTokens"]}  # fmt: skip
        return 200, {"models": [model]}, {}
    if host == "models.dev":
        listing = json.loads(json.dumps(MODELS_DEV, default=float))
        listing.setdefault("google", {}).setdefault("models", {})[google_name] = {
            "id": google_name, "name": google_name, "tool_call": True,
            "structured_output": True, "reasoning": False, "release_date": "2026-03-01",
            "modalities": {"input": ["text"], "output": ["text"]},
            "limit": {"context": 1_000_000, "output": 65_536},
            "cost": {"input": 0.25, "output": 1.5},
        }  # fmt: skip
        return 200, listing, {}
    return None
