"""TL-017: the real Claude Code, Codex and OpenCode programs, each asking for one short reply.

The agents must already be installed in a throwaway folder (official npm packages):

    npm install --prefix $DIR/npm @anthropic-ai/claude-code @openai/codex opencode-ai
    (then run the two packages' own install scripts, if npm held them back)
    CLIENTS_DIR=$DIR/npm apps/api/.venv/bin/python system-tests/a/clients.py

Each agent gets only the variables below: a new home, the test server's own made-up key and a
proxy that refuses and records every call that is not to this computer. A program that ignores
proxy variables is not stopped by it. Shell and file tools are denied.
"""

import asyncio
import json
import os
import shutil
import signal
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lib.harness import Suite, run, text_stream

from tests.test_step2 import responses_reply, sse

suite = Suite()
ASK = "Reply with the single word hello. Do not use any tool."


def codex_stream() -> list[bytes]:
    """A Responses reply with the item events a real provider sends, which Codex reads."""
    text = {"type": "output_text", "text": "hello", "annotations": []}
    item = {"id": "m1", "type": "message", "role": "assistant", "status": "completed"}
    done = {**item, "content": [text]}
    at = {"item_id": "m1", "output_index": 0, "content_index": 0}
    empty = {**item, "status": "in_progress", "content": []}
    events = [
        {"type": "response.created", "response": responses_reply([], "in_progress")},
        {"type": "response.output_item.added", "output_index": 0, "item": empty},
        {"type": "response.content_part.added", **at, "part": {**text, "text": ""}},
        {"type": "response.output_text.delta", **at, "delta": "hello", "logprobs": []},
        {"type": "response.output_text.done", **at, "text": "hello", "logprobs": []},
        {"type": "response.content_part.done", **at, "part": text},
        {"type": "response.output_item.done", "output_index": 0, "item": done},
        {"type": "response.completed", "response": responses_reply([done], "completed")},
    ]
    return [sse({**e, "sequence_number": n}, named=True) for n, e in enumerate(events)]


def script(path: str, body: dict) -> list[bytes]:
    if path.endswith("/responses"):
        return codex_stream()
    return text_stream("messages" if path.endswith("/messages") else "chat")


