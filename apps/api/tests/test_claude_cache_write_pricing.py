"""Claude prompt-cache writes are billed by their 5-minute or 1-hour lifetime."""

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import pytest

from heimdall_api.costs import TokenPrice, cost_of, price_from_offer
from heimdall_api.formats.base import Outcome
from heimdall_api.formats.chat import Chat
from heimdall_api.formats.messages import Messages
from heimdall_api.formats.responses import Responses
from heimdall_api.ledger import Usage
from heimdall_api.money import token_cost_ceiling
from heimdall_api.offer import Offer, Price, When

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
            Price(what="cache_write", usd=Decimal("0.2"), when=When(kept_minutes=60)),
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
                usd=Decimal("1"),
                when=When(above_tokens=100_000, kept_minutes=60),
            ),
        )
    )
    short = price_from_offer(offer, 100_000)
    long = price_from_offer(offer, 100_001)
    assert short is not None and short.cache_write_1h == 200_000_000
    assert long is not None and long.cache_write_1h == 1_000_000_000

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
        cost_nanos=187_500_000,
        served_model="anthropic/claude-sonnet",
        input_tokens=300_000,
        output_tokens=1_000,
        cache_write_tokens=100_000,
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
