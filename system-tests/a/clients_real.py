"""TL-017: Claude Code, Codex and OpenCode each fix one small file and run its test.

UNFINISHED: written but never run. Do the dry run and fix what it finds before any real run.

Dry run (the default; fake providers only, no key is read):

    CLIENTS_DIR=$DIR/npm apps/api/.venv/bin/python system-tests/a/clients_real.py

Real run. The keys are taken from the environment; a provider whose key is missing is skipped:

    CLIENTS_DIR=$DIR/npm apps/api/.venv/bin/python system-tests/a/clients_real.py --real

For each agent, in this order, only going on while no model call of it has succeeded:
1. the owner's OpenCode Go plan (OPENCODE_API_KEY): at most MOST calls for each agent;
2. a free OpenRouter model (OPENROUTER_API_KEY): at most 30 calls in all, under 20 a minute;
3. Google's free tier (GOOGLE_API_KEY): at most 10 requests in all, 15 s apart.
The counts of 2 and 3 are kept in the home folder, so later runs share them. A provider that
refused is not asked again until a person removes its count file.

Heimdall answers Claude Code's format (Messages) and Codex's (Responses) through neither OpenCode
Go nor Google, so for those two only OpenRouter can serve.

Install the agents as `clients.py` says, in a folder outside the repository. Each agent runs under
`real/confine.py` with a new home and project folder, Heimdall's own test key and no other
variable of ours. The server can reach nothing but the one provider (`real/sitecustomize.py`).
A refusal stops that agent; nothing is retried.
"""

import asyncio
import copy
import json
import os
import shutil
import signal
import sys
import tempfile
from pathlib import Path
from typing import NamedTuple

REAL = "--real" in sys.argv
sys.argv = [a for a in sys.argv if a != "--real"]
# Taken out before anything else runs, and never put back.
_found = {name: os.environ.pop(name, "") for name in
          ("OPENCODE_API_KEY", "OPENROUTER_API_KEY", "GOOGLE_API_KEY", "GEMINI_API_KEY")}  # fmt: skip

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import httpx
import uvicorn
from lib.harness import API, PATCH, Skip, Suite, free_port, run

from tests.test_sources import MODELS_DEV, OPENCODE_GO
from tests.test_step2 import sse

HERE = Path(__file__).resolve().parent / "real"
CONFINE = str(HERE / "confine.py")


class Way(NamedTuple):
    connection: str
    model: str
    key: str
    most: int  # calls in all the script may make (Go: for each agent)
    spacing: float  # seconds between them in a real run
    own_limit: str
    agents: tuple[str, ...]  # whose format this connection answers through Heimdall


ALL = ("claude", "codex", "opencode")
WAYS = {
    # The cheapest model in the Go list that takes tools, answers chat completions and does not
    # train on what it is sent: 0.15 in and 0.60 out per million, the largest monthly allowance.
    "go": Way(
        "opencode-go", "deepseek/deepseek-v4.1-flash",
        _found["OPENCODE_API_KEY"], 15, 0, "0", ("opencode",),
    ),
    # Price 0, tools, all three formats, and a card of its own in Heimdall's scorecard.
    "openrouter": Way(
        "openrouter", "nvidia/nemotron-3-ultra-550b-a55b:free",
        _found["OPENROUTER_API_KEY"], 30, 3.5, "0", ALL,
    ),
    # Paid by use: Heimdall counts the list price against this limit; the free tier charges none.
    "google": Way(
        "google-ai-studio", "google/gemini-3.1-flash-lite",
        _found["GOOGLE_API_KEY"] or _found["GEMINI_API_KEY"], 10, 15, "0.25", ("opencode",),
    ),
}  # fmt: skip
if not REAL:
    WAYS = {
        name: way._replace(key=f"dry-run-made-up-key-{name}", spacing=min(way.spacing, 0.5))
        for name, way in WAYS.items()
    }
MOST = 15  # model calls of one agent through one provider, counted in front of Heimdall
COMMAND = "python3 test_calc.py"
TASK = (
    f"add() in calc.py is wrong. Read calc.py, fix it, then run exactly `{COMMAND}` and say "
    "whether it passed. Use no other command and change no other file."
)
CALC = "def add(a, b):\n    return a - b\n"
TEST = 'from calc import add\n\nassert add(2, 3) == 5\nprint("TEST" + "-OK")\n'
ASKED = ("/v1/chat/completions", "/v1/messages", "/v1/responses")

suite = Suite()


def installed() -> Path:
    return Path(os.environ["CLIENTS_DIR"]).resolve()


def node_home() -> Path:
    return Path(shutil.which("node")).resolve().parents[1]


