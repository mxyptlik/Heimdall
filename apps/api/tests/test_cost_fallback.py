"""Calculated token costs for providers that do not report a dollar cost."""

import asyncio
import json
import logging
import uuid
from collections.abc import AsyncIterator, Coroutine
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, cast

import asyncpg
import pytest

from heimdall_api import db
from heimdall_api.calls import Call, Calls, Plan
from heimdall_api.formats import Format, Media, Outcome
from heimdall_api.formats.chat import Chat
from heimdall_api.formats.messages import Messages
from heimdall_api.formats.responses import Responses
from heimdall_api.ledger import (
    Balance,
    CostSource,
    Ending,
    Hold,
    Ledger,
    OverCap,
    Usage,
)
from heimdall_api.offer import Limits, Offer, Price
from heimdall_api.plan import PlanRules, make_plan
from heimdall_api.pool import Choice, Model, Prices
from heimdall_api.provider import OpenRouter
from heimdall_api.receipts import show_receipt

from .conftest import MODEL, Database, Start, Upstream

NANOS = 1_000_000_000
READ_AT = datetime(2026, 12, 24, 12, 0, tzinfo=UTC)
BASE_RATES = Prices(
    above_tokens=0,
    input=100_000_000,
    output=500_000_000,
    cache_read=10_000_000,
    cache_write=125_000_000,
)
LONG_RATES = Prices(
    above_tokens=100_000,
    input=500_000_000,
    output=2_500_000_000,
    cache_read=50_000_000,
    cache_write=625_000_000,
)
USAGES: tuple[tuple[Format, dict[str, Any]], ...] = (
    (
        Chat(),
        {
            "prompt_tokens": 1_000_000,
            "completion_tokens": 500_000,
            "prompt_tokens_details": {
                "cached_tokens": 200_000,
                "cache_write_tokens": 100_000,
            },
        },
    ),
    (
        Responses(),
        {
            "input_tokens": 1_000_000,
            "output_tokens": 500_000,
            "input_tokens_details": {
                "cached_tokens": 200_000,
                "cache_write_tokens": 100_000,
            },
        },
    ),
    (
        Messages(),
        {
            "input_tokens": 700_000,
            "output_tokens": 500_000,
            "cache_read_input_tokens": 200_000,
            "cache_creation_input_tokens": 100_000,
        },
    ),
)


def sse(data: dict[str, Any] | str) -> bytes:
    text = data if isinstance(data, str) else json.dumps(data)
    return f"data: {text}\n\n".encode()


def make_model(rates: tuple[Prices, ...] = (BASE_RATES, LONG_RATES)) -> Model:
    return Model(
        id="maker/model",
        prices=rates,
        context_tokens=1_000_000,
        max_output_tokens=100_000,
        tools=True,
        json_schema=True,
        efforts=frozenset(),
    )


def make_offer() -> Offer:
    return Offer(
        connection="openrouter",
        id="maker/model",
        name="Model",
        kind="chat",
        read_at=READ_AT,
        reads=frozenset({"text"}),
        writes=frozenset({"text"}),
        limits=Limits(context=1_000_000, input=1_000_000, output=100_000),
        prices=(
            Price(what="input", usd=Decimal("0.1")),
            Price(what="output", usd=Decimal("0.5")),
            Price(what="cache_read", usd=Decimal("0.01")),
            Price(what="cache_write", usd=Decimal("0.125")),
        ),
    )


def outcome_for(fmt: Format, usage: dict[str, Any]) -> Outcome:
    outcome = Outcome()
    if fmt.name == "chat":
        fmt.read(
            {
                "id": "gen-1",
                "object": "chat.completion",
                "model": "maker/model-1",
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": "hi"},
                        "finish_reason": "stop",
                    }
                ],
                "usage": usage,
            },
            outcome,
        )
    elif fmt.name == "responses":
        fmt.read(
            {
                "type": "response.completed",
                "response": {
                    "id": "resp-1",
                    "object": "response",
                    "model": "maker/model-1",
                    "status": "completed",
                    "output": [],
                    "usage": usage,
                },
            },
            outcome,
        )
    else:
        fmt.read(
            {
                "type": "message",
                "model": "maker/model-1",
                "stop_reason": "end_turn",
                "usage": usage,
            },
            outcome,
        )
    assert outcome.finished and not outcome.failed
    return outcome


