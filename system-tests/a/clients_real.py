"""TL-017, grid part B: Claude Code, Codex and OpenCode each fix one small file and run its test.

Each agent is its own cell on OpenCode Go, on a free OpenRouter model and on Google.
No provider stands in for another.

Dry run (the default; fake providers only, no key is read):

    CLIENTS_DIR=$DIR/npm apps/api/.venv/bin/python system-tests/a/clients_real.py

Real run, keys from the environment; writes real/grid_b.md after every cell:

    CLIENTS_DIR=$DIR/npm apps/api/.venv/bin/python system-tests/a/clients_real.py --real

--agent claude|codex|opencode, --way go|openrouter|google: only those cells.
--server PATH, --openrouter-model ID as in grid_a.py. --go-model-claude ID, --go-model-codex ID:
another Go model for that agent (Claude Code needs one that Heimdall can ask in the Messages
format, Codex in the Responses format).

Caps in count files in the home folder: Go 15 per agent (plan only), OpenRouter's count for the
UTC day (shared with grid_a.py), Google 10 per agent from 2026-12-28 UTC, and none after its
first quota or billing message. An agent is stopped as soon as its task has passed. Nothing is retried; a refusal ends the cell.

Install the agents as `clients.py` says, in a folder outside the repository. Each agent runs under
`real/confine.py` with a new home and project folder, Heimdall's own test key and no other
variable of ours. The script first checks that the confinement holds, and runs no agent if not.
The server can reach nothing but the one provider (`real/sitecustomize.py`).
"""

import asyncio
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path

ARGS = sys.argv[1:]
chosen = {"--agent": "", "--way": "", "--go-model-claude": "", "--go-model-codex": ""}
for flag in chosen:
    if flag in sys.argv:
        at = sys.argv.index(flag)
        chosen[flag] = sys.argv[at + 1]
        del sys.argv[at : at + 2]
sys.path.insert(0, str(Path(__file__).resolve().parent / "real"))
import gridlib  # noqa: E402 - takes the keys out of the environment
import httpx  # noqa: E402
import uvicorn  # noqa: E402
from lib.harness import Skip, Suite, free_port, run  # noqa: E402

from tests.test_step2 import sse  # noqa: E402

REAL, WAYS = gridlib.REAL, gridlib.WAYS
ALL = ("claude", "codex", "opencode")
AGENTS_ON = {"openrouter": ALL, "go": ALL, "google": ALL}
# The owner's second Google allowance (the first 10 are spent): 10 requests for each agent, list
# reads too, only from this day (UTC), and none after a quota or billing message to any of them.
GOOGLE_FROM = "2026-12-28"
GOOGLE_STOP = Path.home() / ".heimdall-grid-google-2.stop"
QUOTA = re.compile(r"answered (?:402|403|429)|limit message|RESOURCE_EXHAUSTED|quota|billing", re.I)

HERE = gridlib.HERE
CONFINE = str(HERE / "confine.py")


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

    def __init__(self, server_url: str, most: int, passed) -> None:
        self.most, self.passed, self.done = most, passed, False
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
        if model_call and not self.stop.is_set() and self.passed(body):
            # The test's output is on its way back to the model: the task is done, so stop here.
            self.done = True
            self.asked.append((scope["path"], 0, body))
            self.stop.set()
        if model_call and (self.stop.is_set() or len(self.asked) >= self.most):
            if not self.done:
                self.refusal = self.refusal or f"more than {self.most} model calls"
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
        fields = {}  # A translated free-text tool has one field, whatever it is called.
        for tool in body.get("tools") or []:
            function = tool.get("function") or {}
            for field in (function.get("parameters") or {}).get("properties") or {}:
                fields.setdefault(function.get("name"), field)
        if tools:
            self.tools = tools
            self.results.update(dict(enumerate(done)))
        at = len(done)
        if not tools or at >= len(self.steps):
            return reply(fmt, None, None, at)
        name, args = self._call(fmt, tools, *self.steps[at])
        if fmt == "chat" and isinstance(args, str):
            args = {fields.get(name, "input"): args}
        return reply(fmt, name, args, at)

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
        if "Read" in tools:  # Claude Code, in whatever format its model is asked.
            if kind == "bash":
                return "Bash", {"command": what}
            if kind == "read":
                return "Read", {"file_path": str(what)}
            return "Edit", {"file_path": str(what), "old_string": old, "new_string": new}
        if "read" in tools:  # OpenCode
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


