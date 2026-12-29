"""Prices and facts that a provider leaves out, and what happens when they are missing."""

import json
import threading
from collections.abc import AsyncIterator, Sequence
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from hashlib import sha256
from typing import Any

import asyncpg
import httpx
import pytest

from heimdall_api import db
from heimdall_api.catalog import SCORECARD, read_cards
from heimdall_api.model_identity import offer_card_model
from heimdall_api.offer import Limits, Offer, Price, When
from heimdall_api.offer_catalog import model_for_offer, offer_problem
from heimdall_api.offer_matching import match_card
from heimdall_api.offer_store import LostLease, OfferStore
from heimdall_api.refresh import Refresher
from heimdall_api.sources import (
    BY_CONNECTION,
    REFERENCES,
    SOURCES,
    anthropic,
    fill,
    google,
    model_prices,
    openai,
)

from .conftest import new_database

NOW = datetime(2026, 12, 25, 12, tzinfo=UTC)
CARDS = read_cards(SCORECARD)
KEYS = {"openai": "sk-test", "anthropic": "sk-test", "google-ai-studio": "sk-test"}


def period(start: str | None = None, **rates: Any) -> dict[str, Any]:
    return {"start": start, "rates": {"source": "https://example.com", **rates}}


def price_list(**changes: Any) -> dict[str, Any]:
    """The real shape and prices of 2026-12-25, for one model of each provider."""
    prices: dict[str, Any] = {
        "openai": {
            "gpt-6.3-astra": {
                "standard": [
                    period(
                        input=8.0,
                        output=40.0,
                        cache_read=0.4,
                        cache_write=10.0,
                        cache_write_1h_multiple=2.5,
                        tiers=[
                            {
                                "above": 272000,
                                "input": 16.0,
                                "output": 60.0,
                                "cache_read": 0.8,
                                "cache_write": 20.0,
                            }
                        ],
                    )
                ]
            }
        },
        "anthropic": {
            "claude-opus-5-6": {
                "standard": [
                    period(
                        input=4.0,
                        output=20.0,
                        cache_read=0.2,
                        cache_write=5.0,
                        cache_write_1h_multiple=2.0,
                    )
                ]
            }
        },
        "google": {
            "gemini-3.8-flash": {
                "standard": [
                    period(input=3.0, output=9.0),
                    period("2026-11-12T05:14:49Z", input=0.75, output=3.75, cache_read=0.075),
                    period("2027-01-01T00:00:00Z", input=1.5, output=7.5, cache_read=0.15),
                ]
            }
        },
    }
    return {"schema": 2, "prices": prices | changes}


def facts(**changes: Any) -> dict[str, Any]:
    def model(name: str, context: int, usd: tuple[float, ...]) -> dict[str, Any]:
        return {
            "id": name,
            "name": name,
            "canonical_model_id": "somebody/else",
            "family": "other",
            "reasoning": True,
            "reasoning_options": [{"type": "effort", "values": ["low", "high"]}],
            "tool_call": True,
            "structured_output": True,
            "modalities": {"input": ["text", "image"], "output": ["text"]},
            "limit": {"context": context, "output": 64000},
            "cost": dict(zip(("input", "output", "cache_read", "cache_write"), usd, strict=False)),
        }

    found = {
        "openai": {"models": {"gpt-6.3-astra": model("gpt-6.3-astra", 1050000, (8, 40, 0.4, 10))}},
        "anthropic": {
            "models": {"claude-opus-5-6": model("claude-opus-5-6", 1000000, (4, 20, 0.2, 5))}
        },
        # models.dev really was twice Google's own price on this day.
        "google": {
            "models": {"gemini-3.8-flash": model("gemini-3.8-flash", 1048576, (1.5, 7.5, 0.15))}
        },
    }
    return found | changes


def prices_of(offer: Offer) -> dict[tuple[str, int | None, int | None], Decimal]:
    return {(p.what, p.when.above_tokens, p.when.kept_minutes): p.usd for p in offer.prices}


def exact(data: Any) -> Any:
    return json.loads(json.dumps(data), parse_float=Decimal)


def read(data: Any, at: datetime = NOW) -> dict[str, Offer]:
    return {offer.id: offer for offer in fill.read_prices(exact(data), at).offers}


OPENAI_LIST = {
    "object": "list",
    "data": [{"id": "gpt-6.3-astra", "object": "model", "created": 1, "owned_by": "system"}],
}
ANTHROPIC_LIST = {
    "data": [
        {
            "id": "claude-opus-5-6",
            "type": "model",
            "display_name": "Claude Opus 5.6",
            "created_at": "2026-12-21T00:00:00Z",
            "max_input_tokens": 1000000,
            "max_tokens": 128000,
        }
    ]
}
GOOGLE_LIST = {
    "models": [
        {
            "name": "models/gemini-3.8-flash",
            "displayName": "Gemini 3.8 Flash",
            "inputTokenLimit": 1048576,
            "outputTokenLimit": 65536,
            "supportedGenerationMethods": ["generateContent"],
        }
    ]
}


# --- The price list ------------------------------------------------------------------------


def test_the_price_in_force_today_is_used_and_an_announced_one_waits() -> None:
    today = prices_of(read(price_list())["google/gemini-3.8-flash"])
    assert today["input", None, None] == Decimal("0.75")
    new_year = datetime(2027, 1, 1, tzinfo=UTC)
    later = prices_of(read(price_list(), new_year)["google/gemini-3.8-flash"])
    assert (later["input", None, None], later["output", None, None]) == (
        Decimal("1.5"),
        Decimal("7.5"),
    )


