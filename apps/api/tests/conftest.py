"""Tests run the real server process against real PostgreSQL.

Only the provider is a stand-in: a local HTTP server answering in OpenRouter's shape.
"""

import asyncio
import json
import os
import socket
import subprocess
import sys
import uuid
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit

import asyncpg
import httpx
import pytest
import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import Response

KEY = "test-key-that-is-long-enough-0001"
MODEL = "test/model"
# "hi" is 2 bytes, plus 64 per message and 512 per request: 578 tokens at $1 per million,
# and 1000 output tokens at $2 per million.
HOLD = "0.002578000"
CHAT: dict[str, Any] = {
    "model": MODEL,
    "max_tokens": 1000,
    "messages": [{"role": "user", "content": "hi"}],
}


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
    calls: list[dict[str, Any]] = field(default_factory=list)
    running: int = 0
    peak: int = 0

    def answer(self) -> bytes:
        if self.raw is not None:
            return self.raw
        usage: dict[str, Any] = {"prompt_tokens": 9, "completion_tokens": 3, "total_tokens": 12}
        body = {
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
            "usage": usage,
        }
        text = json.dumps(body)
        if self.cost is not None:
            text = text.replace('"total_tokens": 12', f'"total_tokens": 12, "cost": {self.cost}')
        return text.encode()


@pytest.fixture
async def upstream() -> AsyncIterator[Upstream]:
    state = Upstream()
    app = FastAPI()

    @app.post("/chat/completions")
    async def complete(request: Request) -> Response:
        state.calls.append(await request.json())
        state.running += 1
        state.peak = max(state.peak, state.running)
        try:
            await asyncio.sleep(state.delay)
        finally:
            state.running -= 1
        return Response(state.answer(), state.status, media_type="application/json")

    port = free_port()
    server = uvicorn.Server(uvicorn.Config(app, port=port, log_level="error", lifespan="off"))
    task = asyncio.create_task(server.serve())
    while not server.started:
        await asyncio.sleep(0.02)
    state.url = f"http://127.0.0.1:{port}"
    yield state
    server.should_exit = True
    server.force_exit = True
    await task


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


@pytest.fixture
async def database() -> AsyncIterator[Database]:
    base = os.environ.get("TEST_DATABASE_URL")
    if not base:
        pytest.fail("TEST_DATABASE_URL is required; these tests never skip")
    admin = await asyncpg.connect(base)
    name = f"heimdall_api_test_{uuid.uuid4().hex[:12]}"
    await admin.execute(f'CREATE DATABASE "{name}"')
    yield Database(name, urlunsplit(urlsplit(base)._replace(path=f"/{name}")), admin)
    await admin.execute(f'DROP DATABASE "{name}" WITH (FORCE)')
    await admin.close()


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

    def kill(self) -> None:
        self.process.kill()
        self.process.wait()


type Start = Callable[..., Any]


@pytest.fixture
async def start(upstream: Upstream, database: Database, tmp_path: Path) -> AsyncIterator[Start]:
    models = tmp_path / "models.json"
    model = {
        "id": MODEL,
        "input_usd_per_million": "1",
        "output_usd_per_million": "2",
        "context_tokens": 100_000,
        "max_output_tokens": 8000,
    }
    models.write_text(json.dumps({"models": [model]}))
    running: list[Gateway] = []

    async def launch(cap: str = "1", timeout: str = "20", **extra: str) -> Gateway:
        port = free_port()
        env = {
            **os.environ,
            "HEIMDALL_DATABASE_URL": database.url,
            "HEIMDALL_API_KEY": KEY,
            "OPENROUTER_API_KEY": "stand-in",
            "HEIMDALL_WORKSPACE_ID": "ws",
            "HEIMDALL_CAP_USD": cap,
            "HEIMDALL_MODELS_FILE": str(models),
            "HEIMDALL_PROVIDER_URL": upstream.url,
            "HEIMDALL_PROVIDER_TIMEOUT_S": timeout,
            "HEIMDALL_PORT": str(port),
            **extra,
        }
        log = (tmp_path / f"server-{port}.log").open("wb")
        process = subprocess.Popen(
            [sys.executable, "-m", "heimdall_api"], env=env, stdout=log, stderr=log
        )
        log.close()
        client = httpx.AsyncClient(
            base_url=f"http://127.0.0.1:{port}",
            headers={"Authorization": f"Bearer {KEY}"},
            timeout=60,
            limits=httpx.Limits(max_connections=300),
        )
        gateway = Gateway(client, process)
        running.append(gateway)
        for _ in range(300):
            if process.poll() is not None:
                pytest.fail(Path(log.name).read_text())
            try:
                await client.get("/healthz")
                return gateway
            except httpx.TransportError:
                await asyncio.sleep(0.1)
        pytest.fail("server did not start")

    yield launch
    for gateway in running:
        await gateway.client.aclose()
        gateway.kill()
