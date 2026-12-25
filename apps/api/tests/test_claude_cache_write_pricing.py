"""Claude prompt-cache writes are billed by their 5-minute or 1-hour lifetime."""

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import pytest

from heimdall_api.costs import TokenPrice, cost_of, price_from_model, price_from_offer
from heimdall_api.formats.base import Outcome
from heimdall_api.formats.chat import Chat
from heimdall_api.formats.messages import Messages
from heimdall_api.formats.responses import Responses
from heimdall_api.ledger import Usage
from heimdall_api.money import token_cost_ceiling
from heimdall_api.offer import Offer, Price, When
from heimdall_api.pool import Model, Prices

READ_AT = datetime(2026, 12, 24, 12, 0, tzinfo=UTC)
BASE = TokenPrice(
    input=100_000_000,
    output=500_000_000,
    cache_read=10_000_000,
    cache_write=125_000_000,
)
MIXED_WRITE = 374_500_000
FIVE_MINUTE_ONLY = 334_500_000


def make_offer(prices: tuple[Price, ...]) -> Offer:
    return Offer(
        connection="openrouter",
        id="anthropic/claude-sonnet",
        name="Claude Sonnet",
        kind="chat",
        read_at=READ_AT,
        prices=prices,
    )


def priced_offer(*, hour_price: str | None = "0.2") -> Offer:
    prices = [
        Price(what="input", usd=Decimal("0.1")),
        Price(what="output", usd=Decimal("0.5")),
        Price(what="cache_read", usd=Decimal("0.01")),
        Price(what="cache_write", usd=Decimal("0.125")),
    ]
    if hour_price is not None:
        prices.append(
            Price(what="cache_write", usd=Decimal(hour_price), when=When(kept_minutes=60))
        )
    return make_offer(tuple(prices))


def normal_reply(usage: dict[str, Any]) -> Outcome:
    outcome = Outcome()
    Messages().read(
        {
            "type": "message",
            "model": "anthropic/claude-sonnet",
            "stop_reason": "end_turn",
            "usage": usage,
        },
        outcome,
    )
    assert outcome.finished and not outcome.failed
    return outcome


def mixed_usage() -> dict[str, Any]:
    return {
        "input_tokens": 700_000,
        "output_tokens": 500_000,
        "cache_read_input_tokens": 200_000,
        "cache_creation_input_tokens": 300_000,
        "cache_creation": {
            "ephemeral_5m_input_tokens": 100_000,
            "ephemeral_1h_input_tokens": 200_000,
        },
    }


def test_mixed_five_minute_and_one_hour_writes_use_their_own_prices() -> None:
    outcome = normal_reply(mixed_usage())
    assert cost_of(Messages(), outcome, priced_offer()) == Usage(
        cost_nanos=MIXED_WRITE,
        served_model="anthropic/claude-sonnet",
        input_tokens=1_200_000,
        output_tokens=500_000,
        cache_read_tokens=200_000,
        cache_write_tokens=300_000,
    )


def test_missing_one_hour_price_uses_twice_input_and_never_five_minute() -> None:
    offer = priced_offer(hour_price=None)
    prices = price_from_offer(offer, 1_000_000)
    assert prices is not None
    assert prices.cache_write == 125_000_000
    assert prices.cache_write_1h == 200_000_000
    assert prices.cache_write_1h != prices.cache_write

    usage = {
        "input_tokens": 700_000,
        "output_tokens": 500_000,
        "cache_read_input_tokens": 200_000,
        "cache_creation_input_tokens": 200_000,
        "cache_creation": {
            "ephemeral_5m_input_tokens": 0,
            "ephemeral_1h_input_tokens": 200_000,
        },
    }
    outcome = normal_reply(usage)
    assert cost_of(Messages(), outcome, offer) == Usage(
        cost_nanos=362_000_000,
        served_model="anthropic/claude-sonnet",
        input_tokens=1_100_000,
        output_tokens=500_000,
        cache_read_tokens=200_000,
        cache_write_tokens=200_000,
    )