def test_long_prompts_and_hour_long_writes_keep_their_own_prices() -> None:
    found = read(price_list())
    astra = prices_of(found["openai/gpt-6.3-astra"])
    assert astra["input", 272000, None] == 16 and astra["output", 272000, None] == 60
    assert ("cache_write", None, 60) not in astra
    assert prices_of(found["anthropic/claude-opus-5-6"])["cache_write", None, 60] == 8


SHORT = {"input": 0.1, "output": 0.5, "cache_read": 0.01, "cache_write": 0.125}
LONG = {"input": 0.5, "output": 2.5, "cache_read": 0.05, "cache_write": 0.625}


def haiku(
    ours: dict[str, float] = LONG, theirs: dict[str, Any] | None = None
) -> tuple[Offer, Offer]:
    """A model with a long-prompt price five times its short one, as both lists have it."""
    name = "claude-haiku-5-5"
    ours_rates: dict[str, Any] = {
        **SHORT,
        "cache_write_1h_multiple": 2.0,
        "tiers": [{"above": 100000, **ours}],
    }
    listed = price_list(anthropic={name: {"standard": [period(**ours_rates)]}})
    data = facts()
    cost = SHORT | ({"tiers": [{"tier": {"type": "context", "size": 100000}, **LONG}]})
    model = data["anthropic"]["models"]["claude-opus-5-6"] | {"id": name}
    model["cost"] = cost if theirs is None else SHORT | theirs
    data["anthropic"]["models"] = {name: model}
    other = {o.id: o for o in fill.read_facts(exact(data), NOW).offers}[f"anthropic/{name}"]
    return read(listed)[f"anthropic/{name}"], other


def filled(priced: Offer, other: Offer) -> bool:
    (offer,) = anthropic.read_models(ANTHROPIC_LIST, NOW).offers
    offer = offer.model_copy(update={"id": other.id.partition("/")[2]})
    return bool(fill.fill(offer, priced, other).prices)


@pytest.mark.parametrize("what", ["input", "output", "cache_read", "cache_write"])
@pytest.mark.parametrize("factor", [101.0, 4.5, 1.0])
def test_long_prompt_prices_are_checked_against_the_same_length(what: str, factor: float) -> None:
    theirs = {**LONG, what: LONG[what] * factor}
    tier = {"tier": {"type": "context", "size": 100000}, **theirs}
    assert filled(*haiku(theirs={"tiers": [tier]})) is (factor == 1.0)


def test_the_older_models_dev_long_price_is_checked_too() -> None:
    over = {"tiers": [], "context_over_200k": {"input": 50, "output": 250}}
    priced, other = haiku(theirs=over)
    at_200k = tuple(
        p.model_copy(update={"when": p.when.model_copy(update={"above_tokens": 200000})})
        if p.when.above_tokens
        else p
        for p in priced.prices
    )
    assert not filled(priced.model_copy(update={"prices": at_200k}), other)


@pytest.mark.parametrize(
    "theirs",
    [
        {},
        {"tiers": [{"tier": {"type": "context", "size": 200000}, "input": 9}]},
        {"tiers": [{"tier": {"type": "context", "size": 100000}, "input": 0.5}]},
    ],
)
def test_without_a_long_price_to_compare_only_an_absurd_one_is_refused(
    theirs: dict[str, Any],
) -> None:
    assert filled(*haiku(theirs=theirs))
    for what in ("output", "cache_read", "cache_write"):
        assert not filled(*haiku({**LONG, what: SHORT[what] * 11}, theirs))


def test_long_prompts_have_their_own_hour_long_write_price() -> None:
    found = prices_of(haiku()[0])
    assert found["cache_write", None, 60] == Decimal("0.2")
    assert found["cache_write", 100000, 60] == 1
    dearer = prices_of(haiku({**LONG, "cache_write": 1.5})[0])
    assert dearer["cache_write", 100000, 60] == Decimal("1.5")
    unwritten = {name: usd for name, usd in LONG.items() if name != "cache_write"}
    short: dict[str, Any] = {"input": 0.1, "output": 0.5, "cache_write_1h_multiple": 3.0}
    rates = period(**short, tiers=[{"above": 100000, **unwritten}])
    listed = read(price_list(anthropic={"m": {"standard": [rates]}}))
    assert prices_of(listed["anthropic/m"])["cache_write", 100000, 60] == Decimal("1.5")