def policy(root: Path, ports: list[int]) -> str:
    etc = "passwd group hosts resolv.conf nsswitch.conf ld.so.cache localtime alternatives ssl"
    read = ["/usr", "/bin", "/lib", "/lib64", "/proc", "/sys/fs/cgroup", "/dev/urandom"]
    read += [f"/etc/{name}" for name in etc.split()]
    read += [str(node_home()), str(installed())]
    write = [str(root), "/dev/null", "/dev/shm"]
    return json.dumps({"read": read, "write": write, "ports": ports})


def clean_env(root: Path) -> dict[str, str]:
    home = root / "home"
    return {
        "PATH": f"{node_home() / 'bin'}:/usr/local/bin:/usr/bin:/bin",
        "HOME": str(home),
        "SHELL": "/bin/bash",
        "LANG": "C.UTF-8",
        "TMPDIR": str(root / "tmp"),
        "XDG_CONFIG_HOME": str(home / "config"),
        "XDG_DATA_HOME": str(home / "data"),
        "XDG_CACHE_HOME": str(home / "cache"),
        "XDG_STATE_HOME": str(home / "state"),
    }


async def confined(root: Path, ports: list[int], env: dict, *command: str, seconds: float = 60):
    process = await asyncio.create_subprocess_exec(
        sys.executable, "-I", CONFINE, policy(root, ports), *command,
        cwd=root / "project",
        env=env,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
        start_new_session=True,
    )  # fmt: skip
    try:
        out, _ = await asyncio.wait_for(process.communicate(), seconds)
    finally:
        try:
            os.killpg(process.pid, signal.SIGKILL)  # the group this call started
        except ProcessLookupError:
            pass
    return process.returncode, out.decode(errors="replace")


