"""Tests run the real server process against real PostgreSQL.

Only the provider is a stand-in: a local HTTP server answering in OpenRouter's shape.
"""

import asyncio
import base64
import hashlib
import json
import os
import socket
import subprocess
import sys
import time
import uuid
from collections.abc import AsyncIterator, Callable, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from email import message_from_bytes, policy
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlsplit, urlunsplit

import asyncpg
import httpx
import jwt
import pytest
import uvicorn
from cryptography.hazmat.primitives.asymmetric import rsa
from jwt.algorithms import RSAAlgorithm
from starlette.requests import Request
from starlette.responses import JSONResponse

KEY = "test-key-that-is-long-enough-0001"
MODEL = "test/model"
CHAT: dict[str, Any] = {
    "model": MODEL,
    "max_tokens": 1000,
    "messages": [{"role": "user", "content": "hi"}],
}
# Exactly what the provider should receive for CHAT.
SENT = (
    '{"model":"test/model","messages":[{"role":"user","content":"hi"}],"max_tokens":1000,'
    '"provider":{"max_price":{"prompt":1.0,"completion":2.0,"request":0},"data_collection":"allow"}}'
)
# One token per byte plus 2048 at $1 per million, and 1000 output tokens at $2 per million.
HOLD_NANOS = (len(SENT) + 2048) * 1000 + 1000 * 2000
HOLD = f"0.{HOLD_NANOS:09d}"


def model(name: str, price: str, **extra: Any) -> dict[str, Any]:
    return {
        "id": f"test/{name}",
        "input_usd_per_million": price,
        "output_usd_per_million": str(2 * float(price)),
        "cache_read_usd_per_million": str(float(price) / 10),
        "context_tokens": 100_000,
        "max_output_tokens": 8000,
        "tools": True,
        "json_schema": True,
        "efforts": ["low", "medium", "high"],
        **extra,
    }


POOL: dict[str, Any] = {
    "version": "test-pool",
    "basis": "estimate",
    "safe_default": {"model": MODEL, "effort": "medium"},
    "high_risk": [
        {"model": MODEL, "effort": "high"},
        {"model": "test/strong", "effort": "high"},
    ],
    "tasks": {
        "classify": [
            {"model": "test/cheap", "effort": "low"},
            {"model": "test/plain", "effort": None},
        ],
    },
    "models": [
        model("model", "1"),
        model("strong", "3", reads=["image", "file", "document"], image_tokens=1500),
        model("cheap", "0.1"),
        model("plain", "0.05", tools=False, json_schema=False, context_tokens=20_000),
    ],
}
CUT = "cut"
OPERATOR_KEY = "operator-key-for-tests-only"
"""In a scripted stream: drop the connection without ending the reply."""


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