def test_five_minute_only_explicit_breakdown_is_unchanged() -> None:
    usage = {
        "input_tokens": 700_000,
        "output_tokens": 500_000,
        "cache_read_input_tokens": 200_000,
        "cache_creation_input_tokens": 100_000,
        "cache_creation": {
            "ephemeral_5m_input_tokens": 100_000,
            "ephemeral_1h_input_tokens": 0,
        },
    }
    outcome = normal_reply(usage)
    assert cost_of(Messages(), outcome, priced_offer()) == Usage(
        cost_nanos=FIVE_MINUTE_ONLY,
        served_model="anthropic/claude-sonnet",
        input_tokens=1_000_000,
        output_tokens=500_000,
        cache_read_tokens=200_000,
        cache_write_tokens=100_000,
    )


def test_absent_breakdown_falls_back_to_total_as_five_minute_writes() -> None:
    usage = {
        "input_tokens": 700_000,
        "output_tokens": 500_000,
        "cache_read_input_tokens": 200_000,
        "cache_creation_input_tokens": 100_000,
    }
    outcome = normal_reply(usage)
    assert cost_of(Messages(), outcome, priced_offer()) == Usage(
        cost_nanos=FIVE_MINUTE_ONLY,
        served_model="anthropic/claude-sonnet",
        input_tokens=1_000_000,
        output_tokens=500_000,
        cache_read_tokens=200_000,
        cache_write_tokens=100_000,
    )


def test_breakdown_residual_is_billed_conservatively_as_one_hour() -> None:
    usage = mixed_usage()
    usage["cache_creation"] = {
        "ephemeral_5m_input_tokens": 100_000,
        "ephemeral_1h_input_tokens": 100_000,
    }
    outcome = normal_reply(usage)
    assert cost_of(Messages(), outcome, priced_offer()) == Usage(
        cost_nanos=MIXED_WRITE,
        served_model="anthropic/claude-sonnet",
        input_tokens=1_200_000,
        output_tokens=500_000,
        cache_read_tokens=200_000,
        cache_write_tokens=300_000,
    )


def test_explicit_breakdown_wins_when_counts_exceed_reported_total() -> None:
    usage = mixed_usage()
    usage["cache_creation_input_tokens"] = 150_000
    outcome = normal_reply(usage)
    assert cost_of(Messages(), outcome, priced_offer()) == Usage(
        cost_nanos=MIXED_WRITE,
        served_model="anthropic/claude-sonnet",
        input_tokens=1_200_000,
        output_tokens=500_000,
        cache_read_tokens=200_000,
        cache_write_tokens=300_000,
    )


def test_prompt_length_tier_applies_to_sixty_minute_price() -> None:
    offer = make_offer(
        (
            Price(what="input", usd=Decimal("0.1")),
            Price(what="output", usd=Decimal("0.5")),
            Price(what="cache_read", usd=Decimal("0.01")),
            Price(what="cache_write", usd=Decimal("0.125")),
            Price(what="cache_write", usd=Decimal("0.15"), when=When(kept_minutes=60)),
            Price(
                what="input",
                usd=Decimal("0.5"),
                when=When(above_tokens=100_000),
            ),
            Price(
                what="output",
                usd=Decimal("2.5"),
                when=When(above_tokens=100_000),
            ),
            Price(
                what="cache_read",
                usd=Decimal("0.05"),
                when=When(above_tokens=100_000),
            ),
            Price(
                what="cache_write",
                usd=Decimal("0.625"),
                when=When(above_tokens=100_000),
            ),
            Price(
                what="cache_write",
                usd=Decimal("0.9"),
                when=When(above_tokens=100_000, kept_minutes=60),
            ),
        )
    )
    short = price_from_offer(offer, 100_000)
    long = price_from_offer(offer, 100_001)
    assert short is not None and short.cache_write_1h == 150_000_000
    assert long is not None and long.cache_write_1h == 900_000_000

    usage = {
        "input_tokens": 200_000,
        "output_tokens": 1_000,
        "cache_creation_input_tokens": 100_000,
        "cache_creation": {
            "ephemeral_5m_input_tokens": 40_000,
            "ephemeral_1h_input_tokens": 60_000,
        },
    }
    outcome = normal_reply(usage)
    assert cost_of(Messages(), outcome, offer) == Usage(
        cost_nanos=181_500_000,
        served_model="anthropic/claude-sonnet",
        input_tokens=300_000,
        output_tokens=1_000,
        cache_write_tokens=100_000,
    )