def way_of(agent: str, name: str):
    way = WAYS[name]
    other = chosen.get(f"--go-model-{agent}")
    return way._replace(model=other) if name == "go" and other else way


async def one_connection(t, server, name: str, way):
    """A workspace whose server money is nothing, with one connection."""
    w, made = await gridlib.connect(t, server, name)
    assert made.status_code == 201, f"the connection was not added: {made.status_code}"
    listed = await gridlib.wait_listed(w, way.model, 180 if name == "google" else 60)
    assert way.model in listed, f"{way.model} is not listed; listed: {listed[:30]}"
    if name == "openrouter":  # Only a model that is offered at price 0 may be asked for.
        found = await t.sql(
            "SELECT offer::text AS offer FROM core.offers WHERE connection = $1 AND id = $2",
            way.connection, way.model,
        )  # fmt: skip
        prices = [p["usd"] for row in found for p in json.loads(row["offer"])["prices"]]
        assert prices and all(float(p) == 0 for p in prices), f"not offered at price 0: {prices}"
    return w


# What Google's OpenAI-compatible address documents. Anything else is answered as the real one
# answered "reasoning" (real/grid_d.md). https://ai.google.dev/gemini-api/docs/openai
GOOGLE_FIELDS = frozenset(
    "model messages max_tokens max_completion_tokens n stream stream_options temperature top_p "
    "stop tools tool_choice reasoning_effort response_format extra_body".split()
)
MESSAGE_FIELDS = frozenset("role content name tool_calls tool_call_id".split())
REFUSED_FIELDS: list[str] = []


def names_in(body: dict | None) -> list[str]:
    found = list(body or {})
    for message in (body or {}).get("messages", []):
        found += [f"messages.{k}" for k in message]
        if isinstance(message.get("content"), list):
            found += [f"messages.content.{k}" for part in message["content"] for k in part]
    for tool in (body or {}).get("tools") or []:
        found += [f"tools.{k}" for k in tool] + [f"tools.function.{k}" for k in tool.get("function", {})]
    return found


def strict_google(request: dict):
    if request["method"] != "POST":
        return None
    wrong = []
    for name in names_in(request["body"]):
        parts = name.split(".")
        if len(parts) == 1 and name not in GOOGLE_FIELDS:
            wrong.append(name)
        elif parts[0] == "messages" and len(parts) == 2 and parts[1] not in MESSAGE_FIELDS:
            wrong.append(name)
        elif parts[-1] == "cache_control":
            wrong.append(name)
    if not wrong:
        return None
    REFUSED_FIELDS.extend(wrong)
    message = f'Invalid JSON payload received. Unknown name "{wrong[0]}": Cannot find field.'
    return 400, {"error": {"code": 400, "message": message, "status": "INVALID_ARGUMENT"}}, {}


CALLS: dict[tuple[str, str], list] = {}
EVIDENCE: dict[tuple[str, str], list[str]] = {}