@dataclass
class Upstream:
    url: str = ""
    cost: str | None = "0.0001"
    status: int = 200
    raw: bytes | None = None
    delay: float = 0
    mail_port: int = 0
    refused: bool = False
    """Whether any call was refused. The server then rests that model for a while."""
    down: dict[str, int] = field(default_factory=dict)
    """Models that refuse, and the status they refuse with."""
    headers: dict[str, str] = field(default_factory=dict)
    script: Callable[[str, dict[str, Any]], Sequence[bytes | str | asyncio.Event]] | None = None
    """Given the path and request, the stream to send. An Event pauses until it is set."""
    decide: Callable[[str], dict[str, Any]] | None = None
    """The answers of a decision model, given the text it was shown."""
    host_name: str | None = None
    """Which host a decision model says answered, if it says."""
    lookups: dict[str, Any] = field(default_factory=dict)
    looked_up: list[str] = field(default_factory=list)
    calls: list[dict[str, Any]] = field(default_factory=list)
    bodies: list[bytes] = field(default_factory=list)
    abandoned: asyncio.Event = field(default_factory=asyncio.Event)
    """Set when Heimdall closes a call before its reply is complete."""

    def answer(self) -> bytes:
        if self.raw is not None:
            return self.raw
        text = json.dumps(
            {
                "id": "gen-1",
                "model": "test/model-20261201",
                "object": "chat.completion",
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": "hello \u0000 there"},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"prompt_tokens": 9, "completion_tokens": 3, "total_tokens": 12},
            }
        )
        if self.cost is not None:
            text = text.replace('"total_tokens": 12', f'"total_tokens": 12, "cost": {self.cost}')
        return text.encode()

    async def app(self, scope: Any, receive: Any, send: Any) -> None:
        if scope["method"] == "GET":
            wanted = scope["query_string"].decode().removeprefix("id=")
            self.looked_up.append(wanted)
            found = self.lookups.get(wanted)
            await self._reply(send, 200 if found else 404, json.dumps({"data": found}).encode())
            return
        body = b""
        while True:
            part = await receive()
            body += part.get("body", b"")
            if not part.get("more_body"):
                break
        request = json.loads(body)
        self.calls.append(request)
        self.bodies.append(body)
        work = asyncio.create_task(self._serve(scope["path"], request, send))
        gone = asyncio.create_task(receive())
        await asyncio.wait({work, gone}, return_when=asyncio.FIRST_COMPLETED)
        if work.done():
            gone.cancel()
            work.result()
        else:
            self.abandoned.set()
            work.cancel()

    async def _serve(self, path: str, request: dict[str, Any], send: Any) -> None:
        await asyncio.sleep(self.delay)
        if request["model"] in self.down:
            status = self.down[request["model"]]
            await self._reply(send, status, b'{"error": {"message": "unavailable"}}')
            return
        if self.decide is not None and "questions" in request:
            said = {"model": "maker/decider-1", "answers": self.decide(request["state"])}
            said["usage"] = {"cost": 0, "input_tokens": 9}
            if self.host_name is not None:
                said["provider"] = self.host_name
                said["model"] = request["model"]  # The judge accepts no other.
            await self._reply(send, 200, json.dumps(said).encode())
            return
        if self.script is None or self.status != 200:
            await self._reply(send, self.status, self.answer())
            return
        await self._start(send, 200, "text/event-stream")
        for step in self.script(path, request):
            if isinstance(step, asyncio.Event):
                await step.wait()
            elif step == CUT:
                await asyncio.sleep(0.1)
                raise ConnectionResetError("scripted cut")
            else:
                assert isinstance(step, bytes)
                await send({"type": "http.response.body", "body": step, "more_body": True})
        await send({"type": "http.response.body", "body": b""})

    async def _start(self, send: Any, status: int, kind: str) -> None:
        headers = {"content-type": kind, **self.headers}
        raw = [(k.encode(), v.encode()) for k, v in headers.items()]
        await send({"type": "http.response.start", "status": status, "headers": raw})

    async def _reply(self, send: Any, status: int, body: bytes) -> None:
        self.refused |= status >= 400
        await self._start(send, status, "application/json")
        await send({"type": "http.response.body", "body": body})


