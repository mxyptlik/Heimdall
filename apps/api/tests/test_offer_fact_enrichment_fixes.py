"""Regression tests for the Task 2 verification findings."""

from datetime import timedelta
from decimal import Decimal
from typing import Any

import pytest

from heimdall_api.catalog import SCORECARD, read_cards
from heimdall_api.offer import Price, When
from heimdall_api.offer_catalog import offer_problem
from heimdall_api.offer_matching import match_card
from heimdall_api.sources import anthropic, fill, model_prices, openai

from .test_offer_fact_enrichment import (
    ANTHROPIC_LIST,
    NOW,
    OPENAI_LIST,
    exact,
    facts,
    pair,
    prices_of,
)


def test_unverified_cache_prices_are_not_copied_from_the_price_list() -> None:
    (offer,) = openai.read_models(OPENAI_LIST, NOW).offers
    priced, known = pair(offer)

    bad_read = tuple(
        p.model_copy(update={"usd": Decimal("0.08")})
        if p.what == "cache_read" and p.when.above_tokens is None
        else p
        for p in priced.prices
    )
    filled = fill.fill(offer, priced.model_copy(update={"prices": bad_read}), known)
    assert filled.prices
    assert ("cache_read", None, None) not in prices_of(filled)
    assert prices_of(filled)["input", None, None] == Decimal(8)
    assert filled.sources["prices"] == "model-prices"

    bad_write = tuple(
        p.model_copy(update={"usd": Decimal("0.08")})
        if p.what == "cache_write" and p.when.above_tokens is None
        else p
        for p in priced.prices
    )
    filled = fill.fill(offer, priced.model_copy(update={"prices": bad_write}), known)
    assert filled.prices
    assert ("cache_write", None, None) not in prices_of(filled)

    without_cache = tuple(
        p for p in known.prices if not (p.what == "cache_read" and p.when.above_tokens is None)
    )
    filled = fill.fill(offer, priced, known.model_copy(update={"prices": without_cache}))
    assert filled.prices and ("cache_read", None, None) not in prices_of(filled)


def test_unverified_or_disagreeing_tier_disables_the_model_price() -> None:
    (offer,) = openai.read_models(OPENAI_LIST, NOW).offers
    priced, known = pair(offer)
    card = match_card(offer, read_cards(SCORECARD))
    assert card is not None

    bad_tier = tuple(
        p.model_copy(update={"usd": Decimal("1")})
        if p.when.above_tokens is not None and p.what == "input"
        else p
        for p in priced.prices
    )
    filled = fill.fill(offer, priced.model_copy(update={"prices": bad_tier}), known)
    assert filled.prices == ()
    assert offer_problem(filled, card) is not None

    without_tier = tuple(p for p in known.prices if p.when.above_tokens is None)
    filled = fill.fill(offer, priced, known.model_copy(update={"prices": without_tier}))
    assert filled.prices == ()
    assert offer_problem(filled, card) is not None


def test_models_dev_extra_prices_are_never_added_to_the_price_list() -> None:
    (offer,) = anthropic.read_models(ANTHROPIC_LIST, NOW).offers
    priced, known = pair(offer)
    extra = Price(what="input", usd=Decimal("4"), when=When(above_tokens=1))
    facts_with_extra = known.model_copy(update={"prices": (*known.prices, extra)})
    filled = fill.fill(offer, priced, facts_with_extra)
    assert all(p.when.above_tokens is None for p in filled.prices)
    assert not any(p.when.above_tokens == 1 for p in filled.prices)


def test_models_dev_extreme_price_is_dropped_without_an_overflow() -> None:
    data = facts()
    model = data["openai"]["models"]["gpt-6.3-astra"]
    model["cost"]["input"] = "1e2000000"
    reading = fill.read_facts(exact(data), NOW)
    offer = next(item for item in reading.offers if item.id == "openai/gpt-6.3-astra")
    assert ("input", None, None) not in prices_of(offer)
    assert offer.limits.context == 1050000


def test_believable_returns_false_when_comparison_would_overflow() -> None:
    (offer,) = openai.read_models(OPENAI_LIST, NOW).offers
    priced, known = pair(offer)
    huge = known.model_copy(
        update={
            "prices": tuple(
                p.model_copy(update={"usd": Decimal("1e2000000")}) if p.what == "input" else p
                for p in known.prices
            )
        }
    )
    assert fill._believable(priced, huge) is False
    assert fill.fill(offer, priced, huge).prices == ()


