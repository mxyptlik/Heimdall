"""Build step 3: rules, the task table, staying on one model, and receipts.

Each routing fault found in the 2026-12-22 review has a test here.
"""

import asyncio
import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from heimdall_api.errors import ApiError
from heimdall_api.formats import Turns
from heimdall_api.pool import Pool, load_pool
from heimdall_api.routing import AUTO, Ask, Pin, Router

from .conftest import MODEL, POOL, Database, Gateway, Start, Upstream
from .test_step2 import FORMATS, ask, text_stream

Json = dict[str, Any]
CHEAP, PLAIN, STRONG = "test/cheap", "test/plain", "test/strong"
CLASSIFY = {"Heimdall-Task": "classify"}
HIGH_RISK = {"Heimdall-Risk": "high"}


# --- The rules on their own ---------------------------------------------------------------


@pytest.fixture
def pool(tmp_path: Path) -> Pool:
    file = tmp_path / "pool.json"
    file.write_text(json.dumps(POOL))
    return load_pool(file)


def asking(**changes: Any) -> Ask:
    turns = {
        "first_user_text": "hi",
        "assistant_turns": 0,
        "tool_results": 0,
        "tool_errors": 0,
        "tool_result_last": False,
        "tools": 0,
        "json_schema": False,
    }
    shape = {k: changes.pop(k) for k in list(changes) if k in turns}
    base: Json = {
        "model": AUTO,
        "task": None,
        "high_risk": False,
        "input_bytes": 400,
        "output_limit": None,
    }
    return Ask(**{**base, **changes}, turns=Turns(**{**turns, **shape}))


def picked(pool: Pool, asked: Ask, pin: Pin | None = None) -> tuple[str, str, str]:
    found = Router(pool).decide(asked, pin)
    return found.choice.model, found.reason, found.session


def test_even_a_tiny_saving_picks_the_cheaper_good_enough_model(pool: Pool) -> None:
    # The old gateway needed a $0.05 saving, so small jobs stayed on dear models.
    assert picked(pool, asking(task="classify")) == (PLAIN, "cheapest_good_enough", "new")


def test_unknown_work_goes_to_the_safe_default(pool: Pool) -> None:
    assert picked(pool, asking()) == (MODEL, "no_task_given", "new")
    assert picked(pool, asking(task="poetry")) == (MODEL, "unknown_task", "new")


@pytest.mark.parametrize("size", [400, 40_000, 200_000])
def test_high_risk_never_uses_a_cheap_model_at_any_length(pool: Pool, size: int) -> None:
    # The old gateway forgot about risk beyond about 8,000 tokens.
    asked = asking(task="classify", high_risk=True, input_bytes=size)
    decision = Router(pool).decide(asked, None)
    assert (decision.choice.model, decision.choice.effort) == (MODEL, "high")
    assert {c.model for c in decision.backups} <= {MODEL, STRONG}


def test_models_that_cannot_do_the_job_are_excluded(pool: Pool) -> None:
    for need in ({"tools": 1}, {"json_schema": True}, {"input_bytes": 100_000}):
        decision = Router(pool).decide(asking(task="classify", **need), None)
        assert decision.choice.model == CHEAP
        excluded = {c["model"]: c["excluded"] for c in decision.record["considered"]}
        assert excluded[PLAIN] is not None and excluded[CHEAP] is None


def test_nothing_suitable_is_an_error_not_a_free_for_all(pool: Pool) -> None:
    for asked in (asking(input_bytes=4_000_000), asking(output_limit=9000, task="classify")):
        with pytest.raises(ApiError) as caught:
            Router(pool).decide(asked, None)
        assert caught.value.code == "NO_SUITABLE_MODEL"


def test_a_conversation_stays_put(pool: Pool) -> None:
    pin = Pin(CHEAP, "low", "classify", 60)
    later = {"assistant_turns": 1}
    assert picked(pool, asking(**later), pin) == (CHEAP, "same_conversation", "stayed")
    assert picked(pool, asking(task="classify", **later), pin)[2] == "stayed"
    # A first message is a new conversation, whatever was remembered.
    assert picked(pool, asking(), pin) == (MODEL, "no_task_given", "new")