class Google:
    """A stand-in for Google sign-in that signs real tokens and checks the PKCE proof."""

    def __init__(self) -> None:
        self.url = ""
        self.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.codes: dict[str, tuple[str, dict[str, Any]]] = {}
        """Code to the PKCE challenge it was issued for, and the claims to return."""
        self.sign: Callable[[dict[str, Any]], str] = self.usual

    def usual(self, claims: dict[str, Any]) -> str:
        return jwt.encode(claims, self.key, algorithm="RS256", headers={"kid": "1"})

    def approve(self, url: str, email: str, **claims: Any) -> tuple[str, str]:
        """Act as the person pressing "Continue": returns the state and a one-use code."""
        asked = dict(parse_qsl(urlsplit(url).query))
        assert asked["code_challenge_method"] == "S256"
        code = uuid.uuid4().hex
        now = int(time.time())
        self.codes[code] = (
            asked["code_challenge"],
            {
                "iss": self.url,
                "aud": asked["client_id"],
                "sub": email,
                "email": email,
                "email_verified": True,
                "nonce": asked["nonce"],
                "iat": now,
                "exp": now + 3600,
                **claims,
            },
        )
        return asked["state"], code

    async def app(self, scope: Any, receive: Any, send: Any) -> None:
        request = Request(scope, receive)
        path = scope["path"].removeprefix("/google")
        reply: dict[str, Any] = {"error": "invalid_grant"}
        status = 200
        if path == "/.well-known/openid-configuration":
            reply = {
                "issuer": self.url,
                "authorization_endpoint": f"{self.url}/authorize",
                "token_endpoint": f"{self.url}/token",
                "jwks_uri": f"{self.url}/keys",
            }
        elif path == "/keys":
            public = json.loads(RSAAlgorithm.to_jwk(self.key.public_key()))
            reply = {"keys": [{**public, "kid": "1", "alg": "RS256", "use": "sig"}]}
        else:
            form = dict(parse_qsl((await request.body()).decode()))
            challenge, claims = self.codes.pop(form.get("code", ""), ("", {}))
            proof = hashlib.sha256(form.get("code_verifier", "").encode()).digest()
            if base64.urlsafe_b64encode(proof).rstrip(b"=").decode() == challenge:
                reply = {"id_token": self.sign(claims)}
            else:
                status = 400
        await JSONResponse(reply, status)(scope, receive, send)