def test_offer_sixty_minute_price_wins_over_twice_input() -> None:
    offer = priced_offer(hour_price="0.3")
    prices = price_from_offer(offer, 1_000_000)
    assert prices is not None
    assert prices.cache_write_1h == 300_000_000
    assert prices.cache_write_1h != 2 * prices.input
    usage = {
        "input_tokens": 700_000,
        "output_tokens": 500_000,
        "cache_read_input_tokens": 200_000,
        "cache_creation_input_tokens": 200_000,
        "cache_creation": {
            "ephemeral_5m_input_tokens": 0,
            "ephemeral_1h_input_tokens": 200_000,
        },
    }
    outcome = normal_reply(usage)
    assert cost_of(Messages(), outcome, offer) == Usage(
        cost_nanos=382_000_000,
        served_model="anthropic/claude-sonnet",
        input_tokens=1_100_000,
        output_tokens=500_000,
        cache_read_tokens=200_000,
        cache_write_tokens=200_000,
    )


def test_unrepresentable_offer_sixty_minute_price_is_unavailable() -> None:
    assert price_from_offer(priced_offer(hour_price="10000000000"), 1_000_000) is None


def test_model_price_falls_back_to_twice_input_for_one_hour_writes() -> None:
    model = Model(
        id="maker/model",
        prices=(
            Prices(
                above_tokens=0,
                input=BASE.input,
                output=BASE.output,
                cache_read=BASE.cache_read,
                cache_write=BASE.cache_write,
            ),
        ),
        context_tokens=1_000_000,
        max_output_tokens=10_000,
        tools=True,
        json_schema=True,
        efforts=frozenset(),
    )
    prices = price_from_model(model, 1_200_000)
    assert prices is not None
    assert prices.cache_write_1h is None
    outcome = normal_reply(mixed_usage())
    assert cost_of(Messages(), outcome, model) == Usage(
        cost_nanos=MIXED_WRITE,
        served_model="anthropic/claude-sonnet",
        input_tokens=1_200_000,
        output_tokens=500_000,
        cache_read_tokens=200_000,
        cache_write_tokens=300_000,
    )


def test_token_price_without_one_hour_price_falls_back_to_twice_input() -> None:
    assert BASE.cache_write_1h is None
    outcome = normal_reply(mixed_usage())
    assert cost_of(Messages(), outcome, BASE) == Usage(
        cost_nanos=MIXED_WRITE,
        served_model="anthropic/claude-sonnet",
        input_tokens=1_200_000,
        output_tokens=500_000,
        cache_read_tokens=200_000,
        cache_write_tokens=300_000,
    )


@pytest.mark.parametrize(
    ("breakdown", "expected_cost"),
    [
        (
            {"ephemeral_5m_input_tokens": "100000", "ephemeral_1h_input_tokens": 200_000},
            382_000_000,
        ),
        (
            {
                "ephemeral_5m_input_tokens": Decimal("100000"),
                "ephemeral_1h_input_tokens": 200_000,
            },
            382_000_000,
        ),
        (
            {"ephemeral_5m_input_tokens": 100000.0, "ephemeral_1h_input_tokens": 200_000},
            382_000_000,
        ),
        (
            {"ephemeral_5m_input_tokens": -1, "ephemeral_1h_input_tokens": 200_000},
            382_000_000,
        ),
        (
            {"ephemeral_5m_input_tokens": True, "ephemeral_1h_input_tokens": 200_000},
            382_000_000,
        ),
        (
            {"ephemeral_5m_input_tokens": None, "ephemeral_1h_input_tokens": 200_000},
            382_000_000,
        ),
        (
            {"ephemeral_5m_input_tokens": 100_000, "ephemeral_1h_input_tokens": "200000"},
            MIXED_WRITE,
        ),
        (
            {"ephemeral_5m_input_tokens": 100_000, "ephemeral_1h_input_tokens": -1},
            MIXED_WRITE,
        ),
        (
            {"ephemeral_5m_input_tokens": 100_000, "ephemeral_1h_input_tokens": True},
            MIXED_WRITE,
        ),
        (
            {"ephemeral_5m_input_tokens": 100_000, "ephemeral_1h_input_tokens": None},
            MIXED_WRITE,
        ),
        (
            {
                "ephemeral_5m_input_tokens": 100_000,
                "ephemeral_1h_input_tokens": Decimal("200000"),
            },
            MIXED_WRITE,
        ),
        (
            {"ephemeral_5m_input_tokens": "100000", "ephemeral_1h_input_tokens": "200000"},
            382_000_000,
        ),
        ("bad", 382_000_000),
        (["bad"], 382_000_000),
        (123, 382_000_000),
    ],
)
def test_malformed_explicit_breakdown_never_downgrades_to_five_minute(
    breakdown: Any, expected_cost: int
) -> None:
    usage = mixed_usage()
    usage["cache_creation"] = breakdown
    outcome = normal_reply(usage)
    assert cost_of(Messages(), outcome, priced_offer()) == Usage(
        cost_nanos=expected_cost,
        served_model="anthropic/claude-sonnet",
        input_tokens=1_200_000,
        output_tokens=500_000,
        cache_read_tokens=200_000,
        cache_write_tokens=300_000,
    )