class RecordingLedger:
    def __init__(self) -> None:
        self.settled: list[tuple[Hold, Usage, Ending, CostSource]] = []
        self.unknown: list[tuple[Hold, Ending]] = []

    async def settle(
        self,
        hold: Hold,
        usage: Usage,
        ending: Ending,
        cost_source: CostSource = "response",
    ) -> None:
        self.settled.append((hold, usage, ending, cost_source))

    async def settle_unknown(self, hold: Hold, ending: Ending) -> None:
        self.unknown.append((hold, ending))


class NoRest:
    def rest(self, model: str, *, not_private: bool = False, **_: Any) -> None:
        return None


def _spawn[T](work: Coroutine[Any, Any, T]) -> asyncio.Task[T]:
    return asyncio.create_task(work)


def make_calls(ledger: RecordingLedger) -> Calls:
    return Calls(cast(Ledger, ledger), cast(OpenRouter, None), NoRest(), 10.0, _spawn)


def make_call(
    fmt: Format,
    hold: Hold,
    pricing: Model | Offer | None,
    *,
    held_nanos: int = 10_000_000_000,
) -> Call:
    plan = Plan(
        model="maker/model",
        effort=None,
        payload=b"{}",
        held_nanos=held_nanos,
        decision={"data_collection": "allow", "reason": "test"},
        session=None,
        pricing=pricing,
    )
    return Call(fmt=fmt, hold=hold, plan=plan, backups=(), keep_reply=True)


@pytest.mark.parametrize(("fmt", "usage"), USAGES, ids=("chat", "responses", "messages"))
async def test_cost_is_calculated_from_tokens_when_provider_reports_no_cost(
    fmt: Format, usage: dict[str, Any]
) -> None:
    outcome = outcome_for(fmt, usage)
    assert fmt.usage(outcome) is None
    ledger = RecordingLedger()
    hold = Hold(uuid.uuid4(), uuid.uuid4())

    await make_calls(ledger)._finish(
        make_call(fmt, hold, make_model()), outcome, "succeeded", None, b"ok"
    )

    assert ledger.unknown == []
    [(got_hold, got_usage, ending, source)] = ledger.settled
    assert got_hold == hold
    assert source == "calculated"
    assert ending.state == "succeeded" and ending.response == b"ok"
    assert got_usage == Usage(
        cost_nanos=1_672_500_000,
        served_model="maker/model-1",
        input_tokens=1_000_000,
        output_tokens=500_000,
        cache_read_tokens=200_000,
        cache_write_tokens=100_000,
    )


@pytest.mark.parametrize(
    ("fmt", "usage", "expected"),
    [
        (
            Chat(),
            {
                "prompt_tokens": 1_000_000,
                "completion_tokens": 500_000,
                "prompt_tokens_details": {"cached_tokens": 200_000},
                "cost": 0,
                "opencode": {"billing_source": "go"},
            },
            0,
        ),
        (
            Responses(),
            {
                "input_tokens": 1_000_000,
                "output_tokens": 500_000,
                "input_tokens_details": {"cached_tokens": 200_000},
                "cost": Decimal("0.0001"),
            },
            100_000,
        ),
        (
            Messages(),
            {
                "input_tokens": 700_000,
                "output_tokens": 500_000,
                "cache_read_input_tokens": 200_000,
                "cache_creation_input_tokens": 100_000,
                "cost": Decimal("0.0002"),
            },
            200_000,
        ),
    ],
    ids=("chat-zero-plan", "responses", "messages"),
)
async def test_provider_reported_cost_is_authoritative(
    fmt: Format, usage: dict[str, Any], expected: int
) -> None:
    outcome = outcome_for(fmt, usage)
    reported = fmt.usage(outcome)
    assert reported is not None and reported.cost_nanos == expected
    ledger = RecordingLedger()
    hold = Hold(uuid.uuid4(), uuid.uuid4())

    await make_calls(ledger)._finish(
        make_call(fmt, hold, make_model()), outcome, "succeeded", None, b"ok"
    )

    assert ledger.unknown == []
    [(_hold, got_usage, _ending, source)] = ledger.settled
    assert source == "response"
    assert got_usage == reported