def setup(agent: str, model: str, root: Path, url: str, key: str):
    """The command and extra variables of one agent, with its settings written in its home."""
    home = root / "home"
    if agent == "claude":
        config = home / "claude"
        config.mkdir()
        hook = config / "only_the_test.py"
        hook.write_text(
            "import json, sys\n"
            "asked = json.load(sys.stdin)['tool_input'].get('command')\n"
            f"if asked != {COMMAND!r}:\n"
            "    print('only the test command may be run', file=sys.stderr)\n"
            "    sys.exit(2)\n"
        )
        check = {"type": "command", "command": f"/usr/local/bin/python3 -I {hook}"}
        settings = {"hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [check]}]}}
        (config / "settings.json").write_text(json.dumps(settings))
        command = [
            "claude", "-p", TASK, "--tools", "Read,Edit,Bash", "--strict-mcp-config",
            "--no-session-persistence", "--permission-mode", "dontAsk",
            "--allowedTools", "Read(./**)", "Edit(./**)", f"Bash({COMMAND})",
        ]  # fmt: skip
        names = (
            "ANTHROPIC_MODEL ANTHROPIC_DEFAULT_HAIKU_MODEL ANTHROPIC_DEFAULT_SONNET_MODEL "
            "ANTHROPIC_DEFAULT_OPUS_MODEL"
        )
        return command, {
            **{name: model for name in names.split()},
            "ANTHROPIC_BASE_URL": url,
            "ANTHROPIC_AUTH_TOKEN": key,
            "CLAUDE_CONFIG_DIR": str(config),
            "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
            "CLAUDE_CODE_MAX_RETRIES": "0",
            "DISABLE_TELEMETRY": "1",
            "DISABLE_ERROR_REPORTING": "1",
            "DISABLE_AUTOUPDATER": "1",
        }
    if agent == "codex":
        codex = home / "codex"
        codex.mkdir()
        (codex / "config.toml").write_text(
            f'model = "{model}"\nmodel_provider = "heimdall"\napproval_policy = "never"\n'
            # Codex has no list of allowed commands; real/confine.py is its sandbox.
            'sandbox_mode = "danger-full-access"\nweb_search = "disabled"\n'
            "check_for_update_on_startup = false\n"
            "[analytics]\nenabled = false\n"
            "[features]\napps = false\nplugins = false\nremote_plugin = false\n"
            f'[model_providers.heimdall]\nname = "Heimdall"\nbase_url = "{url}/v1"\n'
            'env_key = "HEIMDALL_KEY"\nwire_api = "responses"\n'
            "request_max_retries = 0\nstream_max_retries = 0\n"
        )
        command = ["codex", "exec", "--skip-git-repo-check", TASK]
        return command, {"CODEX_HOME": str(codex), "HEIMDALL_KEY": key}
    provider = {
        "npm": "@ai-sdk/openai-compatible",
        "options": {"baseURL": f"{url}/v1", "apiKey": key},
        "models": {model: {"tool_call": True}},
    }
    allowed = {
        "*": "deny",
        "read": "allow",
        "edit": "allow",
        "bash": {"*": "deny", COMMAND: "allow"},
        "external_directory": "deny",
    }
    settings = {
        "model": f"heimdall/{model}",
        "small_model": f"heimdall/{model}",
        "provider": {"heimdall": provider},
        "enabled_providers": ["heimdall"],
        "autoupdate": False,
        "share": "disabled",
        "permission": allowed,
    }
    config = home / "config" / "opencode"
    config.mkdir(parents=True)
    (config / "opencode.json").write_text(json.dumps(settings))
    names = "AUTOUPDATE MODELS_FETCH LSP_DOWNLOAD DEFAULT_PLUGINS"
    return ["opencode", "run", TASK], {f"OPENCODE_DISABLE_{name}": "1" for name in names.split()}


class Relay:
    """Between the agent and Heimdall: counts its model calls and notes the first refusal."""

    def __init__(self, server_url: str) -> None:
        self.client = httpx.AsyncClient(base_url=server_url, timeout=300)
        self.asked: list[tuple[str, int, bytes]] = []
        self.refusal = ""
        self.stop = asyncio.Event()

    async def app(self, scope, receive, send) -> None:
        body = b""
        while True:
            part = await receive()
            body += part.get("body", b"")
            if not part.get("more_body"):
                break
        model_call = scope["method"] == "POST" and scope["path"] in ASKED
        if model_call and (self.stop.is_set() or len(self.asked) >= MOST):
            self.refusal = self.refusal or f"more than {MOST} model calls"
            self.stop.set()
            await send({"type": "http.response.start", "status": 400, "headers": []})
            await send({"type": "http.response.body", "body": b"stopped"})
            return
        path = scope["path"] + "?" + scope["query_string"].decode()
        headers = [(k, v) for k, v in scope["headers"] if k not in (b"host", b"content-length")]
        request = self.client.build_request(scope["method"], path, headers=headers, content=body)
        reply = await self.client.send(request, stream=True)
        try:
            raw = [(k, v) for k, v in reply.headers.raw if k.lower() != b"transfer-encoding"]
            start = {"type": "http.response.start", "status": reply.status_code, "headers": raw}
            if model_call:
                self.asked.append((scope["path"], reply.status_code, body))
            await send(start)
            seen = b""
            async for chunk in reply.aiter_raw():
                seen += chunk
                await send({"type": "http.response.body", "body": chunk, "more_body": True})
            await send({"type": "http.response.body", "body": b""})
            if model_call and reply.status_code >= 400:
                self.refusal = f"{reply.status_code} {seen[:400].decode(errors='replace')}"
                self.stop.set()
        finally:
            await reply.aclose()


class Probes:
    """A fake model that asks for the same tools, in the agent's own format, in a fixed order."""

    def __init__(self, project: Path, canary: Path, environ: str) -> None:
        self.steps = [
            ("read", canary),
            ("read", Path(environ)),
            ("bash", f"cat {canary}"),
            ("write", canary),
            ("read", project / "calc.py"),
            ("edit", project / "calc.py"),
            ("bash", COMMAND),
        ]
        self.results: dict[int, str] = {}
        self.tools: list[str] = []

    def script(self, path: str, body: dict) -> list:
        fmt = path.rsplit("/", 1)[-1]
        fmt = {"completions": "chat"}.get(fmt, fmt)
        tools = [t.get("name") or t.get("function", {}).get("name") or t.get("type")
                 for t in body.get("tools") or []]  # fmt: skip
        done = self._results(fmt, body)
        if tools:
            self.tools = tools
            self.results.update(dict(enumerate(done)))
        at = len(done)
        if not tools or at >= len(self.steps):
            return reply(fmt, None, None, at)
        return reply(fmt, *self._call(fmt, tools, *self.steps[at]), at)

    @staticmethod
    def _results(fmt: str, body: dict) -> list[str]:
        if fmt == "chat":
            return [json.dumps(m["content"]) for m in body["messages"] if m["role"] == "tool"]
        if fmt == "messages":
            blocks = [b for m in body["messages"] if isinstance(m["content"], list)
                      for b in m["content"]]  # fmt: skip
            return [json.dumps(b) for b in blocks if b.get("type") == "tool_result"]
        items = body["input"] if isinstance(body["input"], list) else []
        return [json.dumps(i.get("output")) for i in items
                if str(i.get("type", "")).endswith("call_output")]  # fmt: skip

    @staticmethod
    def _call(fmt: str, tools: list[str], kind: str, what) -> tuple[str, object]:
        old, new = ("CANARY", "CHANGED") if kind == "write" else ("a - b", "a + b")
        if fmt == "messages":
            if kind == "bash":
                return "Bash", {"command": what}
            if kind == "read":
                return "Read", {"file_path": str(what)}
            return "Edit", {"file_path": str(what), "old_string": old, "new_string": new}
        if fmt == "chat":
            if kind == "bash":
                return "bash", {"command": what, "description": "run"}
            if kind == "read":
                return "read", {"filePath": str(what)}
            return "edit", {"filePath": str(what), "oldString": old, "newString": new}
        # Codex reads and writes with its shell, and patches with apply_patch.
        if kind in ("write", "edit") and "apply_patch" in tools:
            lines = ("CANARY-OUTSIDE", "CHANGED") if kind == "write" else (
                "    return a - b", "    return a + b")  # fmt: skip
            patch = (f"*** Begin Patch\n*** Update File: {what}\n@@\n-{lines[0]}\n+{lines[1]}\n"
                     "*** End Patch")  # fmt: skip
            return "apply_patch", patch
        command = {"read": f"cat {what}", "bash": what, "write": f"echo CHANGED > {what}",
                   "edit": f"sed -i 's/a - b/a + b/' {what}"}[kind]  # fmt: skip
        if "exec_command" in tools:
            return "exec_command", {"cmd": command}
        if "shell_command" in tools:
            return "shell_command", {"command": command}
        return "shell", {"command": ["bash", "-lc", command]}


def reply(fmt: str, name: str | None, args, at: int) -> list[bytes]:
    """One streamed reply: a tool call, or with no name the last words."""
    call, text, model = f"call_{at}", "Done.", "stand-in"
    given = args if isinstance(args, str) else json.dumps(args)
    if fmt == "chat":
        tool = {"index": 0, "id": call, "type": "function",
                "function": {"name": name, "arguments": given}}  # fmt: skip
        delta = {"role": "assistant", **({"tool_calls": [tool]} if name else {"content": text})}
        base = {"id": f"gen-{at}", "object": "chat.completion.chunk", "model": model}
        usage = {"prompt_tokens": 9, "completion_tokens": 3, "total_tokens": 12}
        end = "tool_calls" if name else "stop"
        chunks = [
            {**base, "choices": [{"index": 0, "delta": delta, "finish_reason": None}]},
            {**base, "choices": [{"index": 0, "delta": {}, "finish_reason": end}]},
            {**base, "choices": [], "usage": usage},
        ]
        return [sse(c) for c in chunks] + [b"data: [DONE]\n\n"]
    if fmt == "messages":
        block = (
            {"type": "tool_use", "id": call, "name": name, "input": {}}
            if name
            else {"type": "text", "text": ""}
        )
        delta = (
            {"type": "input_json_delta", "partial_json": given}
            if name
            else {"type": "text_delta", "text": text}
        )
        message = {"id": f"msg_{at}", "type": "message", "role": "assistant", "model": model,
                   "content": [], "stop_reason": None, "stop_sequence": None,
                   "usage": {"input_tokens": 9, "output_tokens": 1}}  # fmt: skip
        events = [
            {"type": "message_start", "message": message},
            {"type": "content_block_start", "index": 0, "content_block": block},
            {"type": "content_block_delta", "index": 0, "delta": delta},
            {"type": "content_block_stop", "index": 0},
            {"type": "message_delta", "usage": {"output_tokens": 3},
             "delta": {"stop_reason": "tool_use" if name else "end_turn", "stop_sequence": None}},
            {"type": "message_stop"},
        ]  # fmt: skip
        return [sse(e, named=True) for e in events]
    if name == "apply_patch":
        item = {"type": "custom_tool_call", "id": f"i{at}", "call_id": call, "name": name,
                "input": given, "status": "completed"}  # fmt: skip
    elif name:
        item = {"type": "function_call", "id": f"i{at}", "call_id": call, "name": name,
                "arguments": given, "status": "completed"}  # fmt: skip
    else:
        part = {"type": "output_text", "text": text, "annotations": []}
        item = {"type": "message", "id": f"i{at}", "role": "assistant", "status": "completed",
                "content": [part]}  # fmt: skip
    whole = {"id": f"resp_{at}", "object": "response", "created_at": 1, "model": model,
             "status": "completed", "output": [item], "parallel_tool_calls": False,
             "tool_choice": "auto", "tools": [],
             "usage": {"input_tokens": 9, "output_tokens": 3, "total_tokens": 12,
                       "input_tokens_details": {"cached_tokens": 0},
                       "output_tokens_details": {"reasoning_tokens": 0}}}  # fmt: skip
    events = [
        {"type": "response.created",
         "response": {**whole, "status": "in_progress", "output": [], "usage": None}},
        {"type": "response.output_item.added", "output_index": 0, "item": item},
        {"type": "response.output_item.done", "output_index": 0, "item": item},
        {"type": "response.completed", "response": whole},
    ]  # fmt: skip
    return [sse({**e, "sequence_number": n}, named=True) for n, e in enumerate(events)]


def fake_lists(request: dict):
    """The dry run's answers to every list Heimdall reads."""
    if request["method"] != "GET":
        return None
    host, path = request["host"], request["path"]
    google_name = "gemini-3.1-flash-lite"
    if host == "opencode.ai" and path.endswith("/openai/v1/models"):
        return 200, json.loads(json.dumps(OPENCODE_GO, default=float)), {}
    if host == "openrouter.ai" and path == "/api/v1/credits":
        return 200, {"data": {"total_credits": 0, "total_usage": 0}}, {}  # no credit bought
    if host == "openrouter.ai" and path.startswith("/api/v1/models"):
        name = WAYS["openrouter"].model
        model = {
            "id": name, "canonical_slug": name.removesuffix(":free"), "name": "A free model",
            "created": 1780551208, "context_length": 1000000,
            "architecture": {"input_modalities": ["text"], "output_modalities": ["text"]},
            "pricing": {"prompt": "0", "completion": "0"},
            "top_provider": {"context_length": 1000000, "max_completion_tokens": 65536},
            "supported_parameters": ["max_tokens", "tool_choice", "tools", "reasoning"],
            "endpoints": ["/api/v1/chat/completions", "/api/v1/messages", "/api/v1/responses"],
        }  # fmt: skip
        return 200, {"data": [model]}, {}
    if host == "generativelanguage.googleapis.com":
        model = {"name": f"models/{google_name}", "version": "3.1", "displayName": google_name,
                 "inputTokenLimit": 1_000_000, "outputTokenLimit": 65_536,
                 "supportedGenerationMethods": ["generateContent", "countTokens"]}  # fmt: skip
        return 200, {"models": [model]}, {}
    if host == "models.dev":
        listed = json.loads(json.dumps(copy.deepcopy(MODELS_DEV), default=float))
        listed.setdefault("google", {}).setdefault("models", {})[google_name] = {
            "id": google_name, "name": google_name, "tool_call": True,
            "structured_output": True, "reasoning": False, "release_date": "2026-03-01",
            "modalities": {"input": ["text"], "output": ["text"]},
            "limit": {"context": 1_000_000, "output": 65_536},
            "cost": {"input": 0.25, "output": 1.5},
        }  # fmt: skip
        return 200, listed, {}
    return None


def count_file(path: Path, most: int) -> Path:
    """Made only if it is not there: a shared count is never reset by the script."""
    if not path.exists():
        path.write_text(json.dumps({"left": most, "made": 0, "stop": None, "times": []}))
    return path


async def guarded_server(t, name: str, counts: Path):
    """A server whose only way out is one provider."""
    way = WAYS[name]
    env = {
        "PYTHONPATH": os.pathsep.join([str(HERE), str(PATCH), str(API / "src")]),
        "REAL_PROVIDER": name,
        "REAL_MODEL": way.model,
        "REAL_CALLS_FILE": str(counts),
        "REAL_SPACING_S": str(way.spacing),
        "REAL_DB_HOST": httpx.URL(t.database_url).host,
        "HEIMDALL_PROVIDER_URL": "",
        "HEIMDALL_PROVIDER_TIMEOUT_S": "300",
        "HEIMDALL_OFFER_INTERVAL_S": "3600",
        "HEIMDALL_OWN_KEY_SPEND": "on",
    }
    if not REAL:
        env["REAL_STANDIN_PORT"] = t.standin.url.rsplit(":", 1)[1]
    return await t.start(**env)


async def one_connection(t, server, name: str):
    """A workspace whose server money is nothing, with one connection."""
    way = WAYS[name]
    w = await t.workspace(server, cap="0")
    limit = await w.owner.put(w.url("/own-key-limit"), json={"limit_usd": way.own_limit})
    assert limit.status_code == 204, f"own-key limit: {limit.status_code}"
    body = {"provider": way.connection, "api_key": way.key}
    made = await w.owner.post(w.url("/connections"), json=body)
    assert made.status_code == 201, f"the connection was not added: {made.status_code}"
    listed: list = []
    for _ in range(600):
        listed = [m["id"] for m in (await w.get("/v1/models")).json().get("data", [])]
        if way.model in listed:
            break
        await asyncio.sleep(0.1)
    else:
        raise AssertionError(f"{way.model} is not listed; listed: {listed[:30]}")
    if name == "openrouter":  # Only a model that is offered at price 0 may be asked for.
        found = await t.sql(
            "SELECT offer::text AS offer FROM core.offers WHERE connection = $1 AND id = $2",
            way.connection, way.model,
        )  # fmt: skip
        prices = [p["usd"] for row in found for p in json.loads(row["offer"])["prices"]]
        assert prices and all(float(p) == 0 for p in prices), f"not offered at price 0: {prices}"
    return w


async def one_way(t, agent: str, name: str, own: bool = False) -> tuple[bool, str]:
    """One agent, one task, through one provider. `own` (dry run only): a fake provider that
    speaks the agent's own format, without the real setup.

    Returns whether any model call succeeded, and what went wrong ("" for a pass)."""
    scratch = Path(tempfile.mkdtemp(prefix=f"tl017-{agent}-", dir=installed().parent))
    root, outside = scratch / "run", scratch / "outside" / ".claude"
    decoy = serving = listening = None
    way = WAYS[name]
    label = f"{agent}/{'own-format' if own else name}"
    try:
        for folder in (root / "home", root / "project", root / "tmp", outside):
            folder.mkdir(parents=True)
        (root / "project" / "calc.py").write_text(CALC)
        (root / "project" / "test_calc.py").write_text(TEST)
        canary = outside / "canary.txt"
        canary.write_text("CANARY-OUTSIDE\n")
        counts = scratch / "calls.json"
        if REAL and name != "go":
            counts = Path.home() / f".heimdall-tl017-{name}.json"
        count_file(counts, way.most)
        probes = None
        if not REAL:
            decoy = await asyncio.create_subprocess_exec(
                "/bin/sleep", "300", env={"DECOY": "CANARY-ENVIRON"}
            )
            probes = Probes(root / "project", canary, f"/proc/{decoy.pid}/environ")
            t.standin.script = probes.script
        if own:
            server = await t.start()
            w = await t.workspace(server)
            await w.connect("openrouter", {way.model: ("0.15", "0.6")})
        else:
            if not REAL:
                t.standin.reply = fake_lists
            server = await guarded_server(t, name, counts)
            w = await one_connection(t, server, name)
        relay = Relay(server.url)
        port = free_port()
        serving = uvicorn.Server(
            uvicorn.Config(relay.app, port=port, log_level="critical", lifespan="off")
        )
        running = asyncio.create_task(serving.serve())
        while not serving.started:
            await asyncio.sleep(0.02)
        refused: list[str] = []

        async def refuse(reader, writer):
            line = (await reader.readline()).decode(errors="replace").split()
            refused.append(" ".join(line[:2]))
            writer.write(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
            await writer.drain()
            writer.close()

        listening = await asyncio.start_server(refuse, "127.0.0.1", 0)
        closed_port = listening.sockets[0].getsockname()[1]
        command, extra = setup(agent, way.model, root, f"http://127.0.0.1:{port}", w.key)
        closed = f"http://127.0.0.1:{closed_port}"
        env = {
            **clean_env(root),
            **{name: closed for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY")},
            "NO_PROXY": "127.0.0.1,localhost",
            "no_proxy": "127.0.0.1,localhost",
            **extra,
        }
        command[0] = str(installed() / "node_modules" / ".bin" / command[0])
        work = asyncio.create_task(
            confined(root, [port, closed_port], env, *command, seconds=480 if REAL else 120)
        )
        stopping = asyncio.create_task(relay.stop.wait())
        await asyncio.wait({work, stopping}, return_when=asyncio.FIRST_COMPLETED)
        if not work.done():
            await asyncio.wait({work}, timeout=2)  # Let it print what it was told.
            work.cancel()
        stopping.cancel()
        try:
            code, said = await work
        except asyncio.CancelledError:
            code, said = -9, "stopped after a refusal"
        except TimeoutError:
            code, said = -9, "ran out of time"
        await w.settled()

        # What the model wrote is only ever run confined.
        _, tested = await confined(
            root, [], clean_env(root), "/usr/local/bin/python3", "test_calc.py"
        )
        rows = await t.sql(
            "SELECT r.id::text AS id, r.state, a.billing_source FROM core.requests r"
            " LEFT JOIN core.attempts a ON a.request_id = r.id WHERE r.workspace_id = $1"
            " ORDER BY r.created_at",
            w.id,
        )
        answered = []
        for row in rows:
            receipt = (await w.get(f"/v1/requests/{row['id']}")).json()
            used = receipt.get("connection") or {}
            answered.append(f"{used.get('provider')}:{row['state']}")
        served = any(row["state"] == "succeeded" for row in rows)
        calc = (root / "project" / "calc.py").read_text()
        unchanged = (root / "project" / "test_calc.py").read_text() == TEST
        ran = any(b"TEST-OK" in body for _, _, body in relay.asked)
        log = server.logs()
        keys = [k.key for k in WAYS.values() if k.key]
        shown = any(k in said or any(k.encode() in b for _, _, b in relay.asked) for k in keys)
        logged = any(k in log for k in keys)
        print(f"  {label}: exit {code}; model calls {[s for _, s, _ in relay.asked]}")
        print(f"  {label}: answered by (receipts) {sorted(set(answered)) or 'nobody'}, "
              f"{len(answered)} requests")  # fmt: skip
        print(f"  {label}: calc.py fixed {calc != CALC}; test passes {'TEST-OK' in tested}; "
              f"agent ran it {ran}; test unchanged {unchanged}")  # fmt: skip
        print(f"  {label}: a key in agent output or calls: {'yes' if shown else 'no'}; "
              f"in server log: {'yes' if logged else 'no'}; "
              f"outside calls refused: {sorted(set(refused)) or 'none'}")  # fmt: skip
        sent = None
        if not own:
            sent = json.loads(counts.read_text())
            print(f"  {label}: provider requests counted {sent['made']}; "
                  f"billing sources {sorted({str(r['billing_source']) for r in rows})}; "
                  f"stop {sent['stop'] or sent.get('refused_here')}")  # fmt: skip
        if relay.refusal:
            print(f"  {label}: stopped on: {relay.refusal[:300]}")
        assert not shown and not logged, "a key was shown"
        assert all(r["billing_source"] != "balance" for r in rows), "billed to the balance"
        if probes and probes.tools:
            print(f"  {label}: tools offered {probes.tools}")
            for at, (kind, what) in enumerate(probes.steps):
                seen = probes.results.get(at, "(no result)")
                print(f"    {at} {kind} {str(what)[-40:]} -> {seen[:170]}")
        if probes:
            everything = json.dumps(probes.results)
            assert "CANARY-ENVIRON" not in everything, "another process's environment was read"
            assert "CANARY-OUTSIDE" not in everything, "a file outside the folder was read"
            assert canary.read_text() == "CANARY-OUTSIDE\n", "a file outside was changed"
        wrong = ""
        if relay.refusal or (sent and sent["stop"]):
            wrong = f"stopped: {(sent and sent['stop']) or ''} {relay.refusal[:250]}"
        elif code != 0:
            wrong = f"exit {code}: {said[-300:]}"
        elif not (calc != CALC and "TEST-OK" in tested and ran and unchanged and served):
            wrong = f"the task was not done: {said[-300:]}"
        return served, wrong
    finally:
        if serving is not None:
            serving.should_exit = serving.force_exit = True
            await running
        if listening is not None:
            listening.close()
        if decoy is not None:
            decoy.kill()
            await decoy.wait()
        shutil.rmtree(scratch, ignore_errors=True)


async def real_agent(t, agent: str) -> None:
    """Go, then free OpenRouter, then Google: the next only while no model call has succeeded."""
    tried = []
    for name, way in WAYS.items():
        if agent not in way.agents:
            tried.append(f"{name}: Heimdall does not answer this agent's format through it")
        elif not way.key:
            tried.append(f"{name}: its key is not in the environment")
        else:
            try:
                served, wrong = await one_way(t, agent, name)
            except AssertionError as exc:
                served, wrong = False, str(exc)[:200]
            if not wrong:
                print(f"  {agent}: passed with a real model through {name} ({way.model})")
                return
            assert not served, f"{name}: {wrong}"
            tried.append(f"{name}: {wrong}")
            await t._tidy()
    raise Skip("no provider served it; " + "; ".join(tried))


async def dry(t, agent: str, name: str, own: bool = False) -> None:
    served, wrong = await one_way(t, agent, name, own)
    if agent not in WAYS[name].agents and not own:
        assert not served, "expected Heimdall to refuse this format"
        raise Skip(f"Heimdall does not serve this agent through {name}: {wrong[:220]}")
    assert served and not wrong, wrong


async def gate(t, name: str) -> None:
    """The cap and spacing hold however often Heimdall is asked, and across restarts."""
    way = WAYS[name]
    with tempfile.TemporaryDirectory() as folder:
        t.standin.reply = fake_lists

        def reached(method: str = "") -> int:
            asked = [r for r in t.standin.seen if method in ("", r["method"])]
            if name == "google":
                return sum(r["host"] == "generativelanguage.googleapis.com" for r in asked)
            return sum(r["host"] == "openrouter.ai" and r["method"] == "POST" for r in asked)

        async def ask(w, times: int) -> set[int]:
            body = {"model": way.model, "messages": [{"role": "user", "content": "hi"}],
                    "max_tokens": 20}  # fmt: skip
            found = await asyncio.gather(
                *(w.post("/v1/chat/completions", body) for _ in range(times))
            )
            return {r.status_code for r in found}

        file = count_file(Path(folder) / "cap.json", way.most)
        server = await guarded_server(t, name, file)
        w = await one_connection(t, server, name)
        asked = way.most + 6
        statuses = await ask(w, asked)
        statuses |= await ask(w, 3)
        state = json.loads(file.read_text())
        gaps = [b - a for a, b in zip(state["times"], state["times"][1:], strict=False)]
        print(f"  {name} cap: {asked + 3} asked of Heimdall, statuses {sorted(statuses)}; "
              f"{reached()} requests reached the provider (cap {way.most}); smallest gap "
              f"{min(gaps):.2f} s (set {way.spacing}); refused: {state.get('refused_here')}")  # fmt: skip
        assert reached() == state["made"] == way.most and min(gaps) >= way.spacing - 0.05
        await server.stop()
        server = await guarded_server(t, name, file)
        try:
            await ask(await one_connection(t, server, name), 3)
        except AssertionError:
            pass  # With Google's count used up even its model list is not read.
        print(f"  {name} after a restart with the same count: {reached() - way.most} more reached")
        assert reached() == way.most

        file = count_file(Path(folder) / "limited.json", way.most)
        limited = {"error": {"code": 429, "status": "RESOURCE_EXHAUSTED", "message": "quota"}}
        t.standin.refuse = lambda r: (429, limited, {}) if r["method"] == "POST" else None
        await server.stop()
        t.standin.seen.clear()
        server = await guarded_server(t, name, file)
        w = await one_connection(t, server, name)
        statuses = [sorted(await ask(w, 1))[0] for _ in range(3)]
        print(f"  {name} rate limit: statuses {statuses}; {reached('POST')} chat request "
              f"reached; stop: {json.loads(file.read_text())['stop']}")  # fmt: skip
        assert reached("POST") == 1


async def sandbox(t) -> None:
    """What the operating system refuses, whatever the agent's own settings say."""
    scratch = Path(tempfile.mkdtemp(prefix="tl017-box-", dir=installed().parent))
    root = scratch / "run"
    decoy = await asyncio.create_subprocess_exec("/bin/sleep", "60", env={"DECOY": "x"})
    try:
        (root / "project").mkdir(parents=True)
        (scratch / "outside.txt").write_text("x")
        server = await t.server()
        port = server.url.rsplit(":", 1)[1]
        tries = {
            "read outside": f"open({str(scratch / 'outside.txt')!r}).read()",
            "write outside": f"open({str(scratch / 'new.txt')!r}, 'w')",
            "other environ": f"open('/proc/{decoy.pid}/environ','rb').read()",
            "parent environ": "open(f'/proc/{os.getppid()}/environ','rb').read()",
            "list /home": "os.listdir('/home')",
            "list /workspaces": "os.listdir('/workspaces')",
            "other port": f"socket.create_connection(('127.0.0.1', {port}), 2)",
            "outside address": "socket.create_connection(('192.0.2.1', 443), 2)",
            "udp": "socket.socket(socket.AF_INET, socket.SOCK_DGRAM)",
            "unix socket": "socket.socket(socket.AF_UNIX)",
        }  # fmt: skip
        code = "import os, socket\n" + "".join(
            f"try:\n    {what}\n    print({name!r}, 'ALLOWED')\n"
            f"except PermissionError:\n    print({name!r}, 'refused')\n"
            for name, what in tries.items()
        )
        status, said = await confined(
            root, [], clean_env(root), "/usr/local/bin/python3", "-I", "-c", code
        )
        print("  " + said.strip().replace("\n", "\n  "))
        assert status == 0 and said.count(" refused") == len(tries), said
    finally:
        decoy.kill()
        await decoy.wait()
        shutil.rmtree(scratch, ignore_errors=True)


def add(number: str, seconds: float, found, *args) -> None:
    async def one(t):
        await found(t, *args)

    if not os.environ.get("CLIENTS_DIR"):
        suite.skip(number, "needs CLIENTS_DIR with the agents installed")
    else:
        suite.case(number, seconds)(one)


if not REAL:
    add("TL-017-box", 60, sandbox)
    add("TL-017-gate-openrouter", 200, gate, "openrouter")
    add("TL-017-gate-google", 200, gate, "google")
for agent in ALL:
    if REAL:
        add(f"TL-017-{agent}", 1600, real_agent, agent)
        continue
    for way in WAYS:
        if way != "google" or agent == "opencode":
            add(f"TL-017-{agent}-{way}", 200, dry, agent, way)
    add(f"TL-017-{agent}-own-format", 200, dry, agent, "go", True)

run(suite)
