"""Exact token-based cost calculation."""

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import pytest

from heimdall_api.costs import TokenPrice, cost_of, price_from_model, price_from_offer
from heimdall_api.formats.base import Format, Outcome
from heimdall_api.formats.chat import Chat
from heimdall_api.formats.messages import Messages
from heimdall_api.formats.responses import Responses
from heimdall_api.ledger import Usage
from heimdall_api.money import token_cost_ceiling
from heimdall_api.offer import Hours, Offer, Price, When
from heimdall_api.pool import Model, Prices

READ_AT = datetime(2026, 12, 24, 12, 0, tzinfo=UTC)
BASE = TokenPrice(
    input=100_000_000,
    output=500_000_000,
    cache_read=10_000_000,
    cache_write=125_000_000,
)
LONG = TokenPrice(
    input=500_000_000,
    output=2_500_000_000,
    cache_read=50_000_000,
    cache_write=625_000_000,
)


def make_offer(prices: tuple[Price, ...]) -> Offer:
    return Offer(
        connection="openrouter",
        id="maker/model",
        name="Model",
        kind="chat",
        read_at=READ_AT,
        prices=prices,
    )


def make_model() -> Model:
    return Model(
        id="maker/model",
        prices=(
            Prices(
                above_tokens=0,
                input=BASE.input,
                output=BASE.output,
                cache_read=BASE.cache_read,
                cache_write=BASE.cache_write,
            ),
            Prices(
                above_tokens=100_000,
                input=LONG.input,
                output=LONG.output,
                cache_read=LONG.cache_read,
                cache_write=LONG.cache_write,
            ),
        ),
        context_tokens=1_000_000,
        max_output_tokens=10_000,
        tools=True,
        json_schema=True,
        efforts=frozenset(),
    )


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
        (
            Messages(),
            {
                "input_tokens": 700_000,
                "output_tokens": 500_000,
                "cache_read_input_tokens": 200_000,
                "cache_creation_input_tokens": 100_000,
            },
        ),
    ],
)
def test_cost_matches_each_formats_token_shape(fmt: Format, usage: dict[str, Any]) -> None:
    outcome = Outcome(served_model="maker/model-1", usage=usage)
    assert cost_of(fmt, outcome, BASE) == Usage(
        cost_nanos=334_500_000,
        served_model="maker/model-1",
        input_tokens=1_000_000,
        output_tokens=500_000,
        cache_read_tokens=200_000,
        cache_write_tokens=100_000,
    )


def test_model_long_prompt_tier_is_strictly_above_the_threshold() -> None:
    model = make_model()
    assert price_from_model(model, 100_000) == BASE
    assert price_from_model(model, 100_001) == LONG
    outcome = Outcome(
        served_model="maker/model",
        usage={
            "prompt_tokens": 100_001,
            "completion_tokens": 1_000,
            "prompt_tokens_details": {"cached_tokens": 100_000},
        },
    )
    found = cost_of(Chat(), outcome, model)
    assert found is not None
    assert found.cost_nanos == 7_500_500
    assert cost_of(Chat(), outcome, LONG) == found


def test_offer_prices_convert_decimal_and_ignore_nonstandard_lines() -> None:
    offer = make_offer(
        (
            Price(what="input", usd=Decimal("0.1")),
            Price(what="output", usd=Decimal("0.5")),
            Price(what="cache_read", usd=Decimal("0.01")),
            Price(what="cache_write", usd=Decimal("0.125")),
            Price(what="input", usd=Decimal("9"), when=When(tier="fast")),
            Price(what="input", usd=Decimal("9"), when=When(batch=True)),
            Price(what="input", usd=Decimal("9"), when=When(region="us")),
            Price(what="input", usd=Decimal("9"), when=When(detail="high")),
            Price(
                what="input",
                usd=Decimal("9"),
                when=When(hours=(Hours(start=0, end=1440),)),
            ),
            Price(what="input", usd=Decimal("9"), per="request"),
            Price(what="cache_write", usd=Decimal("9"), when=When(kept_minutes=30)),
            Price(what="input", usd=Decimal("0.5"), when=When(above_tokens=100_000)),
            Price(what="output", usd=Decimal("2.5"), when=When(above_tokens=100_000)),
            Price(what="cache_read", usd=Decimal("0.05"), when=When(above_tokens=100_000)),
            Price(
                what="cache_write",
                usd=Decimal("0.625"),
                when=When(above_tokens=100_000, kept_minutes=5),
            ),
        )
    )
    assert price_from_offer(offer, 100_000) == TokenPrice(
        input=BASE.input,
        output=BASE.output,
        cache_read=BASE.cache_read,
        cache_write=BASE.cache_write,
        cache_write_1h=200_000_000,
    )
    assert price_from_offer(offer, 100_001) == TokenPrice(
        input=LONG.input,
        output=LONG.output,
        cache_read=LONG.cache_read,
        cache_write=LONG.cache_write,
        cache_write_1h=1_000_000_000,
    )