@pytest.mark.parametrize(
    "breakdown",
    [
        {"ephemeral_5m_input_tokens": "100000"},
        {"ephemeral_1h_input_tokens": None},
        {"ephemeral_5m_input_tokens": 100_000, "ephemeral_1h_input_tokens": "bad"},
        "bad",
    ],
)
def test_malformed_breakdown_without_reported_total_is_unknown(breakdown: Any) -> None:
    usage = {
        key: value for key, value in mixed_usage().items() if key != "cache_creation_input_tokens"
    }
    usage["cache_creation"] = breakdown
    outcome = normal_reply(usage)
    assert cost_of(Messages(), outcome, priced_offer()) is None


def test_null_cache_creation_falls_back_to_total_as_five_minute_writes() -> None:
    usage = mixed_usage() | {"cache_creation": None}
    outcome = Outcome(served_model="anthropic/claude-sonnet", usage=usage)
    assert cost_of(Messages(), outcome, priced_offer()) == Usage(
        cost_nanos=359_500_000,
        served_model="anthropic/claude-sonnet",
        input_tokens=1_200_000,
        output_tokens=500_000,
        cache_read_tokens=200_000,
        cache_write_tokens=300_000,
    )


def test_streaming_message_merges_cache_creation_breakdown_across_events() -> None:
    fmt = Messages()
    outcome = Outcome()
    fmt.read(
        {
            "type": "message_start",
            "message": {
                "id": "msg_1",
                "type": "message",
                "role": "assistant",
                "model": "anthropic/claude-sonnet",
                "content": [],
                "stop_reason": None,
                "usage": {
                    "input_tokens": 700_000,
                    "output_tokens": 1,
                    "cache_read_input_tokens": 200_000,
                    "cache_creation_input_tokens": 300_000,
                    "cache_creation": {"ephemeral_5m_input_tokens": 100_000},
                },
            },
        },
        outcome,
    )
    fmt.read(
        {
            "type": "message_delta",
            "delta": {"stop_reason": "end_turn"},
            "usage": {
                "output_tokens": 500_000,
                "cache_creation": {"ephemeral_1h_input_tokens": 200_000},
            },
        },
        outcome,
    )
    fmt.read({"type": "message_stop"}, outcome)

    assert outcome.finished
    assert outcome.usage["cache_creation_input_tokens"] == 300_000
    assert outcome.usage["cache_creation"] == {
        "ephemeral_5m_input_tokens": 100_000,
        "ephemeral_1h_input_tokens": 200_000,
    }
    assert cost_of(fmt, outcome, priced_offer()) == Usage(
        cost_nanos=MIXED_WRITE,
        served_model="anthropic/claude-sonnet",
        input_tokens=1_200_000,
        output_tokens=500_000,
        cache_read_tokens=200_000,
        cache_write_tokens=300_000,
    )