@pytest.mark.parametrize(
    "rates",
    [
        {"input": 0, "output": 0},
        {"input": 0.004, "output": 0.02},
        {"input": 4.0},
        {"input": -4.0, "output": 20.0},
        {"input": 4000.0, "output": 20000.0},
        {"input": "four", "output": 20.0},
        {"input": 4.0, "output": 20.0, "cache_read": "cheap"},
        {"input": 4.0, "output": 20.0, "tiers": [{"above": 200000, "input": 8.0}]},
        {"input": 4.0, "output": 20.0, "tiers": [{"input": 8.0, "output": 30.0}]},
        {"input": 4.0, "output": 20.0, "tiers": [{"above": 9, "input": 0, "output": 0}]},
        {"input": 4.0, "output": 20.0, "tiers": [{"above": 9, "input": 0.4, "output": 20.0}]},
        {"input": 4.0, "output": 20.0, "tiers": {"above": 9, "input": 8.0, "output": 30.0}},
        {
            "input": 4.0,
            "output": 20.0,
            "cache_read": 0.4,
            "tiers": [{"above": 9, "input": 8.0, "output": 30.0}],
        },
        {
            "input": 4.0,
            "output": 20.0,
            "tiers": [{"above": n, "input": 8.0, "output": 30.0} for n in range(1, 60)],
        },
        {
            "input": 4.0,
            "output": 20.0,
            "cache_read": 0.4,
            "tiers": [{"above": 9, "input": 8.0, "output": 30.0, "cache_read": 0.08}],
        },
        {
            "input": 4.0,
            "output": 20.0,
            "tiers": [{"above": 10**4000, "input": 8.0, "output": 30.0}],
        },
        {"input": 4.0, "output": 20.0, "cache_read": 0},
        {"input": 4.0, "output": 20.0, "cache_write": 0.004},
        {"input": 4.0, "output": 20.0, "cache_write_1h_multiple": 0},
    ],
)
def test_a_price_that_cannot_be_right_is_no_price(rates: dict[str, Any]) -> None:
    good = price_list()["prices"]["anthropic"]
    data = price_list(anthropic=good | {"claude-odd-1": {"standard": [period(**rates)]}})
    reading = fill.read_prices(exact(data), NOW)
    assert "anthropic/claude-odd-1" in dict(reading.skipped)
    found = {offer.id: offer.prices for offer in reading.offers}
    assert found["anthropic/claude-odd-1"] == () and found["anthropic/claude-opus-5-6"]


def test_a_start_date_that_cannot_exist_loses_only_that_model() -> None:
    odd = {"standard": [period("0001-01-01T00:00:00+05:00", input=4.0, output=20.0)]}
    good = price_list()["prices"]["anthropic"]
    found = read(price_list(anthropic=good | {"odd": odd}))
    assert found["anthropic/odd"].prices == () and found["anthropic/claude-opus-5-6"].prices


def test_an_announced_price_that_makes_no_sense_ends_todays_and_nothing_else() -> None:
    twice = [{"above": 9, "input": 8.0, "output": 40.0}] * 2
    odd = {
        "standard": [
            period(input=4.0, output=20.0),
            period("2027-01-01T00:00:00Z", input=4.0, output=20.0, tiers=twice),
        ]
    }
    good = price_list()["prices"]["anthropic"]
    found = read(price_list(anthropic=good | {"odd": odd}))
    assert found["anthropic/odd"].prices != ()
    assert found["anthropic/odd@2027-01-01T00:00:00+00:00"].prices == ()
    assert "anthropic/claude-opus-5-6" in found


def test_a_model_with_endless_announcements_has_no_price() -> None:
    many = [period(f"{year}-01-01T00:00:00Z", input=4.0, output=20.0) for year in range(2027, 2047)]
    odd = {"standard": [period(input=4.0, output=20.0), *many]}
    good = price_list()["prices"]["anthropic"]
    found = read(price_list(anthropic=good | {"odd": odd}))
    assert found["anthropic/odd"].prices == ()
    assert not [name for name in found if name.startswith("anthropic/odd@")]


def test_an_endless_list_is_refused_whole() -> None:
    good = price_list()["prices"]["openai"]["gpt-6.3-astra"]
    with pytest.raises(ValueError, match="too many"):
        read(price_list(openai={f"m{n}": good for n in range(3000)}))
    only, full = frozenset({"openai"}), {f"m{n}": good for n in range(1000)}
    assert len(model_prices.read_prices(exact(price_list(openai=full)), only, NOW).offers) == 1000
    with pytest.raises(ValueError, match="too many"):
        model_prices.read_prices(exact(price_list(openai=full | {"more": good})), only, NOW)
    later = [
        period(f"{year}-01-01T00:00:00Z", input=8.0, output=40.0) for year in range(2027, 2035)
    ]
    with pytest.raises(ValueError, match="too many"):
        both = {"standard": [*good["standard"], *later]}
        read(price_list(openai={f"m{n}": both for n in range(200)}))
    model = facts()["openai"]["models"]["gpt-6.3-astra"]
    many = {f"m{n}": model | {"id": f"m{n}"} for n in range(3000)}
    with pytest.raises(ValueError, match="too many"):
        fill.read_facts(exact(facts(openai={"models": many})), NOW)
    levels = [{"type": "effort", "values": [f"level-{n}" for n in range(200_000)]}]
    huge = {"gpt-6.3-astra": model | {"reasoning_options": levels}}
    with pytest.raises(ValueError, match="too large"):
        fill.read_facts(exact(facts(openai={"models": huge})), NOW)


def test_only_the_models_of_models_dev_are_read_and_not_too_many() -> None:
    data = facts()
    data["openai"] |= {f"extra-{n}": n for n in range(1000)}
    for offer in fill.read_facts(exact(data), NOW).offers:
        assert not [name for name in offer.not_understood if "extra" in name]
    data["openai"]["models"] = {f"m{n}": {} for n in range(1500)}
    with pytest.raises(ValueError, match="too many"):
        fill.read_facts(exact(data), NOW)


