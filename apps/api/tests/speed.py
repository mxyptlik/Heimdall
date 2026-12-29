"""How much time Heimdall itself adds. The models are a stand-in that answers at once.

    python -m pytest -q -s tests/speed.py

It needs TEST_DATABASE_URL and spends nothing. SPEED_PROFILE=folder also saves cProfile files.
Times depend on the computer; database trips and processor time for each request hardly do.
"""

import asyncio
import json
import os
import subprocess
import time
import uuid
from pathlib import Path
from typing import Any

import httpx
import pytest

from .conftest import OPERATOR_KEY, Database, Google, Upstream, launch
from .test_step2 import text_stream
from .test_step4 import address, try_sign_in

REQUESTS = int(os.environ.get("SPEED_REQUESTS", "200"))
PROFILE = os.environ.get("SPEED_PROFILE")
OPERATOR = {"Authorization": f"Bearer {OPERATOR_KEY}"}
SHAPE = {
    "type": "object",
    "properties": {
        name: {"type": "string", "description": "What this argument is for. " * 4}
        for name in ("path", "text", "start", "end")
    },
}


def body(turns: int, tools: int, text: int) -> dict[str, Any]:
    """A conversation as an agent sends it: long, with tools, and new only at its end."""
    said: list[dict[str, Any]] = [{"role": "system", "content": "You are an agent. " * (text // 9)}]
    said.append({"role": "user", "content": f"start {uuid.uuid4()}"})
    for n in range(turns):
        call = {"name": "tool0", "arguments": json.dumps({"path": f"src/{n}.py"})}
        made = [{"id": f"c{n}", "type": "function", "function": call}]
        said.append({"role": "assistant", "content": None, "tool_calls": made})
        said.append({"role": "tool", "tool_call_id": f"c{n}", "content": "x = 1\n" * (text // 6)})
        said.append({"role": "assistant", "content": f"Done with {n}."})
        said.append({"role": "user", "content": f"next {n} {uuid.uuid4()}"})
    offered = [
        {
            "type": "function",
            "function": {"name": f"tool{n}", "description": "Does it. " * 20, "parameters": SHAPE},
        }
        for n in range(tools)
    ]
    made_body = {"model": "auto", "stream": True, "max_tokens": 1000, "messages": said}
    return {**made_body, "tools": offered} if offered else made_body


@pytest.mark.own_database
async def test_speed(
    tmp_path: Path,
    database: Database,
    upstream: Upstream,
    google: Google,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    real = subprocess.Popen

    def ours(args: list[str], **kwargs: Any) -> subprocess.Popen[bytes]:
        return real([args[0], str(Path(__file__).with_name("speed_server.py"))], **kwargs)

    monkeypatch.setattr(subprocess, "Popen", ours)
    upstream.script = lambda path, request: text_stream("chat")
    extra = {"HEIMDALL_POOL_FILE": "", "HEIMDALL_CAP_USD": "1000"}
    gateway = await launch(tmp_path, database, upstream, "speed", extra)
    monkeypatch.undo()
    site = str(gateway.client.base_url).rstrip("/")
    await gateway.client.aclose()
    limits = httpx.Limits(max_connections=100, keepalive_expiry=1)
    client = httpx.AsyncClient(base_url=site, timeout=120, limits=limits)
    try:
        keys = []
        for n in range(8):
            email = address(f"speed{n}")
            wanted = {"name": f"Speed {n}", "owner_email": email, "cap_usd": "1000"}
            made = await client.post("/v1/operator/workspaces", json=wanted, headers=OPERATOR)
            async with httpx.AsyncClient(base_url=site, headers={"Origin": site}) as owner:
                await try_sign_in(google, owner, email)
                where = f"/v1/workspaces/{made.json()['id']}/keys"
                keys.append((await owner.post(where, json={"name": "a"})).json()["key"])

        async def used(**params: str) -> dict[str, float]:
            found: dict[str, float] = (await client.get("/speed", params=params)).json()
            return found

        async def run(name: str, sent: bytes, count: int, at_once: int, teams: int) -> None:
            took: list[float] = []
            left = iter(range(count))

            async def one() -> None:
                for n in left:
                    headers = {"Authorization": f"Bearer {keys[n % teams]}"}
                    begun = time.perf_counter()
                    reply = await client.post("/v1/chat/completions", content=sent, headers=headers)
                    took.append(time.perf_counter() - begun)
                    assert reply.status_code == 200, reply.text

            await one_warm(sent)
            before = await used(**({"start": "1"} if PROFILE else {}))
            begun = time.perf_counter()
            await asyncio.gather(*(one() for _ in range(at_once)))
            whole = time.perf_counter() - begun
            save = {"save": str(Path(PROFILE) / f"{name}.prof")} if PROFILE else {}
            after = await used(**save)
            took.sort()
            print(
                f"{name:<22}{count / whole:8.1f}/s"
                f"  half {took[len(took) // 2] * 1000:7.1f} ms"
                f"  95% {took[int(len(took) * 0.95)] * 1000:7.1f} ms"
                f"  cpu {(after['cpu'] - before['cpu']) / count * 1000:6.2f} ms"
                f"  trips {(after['trips'] - before['trips']) / count:5.1f}"
            )

        async def one_warm(sent: bytes) -> None:
            for key in keys:
                headers = {"Authorization": f"Bearer {key}"}
                await client.post("/v1/chat/completions", content=sent, headers=headers)

        small = json.dumps(body(0, 0, 90)).encode()
        large = json.dumps(body(40, 30, 4000)).encode()
        print(f"\nsmall request {len(small) // 1024} KB, large request {len(large) // 1024} KB")
        await run("small-one-by-one", small, REQUESTS, 1, 1)
        await run("small-16-one-team", small, REQUESTS * 2, 16, 1)
        await run("small-16-eight-teams", small, REQUESTS * 2, 16, 8)
        await run("large-one-by-one", large, REQUESTS // 4, 1, 1)
        await run("large-16-eight-teams", large, REQUESTS // 2, 16, 8)
    finally:
        await client.aclose()
        gateway.kill()
