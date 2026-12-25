"""Build step 1: the cap holds, one key makes one call, and no ledger means no call."""

import asyncio
from typing import Any

import httpx
import pytest

from .conftest import CHAT, HOLD, HOLD_NANOS, SENT, Database, Start, Upstream


async def test_200_at_once_never_pass_the_cap(start: Start, upstream: Upstream) -> None:
    upstream.delay, upstream.cost = 1.5, HOLD
    gateway = await start(cap=f"0.{HOLD_NANOS * 10:09d}")  # exactly ten worst-case calls
    replies = await asyncio.gather(*(gateway.chat() for _ in range(200)))
    others = {r.text for r in replies if r.status_code not in (200, 402)}
    codes = [r.status_code for r in replies]
    assert (codes.count(200), codes.count(402)) == (10, 190), others
    assert len(upstream.calls) == 10
    usage = await gateway.usage()
    assert usage["spent"] == usage["cap"] == f"0.{HOLD_NANOS * 10:09d}"
    assert (usage["held"], usage["remaining"]) == ("0.000000000", "0.000000000")


async def test_spend_accumulates_and_survives_a_restart(start: Start, upstream: Upstream) -> None:
    upstream.cost = "0.001"
    gateway = await start(cap="0.006")
    assert [(await gateway.chat()).status_code for _ in range(3)] == [200, 200, 402]
    gateway.kill()
    again = await start(cap="0.006")
    assert (await again.usage())["spent"] == "0.002000000"
    assert (await again.chat()).status_code == 402
    assert len(upstream.calls) == 2


async def test_same_key_at_once_makes_one_call(start: Start, upstream: Upstream) -> None:
    upstream.delay = 1
    gateway = await start()
    replies = await asyncio.gather(*(gateway.chat("k1") for _ in range(20)))
    codes = [r.status_code for r in replies]
    assert (codes.count(200), codes.count(409)) == (1, 19)
    assert len(upstream.calls) == 1
    first = next(r for r in replies if r.status_code == 200)
    replay = await gateway.chat("k1")
    assert replay.headers["idempotency-replayed"] == "true"
    assert replay.content == first.content
    assert replay.headers["heimdall-request-id"] == first.headers["heimdall-request-id"]
    other = await gateway.chat("k1", {**CHAT, "max_tokens": 5})
    assert (other.status_code, other.json()["error"]["code"]) == (422, "IDEMPOTENCY_KEY_REUSED")
    assert len(upstream.calls) == 1
    assert (await gateway.usage())["spent"] == "0.000100000"


@pytest.mark.own_database
async def test_no_database_means_no_call(
    start: Start, upstream: Upstream, database: Database
) -> None:
    gateway = await start()
    assert (await gateway.chat()).status_code == 200
    await database.cut()
    refused = await gateway.chat()
    assert (refused.status_code, refused.json()["error"]["code"]) == (503, "LEDGER_UNAVAILABLE")
    assert len(upstream.calls) == 1
    await database.restore()
    assert (await gateway.chat()).status_code == 200


@pytest.mark.own_database
async def test_database_lost_mid_call_keeps_the_hold(
    start: Start, upstream: Upstream, database: Database
) -> None:
    upstream.delay = 1.5
    gateway = await start()
    call = asyncio.create_task(gateway.chat("k"))
    while not upstream.calls:
        await asyncio.sleep(0.02)
    await database.cut()
    assert (await call).status_code == 200  # the customer still gets the answer paid for
    await database.restore()
    usage = await gateway.usage()
    assert (usage["held"], usage["spent"]) == (HOLD, "0.000000000")
    assert (await gateway.chat("k")).status_code == 409
    assert len(upstream.calls) == 1


@pytest.mark.own_database
async def test_crash_mid_call_counts_as_spent(
    start: Start, upstream: Upstream, database: Database
) -> None:
    upstream.delay = 3
    gateway = await start()
    call = asyncio.create_task(gateway.chat("k"))
    while not upstream.calls:
        await asyncio.sleep(0.02)
    gateway.kill()
    with pytest.raises(httpx.TransportError):
        await call
    await database.rows("UPDATE core.attempts SET lease_expires_at = now()")
    again = await start()
    for _ in range(50):
        if (await again.usage())["held"] == "0.000000000":
            break
        await asyncio.sleep(0.1)
    assert (await again.usage())["spent"] == HOLD
    retry = await again.chat("k")
    error = retry.json()["error"]
    assert (error["code"], error["billed"]) == ("OUTCOME_UNKNOWN", "maybe")
    assert len(upstream.calls) == 1