def test_only_what_is_used_of_a_model_is_kept() -> None:
    data = facts()
    model = data["openai"]["models"]["gpt-6.3-astra"]
    plain = fill.read_facts(exact(data), NOW).offers
    # Numbers that share one hash would make every later look at the offer slow.
    sizes = [{"tier": {"size": 1000 + n * (2**61 - 1)}, "input": 1} for n in range(1, 300)]
    model["cost"] |= {"tiers": sizes, "context_over_200k": {"other": 1}}
    model["experimental"] = {"modes": {"fast": {"cost": {"input": 1}}}}
    model["limit"]["other"] = model["surprise"] = {"a": 1}
    assert fill.read_facts(exact(data), NOW).offers == plain
    assert plain[-1].limits.context and plain[-1].can.effort and len(plain[-1].prices) == 4


def test_of_models_devs_long_prices_only_a_few_with_a_real_length_are_kept() -> None:
    data = facts()
    model = data["openai"]["models"]["gpt-6.3-astra"]
    line = {"input": 16, "other": 1}
    odd = [None, True, 0, -1, 10**30, "1000"]
    tiers = [{"tier": {"size": size}, **line} for size in odd]
    tiers += [{"tier": {"type": "other", "size": 5}, **line}]
    tiers += [{"tier": {"size": 1000 + n}, **line} for n in range(50)]
    model["cost"] |= {"tiers": tiers}
    (offer,) = [
        o for o in fill.read_facts(exact(data), NOW).offers if o.id == "openai/gpt-6.3-astra"
    ]
    lengths = [p.when.above_tokens for p in offer.prices if p.when.above_tokens is not None]
    assert lengths == [1000] and len(offer.prices) == 5


def test_old_prices_do_not_count_towards_the_limit() -> None:
    old = [period(f"{year}-01-01T00:00:00Z", input=4.0, output=20.0) for year in range(1900, 2020)]
    found = read(price_list(openai={f"m{n}": {"standard": old} for n in range(100)}))
    assert found["openai/m99"].prices


def test_a_provider_whose_prices_are_all_unreadable_refuses_the_list() -> None:
    bad = {"gpt-6.3-astra": {"standard": [period(input=0, output=0)]}}
    with pytest.raises(ValueError, match="no prices for openai"):
        read(price_list(openai=bad))


def test_an_ended_price_is_not_used() -> None:
    ended = {"standard": [period(input=4.0, output=20.0), {"start": "2026-12-01T00:00:00Z"}]}
    good = price_list()["prices"]["anthropic"]
    assert read(price_list(anthropic=good | {"old": ended}))["anthropic/old"].prices == ()


def test_pictures_that_cost_more_than_text_are_not_priced_as_text() -> None:
    rates = period(input=4.0, output=20.0, modalities={"image": {"input": 8.0, "output": 32.0}})
    offer = read(price_list(openai={"gpt-image": {"standard": [rates]}}))["openai/gpt-image"]
    found = prices_of(offer)
    assert found["image_input", None, None] == 8 and found["image_output", None, None] == 32


@pytest.mark.parametrize("data", [[], {}, price_list() | {"schema": 3}, price_list(openai={})])
def test_a_list_of_another_shape_is_refused_whole(data: Any) -> None:
    with pytest.raises(ValueError):
        fill.read_prices(exact(data), NOW)


@pytest.mark.parametrize(
    "latest",
    [
        {},
        {"sha256": "../../other", "published_at": "2026-12-25T11:00:00Z"},
        {"sha256": "a" * 64},
        {"sha256": "a" * 64, "published_at": "2026-12-22T11:00:00Z"},
        {"sha256": "a" * 64, "published_at": "2099-12-22T11:00:00Z"},
    ],
)
def test_a_price_list_that_has_stopped_is_refused(latest: dict[str, str]) -> None:
    with pytest.raises(ValueError):
        model_prices.snapshot(latest, NOW)


# --- Filling -------------------------------------------------------------------------------


def pair(offer: Offer) -> tuple[Offer, Offer]:
    item_id = f"{fill.PROVIDERS[offer.connection]}/{offer.id}"
    known = {found.id: found for found in fill.read_facts(exact(facts()), NOW).offers}
    return read(price_list())[item_id], known[item_id]


LISTS: list[tuple[Any, Any, str]] = [
    (openai, OPENAI_LIST, "openai/gpt-6.3-astra"),
    (anthropic, ANTHROPIC_LIST, "anthropic/claude-opus-5.6"),
    (google, GOOGLE_LIST, "google/gemini-3.8-flash"),
]


@pytest.mark.parametrize(("source", "reply", "card_id"), LISTS)
def test_each_provider_goes_from_unusable_to_priced(source: Any, reply: Any, card_id: str) -> None:
    (offer,) = source.read_models(reply, NOW).offers
    card = match_card(offer, CARDS)
    assert card is not None and card["model_id"] == card_id
    assert offer_problem(offer, card, model_id=card_id) is not None

    priced, known = pair(offer)
    full = fill.fill(offer, priced, known)
    assert offer_problem(full, card, model_id=card_id) is None
    assert match_card(full, CARDS) == card
    assert (full.id, full.maker, full.family, full.canonical_id) == (
        offer.id,
        offer.maker,
        offer.family,
        offer.canonical_id,
    )
    assert full.sources["prices"] == "model-prices"
    assert {who for name, who in full.sources.items() if name != "prices"} == {"models-dev"}
    # The dearest possible answer is held in full, at the price in force today.
    model = model_for_offer(full, card, model_id=card_id)
    assert model.worst_case(1000, 1000, hour_cache=False) >= int(
        (priced.prices[0].usd + priced.prices[1].usd) * 1_000_000
    )