def test_never_moves_between_a_tool_call_and_its_result(pool: Pool) -> None:
    pin = Pin(CHEAP, "low", "classify", 9999)
    asked = asking(assistant_turns=1, tool_result_last=True, high_risk=True, tools=1)
    router = Router(pool)
    router.rest(CHEAP)
    decision = router.decide(asked, pin)
    assert (decision.choice.model, decision.session) == (CHEAP, "locked")
    assert decision.backups == ()


def test_moves_at_a_boundary_and_says_so(pool: Pool) -> None:
    pin = Pin(CHEAP, "low", "classify", 60)
    later = {"assistant_turns": 1}
    assert picked(pool, asking(high_risk=True, **later), pin) == (MODEL, "high_risk", "switched")
    assert picked(pool, asking(task="poetry", **later), pin) == (MODEL, "task_changed", "switched")
    long = asking(input_bytes=500_000, **later)
    with pytest.raises(ApiError):
        picked(pool, long, pin)
    assert picked(
        pool, asking(input_bytes=100_000, tools=1, **later), Pin(PLAIN, None, None, 1)
    ) == (
        MODEL,
        "no_tools",
        "switched",
    )


def test_a_switch_must_repay_the_lost_cache(pool: Pool) -> None:
    asked = asking(assistant_turns=1, task="classify", input_bytes=40_000, output_limit=1)
    # The other model's list price is half, but this one has the conversation cached at a tenth.
    assert picked(pool, asked, Pin(CHEAP, "low", None, 60))[::2] == (CHEAP, "stayed")
    # Once the cache has expired the saving is real, so it moves.
    expired = Pin(CHEAP, "low", "classify", 4000)
    assert picked(pool, asked, expired) == (PLAIN, "cache_expired", "switched")


def test_a_resting_model_is_avoided_then_used_again(pool: Pool) -> None:
    now = [0.0]
    router = Router(pool, clock=lambda: now[0])
    router.rest(MODEL)
    assert router.decide(asking(), None).choice.model == STRONG  # unknown work: only the best
    router.rest(STRONG)
    with pytest.raises(ApiError) as caught:
        router.decide(asking(), None)
    assert caught.value.code == "MODELS_UNAVAILABLE"
    now[0] = 31
    assert router.decide(asking(), None).choice.model == MODEL


def test_the_shipped_pool_routes_sensibly() -> None:
    router = Router(load_pool())
    assert router.decide(asking(), None).choice.model == "openai/gpt-6.2-sol"
    simple = router.decide(asking(task="classify"), None).choice.model
    assert simple in ("anthropic/claude-haiku-5.5", "deepseek/deepseek-v4.1-flash")
    # Above 100,000 tokens one of them costs five times more, and routing notices.
    long = router.decide(asking(task="classify", input_bytes=600_000), None).choice.model
    assert long == "deepseek/deepseek-v4.1-flash"


# --- Through the real server ---------------------------------------------------------------


async def send(
    gateway: Gateway, fmt: str = "chat", headers: Json | None = None, **extra: Any
) -> httpx.Response:
    path, body = ask(fmt, **{"model": AUTO, "stream": False, **extra})
    return await gateway.client.post(path, json=body, headers=headers or {})


async def receipt(gateway: Gateway, reply: httpx.Response) -> Json:
    found = await gateway.client.get(f"/v1/requests/{reply.headers['heimdall-request-id']}")
    assert found.status_code == 200, found.text
    data: Json = found.json()
    return data


