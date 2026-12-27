"""Streaming, cancelling and restarts: TL-139 to TL-147, TL-240 to TL-243, TL-257."""

import asyncio
import json
import signal
import statistics
import time
from decimal import Decimal

import httpx

from _common import (
    CHAT, PATHS, Suite, body_for, code, expect, paused_stream, pooled, pw, run, stream,
    text_stream, wait,
)

suite = Suite()


async def states(t, w):
    found = await t.sql("SELECT state FROM core.requests WHERE workspace_id = $1"
                        " ORDER BY created_at", w.id)
    return [r["state"] for r in found]


async def finished(t, w):
    await wait(lambda: all_done(t, w), 20, "requests finished")


async def all_done(t, w):
    found = await states(t, w)
    return bool(found) and "running" not in found


@suite.case("TL-139")
async def cancel_stream(t):
    w = await pw(t)
    expect(await w.owner.patch(w.url(f"/keys/{w.key_id}"), json={"limit_usd": "0.5"}), 200)
    gate = asyncio.Event()
    t.standin.script = paused_stream(gate)
    async with stream(w) as reply:
        await anext(reply.aiter_bytes())
    await wait(lambda: t.standin.abandoned, what="provider call stopped")
    await finished(t, w)
    await w.settled()
    assert await states(t, w) == ["cancelled"], await states(t, w)


async def post_and_leave(w, seconds, **extra):
    try:
        await w.server.client.post(
            PATHS["chat"], json=body_for("chat", **extra),
            headers={"Authorization": f"Bearer {w.key}"}, timeout=seconds)
    except httpx.TimeoutException:
        return
    raise AssertionError("the reply came before we left")


@suite.case("TL-140")
async def cancel_plain(t):
    w = await pw(t)
    t.standin.delay = 2
    await post_and_leave(w, 0.5)
    await finished(t, w)
    usage = await w.settled()
    assert Decimal(usage["spent"]) > 0, usage


suite.skip("TL-140b", "leaving before anything is sent needs a hook inside the server")


@suite.case("TL-141")
async def provider_cuts(t):
    w = await pw(t)
    events = text_stream("chat")
    t.standin.script = lambda *_: [*events[:2], "cut"]
    async with stream(w) as reply:
        body = (await reply.aread()).decode()
    assert "PROVIDER_FAILED" in body and "[DONE]" not in body, body[-400:]
    assert len(t.standin.calls) == 1


@suite.case("TL-142", 90)
async def provider_silent(t):
    server = await t.start(pool_file=True, HEIMDALL_PROVIDER_TIMEOUT_S="3",
                           HEIMDALL_PROVIDER_IDLE_S="2")
    w = await t.workspace(server)
    t.standin.delay = 30
    started = time.monotonic()
    reply = await w.chat()
    assert reply.status_code == 502 and time.monotonic() - started < 15, reply.text
    t.standin.delay = 0
    w = await t.workspace(server)
    t.standin.script = paused_stream(asyncio.Event())
    async with stream(w) as reply:
        body = (await reply.aread()).decode()
    assert "error" in body and "[DONE]" not in body, body[-400:]
    await finished(t, w)
    usage = await w.usage()
    assert Decimal(usage["held"]) == 0 and Decimal(usage["spent"]) > 0, usage


@suite.case("TL-143", 90)
async def graceful(t):
    server = await t.start(pool_file=True)
    w = await t.workspace(server)
    t.standin.delay = 3
    running = asyncio.create_task(w.chat())
    await wait(lambda: t.standin.calls)
    server.process.send_signal(signal.SIGTERM)
    expect(await running, 200)
    await wait(lambda: server.process.poll() is not None, 30, "server exit")
    assert await states(t, w) == ["succeeded"]


@suite.case("TL-144", 120)
async def hard_kill(t):
    env = {"HEIMDALL_PROVIDER_TIMEOUT_S": "1"}
    server = await t.start(pool_file=True, **env)
    w = await t.workspace(server)
    expect(await w.chat("auto", headers={"Heimdall-Session": "kept"}), 200)
    spent = Decimal((await w.settled())["spent"])
    gate = asyncio.Event()
    t.standin.script = paused_stream(gate)

    async def held():
        async with stream(w) as reply:
            await reply.aread()

    running = asyncio.create_task(held())
    await wait(lambda: len(t.standin.calls) == 2)
    await server.stop(signal.SIGKILL)
    await asyncio.gather(running, return_exceptions=True)
    w.server = await t.start(pool_file=True, **env)

    async def recovered():
        usage = await w.usage()
        return Decimal(usage["held"]) == 0 and Decimal(usage["spent"]) > spent

    await wait(recovered, 90, "the hold counted as spent")
    assert "running" not in await states(t, w)
    sessions = await t.sql("SELECT 1 FROM core.sessions WHERE workspace_id = $1", w.id)
    assert sessions, "the committed conversation was lost"