def test_streaming_out_of_order_delta_then_start_keeps_final_usage() -> None:
    fmt = Messages()
    outcome = Outcome()
    fmt.read(
        {
            "type": "message_delta",
            "delta": {"stop_reason": "end_turn"},
            "usage": {
                "output_tokens": 500_000,
                "cache_creation_input_tokens": 300_000,
                "cache_creation": {"ephemeral_1h_input_tokens": 200_000},
            },
        },
        outcome,
    )
    fmt.read(
        {
            "type": "message_start",
            "message": {
                "id": "msg_1",
                "type": "message",
                "role": "assistant",
                "model": "anthropic/claude-sonnet",
                "content": [],
                "stop_reason": None,
                "usage": {
                    "input_tokens": 700_000,
                    "output_tokens": 1,
                    "cache_read_input_tokens": 200_000,
                    "cache_creation_input_tokens": 300_000,
                    "cache_creation": {
                        "ephemeral_5m_input_tokens": 100_000,
                        "ephemeral_1h_input_tokens": 0,
                    },
                },
            },
        },
        outcome,
    )
    fmt.read({"type": "message_stop"}, outcome)
    assert outcome.finished
    assert outcome.usage["output_tokens"] == 500_000
    assert outcome.usage["cache_creation_input_tokens"] == 300_000
    assert outcome.usage["cache_creation"] == {
        "ephemeral_5m_input_tokens": 100_000,
        "ephemeral_1h_input_tokens": 200_000,
    }
    assert cost_of(fmt, outcome, priced_offer()) == Usage(
        cost_nanos=MIXED_WRITE,
        served_model="anthropic/claude-sonnet",
        input_tokens=1_200_000,
        output_tokens=500_000,
        cache_read_tokens=200_000,
        cache_write_tokens=300_000,
    )


def test_streaming_zero_delta_total_does_not_erase_reported_writes() -> None:
    fmt = Messages()
    outcome = Outcome()
    fmt.read(
        {
            "type": "message_start",
            "message": {
                "id": "msg_1",
                "type": "message",
                "role": "assistant",
                "model": "anthropic/claude-sonnet",
                "content": [],
                "stop_reason": None,
                "usage": {
                    "input_tokens": 700_000,
                    "output_tokens": 1,
                    "cache_read_input_tokens": 200_000,
                    "cache_creation_input_tokens": 300_000,
                    "cache_creation": {"ephemeral_1h_input_tokens": 200_000},
                },
            },
        },
        outcome,
    )
    fmt.read(
        {
            "type": "message_delta",
            "delta": {"stop_reason": "end_turn"},
            "usage": {"output_tokens": 500_000, "cache_creation_input_tokens": 0},
        },
        outcome,
    )
    fmt.read({"type": "message_stop"}, outcome)
    assert outcome.finished
    assert outcome.usage["output_tokens"] == 500_000
    assert outcome.usage["cache_creation_input_tokens"] == 300_000
    assert outcome.usage["cache_creation"] == {"ephemeral_1h_input_tokens": 200_000}
    assert cost_of(fmt, outcome, priced_offer()) == Usage(
        cost_nanos=MIXED_WRITE,
        served_model="anthropic/claude-sonnet",
        input_tokens=1_200_000,
        output_tokens=500_000,
        cache_read_tokens=200_000,
        cache_write_tokens=300_000,
    )


def test_streaming_common_start_full_breakdown_then_delta_output_only() -> None:
    fmt = Messages()
    outcome = Outcome()
    usage = mixed_usage() | {"output_tokens": 1}
    fmt.read(
        {
            "type": "message_start",
            "message": {
                "id": "msg_1",
                "type": "message",
                "role": "assistant",
                "model": "anthropic/claude-sonnet",
                "content": [],
                "stop_reason": None,
                "usage": usage,
            },
        },
        outcome,
    )
    fmt.read(
        {
            "type": "message_delta",
            "delta": {"stop_reason": "end_turn"},
            "usage": {"output_tokens": 500_000},
        },
        outcome,
    )
    fmt.read({"type": "message_stop"}, outcome)
    assert outcome.finished
    assert outcome.usage["output_tokens"] == 500_000
    assert outcome.usage["cache_creation_input_tokens"] == 300_000
    assert outcome.usage["cache_creation"] == {
        "ephemeral_5m_input_tokens": 100_000,
        "ephemeral_1h_input_tokens": 200_000,
    }
    assert cost_of(fmt, outcome, priced_offer()) == Usage(
        cost_nanos=MIXED_WRITE,
        served_model="anthropic/claude-sonnet",
        input_tokens=1_200_000,
        output_tokens=500_000,
        cache_read_tokens=200_000,
        cache_write_tokens=300_000,
    )