def test_without_a_price_or_limit_the_model_stays_unused() -> None:
    (offer,) = openai.read_models(OPENAI_LIST, NOW).offers
    card = match_card(offer, CARDS)
    priced, known = pair(offer)
    # models.dev has a price here too. It must never be used as one.
    no_price = fill.fill(offer, None, known)
    assert no_price.prices == () and "prices" not in no_price.sources
    assert offer_problem(no_price, card) is not None
    assert offer_problem(fill.fill(offer, priced, None), card) is not None
    assert fill.fill(offer, None, None) == offer


def test_the_providers_own_word_wins() -> None:
    (offer,) = anthropic.read_models(ANTHROPIC_LIST, NOW).offers
    own = (Price(what="input", usd=Decimal(1)), Price(what="output", usd=Decimal(2)))
    offer = offer.model_copy(
        update={"prices": own, "can": offer.can.model_copy(update={"tools": False})}
    )
    full = fill.fill(offer, *pair(offer))
    assert full.prices == own and "prices" not in full.sources
    assert full.can.tools is False and full.can.structured_output is True
    assert full.limits.output == 128000 and "limits.output" not in full.sources


@pytest.mark.parametrize("factor", [Decimal("0.001"), Decimal("0.2"), Decimal(5)])
def test_lists_that_are_far_apart_give_no_price(factor: Decimal) -> None:
    (offer,) = openai.read_models(OPENAI_LIST, NOW).offers
    priced, known = pair(offer)
    wrong = tuple(p.model_copy(update={"usd": p.usd * factor}) for p in priced.prices)
    assert fill.fill(offer, priced.model_copy(update={"prices": wrong}), known).prices == ()


@pytest.mark.parametrize(
    ("cost", "used"),
    [
        ({"cache_read": 1.7}, False),
        ({"cache_read": 0.09}, False),
        ({"cache_write": 41}, False),
        ({"cache_read": 0.8, "cache_write": 5}, True),
        # Without the other list's word, only a price near that of new text is believed.
        ({"cache_read": None}, False),
        ({"cache_write": None}, True),
    ],
)
def test_the_price_of_stored_text_is_checked_too(cost: dict[str, Any], used: bool) -> None:
    data = facts()
    data["openai"]["models"]["gpt-6.3-astra"]["cost"] |= cost
    other = {o.id: o for o in fill.read_facts(exact(data), NOW).offers}["openai/gpt-6.3-astra"]
    offer = openai.read(OPENAI_LIST, NOW).offers[0]
    filled = fill.fill(offer, read(price_list())["openai/gpt-6.3-astra"], other)
    assert bool(filled.prices) is used


@pytest.mark.parametrize("huge", ["1e2000000", "1e30", 1e300])
def test_an_absurd_second_opinion_loses_only_its_own_model(huge: Any) -> None:
    data = facts()
    models = data["openai"]["models"]
    models["odd"] = models["gpt-6.3-astra"] | {"id": "odd", "cost": {"input": huge, "output": 40}}
    found = {offer.id: offer for offer in fill.read_facts(exact(data), NOW).offers}
    assert found["openai/odd"].prices == ()
    assert found["openai/gpt-6.3-astra"].prices


def test_a_price_without_a_second_opinion_is_not_used() -> None:
    (offer,) = openai.read_models(OPENAI_LIST, NOW).offers
    priced, known = pair(offer)
    assert fill.fill(offer, priced, None).prices == ()
    free = tuple(p.model_copy(update={"usd": Decimal(0)}) for p in known.prices)
    for prices in ((), free):
        assert fill.fill(offer, priced, known.model_copy(update={"prices": prices})).prices == ()


@pytest.mark.parametrize(
    "name", ["bad\0name", "gpt-6.3-astra ", "x" * 10_000, "model@2027-01-01T00:00:00+00:00"]
)
def test_a_name_that_cannot_be_kept_is_left_out(name: str) -> None:
    good = price_list()["prices"]["openai"]
    data = price_list(openai=good | {name: good["gpt-6.3-astra"]})
    reading = fill.read_prices(exact(data), NOW)
    assert "openai/gpt-6.3-astra" in {offer.id for offer in reading.offers}
    ((item_id, _),) = reading.skipped
    assert item_id.isprintable() and len(item_id) <= 160


def test_impossible_limits_are_not_filled() -> None:
    (offer,) = openai.read_models(OPENAI_LIST, NOW).offers
    priced, known = pair(offer)
    huge = known.model_copy(update={"limits": Limits(context=10**15, output=10**15)})
    assert fill.fill(offer, priced, huge).limits == Limits()
    longer = known.model_copy(update={"limits": Limits(context=1000, output=2000)})
    assert fill.fill(offer, priced, longer).limits == Limits(context=1000)


def test_openai_is_only_offered_in_the_format_its_newer_models_accept() -> None:
    (offer,) = openai.read_models(OPENAI_LIST, NOW).offers
    assert [door.format for door in fill.fill(offer, *pair(offer)).doors] == ["responses"]
    (claude,) = anthropic.read_models(ANTHROPIC_LIST, NOW).offers
    assert fill.fill(claude, *pair(claude)).doors == claude.doors