@pytest.mark.parametrize(
    ("fmt", "usage", "pricing"),
    [
        (Chat(), {"total_tokens": 0}, make_model()),
        (Chat(), {"prompt_tokens": 10, "completion_tokens": 2}, None),
        (Responses(), {"input_tokens": 10, "output_tokens": 2}, make_model(rates=())),
        (Messages(), {"output_tokens": 3}, make_model()),
    ],
    ids=("no-tokens", "no-prices", "model-without-prices", "incomplete-tokens"),
)
async def test_missing_tokens_or_prices_settle_unknown(
    fmt: Format, usage: dict[str, Any], pricing: Model | None
) -> None:
    outcome = outcome_for(fmt, usage)
    ledger = RecordingLedger()
    hold = Hold(uuid.uuid4(), uuid.uuid4())

    await make_calls(ledger)._finish(
        make_call(fmt, hold, pricing), outcome, "succeeded", None, b"ok"
    )

    assert ledger.settled == []
    [(got_hold, ending)] = ledger.unknown
    assert got_hold == hold
    assert (ending.state, ending.response) == ("succeeded", b"ok")


@pytest.mark.parametrize(("fmt", "usage"), USAGES, ids=("chat", "responses", "messages"))
async def test_usage_before_the_reply_finishes_is_not_settled_as_calculated_cost(
    fmt: Format, usage: dict[str, Any]
) -> None:
    outcome = Outcome(served_model="maker/model-1", usage=usage)
    assert not outcome.finished
    ledger = RecordingLedger()
    hold = Hold(uuid.uuid4(), uuid.uuid4())

    await make_calls(ledger)._finish(
        make_call(fmt, hold, make_model()), outcome, "cancelled", "CANCELLED", None
    )

    assert ledger.settled == []
    [(got_hold, ending)] = ledger.unknown
    assert got_hold == hold
    assert (ending.state, ending.error_code) == ("cancelled", "CANCELLED")


async def test_offer_pricing_is_used_when_a_plan_carries_an_offer() -> None:
    fmt, usage = USAGES[0]
    outcome = outcome_for(fmt, usage)
    ledger = RecordingLedger()
    hold = Hold(uuid.uuid4(), uuid.uuid4())

    await make_calls(ledger)._finish(
        make_call(fmt, hold, make_offer()), outcome, "succeeded", None, b"ok"
    )

    [(_hold, got_usage, _ending, source)] = ledger.settled
    assert source == "calculated"
    assert got_usage == Usage(
        cost_nanos=334_500_000,
        served_model="maker/model-1",
        input_tokens=1_000_000,
        output_tokens=500_000,
        cache_read_tokens=200_000,
        cache_write_tokens=100_000,
    )


async def test_over_hold_calculated_cost_is_logged_and_settled_in_full(
    caplog: pytest.LogCaptureFixture,
) -> None:
    fmt, usage = USAGES[0]
    outcome = outcome_for(fmt, usage)
    ledger = RecordingLedger()
    hold = Hold(uuid.uuid4(), uuid.uuid4())

    with caplog.at_level(logging.ERROR, logger="heimdall"):
        await make_calls(ledger)._finish(
            make_call(fmt, hold, make_model(), held_nanos=1_000_000),
            outcome,
            "succeeded",
            None,
            b"ok",
        )

    [(_hold, got_usage, _ending, source)] = ledger.settled
    assert source == "calculated"
    assert got_usage.cost_nanos == 1_672_500_000
    assert "provider billed more than the hold" in caplog.text
    assert str(hold.attempt_id) in caplog.text


def plan_rules(model: Model, offer: Offer | None = None) -> PlanRules:
    return PlanRules(
        models={"maker/model": model},
        no_training=False,
        record={},
        session_key=None,
        before=None,
        task=None,
        quick_answers=False,
        media=Media(),
        input_tokens=10,
        work=None,
        offer=offer,
    )