def test_breakdown_without_total_uses_explicit_counts() -> None:
    usage = {
        "input_tokens": 700_000,
        "output_tokens": 500_000,
        "cache_read_input_tokens": 200_000,
        "cache_creation": {"ephemeral_1h_input_tokens": 100_000},
    }
    outcome = normal_reply(usage)
    assert cost_of(Messages(), outcome, priced_offer()) == Usage(
        cost_nanos=342_000_000,
        served_model="anthropic/claude-sonnet",
        input_tokens=1_000_000,
        output_tokens=500_000,
        cache_read_tokens=200_000,
        cache_write_tokens=100_000,
    )


def test_empty_breakdown_does_not_invent_cache_writes() -> None:
    usage = {
        "input_tokens": 10,
        "output_tokens": 2,
        "cache_creation": {},
    }
    outcome = normal_reply(usage)
    assert cost_of(Messages(), outcome, BASE) == Usage(
        cost_nanos=2_000,
        served_model="anthropic/claude-sonnet",
        input_tokens=10,
        output_tokens=2,
    )


def test_provider_reported_cost_keeps_total_cache_write_tokens() -> None:
    usage = mixed_usage() | {"cost": Decimal("0.0002")}
    outcome = normal_reply(usage)
    assert Messages().usage(outcome) == Usage(
        cost_nanos=200_000,
        served_model="anthropic/claude-sonnet",
        input_tokens=1_200_000,
        output_tokens=500_000,
        cache_read_tokens=200_000,
        cache_write_tokens=300_000,
    )


def test_rounding_is_per_component_for_both_cache_lifetimes() -> None:
    prices = TokenPrice(
        input=333_333_333,
        output=999_999_999,
        cache_read=1,
        cache_write=1,
        cache_write_1h=7_000_000,
    )
    usage = {
        "input_tokens": 3,
        "output_tokens": 1,
        "cache_read_input_tokens": 1,
        "cache_creation_input_tokens": 2,
        "cache_creation": {
            "ephemeral_5m_input_tokens": 1,
            "ephemeral_1h_input_tokens": 1,
        },
    }
    outcome = normal_reply(usage)
    found = cost_of(Messages(), outcome, prices)
    assert found is not None
    assert found.cost_nanos == (
        token_cost_ceiling(3, 333_333_333)
        + token_cost_ceiling(1, 999_999_999)
        + token_cost_ceiling(1, 1)
        + token_cost_ceiling(1, 1)
        + token_cost_ceiling(1, 7_000_000)
    )
    assert found.cost_nanos == 2_009


@pytest.mark.parametrize(
    ("fmt", "usage"),
    [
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
    ],
)
def test_non_anthropic_formats_never_use_the_one_hour_price(
    fmt: Chat | Responses, usage: dict[str, Any]
) -> None:
    prices = TokenPrice(
        input=BASE.input,
        output=BASE.output,
        cache_read=BASE.cache_read,
        cache_write=BASE.cache_write,
        cache_write_1h=999_000_000_000,
    )
    outcome = Outcome(served_model="maker/model-1", usage=usage)
    assert cost_of(fmt, outcome, prices) == Usage(
        cost_nanos=FIVE_MINUTE_ONLY,
        served_model="maker/model-1",
        input_tokens=1_000_000,
        output_tokens=500_000,
        cache_read_tokens=200_000,
        cache_write_tokens=100_000,
    )


CACHE_PRICES = TokenPrice(
    input=3_000_000_000,
    output=15_000_000_000,
    cache_read=300_000_000,
    cache_write=3_750_000_000,
    cache_write_1h=6_000_000_000,
)