def test_a_context_below_the_providers_own_input_limit_is_not_filled() -> None:
    (offer,) = openai.read_models(OPENAI_LIST, NOW).offers
    priced, known = pair(offer)
    offer = offer.model_copy(update={"limits": Limits(input=1_000_000)})
    small = known.model_copy(update={"limits": Limits(context=200_000)})
    assert fill.fill(offer, priced, small).limits.context is None


def test_google_gets_no_effort_levels_yet() -> None:
    (offer,) = google.read_models(GOOGLE_LIST, NOW).offers
    assert fill.fill(offer, *pair(offer)).can.effort is None


def test_facts_about_another_model_or_provider_are_refused() -> None:
    (offer,) = openai.read_models(OPENAI_LIST, NOW).offers
    priced, known = pair(offer)
    with pytest.raises(ValueError):
        fill.fill(offer, priced.model_copy(update={"id": "google/gpt-6.3-astra"}), known)
    reseller = offer.model_copy(update={"connection": "vercel"})
    assert fill.fill(reseller, priced, known) == reseller


def test_the_lists_are_not_providers() -> None:
    assert not {s.connection for s in REFERENCES} & {s.connection for s in SOURCES}
    assert set(fill.PROVIDERS) < set(BY_CONNECTION)


# --- Names ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("offer_id", "card_id"),
    [
        ("claude-opus-5-6", "anthropic/claude-opus-5.6"),
        ("claude-haiku-4-5", "anthropic/claude-haiku-4.5"),
        ("claude-opus-5", None),
        ("claude-haiku-4-5-20251001", None),
        ("claude-opus-4-20250514", None),
        ("claude-3-5-haiku-latest", None),
        ("claude-opus-5-6-fast", None),
        ("Claude-Opus-5-6", None),
        ("gpt-5-6", None),
    ],
)
def test_only_claude_version_numbers_are_respelled(offer_id: str, card_id: str | None) -> None:
    assert offer_card_model("anthropic", offer_id) == card_id
    assert offer_card_model("openrouter", offer_id) is None


def test_a_claude_without_exactly_one_card_stays_unmatched() -> None:
    (offer,) = anthropic.read_models(ANTHROPIC_LIST, NOW).offers
    assert match_card(offer.model_copy(update={"id": "claude-opus-9-9"}), CARDS) is None
    twins = [card for card in CARDS if card["model_id"] == "anthropic/claude-opus-5.6"] * 2
    assert match_card(offer, twins) is None


@pytest.mark.parametrize(
    ("owner", "maker"),
    [("openai", "openai"), ("system", "openai"), ("openai-internal", "openai"), ("acme", "acme")],
)
def test_openais_names_for_itself_are_openai(owner: str, maker: str) -> None:
    reply = {"data": [{"id": "gpt-6.3-astra", "owned_by": owner}]}
    assert openai.read_models(reply, NOW).offers[0].maker == maker


# --- Refreshing ----------------------------------------------------------------------------


class World:
    """Stand-ins for every address, and a clock."""

    def __init__(self, pool: db.Database) -> None:
        self.now, self.prices, self.facts = NOW, price_list(), facts()
        self.down: set[str] = set()
        self.tampered = False
        self.asked: list[httpx.Request] = []
        self.alerts: list[str] = []
        self.client = httpx.AsyncClient(transport=httpx.MockTransport(self.answer))
        self.refresher = Refresher(
            pool,
            [BY_CONNECTION[name] for name in KEYS],
            self.client,
            clock=lambda: self.now,
            random_fraction=lambda: 0.5,
            keys=KEYS,
            alert=self.alert,
        )
        self.store = self.refresher.store

    async def alert(self, message: str) -> None:
        self.alerts.append(message)

    def answer(self, request: httpx.Request) -> httpx.Response:
        self.asked.append(request)
        host, path = request.url.host, request.url.path
        if host in self.down:
            return httpx.Response(503)
        if host == "raw.githubusercontent.com":
            body = json.dumps(self.prices).encode()
            if path.endswith("latest.json"):
                latest = {"sha256": sha256(body).hexdigest(), "published_at": self.now.isoformat()}
                return httpx.Response(200, json=latest)
            return httpx.Response(200, content=body + b" " if self.tampered else body)
        replies: dict[str, Any] = {
            "models.dev": self.facts,
            "api.openai.com": OPENAI_LIST,
            "api.anthropic.com": ANTHROPIC_LIST,
            "generativelanguage.googleapis.com": GOOGLE_LIST,
        }
        return httpx.Response(200, json=replies[host])

    async def run(self, after: timedelta = timedelta(0)) -> None:
        self.now += after
        await self.refresher.run_due()

    async def price(self, connection: str = "openai") -> Sequence[Price]:
        (offer,) = await self.store.present(connection)
        return offer.prices


PRICES, FACTS = "raw.githubusercontent.com", "models.dev"


@pytest.fixture
async def world() -> AsyncIterator[World]:
    async with new_database() as database:
        pool = await db.connect(database.url)
        try:
            await db.migrate(pool)
            found = World(pool)
            async with found.client:
                yield found
        finally:
            await pool.close()