class Post:
    """A stand-in mail service that keeps what it is sent."""

    def __init__(self) -> None:
        self.port = 0
        self.refuse = False
        self.sent: list[tuple[str, str]] = []

    async def talk(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        writer.write(b"220 ready\r\n")
        to = ""
        while line := (await reader.readline()).decode():
            word = line[:4].upper()
            if word == "RCPT":
                to = line.partition("<")[2].partition(">")[0]
                writer.write(b"550 no\r\n" if self.refuse else b"250 ok\r\n")
            elif word == "DATA":
                writer.write(b"354 go\r\n")
                raw = await reader.readuntil(b"\r\n.\r\n")
                text = message_from_bytes(raw[:-5], policy=policy.default)
                self.sent.append((to, text.get_content()))
                writer.write(b"250 ok\r\n")
            else:
                writer.write(b"221 bye\r\n" if word == "QUIT" else b"250 ok\r\n")
        writer.close()


@pytest.fixture(scope="session")
async def post() -> AsyncIterator[Post]:
    found = Post()
    server = await asyncio.start_server(found.talk, "127.0.0.1", 0)
    found.port = server.sockets[0].getsockname()[1]
    yield found
    server.close()


@pytest.fixture(scope="session")
def google() -> Google:
    return Google()


@pytest.fixture(scope="session")
async def upstream_server(google: Google, post: Post) -> AsyncIterator[dict[str, Upstream]]:
    current: dict[str, Upstream] = {}

    async def app(scope: Any, receive: Any, send: Any) -> None:
        if scope["path"].startswith("/google/"):
            await google.app(scope, receive, send)
            return
        await current["state"].app(scope, receive, send)

    port = free_port()
    google.url = f"http://127.0.0.1:{port}/google"
    server = uvicorn.Server(uvicorn.Config(app, port=port, log_level="critical", lifespan="off"))
    task = asyncio.create_task(server.serve())
    while not server.started:
        await asyncio.sleep(0.02)
    current["state"] = Upstream(url=f"http://127.0.0.1:{port}", mail_port=post.port)
    yield current
    server.should_exit = True
    server.force_exit = True
    await task


@pytest.fixture
def upstream(upstream_server: dict[str, Upstream]) -> Upstream:
    upstream_server["state"] = Upstream(
        url=upstream_server["state"].url, mail_port=upstream_server["state"].mail_port
    )
    return upstream_server["state"]


@dataclass
class Database:
    name: str
    url: str
    admin: asyncpg.Connection

    async def cut(self) -> None:
        """Take the database away from everyone, as an outage would."""
        await self.admin.execute(f'ALTER DATABASE "{self.name}" ALLOW_CONNECTIONS false')
        await self.admin.execute(
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = $1", self.name
        )

    async def restore(self) -> None:
        await self.admin.execute(f'ALTER DATABASE "{self.name}" ALLOW_CONNECTIONS true')

    async def rows(self, sql: str) -> list[asyncpg.Record]:
        conn = await asyncpg.connect(self.url)
        try:
            return list(await conn.fetch(sql))
        finally:
            await conn.close()


@asynccontextmanager
async def new_database() -> AsyncIterator[Database]:
    base = os.environ.get("TEST_DATABASE_URL")
    if not base:
        pytest.fail("TEST_DATABASE_URL is required; these tests never skip")
    admin = await asyncpg.connect(base)
    name = f"heimdall_api_test_{uuid.uuid4().hex[:12]}"
    await admin.execute(f'CREATE DATABASE "{name}"')
    yield Database(name, urlunsplit(urlsplit(base)._replace(path=f"/{name}")), admin)
    await admin.execute(f'DROP DATABASE "{name}" WITH (FORCE)')
    await admin.close()


@pytest.fixture(scope="session")
async def shared_database() -> AsyncIterator[Database]:
    async with new_database() as found:
        yield found


@pytest.fixture
async def database(
    request: pytest.FixtureRequest, shared_database: Database
) -> AsyncIterator[Database]:
    if request.node.get_closest_marker("own_database"):
        async with new_database() as found:
            yield found
        return
    yield shared_database


@dataclass
class Gateway:
    client: httpx.AsyncClient
    process: subprocess.Popen[bytes]

    async def chat(
        self, key: str | None = None, body: dict[str, Any] | None = None
    ) -> httpx.Response:
        headers = {"Content-Type": "application/json"}
        if key:
            headers["Idempotency-Key"] = key
        content = json.dumps(body or CHAT)  # escapes text that is not valid Unicode
        return await self.client.post("/v1/chat/completions", content=content, headers=headers)

    async def usage(self) -> dict[str, str]:
        reply = await self.client.get("/v1/usage")
        assert reply.status_code == 200, reply.text
        data: dict[str, str] = reply.json()
        return data

    async def settled(self, spent: str, seconds: float = 12) -> None:
        """Wait until nothing is held and exactly this much is spent."""
        usage = {}
        for _ in range(int(seconds * 10)):
            usage = await self.usage()
            if (usage["held"], usage["spent"]) == ("0.000000000", spent):
                return
            await asyncio.sleep(0.1)
        pytest.fail(f"never settled at {spent}: {usage}")

    def kill(self) -> None:
        self.process.kill()
        self.process.wait()


type Start = Callable[..., Any]


async def launch(
    folder: Path, database: Database, upstream: Upstream, workspace: str, extra: dict[str, str]
) -> Gateway:
    pool = folder / "pool.json"
    pool.write_text(json.dumps(POOL))
    port = free_port()
    key = KEY if workspace == "shared" else f"{KEY}-{workspace}"  # a key has one workspace
    env = {
        **os.environ,
        "HEIMDALL_DATABASE_URL": database.url,
        "HEIMDALL_API_KEY": key,
        "OPENROUTER_API_KEY": "stand-in",
        "HEIMDALL_WORKSPACE_ID": workspace,
        "HEIMDALL_CAP_USD": "1",
        "HEIMDALL_OFFER_INTERVAL_S": "0",
        "HEIMDALL_POOL_FILE": str(pool),
        "HEIMDALL_PROVIDER_URL": upstream.url,
        "HEIMDALL_PROVIDER_TIMEOUT_S": "40",
        "HEIMDALL_PORT": str(port),
        "HEIMDALL_REQUESTS_PER_MINUTE": "100000",
        "HEIMDALL_CONCURRENT_REQUESTS": "10000",
        "HEIMDALL_OPERATOR_KEY": OPERATOR_KEY,
        "HEIMDALL_GOOGLE_CLIENT_ID": "our-client",
        "HEIMDALL_GOOGLE_CLIENT_SECRET": "stand-in",
        "HEIMDALL_PUBLIC_URL": f"http://127.0.0.1:{port}",
        "HEIMDALL_SMTP_HOST": "127.0.0.1",
        "HEIMDALL_SMTP_PORT": str(upstream.mail_port),
        "HEIMDALL_MAIL_FROM": "invites@heimdall.example",
        "HEIMDALL_OIDC_ISSUER": f"{upstream.url}/google",
        **extra,
    }
    log = (folder / f"server-{port}.log").open("wb")
    process = subprocess.Popen(
        [sys.executable, "-m", "heimdall_api"], env=env, stdout=log, stderr=log
    )
    log.close()
    client = httpx.AsyncClient(
        base_url=f"http://127.0.0.1:{port}",
        headers={"Authorization": f"Bearer {key}"},
        timeout=60,
        limits=httpx.Limits(max_connections=300),
    )
    for _ in range(300):
        if process.poll() is not None:
            pytest.fail(Path(log.name).read_text())
        try:
            await client.get("/healthz")
            return Gateway(client, process)
        except httpx.TransportError:
            await asyncio.sleep(0.1)
    pytest.fail("server did not start")


@pytest.fixture(scope="session")
async def shared_gateways() -> AsyncIterator[dict[str, Gateway]]:
    found: dict[str, Gateway] = {}
    yield found
    for gateway in found.values():
        await gateway.client.aclose()
        gateway.kill()


async def wipe(database: Database) -> None:
    (made,) = await database.rows("SELECT to_regclass('core.tasks') IS NOT NULL AS ready")
    if not made["ready"]:  # No server has set this database up yet.
        return
    await database.rows(
        "WITH a AS (DELETE FROM core.attempts),"
        " o AS (DELETE FROM core.outcomes), s AS (DELETE FROM core.sessions),"
        " r AS (DELETE FROM core.requests), t AS (DELETE FROM core.tasks)"
        " UPDATE core.workspaces SET held_nanos = 0, spent_nanos = 0,"
        " status = 'active' WHERE id = 'shared'"
    )


@pytest.fixture
async def start(
    request: pytest.FixtureRequest,
    upstream: Upstream,
    database: Database,
    shared_gateways: dict[str, Gateway],
    tmp_path: Path,
) -> AsyncIterator[Start]:
    """Start a real server. Tests wanting the usual settings share one, wiped between tests."""
    own = request.node.get_closest_marker("own_database") is not None
    workspace = f"ws-{uuid.uuid4().hex[:8]}"
    running: list[Gateway] = []
    if not own:
        await wipe(database)  # Tests that start their own server leave their rows behind.

    async def begin(
        cap: str | None = None, timeout: str | None = None, sign_up: str | None = None
    ) -> Gateway:
        chosen = {
            "HEIMDALL_CAP_USD": cap,
            "HEIMDALL_PROVIDER_TIMEOUT_S": timeout,
            "HEIMDALL_SIGN_UP_CAP_USD": sign_up,
        }
        extra = {k: v for k, v in chosen.items() if v is not None}
        if own or extra:
            gateway = await launch(tmp_path, database, upstream, workspace, extra)
            running.append(gateway)
            return gateway
        shared = shared_gateways.get("usual")
        if shared is None or shared.process.poll() is not None:
            shared = await launch(tmp_path, database, upstream, "shared", {})
            shared_gateways["usual"] = shared
        return shared

    yield begin
    for gateway in running:
        await gateway.client.aclose()
        gateway.kill()
    if not own and "usual" in shared_gateways:
        if upstream.refused:  # a resting model would change what the next test sees
            used = shared_gateways.pop("usual")
            await used.client.aclose()
            used.kill()
        await wipe(database)