@suite.case("TL-145", 90)
async def state_after_restart(t):
    server = await t.start(pool_file=True)
    w = await t.workspace(server)
    first = expect(await w.chat("auto", headers={"Heimdall-Session": "s"}), 200)
    op = {"Authorization": "Bearer system-test-operator-key-00000001"}
    other = await t.workspace(server)
    expect(await server.client.patch(f"/v1/operator/workspaces/{other.id}",
                                     json={"status": "suspended"}, headers=op), 204)
    await server.stop(signal.SIGTERM)
    w.server = other.server = await t.start(pool_file=True)
    again = expect(await w.chat("auto", headers={"Heimdall-Session": "s"}), 200)
    assert again.headers["heimdall-model"] == first.headers["heimdall-model"]
    expect(await other.chat(), 403, "WORKSPACE_SUSPENDED")


suite.skip("TL-145b", "refused model and plan limit across restart: see connection cases")


@suite.case("TL-146", 90)
async def workers(t):
    for bad in ("0", "65"):
        await t.refuses_to_start(HEIMDALL_WORKERS=bad)
    server = await t.start(pool_file=True, HEIMDALL_WORKERS="4")
    w = await t.workspace(server)
    key = await w.new_key(requests_per_minute=5)
    replies = await asyncio.gather(*(w.chat(key=key["key"]) for _ in range(20)))
    assert sum(r.status_code == 200 for r in replies) == 5, [r.status_code for r in replies]
    w = await t.workspace(server, cap="0.01")
    await asyncio.gather(*(w.chat() for _ in range(40)))
    usage = await w.settled()
    assert Decimal(usage["spent"]) <= Decimal("0.01"), usage


BAD = [
    ("HEIMDALL_API_KEY", "short"), ("HEIMDALL_CAP_USD", "lots"), ("HEIMDALL_PORT", "x"),
    ("HEIMDALL_DATABASE_URL", "mysql://x"), ("HEIMDALL_WORKERS", "many"),
    ("HEIMDALL_OPERATOR_KEY", "system-test-server-key-000000000001"),
    ("HEIMDALL_CONNECTION_SECRET", "short"), ("HEIMDALL_PROVIDER_URL", "http://example.com"),
    ("HEIMDALL_OFFER_INTERVAL_S", "30"),
]


@suite.case("TL-147", 90)
async def bad_settings(t):
    for name, value in BAD:
        said = await t.refuses_to_start(**{name: value})
        group = "cap, limits, timeouts and port" if name in ("HEIMDALL_CAP_USD", "HEIMDALL_PORT") else ""
        assert name in said or (group and group in said), f"{name}: {said[-300:]}"
        assert "system-test-" not in said and "stand-in@" not in said, f"{name}: secret shown"


@suite.case("TL-240")
async def leave_while_opening(t):
    w = await pw(t)
    t.standin.delay = 3
    await post_and_leave(w, 0.5, stream=True)
    await finished(t, w)
    usage = await w.settled()
    assert Decimal(usage["spent"]) > 0 and await states(t, w) == ["cancelled"], usage


@suite.case("TL-241", 60)
async def leave_at_the_end(t):
    w = await pw(t)
    for _ in range(30):
        async with stream(w) as reply:
            async for part in reply.aiter_bytes():
                if b"[DONE]" in part or b'"usage"' in part:
                    break
    await finished(t, w)
    await w.settled()
    attempts = await t.sql("SELECT count(*) AS n, count(DISTINCT request_id) AS d"
                           " FROM core.attempts WHERE workspace_id = $1", w.id)
    assert attempts[0]["n"] == attempts[0]["d"] == 30, attempts
    assert set(await states(t, w)) <= {"succeeded", "cancelled"}


@suite.case("TL-242", 90)
async def stops_reading(t):
    server = await t.start(pool_file=True, HEIMDALL_PROVIDER_TIMEOUT_S="15")
    w = await t.workspace(server)
    events = text_stream("chat")
    big = events[1].replace(b"hello", b"x" * 100_000)
    t.standin.script = lambda _, body: (
        [*events[:1], *[big] * 200, *events[2:]]
        if "blocked" in json.dumps(body) else events)

    async def timed():
        began = time.monotonic()
        expect(await w.chat(), 200)
        return time.monotonic() - began

    async with stream(w, messages=[{"role": "user", "content": "blocked"}]) as reply:
        assert reply.status_code == 200
        took = [await timed() for _ in range(40)]
        await asyncio.sleep(17)
    await w.settled()
    print(f"# TL-242 median {statistics.median(took):.3f} s max {max(took):.3f} s")
    assert max(took) < 3, took


@suite.case("TL-243", 90)
async def broken_success(t):
    w = await pw(t)
    replies = {
        "truncated": b'{"id": "gen-1", "choices": [',
        "compressed": (b"not gzip at all", {"content-encoding": "gzip"}),
        "huge": b'{"x": "' + b"a" * (65 * 1024 * 1024) + b'"}',
    }
    for name, found in replies.items():
        data, headers = found if isinstance(found, tuple) else (found, {})
        t.standin.calls.clear()
        t.standin.refuse = lambda r, d=data, h=headers: (200, d, h)
        reply = await w.chat()
        assert reply.status_code == 502, f"{name}: {reply.status_code} {reply.text[:200]}"
        assert len(t.standin.calls) == 1, f"{name} was retried"
    usage = await w.settled()
    assert Decimal(usage["spent"]) > 0, usage


suite.skip("TL-257", "needs more than 600 s of sending")

run(suite)