async def test_a_refresh_fills_every_provider_and_stores_only_their_own_words(
    world: World,
) -> None:
    await world.run()
    for connection in KEYS:
        assert await world.price(connection)
        (raw,) = await world.store.present_raw(connection)
        assert raw.prices == () and raw.sources == {}
    # Another process reads the same stored lists.
    other = OfferStore(world.store._pool, clock=lambda: NOW)
    assert (await other.present("openai"))[0].prices == await world.price()
    for request in world.asked:
        if request.url.host in (PRICES, FACTS):
            assert not {"authorization", "x-api-key", "x-goog-api-key"} & set(request.headers)


async def test_a_new_price_shows_and_a_withdrawn_one_disappears(world: World) -> None:
    await world.run()
    models = world.prices["prices"]["openai"]
    models["gpt-6.3-astra"]["standard"][0]["rates"]["input"] = 6.0
    await world.run(timedelta(hours=2))
    assert (await world.price())[0].usd == 6
    models["gpt-other"] = models.pop("gpt-6.3-astra")
    await world.run(timedelta(hours=2))
    await world.run(timedelta(hours=2))
    assert await world.price() == ()
    changes = await world.store.changes("openai")
    assert changes == []


async def test_the_last_good_prices_last_seven_days_and_the_admin_hears_twice(
    world: World,
) -> None:
    await world.run()
    good = await world.price()
    world.down = {PRICES}
    seen: list[tuple[int, int]] = []
    for hour in range(1, 24 * 8):
        await world.run(timedelta(hours=1))
        if len(world.alerts) > len(seen):
            seen.append((hour, len(world.alerts)))
        if hour == 24 * 7:
            assert await world.price() == good
        if hour == 24 * 7 + 1:
            assert await world.price() == ()
    assert len(world.alerts) == 2
    assert 24 <= seen[0][0] <= 30 and 24 * 7 <= seen[1][0] <= 24 * 7 + 6
    assert "model-prices" in world.alerts[0] and "7 days" in world.alerts[1]

    world.down = set()
    await world.run(timedelta(hours=7))
    assert await world.price() == good


async def test_an_announced_price_begins_on_time_while_the_list_is_down(world: World) -> None:
    world.now = datetime(2026, 12, 31, 23, 30, tzinfo=UTC)
    await world.run()
    assert (await world.price("google-ai-studio"))[0].usd == Decimal("0.75")
    world.down = {PRICES}
    world.now = datetime(2027, 1, 1, tzinfo=UTC)
    assert (await world.price("google-ai-studio"))[0].usd == Decimal("1.5")
    world.down = set()
    await world.run(timedelta(hours=2))
    assert (await world.price("google-ai-studio"))[0].usd == Decimal("1.5")
    # Once the list has been read again, what it says now wins over the old announcement.
    periods = world.prices["prices"]["google"]["gemini-3.8-flash"]["standard"]
    periods[-1]["rates"]["input"] = 1.25
    await world.run(timedelta(hours=2))
    assert (await world.price("google-ai-studio"))[0].usd == Decimal("1.25")


@pytest.mark.parametrize("moved_to", [None, "2027-02-01T00:00:00Z"])
async def test_an_announcement_that_is_called_off_or_moved_does_not_begin(
    world: World, moved_to: str | None
) -> None:
    world.now = datetime(2026, 12, 31, 20, tzinfo=UTC)
    await world.run()
    periods = world.prices["prices"]["google"]["gemini-3.8-flash"]["standard"]
    if moved_to is None:
        periods.pop()
    else:
        periods[-1]["start"] = moved_to
    await world.run(timedelta(hours=2))
    world.down = {PRICES}
    for day in (1, 5):
        world.now = datetime(2027, 1, day, tzinfo=UTC)
        assert (await world.price("google-ai-studio"))[0].usd == Decimal("0.75")


@pytest.mark.parametrize("rates", [None, {"input": 0, "output": 0}])
async def test_a_price_that_ends_or_becomes_unreadable_ends_on_time(
    world: World, rates: Any
) -> None:
    periods = world.prices["prices"]["openai"]["gpt-6.3-astra"]["standard"]
    periods.append({"start": "2026-12-26T00:00:00Z", "rates": rates})
    await world.run()
    assert await world.price()
    world.now = datetime(2026, 12, 26, tzinfo=UTC)
    assert await world.price() == ()


async def test_a_list_that_cannot_be_stored_fails_alone(world: World) -> None:
    world.facts["openai"]["models"]["gpt-6.3-astra"]["name"] = "bad\0name"
    await world.run()
    state = await world.store.state("models-dev")
    assert state is not None and state.failures == 1
    assert len(world.alerts) == 1 and "models-dev" in world.alerts[0]
    assert [offer.id for offer in await world.store.present("openai")] == ["gpt-6.3-astra"]


async def test_a_list_that_is_down_for_weeks_does_not_stop_the_others(world: World) -> None:
    await world.run()
    world.down = {PRICES}
    await world.store._pool.execute(
        "UPDATE core.offer_readings SET failures = 5000 WHERE connection = 'model-prices'"
    )
    await world.run(timedelta(hours=2))
    state = await world.store.state("openai")
    assert state is not None and state.last_success == world.now


async def test_a_raise_that_cannot_be_read_ends_the_old_price_at_once(world: World) -> None:
    models = world.prices["prices"]["openai"]
    models["gpt-other"] = price_list()["prices"]["openai"]["gpt-6.3-astra"]
    await world.run()
    assert await world.price()
    models["gpt-6.3-astra"]["standard"][0]["rates"] |= {"input": 16.0, "cache_read": 0}
    await world.run(timedelta(hours=2))
    assert await world.price() == ()