def test_offer_decimal_prices_become_exact_nanos_without_float_error() -> None:
    offer = make_offer(
        (
            Price(what="input", usd=Decimal("0.1")),
            Price(what="output", usd=Decimal("0.2")),
            Price(what="cache_read", usd=Decimal("0.000000001")),
            Price(what="cache_write", usd=Decimal("0.0000000001")),
        )
    )
    assert price_from_offer(offer, 1) == TokenPrice(
        input=100_000_000,
        output=200_000_000,
        cache_read=1,
        cache_write=1,
        cache_write_1h=200_000_000,
    )
    outcome = Outcome(
        usage={
            "prompt_tokens": 1_000_000,
            "completion_tokens": 1_000_000,
            "prompt_tokens_details": {"cached_tokens": 1_000_000},
        }
    )
    found = cost_of(Chat(), outcome, offer)
    assert found is not None
    assert found.cost_nanos == 200_000_000 + token_cost_ceiling(1_000_000, 1)


def test_missing_cache_prices_fall_back_to_input() -> None:
    offer = make_offer(
        (
            Price(what="input", usd=Decimal("0.1")),
            Price(what="output", usd=Decimal("0.5")),
        )
    )
    prices = price_from_offer(offer, 1_000_000)
    assert prices == TokenPrice(
        input=100_000_000,
        output=500_000_000,
        cache_read=100_000_000,
        cache_write=100_000_000,
        cache_write_1h=200_000_000,
    )
    outcome = Outcome(
        usage={
            "prompt_tokens": 1_000_000,
            "completion_tokens": 0,
            "prompt_tokens_details": {"cached_tokens": 400_000},
        }
    )
    found = cost_of(Chat(), outcome, prices)
    assert found is not None
    assert found.cost_nanos == 100_000_000


def test_token_price_equality_and_hash_include_the_one_hour_price() -> None:
    plain = TokenPrice(1, 1, 1, 1)
    hour = TokenPrice(1, 1, 1, 1, cache_write_1h=2)
    other = TokenPrice(1, 1, 1, 1, cache_write_1h=999)
    assert hour != plain
    assert hour != other
    assert hour == TokenPrice(1, 1, 1, 1, cache_write_1h=2)
    assert hash(hour) == hash(TokenPrice(1, 1, 1, 1, cache_write_1h=2))
    assert len({plain, hour, other}) == 3


def test_missing_input_or_output_prices_are_unavailable() -> None:
    assert price_from_offer(make_offer((Price(what="input", usd=Decimal("0.1")),)), 10) is None
    assert price_from_offer(make_offer((Price(what="output", usd=Decimal("0.5")),)), 10) is None
    assert price_from_offer(make_offer(()), 10) is None


def test_offer_price_too_large_for_nanos_is_unavailable() -> None:
    offer = make_offer(
        (
            Price(what="input", usd=Decimal("10000000000")),
            Price(what="output", usd=Decimal("1")),
        )
    )
    assert price_from_offer(offer, 1) is None