@pytest.mark.parametrize("fmt", FORMATS)
async def test_auto_works_in_every_format_with_a_full_receipt(
    start: Start, upstream: Upstream, fmt: str
) -> None:
    upstream.script = lambda *_: text_stream(fmt)
    gateway = await start()
    tools: Json = {
        "chat": {"type": "function", "function": {"name": "read", "parameters": {}}},
        "messages": {"name": "read", "input_schema": {"type": "object"}},
        "responses": {"type": "function", "name": "read", "parameters": {}},
    }
    reply = await send(gateway, fmt, CLASSIFY, tools=[tools[fmt]] * 3, stream=True)
    assert reply.status_code == 200, reply.text
    sent = upstream.calls[0]
    assert sent["model"] == CHEAP
    assert sent["tools"] == [tools[fmt]] * 3  # the old gateway threw tools away
    effort = sent["output_config"] if fmt == "messages" else sent["reasoning"]
    assert effort == {"effort": "low"}
    assert (reply.headers["heimdall-model"], reply.headers["heimdall-reason"]) == (
        CHEAP,
        "cheapest_good_enough",
    )
    shown = await receipt(gateway, reply)
    decision = shown["decision"]
    assert (shown["requested_model"], shown["api"], shown["state"]) == (AUTO, fmt, "succeeded")
    assert (decision["model"], decision["effort"], decision["task"]) == (CHEAP, "low", "classify")
    assert (decision["evidence"], decision["pool"]) == ("estimate", "test-pool")
    assert (decision["selection_probability"], decision["data_collection"]) == (1, "allow")
    assert decision["features"]["tools"] == 3
    why = {c["model"]: c["excluded"] for c in decision["considered"]}
    assert why == {CHEAP: None, PLAIN: "no_tools", MODEL: None}
    (attempt,) = shown["attempts"]
    assert shown["cost"] == attempt["cost"] == "0.000100000"
    assert attempt["held"] == decision["held"]


async def test_receipts_exist_for_named_and_failed_requests(
    start: Start, upstream: Upstream
) -> None:
    gateway = await start()
    named = await receipt(gateway, await send(gateway, model=STRONG))
    assert named["decision"]["reason"] == "named_by_caller"
    assert named["decision"]["effort_set_by"] == "provider"
    assert "reasoning" not in upstream.calls[0]
    assert (await gateway.client.get("/v1/requests/not-an-id")).status_code == 400
    missing = await gateway.client.get("/v1/requests/00000000-0000-0000-0000-000000000000")
    assert missing.status_code == 404
    listed = (await gateway.client.get("/v1/models")).json()["data"]
    assert [m["id"] for m in listed] == [AUTO, MODEL, STRONG, CHEAP, PLAIN]


async def test_a_named_model_is_never_swapped(start: Start, upstream: Upstream) -> None:
    upstream.down = {CHEAP: 429}
    gateway = await start()
    for _ in range(2):  # still tried the second time: a name is a name
        reply = await send(gateway, headers=CLASSIFY, model=CHEAP)
        assert reply.status_code == 429
    assert [c["model"] for c in upstream.calls] == [CHEAP, CHEAP]


@pytest.mark.own_database
@pytest.mark.parametrize("stream", [False, True])
async def test_an_outage_uses_one_backup_and_the_receipt_shows_both(
    start: Start, upstream: Upstream, stream: bool
) -> None:
    upstream.down = {CHEAP: 429, PLAIN: 404}
    upstream.script = (lambda *_: text_stream("chat")) if stream else None
    gateway = await start()
    first = await send(gateway, headers=CLASSIFY, stream=stream)
    assert first.status_code == 429  # two models tried, never a third
    assert [c["model"] for c in upstream.calls] == [PLAIN, CHEAP]
    second = await send(gateway, headers=CLASSIFY, stream=stream)  # both are now resting
    assert (second.status_code, second.headers["heimdall-model"]) == (200, MODEL)
    upstream.down = {MODEL: 429}
    third = await send(gateway, stream=stream)
    assert (third.status_code, third.headers["heimdall-model"]) == (200, STRONG)
    shown = await receipt(gateway, third)
    assert [(a["model"], a["state"]) for a in shown["attempts"]] == [
        (MODEL, "released"),
        (STRONG, "settled"),
    ]
    assert (shown["decision"]["model"], shown["decision"]["instead_of"]) == (STRONG, MODEL)
    assert shown["decision"]["reason"] == "backup"
    assert (await gateway.usage())["held"] == "0.000000000"