def test_make_plan_attaches_model_pricing_and_offer_pricing() -> None:
    model = make_model()
    body: dict[str, Any] = {
        "model": "maker/model",
        "messages": [{"role": "user", "content": "hi"}],
    }
    choice = Choice("maker/model", None)

    plan = make_plan(Chat(), body, choice, None, plan_rules(model))
    assert plan.pricing is model
    assert "pricing" not in repr(plan)
    assert set(plan.decision) == {"model", "effort", "effort_set_by", "data_collection", "held"}
    assert "api_key" not in json.dumps(plan.decision).lower()

    offer = make_offer()
    with_offer = make_plan(Chat(), body, choice, None, plan_rules(model, offer))
    assert with_offer.pricing is offer


@pytest.fixture
async def pool(database: Database) -> AsyncIterator[db.Database]:
    found = await db.connect(database.url)
    await db.migrate(found)
    try:
        yield found
    finally:
        await found.close()


async def make_workspace(pool: db.Database, cap_nanos: int = 1_000 * NANOS) -> str:
    workspace = f"ws-{uuid.uuid4().hex[:12]}"
    await pool.execute(
        "INSERT INTO core.workspaces (id, cap_nanos) VALUES ($1, $2)",
        workspace,
        cap_nanos,
    )
    return workspace


async def hold_one(ledger: Ledger, workspace: str, held_nanos: int = 1_000_000_000) -> Hold:
    hold = Hold(uuid.uuid4(), uuid.uuid4())
    claimed = await ledger.reserve(
        workspace,
        "maker/model",
        held_nanos,
        uuid.uuid4().bytes,
        None,
        "chat",
        "maker/model",
        {"data_collection": "allow", "reason": "test"},
        None,
        hold=hold,
    )
    assert isinstance(claimed, Hold)
    return hold


async def test_calculated_cost_source_is_persisted_and_on_receipt(pool: db.Database) -> None:
    workspace = await make_workspace(pool)
    ledger = Ledger(pool, 60)
    hold = await hold_one(ledger, workspace)
    usage = Usage(
        cost_nanos=334_500_000,
        served_model="maker/model-1",
        input_tokens=1_000_000,
        output_tokens=500_000,
        cache_read_tokens=200_000,
        cache_write_tokens=100_000,
    )

    await ledger.settle(hold, usage, Ending("succeeded", response=b"ok"), "calculated")

    row = await pool.fetchrow(
        "SELECT state, cost_nanos, cost_source, served_model, input_tokens, output_tokens,"
        " cache_read_tokens, cache_write_tokens FROM core.attempts WHERE id = $1",
        hold.attempt_id,
    )
    assert row is not None
    assert (row["state"], row["cost_nanos"], row["cost_source"]) == (
        "settled",
        334_500_000,
        "calculated",
    )
    assert (
        row["served_model"],
        row["input_tokens"],
        row["output_tokens"],
        row["cache_read_tokens"],
        row["cache_write_tokens"],
    ) == ("maker/model-1", 1_000_000, 500_000, 200_000, 100_000)
    assert await ledger.balance(workspace) == Balance(
        cap_nanos=1_000 * NANOS,
        held_nanos=0,
        spent_nanos=334_500_000,
    )

    found = await ledger.receipt(workspace, hold.request_id)
    assert found is not None
    shown = show_receipt(found)
    (attempt,) = shown["attempts"]
    assert (attempt["state"], attempt["cost"], attempt["cost_source"]) == (
        "settled",
        "0.334500000",
        "calculated",
    )
    assert shown["cost"] == "0.334500000"
    assert (
        attempt["input_tokens"],
        attempt["output_tokens"],
        attempt["cache_read_tokens"],
        attempt["cache_write_tokens"],
    ) == (1_000_000, 500_000, 200_000, 100_000)