async def test_a_list_is_read_away_from_the_loop_that_serves_requests(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    threads: set[int] = set()

    def read(data: Any, at: datetime) -> Any:
        threads.add(threading.get_ident())
        return fill.read_prices(data, at)

    monkeypatch.setitem(
        world.refresher._references, "model-prices", REFERENCES[0]._replace(reader=read)
    )
    await world.run()
    assert await world.price()
    assert threads and threading.get_ident() not in threads


@pytest.mark.parametrize(
    "error",
    [TimeoutError(), asyncpg.RaiseError("no"), asyncpg.InterfaceError("closed")],
    ids=["timeout", "refused", "dropped"],
)
async def test_a_list_that_cannot_be_saved_fails_alone(
    world: World, monkeypatch: pytest.MonkeyPatch, error: Exception
) -> None:
    store = world.store.apply_reading

    async def slow(connection: str, *rest: Any) -> Any:
        if connection == "model-prices":
            raise error
        return await store(connection, *rest)

    monkeypatch.setattr(world.store, "apply_reading", slow)
    await world.run()
    state = await world.store.state("model-prices")
    assert state is not None and state.failures == 1 and len(world.alerts) == 1
    assert [offer.id for offer in await world.store.present("openai")] == ["gpt-6.3-astra"]


async def test_only_the_price_list_can_announce_a_price(world: World) -> None:
    models = world.facts["openai"]["models"]
    name = "gpt-6.3-astra@2026-01-01T00:00:00+00:00"
    models[name] = models["gpt-6.3-astra"] | {"id": name, "cost": {"input": 0.02, "output": 0.03}}
    await world.run()
    assert (await world.price())[0].usd == 8


async def test_a_lost_lease_does_not_stop_the_other_connections(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    fail = world.store.apply_reading

    async def lost(connection: str, *rest: Any) -> Any:
        if connection == "anthropic":
            raise LostLease(connection)
        return await fail(connection, *rest)

    monkeypatch.setattr(world.store, "apply_reading", lost)
    await world.run()
    assert await world.price("openai")


async def test_the_first_failure_is_told_when_nothing_was_ever_read(world: World) -> None:
    world.down = {PRICES}
    await world.run()
    await world.run(timedelta(hours=2))
    assert len(world.alerts) == 1
    assert await world.price() == ()


async def test_a_broken_alert_does_not_stop_the_refresh(
    world: World, caplog: pytest.LogCaptureFixture
) -> None:
    async def broken(message: str) -> None:
        raise OSError("no mail")

    world.refresher._alert = broken
    world.down = {PRICES}
    await world.run()
    assert "the alert was not sent" in caplog.text
    assert [offer.id for offer in await world.store.present("openai")] == ["gpt-6.3-astra"]


async def test_a_file_that_does_not_match_its_hash_changes_nothing(world: World) -> None:
    await world.run()
    good = await world.price()
    world.prices["prices"]["openai"]["gpt-6.3-astra"]["standard"][0]["rates"]["input"] = 5.0
    world.tampered = True
    await world.run(timedelta(hours=2))
    assert await world.price() == good
    state = await world.store.state("model-prices")
    assert state is not None and state.last_error == "The reply is not the file that was asked for."


async def test_each_list_fails_alone(world: World) -> None:
    await world.run()
    good = await world.price()
    world.down = {FACTS, "api.openai.com"}
    await world.run(timedelta(hours=2))
    assert await world.price() == good
    assert await world.price("anthropic")


async def test_other_connections_do_not_read_the_lists() -> None:
    async with new_database() as database:
        pool = await db.connect(database.url)
        try:
            await db.migrate(pool)
            async with httpx.AsyncClient() as client:
                refresher = Refresher(pool, [BY_CONNECTION["openrouter"]], client)
                assert list(refresher._sources) == ["openrouter"]
                assert refresher._references == {}
        finally:
            await pool.close()


def test_a_price_line_for_long_prompts_is_not_mistaken_for_the_usual_one() -> None:
    lines = (Price(what="input", usd=Decimal(9), when=When(above_tokens=1)),)
    assert fill._usual(lines, "input") is None


async def test_an_alert_tells_the_operator_what_happened_and_what_to_do(world: World) -> None:
    await world.run()
    world.down = {PRICES}
    for _ in range(24 * 8):
        await world.run(timedelta(hours=1))
    day, week = world.alerts
    last = f"{NOW:%Y-%m-%d %H:%M} UTC"
    stops = f"{NOW + fill.LONGEST:%Y-%m-%d %H:%M} UTC"
    for message in (day, week):
        assert "model-prices list" in message and last in message
        assert "The provider answered with status 503." in message
        assert "OpenAI, Anthropic and Google" in message
        assert "What to do:" in message and "raw.githubusercontent.com" in message
        assert "https://" not in message and not any(key in message for key in KEYS.values())
    assert "for 1 day" in day and "last good copy" in day and stops in day
    assert "for 7 days" in week and "no longer" in week and stops in week


async def test_an_alert_for_a_list_never_read_says_there_is_no_copy(world: World) -> None:
    world.down = {FACTS}
    await world.run()
    (message,) = world.alerts
    assert "models-dev" in message and "never been read" in message
    assert "no stored copy" in message and "status 503" in message
    assert "What to do:" in message and "models.dev" in message