async def test_a_possibly_billed_failure_is_not_sent_to_a_second_model(
    start: Start, upstream: Upstream
) -> None:
    upstream.down = {PLAIN: 500}
    gateway = await start()
    assert (await send(gateway, headers=CLASSIFY)).status_code == 502
    assert len(upstream.calls) == 1


async def test_a_conversation_keeps_its_model_and_a_new_one_does_not(
    start: Start, upstream: Upstream, database: Database
) -> None:
    gateway = await start()
    first = {"role": "user", "content": "label this"}
    answer = {"role": "assistant", "content": "ok"}
    more = {"role": "user", "content": "and this, please"}
    await send(gateway, headers=CLASSIFY, messages=[first])
    # The follow-up names no task, yet stays where the conversation began.
    follow = await send(gateway, messages=[first, answer, more])
    shown = await receipt(gateway, follow)
    assert (shown["decision"]["model"], shown["decision"]["session"]) == (PLAIN, "stayed")
    risky = await send(gateway, headers=HIGH_RISK, messages=[first, answer, more])
    shown = await receipt(gateway, risky)
    assert (shown["decision"]["model"], shown["decision"]["effort"]) == (MODEL, "high")
    assert shown["decision"]["session"] == "switched"
    # A subagent has its own first message, and so its own choice.
    other = await send(gateway, messages=[{"role": "user", "content": "different job"}])
    assert (await receipt(gateway, other))["decision"]["session"] == "new"
    models = [c["model"] for c in upstream.calls]
    assert models == [PLAIN, PLAIN, MODEL, MODEL]
    stored = await database.rows("SELECT * FROM core.sessions")
    # The first conversation is kept by its opening, and then also by its first answer.
    assert len(stored) == 3 and all(b"label" not in r["key"] for r in stored)


async def test_long_risky_work_reaches_the_strong_choice(start: Start, upstream: Upstream) -> None:
    gateway = await start()
    long = [{"role": "user", "content": "fix the login check. " * 2000}]  # about 10,000 tokens
    reply = await send(gateway, headers={**CLASSIFY, **HIGH_RISK}, messages=long)
    assert reply.headers["heimdall-model"] == MODEL
    assert upstream.calls[0]["reasoning"] == {"effort": "high"}


async def test_the_callers_effort_is_kept(start: Start, upstream: Upstream) -> None:
    gateway = await start()
    reply = await send(gateway, reasoning_effort="low")
    assert upstream.calls[0]["reasoning_effort"] == "low"
    assert "reasoning" not in upstream.calls[0]
    assert (await receipt(gateway, reply))["decision"]["effort_set_by"] == "caller"


async def test_outcomes_are_logged_for_later_learning(start: Start, upstream: Upstream) -> None:
    gateway = await start()
    reply = await send(gateway)
    path = f"/v1/requests/{reply.headers['heimdall-request-id']}/outcome"
    for result in ("failure", "success"):  # a corrected report replaces the first
        body = {"source": "tests", "result": result}
        assert (await gateway.client.post(path, json=body)).status_code == 204
    assert (await receipt(gateway, reply))["outcomes"] == [{"source": "tests", "result": "success"}]
    assert (await gateway.client.post(path, json={"source": "me"})).status_code == 400


async def test_routing_keeps_replays_and_the_cap_honest(start: Start, upstream: Upstream) -> None:
    gateway = await start(cap="0.05")
    headers = {**CLASSIFY, "Idempotency-Key": "k"}
    replies = await asyncio.gather(*(send(gateway, headers=headers) for _ in range(10)))
    assert sorted({r.status_code for r in replies}) in ([200], [200, 409])
    assert len(upstream.calls) == 1
    changed = await send(gateway, headers={**headers, **HIGH_RISK})
    assert changed.status_code == 422
    dear = await send(gateway, model=STRONG, max_tokens=8000)
    assert (dear.status_code, dear.json()["error"]["code"]) == (402, "BUDGET_EXCEEDED")
