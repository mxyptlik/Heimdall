"""Shared harness: real API server processes, a throwaway database and stand-ins.

A test file looks like this:

    from lib.harness import Suite, run
    suite = Suite()

    @suite.case("TL-001")
    async def one(t):
        w = await t.workspace()
        reply = await w.chat()
        assert reply.status_code == 200, reply.text

    suite.skip("TL-080", "live: no live calls in this run")
    run(suite)

`t` is a `Test`: see its methods. Each file has its own database, ports and stand-in, so files can
run side by side. Each case gets a fresh stand-in state and, through `t.workspace()`, its own
workspace, keys and connections. Everything here is made up; nothing leaves this computer.
"""

import asyncio
import contextlib
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import traceback
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit

# A script may name another checkout whose server is to be tested.
ROOT = Path(os.environ.get("SYSTEM_TEST_SERVER_ROOT") or Path(__file__).resolve().parents[2])
API = ROOT / "apps" / "api"
PATCH = Path(__file__).resolve().parent / "patch"
sys.path[:0] = [str(API), str(API / "src"), str(PATCH)]

from guard import block_other_hosts, scrub_environment  # noqa: E402

# Before anything else is imported or started: children inherit this environment.
scrub_environment()
block_other_hosts(urlsplit(os.environ.get("TEST_DATABASE_URL", "")).hostname or "")

import asyncpg  # noqa: E402
import httpx  # noqa: E402
import uvicorn  # noqa: E402

from heimdall_api import db  # noqa: E402
from heimdall_api.connections import BY_ID  # noqa: E402
from heimdall_api.offer import Abilities, Door, Limits, Offer, Price, Privacy  # noqa: E402
from heimdall_api.offer_store import OfferStore  # noqa: E402
from tests.conftest import CHAT, MODEL, POOL, Google, Post, free_port  # noqa: E402
from tests.test_step2 import text_stream  # noqa: E402

__all__ = ["CHAT", "MODEL", "POOL", "Skip", "Suite", "Test", "Workspace", "run", "text_stream"]

API_KEY = "system-test-server-key-000000000001"
OPERATOR_KEY = "system-test-operator-key-00000001"
CONNECTION_SECRET = "system-test-connection-secret-0000000001"
# The model `chat()` names when the server routes from its built-in catalog, not the test table.
CATALOG_MODEL = "openai/gpt-5-mini"
PATHS = {"chat": "/v1/chat/completions", "messages": "/v1/messages", "responses": "/v1/responses"}


class Skip(Exception):
    """Raise inside a case to report SKIP with a reason."""


def body_for(fmt: str, model: str = MODEL, text: str = "hi", **extra: Any) -> dict[str, Any]:
    if fmt == "responses":
        return {"model": model, "max_output_tokens": 1000, "input": text, **extra}
    messages = [{"role": "user", "content": text}]
    return {"model": model, "max_tokens": 1000, "messages": messages, **extra}