class Proxy:
    """Refuses everything, and remembers what was asked for."""

    def __init__(self) -> None:
        self.asked: list[str] = []

    async def talk(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        line = (await reader.readline()).decode(errors="replace").split()
        self.asked.append(" ".join(line[:2]))
        writer.write(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
        await writer.drain()
        writer.close()


def setup(agent: str, root: Path, url: str, key: str) -> tuple[list[str], dict[str, str]]:
    """The command and the extra variables for one agent, with its settings files written."""
    project, home = root / "project", root / "home"
    if agent == "claude":
        return (
            ["claude", "-p", ASK, "--tools", "", "--strict-mcp-config", "--no-session-persistence"],
            {
                "ANTHROPIC_BASE_URL": url,
                "ANTHROPIC_AUTH_TOKEN": key,
                "ANTHROPIC_MODEL": "auto",
                "ANTHROPIC_DEFAULT_HAIKU_MODEL": "auto:save",
                "CLAUDE_CONFIG_DIR": str(home / "claude"),
                "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
                "DISABLE_TELEMETRY": "1",
                "DISABLE_ERROR_REPORTING": "1",
                "DISABLE_AUTOUPDATER": "1",
            },
        )
    if agent == "codex":
        codex = home / "codex"
        codex.mkdir()
        (codex / "config.toml").write_text(
            'model = "auto"\nmodel_provider = "heimdall"\napproval_policy = "never"\n'
            'sandbox_mode = "read-only"\nweb_search = "disabled"\n'
            "check_for_update_on_startup = false\n"
            "[analytics]\nenabled = false\n"
            "[features]\nshell_tool = false\nunified_exec = false\napps = false\n"
            "plugins = false\nremote_plugin = false\n"
            f'[model_providers.heimdall]\nname = "Heimdall"\nbase_url = "{url}/v1"\n'
            'env_key = "HEIMDALL_KEY"\nwire_api = "responses"\n'
        )
        return (
            ["codex", "exec", "--skip-git-repo-check", ASK],
            {"CODEX_HOME": str(codex), "HEIMDALL_KEY": key},
        )
    provider = {
        "npm": "@ai-sdk/openai-compatible",
        "options": {"baseURL": f"{url}/v1", "apiKey": key},
        "models": {"auto": {"tool_call": True}, "auto:save": {}},
    }
    settings = {
        "model": "heimdall/auto",
        "small_model": "heimdall/auto:save",
        "provider": {"heimdall": provider},
        "enabled_providers": ["heimdall"],
        "autoupdate": False,
        "share": "disabled",
        "permission": {"*": "deny"},
    }
    (project / "opencode.json").write_text(json.dumps(settings))
    return (
        ["opencode", "run", ASK],
        {
            "OPENCODE_DISABLE_AUTOUPDATE": "1",
            "OPENCODE_DISABLE_MODELS_FETCH": "1",
            "OPENCODE_DISABLE_LSP_DOWNLOAD": "1",
            "OPENCODE_DISABLE_DEFAULT_PLUGINS": "1",
        },
    )


async def ask(agent: str, t) -> None:
    installed = os.environ.get("CLIENTS_DIR") or ""
    server = await t.server()
    w = await t.workspace(server)
    t.standin.script = script
    proxy = Proxy()
    listening = await asyncio.start_server(proxy.talk, "127.0.0.1", 0)
    closed = f"http://127.0.0.1:{listening.sockets[0].getsockname()[1]}"
    root = Path(tempfile.mkdtemp(prefix=f"tl017-{agent}-", dir=Path(installed).parent))
    try:
        for name in ("home", "project", "tmp"):
            (root / name).mkdir()
        command, extra = setup(agent, root, server.url, w.key)
        home = root / "home"
        env = {
            "PATH": f"{Path(shutil.which('node')).parent}:/usr/bin:/bin",
            "HOME": str(home),
            "TMPDIR": str(root / "tmp"),
            "XDG_CONFIG_HOME": str(home / "config"),
            "XDG_DATA_HOME": str(home / "data"),
            "XDG_CACHE_HOME": str(home / "cache"),
            "XDG_STATE_HOME": str(home / "state"),
            "HTTP_PROXY": closed,
            "HTTPS_PROXY": closed,
            "ALL_PROXY": closed,
            "NO_PROXY": "127.0.0.1,localhost",
            "no_proxy": "127.0.0.1,localhost",
            **extra,
        }
        command[0] = str(Path(installed) / "node_modules" / ".bin" / command[0])
        process = await asyncio.create_subprocess_exec(
            *command,
            cwd=root / "project",
            env=env,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            start_new_session=True,
        )
        try:
            out, err = await asyncio.wait_for(process.communicate(), 90)
        finally:
            try:
                os.killpg(process.pid, signal.SIGKILL)  # the group this case started
            except ProcessLookupError:
                pass
            await w.settled()
            rows = await t.sql(
                "SELECT api_key_id::text AS key, state FROM core.requests WHERE workspace_id = $1",
                w.id,
            )
            paths = [c["path"] for c in t.standin.calls]
            print(f"  {agent}: blocked outside calls: {sorted(set(proxy.asked)) or 'none'}")
            print(f"  {agent}: {len(rows)} requests in the log, provider paths {paths}")
        said = (out + err).decode(errors="replace")[-600:]
        assert process.returncode == 0, f"exit {process.returncode}: {said}"
        assert "hello" in out.decode(errors="replace"), f"no reply shown: {said}"
        assert rows, "nothing in the request log"
        assert all(r["key"] == str(w.key_id) and r["state"] == "succeeded" for r in rows), rows
    finally:
        listening.close()
        shutil.rmtree(root, ignore_errors=True)


for name in ("claude", "codex", "opencode"):

    async def one(t, agent=name):
        await ask(agent, t)

    if os.environ.get("CLIENTS_DIR"):
        suite.case(f"TL-017-{name}", 150)(one)
    else:
        suite.skip(f"TL-017-{name}", "needs CLIENTS_DIR with the agents installed")

run(suite)