@pytest.mark.parametrize(
    ("fmt", "usage"),
    [
        (Chat(), {"prompt_tokens": 10}),
        (Chat(), {"completion_tokens": 10}),
        (Responses(), {"input_tokens": 10}),
        (Responses(), {"output_tokens": 10}),
        (Messages(), {"input_tokens": 10}),
        (Messages(), {"output_tokens": 10}),
        (Chat(), {}),
    ],
)
def test_missing_input_or_output_tokens_return_none(fmt: Format, usage: dict[str, Any]) -> None:
    assert cost_of(fmt, Outcome(usage=usage), BASE) is None


def test_missing_prices_return_none() -> None:
    outcome = Outcome(usage={"prompt_tokens": 10, "completion_tokens": 5})
    assert cost_of(Chat(), outcome, None) is None


def test_fractional_costs_round_up_for_each_component() -> None:
    prices = TokenPrice(
        input=333_333_333,
        output=999_999_999,
        cache_read=1,
        cache_write=1,
    )
    outcome = Outcome(
        usage={
            "prompt_tokens": 3,
            "completion_tokens": 1,
            "prompt_tokens_details": {"cached_tokens": 1, "cache_write_tokens": 1},
        }
    )
    found = cost_of(Chat(), outcome, prices)
    assert found is not None
    assert found.cost_nanos == 334 + 1_000 + 1 + 1


def test_cached_tokens_above_input_never_make_a_negative_cost() -> None:
    outcome = Outcome(
        usage={
            "prompt_tokens": 100,
            "completion_tokens": 10,
            "prompt_tokens_details": {"cached_tokens": 150},
        }
    )
    found = cost_of(Chat(), outcome, BASE)
    assert found is not None
    assert found.cost_nanos == 0 + 5_000 + 1_500


@pytest.mark.parametrize(
    ("fmt", "usage"),
    [
        (Chat(), {"prompt_tokens": 0, "completion_tokens": 0}),
        (Responses(), {"input_tokens": 0, "output_tokens": 0}),
        (Messages(), {"input_tokens": 0, "output_tokens": 0}),
    ],
)
def test_reported_zero_tokens_cost_zero(fmt: Format, usage: dict[str, Any]) -> None:
    assert cost_of(fmt, Outcome(served_model="m", usage=usage), BASE) == Usage(
        cost_nanos=0,
        served_model="m",
        input_tokens=0,
        output_tokens=0,
    )


@pytest.mark.parametrize(
    "usage",
    [
        {"prompt_tokens": False, "completion_tokens": 0},
        {"prompt_tokens": 0, "completion_tokens": False},
        {"prompt_tokens": 0.0, "completion_tokens": 0.0},
        {"prompt_tokens": "0", "completion_tokens": "0"},
    ],
)
def test_zero_must_be_a_true_integer_count(usage: dict[str, Any]) -> None:
    assert cost_of(Chat(), Outcome(usage=usage), BASE) is None


class _Counts(Format):
    name = "counts"
    path = "/counts"
    limit_field = "max_tokens"
    fields = frozenset()
    tool_kinds = ()

    def __init__(self, counts: tuple[int | None, int | None, int | None, int | None] | None):
        self._counts = counts

    def token_usage(
        self, outcome: Outcome
    ) -> tuple[int | None, int | None, int | None, int | None] | None:
        return self._counts


def test_cost_of_rejects_a_format_returning_a_boolean_count() -> None:
    assert cost_of(_Counts((False, 0, None, None)), Outcome(), BASE) is None
    assert cost_of(_Counts((0, 0, False, None)), Outcome(), BASE) is None
    assert cost_of(_Counts((0, 0, None, False)), Outcome(), BASE) is None
    assert cost_of(_Counts((1, 1, -1, None)), Outcome(), BASE) is None
    assert cost_of(_Counts((0, 0, None, None)), Outcome(), BASE) == Usage(
        cost_nanos=0,
        input_tokens=0,
        output_tokens=0,
    )


def test_model_prices_in_any_order_use_the_longest_applicable_tier() -> None:
    model = Model(
        id="maker/model",
        prices=(
            Prices(
                above_tokens=100_000,
                input=LONG.input,
                output=LONG.output,
                cache_read=LONG.cache_read,
                cache_write=LONG.cache_write,
            ),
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
    assert price_from_model(model, 100_000) == BASE
    assert price_from_model(model, 100_001) == LONG