def streamed(start: dict[str, Any], *deltas: dict[str, Any]) -> Outcome:
    fmt = Messages()
    outcome = Outcome()
    message = {"model": "anthropic/claude-sonnet", "usage": start}
    fmt.read({"type": "message_start", "message": message}, outcome)
    for usage in deltas:
        fmt.read({"type": "message_delta", "delta": {}, "usage": usage}, outcome)
    fmt.read({"type": "message_stop"}, outcome)
    return outcome


def writes(total: int, five: int, hour: int) -> dict[str, Any]:
    return {
        "cache_creation_input_tokens": total,
        "cache_creation": {"ephemeral_5m_input_tokens": five, "ephemeral_1h_input_tokens": hour},
    }


@pytest.mark.parametrize(
    ("start", "delta", "final"),
    [
        pytest.param(
            {"input_tokens": 100_000, "output_tokens": 1},
            {"input_tokens": 10_000, "cache_read_input_tokens": 90_000, "output_tokens": 10},
            {"input_tokens": 10_000, "cache_read_input_tokens": 90_000, "output_tokens": 10},
            id="input-moved-to-cache-read",
        ),
        pytest.param(
            {"input_tokens": 0, "output_tokens": 1} | writes(100_000, 100_000, 0),
            {"output_tokens": 10} | writes(100_000, 0, 100_000),
            {"input_tokens": 0, "output_tokens": 10} | writes(100_000, 0, 100_000),
            id="writes-moved-to-one-hour",
        ),
        pytest.param(
            {"input_tokens": 100_000, "output_tokens": 50} | writes(100_000, 50_000, 50_000),
            {"input_tokens": 40_000, "output_tokens": 10} | writes(60_000, 20_000, 40_000),
            {"input_tokens": 40_000, "output_tokens": 10} | writes(60_000, 20_000, 40_000),
            id="downward-revision",
        ),
        pytest.param(
            {"input_tokens": 10, "output_tokens": 1} | writes(100_000, 50_000, 50_000),
            {"output_tokens": 10, "cache_creation_input_tokens": 60_000},
            {"input_tokens": 10, "output_tokens": 10} | writes(60_000, 10_000, 50_000),
            id="total-only-shrinks-five-minute-first",
        ),
        pytest.param(
            {"input_tokens": 10, "output_tokens": 1} | writes(100_000, 100_000, 0),
            {
                "output_tokens": 10,
                "cache_creation_input_tokens": 100_000,
                "cache_creation": {"ephemeral_1h_input_tokens": 100_000},
            },
            {"input_tokens": 10, "output_tokens": 10} | writes(100_000, 0, 100_000),
            id="partial-breakdown-move",
        ),
        pytest.param(
            {"input_tokens": 10, "output_tokens": 1} | writes(100_000, 0, 100_000),
            {"input_tokens": 100_010, "output_tokens": 10, "cache_creation_input_tokens": 0},
            {"input_tokens": 100_010, "output_tokens": 10, "cache_creation_input_tokens": 0},
            id="writes-moved-to-input",
        ),
        pytest.param(
            {"input_tokens": 10, "output_tokens": 5} | writes(100_000, 0, 100_000),
            {"input_tokens": 0, "output_tokens": 0} | writes(0, 0, 0),
            {"input_tokens": 10, "output_tokens": 5} | writes(100_000, 0, 100_000),
            id="zero-placeholders",
        ),
    ],
)
def test_stream_bills_the_same_as_the_equal_normal_reply(
    start: dict[str, Any], delta: dict[str, Any], final: dict[str, Any]
) -> None:
    expected = cost_of(Messages(), normal_reply(final), CACHE_PRICES)
    assert expected is not None
    assert cost_of(Messages(), streamed(start, delta), CACHE_PRICES) == expected


def test_malformed_later_one_hour_count_is_not_billed_at_five_minutes() -> None:
    outcome = streamed(
        {"input_tokens": 0, "output_tokens": 0} | writes(100_000, 100_000, 0),
        {"cache_creation": {"ephemeral_1h_input_tokens": "bad"}},
    )
    found = cost_of(Messages(), outcome, CACHE_PRICES)
    assert found is not None
    assert found.cost_nanos == 600_000_000
    assert found.cache_write_tokens == 100_000