async def test_settlement_source_defaults_and_database_refuses_unknown(pool: db.Database) -> None:
    workspace = await make_workspace(pool)
    ledger = Ledger(pool, 60)

    first = await hold_one(ledger, workspace)
    await ledger.settle(first, Usage(100), Ending("succeeded"))
    assert (
        await pool.fetchval("SELECT cost_source FROM core.attempts WHERE id = $1", first.attempt_id)
    ) == "response"

    second = await hold_one(ledger, workspace)
    await ledger.settle(second, Usage(200), Ending("succeeded"), cost_source="calculated")
    assert (
        await pool.fetchval(
            "SELECT cost_source FROM core.attempts WHERE id = $1", second.attempt_id
        )
    ) == "calculated"

    third = await hold_one(ledger, workspace)
    with pytest.raises(asyncpg.CheckViolationError):
        await ledger.settle(third, Usage(300), Ending("succeeded"), cast(CostSource, "invented"))

    fourth = await hold_one(ledger, workspace)
    await pool.execute(
        "SELECT core.settle($1, $2, false, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12::text[], $13)",
        fourth.attempt_id,
        fourth.request_id,
        400,
        None,
        None,
        None,
        None,
        None,
        "succeeded",
        None,
        None,
        [],
        24,
    )
    assert (
        await pool.fetchval(
            "SELECT cost_source FROM core.attempts WHERE id = $1", fourth.attempt_id
        )
    ) == "response"


async def test_calculated_cost_keeps_ledger_cap_behaviour(pool: db.Database) -> None:
    workspace = await make_workspace(pool, cap_nanos=600_000_000)
    ledger = Ledger(pool, 60)
    hold = await hold_one(ledger, workspace, held_nanos=500_000_000)

    await ledger.settle(hold, Usage(cost_nanos=800_000_000), Ending("succeeded"), "calculated")

    assert await ledger.balance(workspace) == Balance(
        cap_nanos=600_000_000,
        held_nanos=0,
        spent_nanos=800_000_000,
    )
    with pytest.raises(OverCap):
        await hold_one(ledger, workspace, held_nanos=1)


@pytest.mark.parametrize(
    ("path", "body", "raw"),
    [
        (
            "/v1/chat/completions",
            {
                "model": MODEL,
                "max_tokens": 1000,
                "messages": [{"role": "user", "content": "hi"}],
            },
            b'{"id":"gen-1","object":"chat.completion","model":"test/model",'
            b'"choices":[{"index":0,"message":{"role":"assistant","content":"hi"},'
            b'"finish_reason":"stop"}],"usage":{"prompt_tokens":9,"completion_tokens":3,'
            b'"total_tokens":12}}',
        ),
        (
            "/v1/responses",
            {"model": MODEL, "max_output_tokens": 1000, "input": "hi"},
            b'{"id":"resp-1","object":"response","model":"test/model",'
            b'"status":"completed","output":[],"usage":{"input_tokens":9,'
            b'"output_tokens":3,"total_tokens":12}}',
        ),
        (
            "/v1/messages",
            {
                "model": MODEL,
                "max_tokens": 1000,
                "messages": [{"role": "user", "content": "hi"}],
            },
            b'{"id":"msg-1","type":"message","role":"assistant","model":"test/model",'
            b'"content":[],"stop_reason":"end_turn","usage":{"input_tokens":9,'
            b'"output_tokens":3}}',
        ),
    ],
    ids=("chat", "responses", "messages"),
)
async def test_server_settles_calculated_cost_without_usage_cost(
    start: Start,
    upstream: Upstream,
    database: Database,
    path: str,
    body: dict[str, Any],
    raw: bytes,
) -> None:
    upstream.raw = raw
    gateway = await start()

    reply = await gateway.client.post(path, json=body)

    assert reply.status_code == 200, reply.text
    await gateway.settled("0.000015000")
    (row,) = await database.rows(
        "SELECT state, cost_source, cost_nanos, input_tokens, output_tokens FROM core.attempts"
    )
    assert (
        row["state"],
        row["cost_source"],
        row["cost_nanos"],
        row["input_tokens"],
        row["output_tokens"],
    ) == ("settled", "calculated", 15_000, 9, 3)
    receipt = await gateway.client.get(f"/v1/requests/{reply.headers['heimdall-request-id']}")
    assert receipt.status_code == 200, receipt.text
    (attempt,) = receipt.json()["attempts"]
    assert (attempt["cost"], attempt["cost_source"]) == ("0.000015000", "calculated")