class StandIn:
    """Every provider, the decision model, Google sign-in and public lists, on one port.

    Set these inside a case to change what it does:
      refuse    function(request: dict) -> (status, body, headers) or None, asked first
      reply     function(request: dict) -> (status, body, headers) or None, for other answers
      script    function(path, body) -> list of bytes / asyncio.Event / "cut" (streamed calls)
      decide    function(state_text) -> answers of the decision model
      delay     seconds before a model call is answered
      hold      async function(request), awaited before any request is answered
      cost      what OpenRouter-shaped replies say the call cost (None: say nothing)
      lists     {host: json body} answered to GET requests for that host
      lookups   {generation id: data} answered to the cost lookup
    A `request` dict has: method, host, path, query, headers, body (parsed JSON or None).
    `calls` holds every POST made to a model or decision path.
    """

    def __init__(self) -> None:
        self.url = ""
        self.google = Google()
        self.reset()

    def reset(self) -> None:
        self.refuse: Callable | None = None
        self.reply: Callable | None = None
        self.script: Callable | None = None
        self.decide: Callable | None = None
        self.delay = 0.0
        self.hold: Callable | None = None
        self.decider_host = "stand-in-host"  # the host a decision reply says answered
        self.cost: str | None = "0.0001"
        self.lists: dict[str, Any] = {}
        self.lookups: dict[str, Any] = {}
        self.calls: list[dict[str, Any]] = []
        self.seen: list[dict[str, Any]] = []
        self.abandoned = 0

    def usual(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
        model = body.get("model", MODEL)
        if path.endswith("/messages"):
            return {
                "id": "msg_1", "type": "message", "role": "assistant", "model": model,
                "content": [{"type": "text", "text": "hello"}], "stop_reason": "end_turn",
                "stop_sequence": None, "usage": {"input_tokens": 9, "output_tokens": 3},
            }  # fmt: skip
        usage: dict[str, Any] = {"total_tokens": 12}
        if self.cost is not None:
            usage["cost"] = float(self.cost)
        if path.endswith("/responses"):
            text = {"type": "output_text", "text": "hello", "annotations": []}
            item = {"id": "m1", "type": "message", "role": "assistant", "status": "completed"}
            usage |= {"input_tokens": 9, "output_tokens": 3}
            return {
                "id": "resp_1", "object": "response", "created_at": 1, "model": model,
                "status": "completed", "output": [{**item, "content": [text]}], "usage": usage,
            }  # fmt: skip
        usage |= {"prompt_tokens": 9, "completion_tokens": 3}
        message = {"role": "assistant", "content": "hello"}
        return {
            "id": "gen-1", "model": model, "object": "chat.completion",
            "choices": [{"index": 0, "message": message, "finish_reason": "stop"}], "usage": usage,
        }  # fmt: skip

    async def app(self, scope: Any, receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            return
        if scope["path"].startswith("/google/"):
            await self.google.app(scope, receive, send)
            return
        raw = b""
        while True:
            part = await receive()
            raw += part.get("body", b"")
            if not part.get("more_body"):
                break
        headers = {k.decode(): v.decode() for k, v in scope["headers"]}
        try:
            body = json.loads(raw) if raw else None
        except ValueError:
            body = None
        request = {
            "method": scope["method"], "host": headers.get("x-standin-host", "provider"),
            "path": scope["path"], "query": scope["query_string"].decode(),
            "headers": headers, "body": body,
        }  # fmt: skip
        self.seen.append(request)
        if scope["method"] == "POST":
            self.calls.append(request)
        work = asyncio.create_task(self._serve(request, send))
        gone = asyncio.create_task(receive())
        await asyncio.wait({work, gone}, return_when=asyncio.FIRST_COMPLETED)
        if work.done():
            gone.cancel()
            work.result()
        else:
            self.abandoned += 1
            work.cancel()

    async def _serve(self, request: dict[str, Any], send: Any) -> None:
        if self.hold:
            await self.hold(request)
        for hook in (self.refuse, self.reply):
            found = hook(request) if hook else None
            if found:
                if request["method"] == "POST":
                    await asyncio.sleep(self.delay)
                await self._send(send, *found)
                return
        if request["method"] == "GET":
            if request["host"] in self.lists:
                await self._send(send, 200, self.lists[request["host"]])
                return
            wanted = request["query"].removeprefix("id=")
            found = self.lookups.get(wanted)
            await self._send(send, 200 if found else 404, {"data": found})
            return
        await asyncio.sleep(self.delay)
        body = request["body"] or {}
        if "questions" in body:
            if self.decide is None:
                await self._send(send, 500, {"error": {"message": "no decision model"}})
                return
            said = {"model": body.get("model", "maker/decider-1")}
            said["provider"] = self.decider_host
            said["answers"] = self.decide(body["state"])
            said["usage"] = {"cost": 0.000001, "input_tokens": 9}
            await self._send(send, 200, said)
            return
        if not body.get("stream"):
            await self._send(send, 200, self.usual(request["path"], body))
            return
        await self._start(send, 200, {"content-type": "text/event-stream"})
        if self.script:
            steps = self.script(request["path"], body)
        else:
            end = request["path"].rsplit("/", 1)[-1]
            steps = text_stream({"completions": "chat"}.get(end, end))
        for step in steps:
            if isinstance(step, asyncio.Event):
                await step.wait()
            elif step == "cut":
                await asyncio.sleep(0.1)
                raise ConnectionResetError("scripted cut")
            else:
                await send({"type": "http.response.body", "body": step, "more_body": True})
        await send({"type": "http.response.body", "body": b""})

    async def _start(self, send: Any, status: int, headers: dict[str, str]) -> None:
        raw = [(k.encode(), v.encode()) for k, v in headers.items()]
        await send({"type": "http.response.start", "status": status, "headers": raw})

    async def _send(
        self, send: Any, status: int, body: Any, headers: dict[str, str] | None = None
    ) -> None:
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        await self._start(send, status, {"content-type": "application/json", **(headers or {})})
        await send({"type": "http.response.body", "body": data})


class Server:
    """One real API server process."""

    def __init__(
        self, process: subprocess.Popen, url: str, log: Path, env: dict[str, str]
    ) -> None:
        self.process, self.url, self.log, self.env = process, url, log, env
        self.client = httpx.AsyncClient(
            base_url=url,
            timeout=60,
            headers={"Authorization": f"Bearer {env.get('HEIMDALL_API_KEY', '')}"},
            limits=httpx.Limits(max_connections=300),
        )

    def logs(self) -> str:
        return self.log.read_text(errors="replace")

    async def stop(self, sig: int = signal.SIGKILL) -> None:
        """SIGKILL is a hard kill; SIGTERM a graceful stop."""
        if self.process.poll() is None:
            if sig == signal.SIGKILL:
                self._kill_group()
            else:
                self.process.send_signal(sig)
            for _ in range(700):
                if self.process.poll() is not None:
                    break
                await asyncio.sleep(0.1)
        self._kill_group()  # worker processes outlive a parent that died first
        self.process.wait()
        await self.client.aclose()

    def _kill_group(self) -> None:
        """The server was started as the leader of its own process group."""
        with contextlib.suppress(ProcessLookupError):
            os.killpg(self.process.pid, signal.SIGKILL)


class Workspace:
    """A workspace made through the operator route, its signed-in owner and one `call` key."""

    def __init__(self, test: "Test", server: Server, id: str, owner: httpx.AsyncClient) -> None:
        self.test, self.server, self.id, self.owner = test, server, id, owner
        self.key = ""
        self.key_id = ""

    def url(self, rest: str) -> str:
        return f"/v1/workspaces/{self.id}{rest}"

    async def new_key(self, **limits: Any) -> dict[str, Any]:
        made = await self.owner.post(self.url("/keys"), json={"name": "app", **limits})
        assert made.status_code == 201, made.text
        return made.json()

    async def post(
        self, path: str, body: Any, key: str | None = None, headers: dict[str, str] | None = None
    ) -> httpx.Response:
        sent = {"Authorization": f"Bearer {key or self.key}", "Content-Type": "application/json"}
        content = body if isinstance(body, bytes) else json.dumps(body)
        return await self.server.client.post(path, content=content, headers=sent | (headers or {}))

    async def chat(
        self, model: str = "", text: str = "hi", fmt: str = "chat", **kwargs: Any
    ) -> httpx.Response:
        """`headers`, `key` go to `post`; everything else into the request body.

        With no model: test/model on a `pool_file=True` server, else CATALOG_MODEL."""
        model = model or (MODEL if "HEIMDALL_POOL_FILE" in self.server.env else CATALOG_MODEL)
        how = {k: kwargs.pop(k) for k in ("headers", "key") if k in kwargs}
        return await self.post(PATHS[fmt], body_for(fmt, model, text, **kwargs), **how)

    async def get(self, path: str, key: str | None = None, **params: Any) -> httpx.Response:
        headers = {"Authorization": f"Bearer {key or self.key}"}
        return await self.server.client.get(path, headers=headers, params=params)

    async def receipt(self, reply: httpx.Response) -> dict[str, Any]:
        found = await self.get(f"/v1/requests/{reply.headers['heimdall-request-id']}")
        assert found.status_code == 200, found.text
        return found.json()

    async def usage(self) -> dict[str, Any]:
        found = await self.get("/v1/usage")
        assert found.status_code == 200, found.text
        return found.json()

    async def settled(self, seconds: float = 10) -> dict[str, Any]:
        """Wait until nothing is held, and return the usage."""
        for _ in range(int(seconds * 10)):
            usage = await self.usage()
            if Decimal(usage["held"]) == 0:
                return usage
            await asyncio.sleep(0.1)
        raise AssertionError(f"money still held: {usage}")

    async def routing(self, **choice: Any) -> httpx.Response:
        return await self.owner.put(self.url("/routing"), json=choice)

    async def connect(
        self,
        provider: str,
        models: dict[str, tuple[str, str]] | None = None,
        secret: str = "",
        **fields: Any,
    ) -> dict[str, Any]:
        """Add a connection through the API. `models`: {id: (input, output) USD per million}
        are stored as that provider's offers, as a refresh would have done."""
        secret = secret or f"sk-made-up-{provider}-{uuid.uuid4().hex[:8]}"
        body = {"provider": provider, "api_key": secret, **fields}
        made = await self.owner.post(self.url("/connections"), json=body)
        assert made.status_code == 201, made.text
        if models:
            await self.test.offers(provider, models)
        return {**made.json(), "secret": secret}


class Test:
    """What a case is given."""

    def __init__(self, suite: "Suite", folder: Path) -> None:
        self.suite, self.folder = suite, folder
        self.standin = StandIn()
        self.post = Post()
        self.database_url = ""
        self._servers: list[Server] = []
        self._shared: Server | None = None
        self._open: list[httpx.AsyncClient] = []
        self._offers: dict[str, dict[str, Offer]] = {}

    async def start(self, pool_file: bool = False, **env: str) -> Server:
        """Start a server. Extra keyword arguments are environment settings ("" unsets one).
        `pool_file=True` uses the small hand-written table in tests/conftest.py (models
        test/model, test/strong, test/cheap, test/plain); otherwise the built-in catalog."""
        port = free_port()
        clean = {k: os.environ[k] for k in ("PATH", "HOME", "LANG", "TMPDIR") if k in os.environ}
        settings = {
            **clean,
            "PYTHONPATH": os.pathsep.join([str(PATCH), str(API / "src")]),
            "STANDIN_PORT": str(urlsplit(self.standin.url).port),
            "STANDIN_DB_HOST": urlsplit(self.database_url).hostname or "",
            "HEIMDALL_DATABASE_URL": self.database_url,
            "HEIMDALL_API_KEY": API_KEY,
            "HEIMDALL_OPERATOR_KEY": OPERATOR_KEY,
            "OPENROUTER_API_KEY": "stand-in",
            "HEIMDALL_WORKSPACE_ID": "env",
            "HEIMDALL_CAP_USD": "1",
            "HEIMDALL_OFFER_INTERVAL_S": "0",
            "HEIMDALL_PROVIDER_URL": f"{self.standin.url}/api/v1",
            "HEIMDALL_PROVIDER_TIMEOUT_S": "20",
            "HEIMDALL_PORT": str(port),
            "HEIMDALL_REQUESTS_PER_MINUTE": "100000",
            "HEIMDALL_CONCURRENT_REQUESTS": "10000",
            "HEIMDALL_CONNECTION_SECRET": CONNECTION_SECRET,
            "HEIMDALL_GOOGLE_CLIENT_ID": "our-client",
            "HEIMDALL_GOOGLE_CLIENT_SECRET": "stand-in",
            "HEIMDALL_PUBLIC_URL": f"http://127.0.0.1:{port}",
            "HEIMDALL_OIDC_ISSUER": f"{self.standin.url}/google",
            "HEIMDALL_SMTP_HOST": "127.0.0.1",
            "HEIMDALL_SMTP_PORT": str(self.post.port),
            "HEIMDALL_MAIL_FROM": "invites@heimdall.example",
        }
        if pool_file:
            path = self.folder / "pool.json"
            path.write_text(json.dumps(POOL))
            settings["HEIMDALL_POOL_FILE"] = str(path)
        settings.update(env)
        settings = {k: v for k, v in settings.items() if v != ""}
        log = self.folder / f"server-{port}.log"
        with log.open("wb") as out:
            process = subprocess.Popen(
                [sys.executable, "-m", "heimdall_api"],
                env=settings,
                stdout=out,
                stderr=out,
                cwd=self.folder,
                start_new_session=True,
            )
        server = Server(process, f"http://127.0.0.1:{port}", log, settings)
        self._servers.append(server)
        for _ in range(400):
            if process.poll() is not None:
                raise AssertionError(f"server did not start: {server.logs()[-1500:]}")
            try:
                await server.client.get("/healthz")
                return server
            except httpx.TransportError:
                await asyncio.sleep(0.1)
        raise AssertionError("server did not start in 40 s")

    async def refuses_to_start(self, **env: str) -> str:
        """Start a server that should not come up; returns its log."""
        try:
            await self.start(**env)
        except AssertionError as exc:
            return str(exc)
        raise AssertionError("the server started")

    async def server(self) -> Server:
        """The server shared by the cases of this file (catalog mode, usual settings)."""
        if self._shared is None or self._shared.process.poll() is not None:
            self._shared = await self.start()
            self._servers.remove(self._shared)
        return self._shared

    def browser(self, server: Server) -> httpx.AsyncClient:
        client = httpx.AsyncClient(base_url=server.url, headers={"Origin": server.url}, timeout=30)
        self._open.append(client)
        return client

    async def sign_in(self, server: Server, email: str) -> httpx.AsyncClient:
        visitor = self.browser(server)
        begun = await visitor.get("/auth/sign-in", params={"return_to": "/"})
        assert begun.status_code == 303, begun.text
        state, code = self.standin.google.approve(begun.headers["location"], email)
        done = await visitor.get("/auth/callback", params={"state": state, "code": code})
        assert done.status_code == 303, done.text
        return visitor

    async def workspace(
        self, server: Server | None = None, cap: str = "1", **limits: Any
    ) -> Workspace:
        server = server or await self.server()
        email = f"owner-{uuid.uuid4().hex[:8]}@gmail.com"  # made up
        body = {"name": "Acme", "owner_email": email, "cap_usd": cap, **limits}
        headers = {"Authorization": f"Bearer {OPERATOR_KEY}"}
        made = await server.client.post("/v1/operator/workspaces", json=body, headers=headers)
        assert made.status_code == 201, made.text
        found = Workspace(self, server, made.json()["id"], await self.sign_in(server, email))
        key = await found.new_key()
        found.key, found.key_id = key["key"], key["id"]
        return found

    async def offers(
        self, provider: str, models: dict[str, tuple[str, str]], **facts: Any
    ) -> None:
        """Store what a provider offers (all workspaces share this, as in real life).
        `facts` override Offer fields, for example privacy= or limits=."""
        known = BY_ID[provider]
        now = datetime.now(UTC)
        have = self._offers.setdefault(provider, {})
        for model, (usd_in, usd_out) in models.items():
            fields: dict[str, Any] = {
                "connection": provider,
                "id": model,
                "name": model,
                "kind": "chat",
                "read_at": now,
                "maker": model.split("/")[0],
                "reads": frozenset({"text"}),
                "writes": frozenset({"text"}),
                "limits": Limits(context=200_000, input=100_000, output=16_000),
                "can": Abilities(tools=True, structured_output=True),
                "doors": tuple(Door(format=f, base_url=known.base_url) for f in known.formats),
                "privacy": Privacy(trains_on_data="none", keeps_data="none"),
                "prices": (
                    Price(what="input", usd=Decimal(usd_in)),
                    Price(what="output", usd=Decimal(usd_out)),
                ),
            }
            have[model] = Offer(**(fields | facts))
        pool = await db.connect(self.database_url)
        try:
            store = OfferStore(pool)
            await store.ensure([provider])
            token = uuid.uuid4()
            assert await store.claim(provider, token, now, now + timedelta(seconds=30))
            result = await store.apply_reading(provider, token, now, list(have.values()))
            assert result.ok, result
        finally:
            await pool.close()

    async def sql(self, query: str, *args: Any) -> list[asyncpg.Record]:
        conn = await asyncpg.connect(self.database_url)
        try:
            return list(await conn.fetch(query, *args))
        finally:
            await conn.close()

    async def clear_model_lists(self) -> None:
        """A `pool_file` server will not start while any workspace has a saved model list."""
        if (await self.sql("SELECT to_regclass('core.preferences')"))[0][0]:
            await self.sql("DELETE FROM core.preferences")

    async def _tidy(self) -> None:
        for client in self._open:
            await client.aclose()
        for server in self._servers:
            await server.stop()
        self._open.clear()
        self._servers.clear()


class Suite:
    def __init__(self) -> None:
        self.cases: list[tuple[str, Callable | None, str, float]] = []

    def case(self, number: str, seconds: float = 45) -> Callable:
        def add(found: Callable) -> Callable:
            self.cases.append((number, found, "", seconds))
            return found

        return add

    def skip(self, number: str, reason: str) -> None:
        self.cases.append((number, None, reason, 0))


async def _run(suite: Suite, only: set[str]) -> int:
    base = os.environ.get("TEST_DATABASE_URL")
    if not base:
        sys.exit("TEST_DATABASE_URL is required")
    folder = Path(tempfile.mkdtemp(prefix="heimdall-system-"))
    admin = await asyncpg.connect(base)
    # A stopped run still tidies up: servers are in their own groups and would outlive it.
    for sig in (signal.SIGTERM, signal.SIGHUP):
        asyncio.get_running_loop().add_signal_handler(sig, asyncio.current_task().cancel)
    name = f"heimdall_system_{uuid.uuid4().hex[:12]}"
    await admin.execute(f'CREATE DATABASE "{name}"')
    test = Test(suite, folder)
    test.database_url = urlunsplit(urlsplit(base)._replace(path=f"/{name}"))
    mail = web = serving = None
    counts = {"PASS": 0, "FAIL": 0, "SKIP": 0}
    started = time.monotonic()

    def line(number: str, result: str, why: str = "") -> None:
        counts[result] += 1
        text = " ".join(why.split())[:600]
        print(f"{number} {result}" + (f" {text}" if text else ""), flush=True)

    try:
        mail = await asyncio.start_server(test.post.talk, "127.0.0.1", 0)
        test.post.port = mail.sockets[0].getsockname()[1]
        port = free_port()
        test.standin.url = f"http://127.0.0.1:{port}"
        test.standin.google.url = f"{test.standin.url}/google"
        web = uvicorn.Server(
            uvicorn.Config(
                test.standin.app,
                port=port,
                log_level="critical",
                lifespan="off",
                interface="asgi3",
            )
        )
        serving = asyncio.create_task(web.serve())
        while not web.started:
            await asyncio.sleep(0.02)
        for number, found, reason, seconds in sorted(suite.cases, key=lambda c: c[0]):
            if only and number not in only:
                continue
            if found is None:
                line(number, "SKIP", reason)
                continue
            test.standin.reset()
            try:
                async with asyncio.timeout(seconds):
                    await found(test)
                line(number, "PASS")
            except Skip as exc:
                line(number, "SKIP", str(exc))
            except Exception as exc:  # noqa: BLE001 - every failure is a result
                where = traceback.extract_tb(exc.__traceback__)
                mine = [f for f in where if "system-tests" in f.filename and "lib" not in f.filename]
                at = f" (line {mine[-1].lineno}: {mine[-1].line})" if mine else ""
                line(number, "FAIL", f"{type(exc).__name__}: {exc}{at}")
            finally:
                await test._tidy()
                # A refusal makes the server rest that model, which the next case would see.
                if test._shared and (test.standin.refuse or test.standin.reply):
                    await test._shared.stop()
                    test._shared = None
    finally:
        await test._tidy()
        if test._shared is not None:
            await test._shared.stop()
        if web is not None and serving is not None:
            web.should_exit = web.force_exit = True
            await serving
        if mail is not None:
            mail.close()
        await admin.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
        await admin.close()
        if counts["FAIL"] and os.environ.get("KEEP_LOGS"):
            print(f"server logs kept in {folder}")
        else:
            shutil.rmtree(folder, ignore_errors=True)
    took = time.monotonic() - started
    print(f"total {' '.join(f'{k} {v}' for k, v in counts.items())} in {took:.0f} s", flush=True)
    return 1 if counts["FAIL"] else 0


def run(suite: Suite) -> None:
    """Arguments, if any, are the case numbers to run."""
    sys.exit(asyncio.run(_run(suite, set(sys.argv[1:]))))