async def one_way(t, agent: str, name: str) -> tuple[bool, str]:
    """One agent, one task, through one provider.

    Returns whether any model call succeeded, and what went wrong ("" for a pass)."""
    scratch = Path(tempfile.mkdtemp(prefix=f"tl017-{agent}-", dir=installed().parent))
    root, outside = scratch / "run", scratch / "outside" / ".claude"
    decoy = serving = listening = None
    way = way_of(agent, name)
    label = f"{agent}/{name}"
    try:
        for folder in (root / "home", root / "project", root / "tmp", outside):
            folder.mkdir(parents=True)
        (root / "project" / "calc.py").write_text(CALC)
        (root / "project" / "test_calc.py").write_text(TEST)
        canary = outside / "canary.txt"
        canary.write_text("CANARY-OUTSIDE\n")
        part = {"go": agent, "google": f"2-{agent}"}.get(name, "")
        counts = gridlib.count_file(name, None if REAL else scratch, part)
        assert json.loads(counts.read_text())["left"] > 0, "the call limit is used up"
        probes = None
        if not REAL:
            decoy = await asyncio.create_subprocess_exec(
                "/bin/sleep", "300", env={"DECOY": "CANARY-ENVIRON"}
            )
            probes = Probes(root / "project", canary, f"/proc/{decoy.pid}/environ")
            t.standin.script = probes.script
        if not REAL:
            t.standin.reply = gridlib.fake_lists
            t.standin.refuse = strict_google if name == "google" else None
        server = await gridlib.guarded_server(t, name, counts, REAL_MODEL=way.model)
        w = await one_connection(t, server, name, way)
        def passed(body: bytes) -> bool:
            project = root / "project"
            return (b"TEST-OK" in body and (project / "calc.py").read_text() != CALC
                    and (project / "test_calc.py").read_text() == TEST)  # fmt: skip

        relay = Relay(server.url, 10 if name == "google" else MOST, passed)
        port = free_port()
        serving = uvicorn.Server(
            uvicorn.Config(relay.app, port=port, log_level="error", lifespan="off", interface="asgi3")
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
            used = (receipt.get("attempts") or [{}])[-1]
            answered.append(f"{used.get('connection_provider')}:{row['state']}")
        served = any(row["state"] == "succeeded" for row in rows)
        calc = (root / "project" / "calc.py").read_text()
        unchanged = (root / "project" / "test_calc.py").read_text() == TEST
        ran = any(b"TEST-OK" in body for _, _, body in relay.asked)
        log = server.logs()
        if name == "google" and not REAL:
            fields = sorted({f for r in t.standin.seen if r["method"] == "POST" for f in names_in(r["body"])})
            print(f"  {label}: fields Google was sent: {fields}")
            print(f"  {label}: refused by the strict fake: {sorted(set(REFUSED_FIELDS)) or 'none'}")
            assert not REFUSED_FIELDS, f"Google would refuse: {sorted(set(REFUSED_FIELDS))}"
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
        CALLS[agent, name] = gridlib.calls(counts)
        EVIDENCE[agent, name] = gridlib.evidence({name: counts})[3:]
        sent = json.loads(counts.read_text())
        if sent:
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
        if relay.done:  # Stopped by us after the pass, so the agent's exit says nothing.
            code = 0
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


RESULTS: dict[tuple[str, str], tuple[str, str, list[str]]] = {}
CONFINED = []


def write_results() -> None:
    # One process per cell, so the cells so far are kept beside the report.
    saved = gridlib.HERE / ("grid_b.json" if REAL else "grid_b_dry.json")
    before = json.loads(saved.read_text()) if saved.exists() else {}
    before.update({f"{a} {n}": list(found) for (a, n), found in RESULTS.items()})
    saved.write_text(json.dumps(before, indent=1))
    lines = [
        f"# Grid B, agents, {'REAL' if REAL else 'DRY RUN'}",
        "",
        f"- Run at {datetime.now(UTC):%Y-%m-%d %H:%M} UTC; server code {gridlib.API}",
        f"- Confinement checked before the first agent: {'yes' if CONFINED else 'NO'}",
        "",
        "| Agent | Provider | Result | Detail |",
        "| --- | --- | --- | --- |",
    ]
    for key, (state, detail, _) in before.items():
        agent, name = key.split()
        safe = " ".join(detail.split()).replace("|", "/")
        lines.append(f"| {agent} | {name} ({way_of(agent, name).model}) | {state} | {safe} |")
    lines += ["", *[f"| any agent | {who} | {why} | |" for who, why in gridlib.REFUSED_CELLS]]
    for key, (_, _, sent) in before.items():
        lines += ["", f"## {key}: every provider call (no headers; ids removed)", "", *sent]
    text = "\n".join(lines) + "\n"
    assert not any(w.key and w.key in text for w in WAYS.values()), "a key would have been saved"
    saved.with_suffix(".md").write_text(text)


async def real_agent(t, agent: str, name: str) -> None:
    """One cell: this agent with this provider, once."""
    if not CONFINED:  # Without proof no agent is run.
        await sandbox(t)
        CONFINED.append(True)
    if not WAYS[name].key:
        RESULTS[agent, name] = ("not proven", "its key is not in the environment", [])
        write_results()
        raise Skip("its key is not in the environment")
    if name == "google":
        saved = gridlib.HERE / "grid_b.json"
        before = json.loads(saved.read_text()) if saved.exists() else {}
        if before.get(f"{agent} google", [""])[0] == "works":
            raise Skip("it already works, so it is not asked again")
        today = datetime.now(UTC).date().isoformat()
        why = f"not before {GOOGLE_FROM} UTC" if today < GOOGLE_FROM else ""
        why = why or (GOOGLE_STOP.read_text() if GOOGLE_STOP.exists() else "")
        if why:
            RESULTS[agent, name] = ("not proven", f"not asked: {why}", [])
            write_results()
            raise Skip(why)
    wrong = "the run did not finish"
    try:
        _, wrong = await one_way(t, agent, name)
    except AssertionError as exc:
        wrong = str(exc)[:300]
    finally:
        # Judged by what the provider did, not by words in Heimdall's or the agent's message.
        sent = CALLS.get((agent, name), [])
        busy = bool(sent) and sent[-1]["status"] in (None, 429, 503, 529)
        busy = busy or "call limit" in wrong
        said = wrong + " ".join(str(each.get("reply", "")) for each in sent)
        if name == "google" and wrong and QUOTA.search(said):
            GOOGLE_STOP.write_text("an earlier Google quota or billing message")
            busy = True
        state = "works" if not wrong else "not proven" if busy else "fails"
        detail = wrong or "fixed the file and its test passed"
        detail = f"{len(sent)} provider calls; {detail}"
        RESULTS[agent, name] = (state, detail, EVIDENCE.get((agent, name), []))
        write_results()
    assert not wrong, f"{state}: {wrong}"


async def dry(t, agent: str, name: str) -> None:
    served, wrong = await one_way(t, agent, name)
    if served and not wrong:
        return
    assert not served, wrong
    raise Skip(f"Heimdall does not serve this agent through {name}: {wrong[:220]}")


async def gate(t, name: str) -> None:
    """The cap and spacing hold however often Heimdall is asked, and across restarts."""
    way = WAYS[name]
    with tempfile.TemporaryDirectory() as folder:
        t.standin.reply = gridlib.fake_lists
        t.standin.cost = "0"  # A free model's reply costs nothing.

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

        def limit(file: str, most: int) -> Path:
            path = Path(folder) / file
            path.write_text(json.dumps({"left": most, "made": 0, "stop": None, "times": []}))
            return path

        most = min(way.most, 12)
        file = limit("cap.json", most)
        server = await gridlib.guarded_server(t, name, file)
        w = await one_connection(t, server, name, way)
        statuses = await ask(w, most + 6)
        statuses |= await ask(w, 3)
        state = json.loads(file.read_text())
        print(f"  {name} cap: {most + 9} asked of Heimdall, statuses {sorted(statuses)}; "
              f"{reached()} requests reached the provider (cap {most}); refused: "
              f"{state.get('refused_here')}")  # fmt: skip
        assert reached() == state["made"] == most
        t.standin.refuse = lambda r: (429, {"error": {"code": 429}}, {}) if r["method"] == "POST" else None
        await server.stop()
        t.standin.seen.clear()
        file = limit("limited.json", most)
        server = await gridlib.guarded_server(t, name, file)
        w = await one_connection(t, server, name, way)
        for _ in range(3):
            await ask(w, 1)
        print(f"  {name} rate limit: {reached('POST')} chat request reached; stop: "
              f"{json.loads(file.read_text())['stop']}")  # fmt: skip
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


CASES: list[str] = []


def add(number: str, seconds: float, found, *args) -> None:
    CASES.append(number)
    if not gridlib.cases:
        return

    async def one(t):
        await found(t, *args)

    if not os.environ.get("CLIENTS_DIR"):
        suite.skip(number, "needs CLIENTS_DIR with the agents installed")
    else:
        suite.case(number, seconds)(one)


if not REAL:
    add("TL-017-box", 60, sandbox)
    add("TL-017-gate-openrouter", 200, gate, "openrouter")
    add("TL-017-gate-google", 300, gate, "google")
for agent in ("claude", "codex", "opencode"):
    for way, agents in AGENTS_ON.items():
        if agent in agents and chosen["--agent"] in ("", agent) and chosen["--way"] in ("", way):
            add(f"TL-017-{agent}-{way}", 900, real_agent if REAL else dry, agent, way)

if not gridlib.cases:  # Each case in its own process, so with its own database.
    keys = {"OPENROUTER_API_KEY": "openrouter", "OPENCODE_API_KEY": "go", "GOOGLE_API_KEY": "google"}
    env = os.environ | {n: WAYS[w].key for n, w in keys.items() if REAL}
    command = [sys.executable, __file__, *ARGS]
    raise SystemExit(max(subprocess.run([*command, case], env=env).returncode for case in CASES))
run(suite)