STREAM_EVENTS: tuple[tuple[str, dict[str, Any], list[bytes]], ...] = (
    (
        "/v1/chat/completions",
        {
            "model": MODEL,
            "max_tokens": 1000,
            "messages": [{"role": "user", "content": "hi"}],
            "stream": True,
        },
        [
            sse(
                {
                    "id": "gen-1",
                    "object": "chat.completion.chunk",
                    "model": "test/model",
                    "choices": [{"index": 0, "delta": {"content": "hi"}, "finish_reason": None}],
                }
            ),
            sse(
                {
                    "id": "gen-1",
                    "object": "chat.completion.chunk",
                    "model": "test/model",
                    "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 9, "completion_tokens": 3},
                }
            ),
            sse("[DONE]"),
        ],
    ),
    (
        "/v1/responses",
        {"model": MODEL, "max_output_tokens": 1000, "input": "hi", "stream": True},
        [
            sse(
                {
                    "type": "response.created",
                    "response": {
                        "id": "resp-1",
                        "object": "response",
                        "model": "test/model",
                        "status": "in_progress",
                        "output": [],
                    },
                }
            ),
            sse(
                {
                    "type": "response.completed",
                    "response": {
                        "id": "resp-1",
                        "object": "response",
                        "model": "test/model",
                        "status": "completed",
                        "output": [],
                        "usage": {"input_tokens": 9, "output_tokens": 3},
                    },
                }
            ),
        ],
    ),
    (
        "/v1/messages",
        {
            "model": MODEL,
            "max_tokens": 1000,
            "messages": [{"role": "user", "content": "hi"}],
            "stream": True,
        },
        [
            sse(
                {
                    "type": "message_start",
                    "message": {
                        "id": "msg-1",
                        "type": "message",
                        "role": "assistant",
                        "model": "test/model",
                        "content": [],
                        "stop_reason": None,
                        "usage": {"input_tokens": 9, "output_tokens": 1},
                    },
                }
            ),
            sse(
                {
                    "type": "message_delta",
                    "delta": {"stop_reason": "end_turn"},
                    "usage": {"output_tokens": 3},
                }
            ),
            sse({"type": "message_stop"}),
        ],
    ),
)


@pytest.mark.parametrize(
    ("path", "body", "events"), STREAM_EVENTS, ids=("chat", "responses", "messages")
)
async def test_streaming_calculated_cost_is_settled(
    start: Start,
    upstream: Upstream,
    database: Database,
    path: str,
    body: dict[str, Any],
    events: list[bytes],
) -> None:
    upstream.script = lambda *_: events
    gateway = await start()

    reply = await gateway.client.post(path, json=body)

    assert reply.status_code == 200, reply.text
    await gateway.settled("0.000015000")
    (row,) = await database.rows("SELECT state, cost_source, cost_nanos FROM core.attempts")
    assert (row["state"], row["cost_source"], row["cost_nanos"]) == (
        "settled",
        "calculated",
        15_000,
    )


async def test_server_keeps_zero_provider_cost(
    start: Start, upstream: Upstream, database: Database
) -> None:
    upstream.raw = (
        b'{"id":"gen-1","object":"chat.completion","model":"test/model",'
        b'"choices":[{"index":0,"message":{"role":"assistant","content":"hi"},'
        b'"finish_reason":"stop"}],"usage":{"prompt_tokens":9,"completion_tokens":3,'
        b'"total_tokens":12,"cost":0}}'
    )
    gateway = await start()

    reply = await gateway.chat()

    assert reply.status_code == 200, reply.text
    await gateway.settled("0.000000000")
    (row,) = await database.rows("SELECT state, cost_source, cost_nanos FROM core.attempts")
    assert (row["state"], row["cost_source"], row["cost_nanos"]) == ("settled", "response", 0)
    receipt = await gateway.client.get(f"/v1/requests/{reply.headers['heimdall-request-id']}")
    assert receipt.status_code == 200, receipt.text
    (attempt,) = receipt.json()["attempts"]
    assert (attempt["cost"], attempt["cost_source"]) == ("0.000000000", "response")