async def test_client_leaving_does_not_lose_the_cost(start: Start, upstream: Upstream) -> None:
    upstream.delay = 1
    gateway = await start()
    with pytest.raises(httpx.ReadTimeout):
        await gateway.client.post("/v1/chat/completions", json=CHAT, timeout=0.4)
    await asyncio.sleep(1.5)
    usage = await gateway.usage()
    assert (usage["held"], usage["spent"]) == ("0.000000000", "0.000100000")


# What OpenRouter really sent on 2026-12-24.
NO_HOST = (
    b'{"error":{"message":"No endpoints found matching your data policy (Free model training).'
    b' Configure: https://openrouter.ai/settings/privacy","code":404}}'
)


@pytest.mark.parametrize(
    ("change", "status", "code", "billed", "spent"),
    [
        ({"status": 429}, 429, "PROVIDER_BUSY", "no", "0.000000000"),
        ({"status": 402}, 502, "PROVIDER_REFUSED", "no", "0.000000000"),
        ({"status": 404}, 502, "PROVIDER_REFUSED", "no", "0.000000000"),
        ({"status": 404, "raw": NO_HOST}, 403, "NO_PRIVATE_HOST", "no", "0.000000000"),
        ({"status": 500}, 502, "PROVIDER_FAILED", "maybe", HOLD),
        ({"raw": b"not json"}, 502, "PROVIDER_FAILED", "maybe", HOLD),
        ({"raw": b'{"error": {"code": 502}}'}, 502, "PROVIDER_FAILED", "maybe", HOLD),
        ({"delay": 4}, 502, "PROVIDER_FAILED", "maybe", HOLD),
    ],
)
async def test_provider_failures(
    start: Start,
    upstream: Upstream,
    change: dict[str, Any],
    status: int,
    code: str,
    billed: str,
    spent: str,
) -> None:
    for name, value in change.items():
        setattr(upstream, name, value)
    gateway = await (start(timeout="2") if "delay" in change else start())
    reply = await gateway.chat("k")
    error = reply.json()["error"]
    assert (reply.status_code, error["code"], error["billed"]) == (status, code, billed)
    usage = await gateway.usage()
    assert (usage["held"], usage["spent"]) == ("0.000000000", spent)
    upstream.status, upstream.raw, upstream.delay = 200, None, 0
    # A free failure can be retried with the same key; a possibly billed one cannot.
    assert (await gateway.chat("k")).status_code == (200 if billed == "no" else 409)


async def test_unknown_cost_counts_the_whole_hold(start: Start, upstream: Upstream) -> None:
    upstream.raw = (
        b'{"id":"gen-1","object":"chat.completion","model":"test/model",'
        b'"choices":[{"index":0,"message":{"role":"assistant","content":"hi"},'
        b'"finish_reason":"stop"}]}'
    )
    gateway = await start()
    assert (await gateway.chat("k")).status_code == 200
    assert (await gateway.usage())["spent"] == HOLD
    assert (await gateway.chat("k")).headers["idempotency-replayed"] == "true"


async def test_what_is_sent_and_recorded(
    start: Start, upstream: Upstream, database: Database
) -> None:
    gateway = await start()
    assert (await gateway.chat()).status_code == 200
    assert upstream.bodies == [SENT.encode()]
    await gateway.chat(body={**CHAT, "max_tokens": 16})
    assert upstream.calls[1]["max_tokens"] == 16
    attempt, _ = await database.rows("SELECT * FROM core.attempts")
    assert attempt["cost_nanos"] == 100_000
    assert attempt["served_model"] == "test/model-20261201"
    assert (attempt["input_tokens"], attempt["output_tokens"]) == (9, 3)
    request, _ = await database.rows("SELECT response FROM core.requests")
    assert request["response"] is None  # answers are kept only for keyed requests


async def test_bad_requests_reach_nobody(start: Start, upstream: Upstream) -> None:
    gateway = await start()
    for body, status in [
        ({**CHAT, "stream": "yes"}, 400),
        ({**CHAT, "plugins": [{"id": "web"}]}, 400),
        ({**CHAT, "max_tokens": 0}, 400),
        ({**CHAT, "messages": [{"role": "user", "content": "\ud800"}]}, 400),
        ({**CHAT, "model": "other"}, 404),
        ({**CHAT, "messages": [{"role": "user", "content": "x" * 33_600_000}]}, 413),
    ]:
        assert (await gateway.chat(body=body)).status_code == status
    for value in ("", "Bearer wrong", "Bearer \xe9"):
        headers = {"Authorization": value.encode("latin-1")}
        for path in ("/v1/chat/completions", "/v1/usage"):
            call = gateway.client.post if "chat" in path else gateway.client.get
            assert (await call(path, headers=headers)).status_code == 401
    assert upstream.calls == []