def test_missing_modalities_stay_unknown_and_temperature_fills_settings() -> None:
    data = facts()
    model = data["openai"]["models"]["gpt-6.3-astra"]
    del model["modalities"]
    model["temperature"] = True
    reading = fill.read_facts(exact(data), NOW)
    known = next(item for item in reading.offers if item.id == "openai/gpt-6.3-astra")
    assert known.reads is None and known.writes is None
    assert known.can.settings == ("temperature",)

    (offer,) = openai.read_models(OPENAI_LIST, NOW).offers
    priced, _ = pair(offer)
    filled = fill.fill(offer, priced, known)
    assert filled.reads is None and filled.writes is None
    assert "reads" not in filled.sources and "writes" not in filled.sources
    assert filled.can.settings == ("temperature",)
    assert filled.sources["can.settings"] == "models-dev"

    known_empty = known.model_copy(update={"reads": frozenset(), "writes": frozenset()})
    filled = fill.fill(offer, priced, known_empty)
    assert filled.reads == frozenset() and filled.writes == frozenset()


def test_price_period_limits_reject_before_working_through_the_list() -> None:
    periods = [
        {"start": f"{year}-01-01T00:00:00Z", "rates": {"input": 4.0, "output": 20.0}}
        for year in range(2027, 2027 + model_prices.MOST_ANNOUNCED + 1)
    ]
    future_and_bad: list[Any] = [
        {"start": None, "rates": {"input": 4.0, "output": 20.0}},
        *periods,
        "not an object",
    ]
    data = {
        "schema": 2,
        "prices": {
            "openai": {"m": {"standard": [{"start": None, "rates": {"input": 8, "output": 40}}]}},
            "anthropic": {
                "a": {"standard": future_and_bad},
                "good": {"standard": [{"start": None, "rates": {"input": 4, "output": 20}}]},
            },
            "google": {"g": {"standard": [{"start": None, "rates": {"input": 3, "output": 9}}]}},
        },
    }
    reading = fill.read_prices(exact(data), NOW)
    assert "too many announced prices" in dict(reading.skipped)["anthropic/a"]

    too_many = [
        {"start": f"{year}-01-01T00:00:00Z", "rates": {"input": 4.0, "output": 20.0}}
        for year in range(1900, 1900 + model_prices.MOST_PERIODS + 1)
    ]
    too_many_data = {
        "schema": 2,
        "prices": {
            "openai": {"m": {"standard": [{"start": None, "rates": {"input": 8, "output": 40}}]}},
            "anthropic": {
                "a": {"standard": ["not an object", *too_many]},
                "good": {"standard": [{"start": None, "rates": {"input": 4, "output": 20}}]},
            },
            "google": {"g": {"standard": [{"start": None, "rates": {"input": 3, "output": 9}}]}},
        },
    }
    reading = fill.read_prices(exact(too_many_data), NOW)
    assert "too many price periods" in dict(reading.skipped)["anthropic/a"]


def test_a_repeated_price_period_start_is_refused() -> None:
    repeated = [
        {"start": None, "rates": {"input": 4.0, "output": 20.0}},
        {"start": None, "rates": {"input": 5.0, "output": 25.0}},
    ]
    data = {
        "schema": 2,
        "prices": {
            "openai": {"m": {"standard": [{"start": None, "rates": {"input": 8, "output": 40}}]}},
            "anthropic": {
                "a": {"standard": repeated},
                "good": {"standard": [{"start": None, "rates": {"input": 4, "output": 20}}]},
            },
            "google": {"g": {"standard": [{"start": None, "rates": {"input": 3, "output": 9}}]}},
        },
    }
    parsed = exact(data)
    found = {offer.id: offer for offer in fill.read_prices(parsed, NOW).offers}
    assert found["anthropic/a"].prices == ()
    assert found["anthropic/good"].prices
    assert "repeated" in dict(fill.read_prices(parsed, NOW).skipped)["anthropic/a"]


def test_models_dev_price_list_accepts_exactly_most_entries() -> None:
    good = {"standard": [{"start": None, "rates": {"input": 4, "output": 20}}]}
    within = {
        "schema": 2,
        "prices": {"openai": {f"m{n}": good for n in range(model_prices.MOST_ENTRIES)}},
    }
    reading = model_prices.read_prices(within, frozenset({"openai"}), NOW)
    assert len(reading.offers) == model_prices.MOST_ENTRIES
    over = {
        "schema": 2,
        "prices": {"openai": {f"m{n}": good for n in range(model_prices.MOST_ENTRIES + 1)}},
    }
    with pytest.raises(ValueError, match="too many"):
        model_prices.read_prices(over, frozenset({"openai"}), NOW)


@pytest.mark.parametrize(
    ("offset", "ok"),
    [
        (timedelta(0), True),
        (-model_prices.OLDEST, True),
        (-model_prices.OLDEST - timedelta(seconds=1), False),
        (timedelta(seconds=1), False),
        (timedelta(days=1), False),
    ],
)
def test_price_list_timestamp_must_be_confirmed_and_not_in_the_future(
    offset: timedelta, ok: bool
) -> None:
    latest = {"sha256": "a" * 64, "published_at": (NOW + offset).isoformat()}
    if ok:
        assert model_prices.published_at(latest, NOW) == NOW + offset
    else:
        with pytest.raises(ValueError):
            model_prices.published_at(latest, NOW)
