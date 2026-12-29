"""The offer and its scorecard card together in the shape the router reads."""

from datetime import date
from decimal import Decimal
from typing import Any

import pytest

from heimdall_api import gates, ranking
from heimdall_api.catalog import SCORECARD, make_model, read_cards
from heimdall_api.offer import Abilities, Effort, Hours, Limits, Offer, Price, When
from heimdall_api.offer_card import as_card
from heimdall_api.sources import models_dev, opencode, openrouter
from tests.test_sources import (
    MODELS_DEV,
    OPENCODE_GO,
    OPENROUTER,
    READ_AT,
    by_id,
)

TODAY = date(2026, 12, 24)


def shipped_cards() -> dict[str, Any]:
    return {card["model_id"]: card for card in read_cards(SCORECARD)}


def make_offer(prices: tuple[Price, ...]) -> Offer:
    return Offer(
        connection="openrouter",
        id="maker/model",
        name="Model",
        kind="chat",
        read_at=READ_AT,
        reads=frozenset({"text"}),
        writes=frozenset({"text"}),
        limits=Limits(context=2_000_000, output=10_000),
        can=Abilities(
            tools=True,
            structured_output=True,
            reasoning=True,
            effort=Effort(levels=("low", "high"), default="high"),
        ),
        prices=prices,
    )


@pytest.mark.parametrize("kind", ["embedding", "embeddings", "reranking", "rerank"])
def test_offer_kind_no_longer_accepts_embedders_or_rerankers(kind: str) -> None:
    with pytest.raises(ValueError):
        Offer(
            connection="openrouter",
            id="maker/model",
            name="Model",
            kind=kind,  # type: ignore[arg-type]
            read_at=READ_AT,
        )


def test_as_card_puts_a_card_and_offer_together_in_the_scorecard_shape() -> None:
    card = shipped_cards()["anthropic/claude-haiku-5.5"]
    offer = by_id(openrouter.read_models(OPENROUTER, READ_AT), "anthropic/claude-haiku-5.5")
    built = as_card(offer, card)
    assert set(built) == set(card)
    for key in (
        "model_id",
        "version",
        "name",
        "provider",
        "family",
        "variant",
        "is_router",
        "released",
        "listed",
        "retires",
        "knowledge_cutoff",
        "open_weight",
        "hosts",
        "scores",
        "read_on",
    ):
        assert built[key] == card[key], key
    assert built["limits"] == {
        "context_window": offer.limits.context,
        "max_output": offer.limits.output,
    }
    assert built["modality"] == {"input": ["file", "image", "text"], "output": ["text"]}
    assert built["supports"]["tools"] is True
    assert built["supports"]["structured_output"] is True
    assert built["supports"]["reasoning"] is True
    assert offer.can.effort is not None
    assert built["supports"]["effort_levels"] == list(offer.can.effort.levels)
    assert built["price_usd_per_million"] == {
        "input": 0.1,
        "output": 0.5,
        "cache_read": 0.01,
        "cache_write": 0.125,
        "cache_write_1h": 0.2,
        "long_prompt": [
            {
                "above_tokens": 100_000,
                "input": 0.5,
                "output": 2.5,
                "cache_read": 0.05,
                "cache_write": 0.625,
                "cache_write_1h": 1.0,
            }
        ],
        "by_time": [],
        "other_usd_per_unit": {"web_search": 0.01},
    }


def test_as_card_with_no_card_uses_the_offer() -> None:
    offer = by_id(openrouter.read_models(OPENROUTER, READ_AT), "anthropic/claude-haiku-5.5")
    built = as_card(offer, None)
    assert built["model_id"] == offer.id
    assert built["version"] is None
    assert built["name"] == offer.name
    assert built["provider"] == "anthropic"
    assert built["family"] == "anthropic"
    assert built["variant"] is None
    assert built["is_router"] is False
    assert built["released"] == offer.released
    assert built["listed"] is None
    assert built["retires"] == offer.retires
    assert built["knowledge_cutoff"] == offer.knowledge_until
    assert built["open_weight"] == offer.open_weights
    assert built["hosts"] is None
    assert built["scores"] == []
    assert built["read_on"] == "2026-12-24"


def test_card_identity_and_scores_win_over_the_offer() -> None:
    base = shipped_cards()["anthropic/claude-haiku-5.5"]
    card = {
        **base,
        "model_id": "card/model",
        "version": "v1",
        "name": "Card Name",
        "provider": "card-maker",
        "family": "card-family",
        "variant": "free",
        "is_router": True,
        "released": "2020-01-01",
        "listed": "2020-01-02",
        "retires": "2030-01-01",
        "knowledge_cutoff": "2019-01",
        "open_weight": True,
        "hosts": [{"name": "host", "uptime_1d": 100, "latency": None, "throughput": None}],
        "scores": [
            {"area": "coding", "source": "test", "test": "t", "effort": "high", "value": 80.0}
        ],
        "read_on": "2026-12-20",
    }
    offer = by_id(openrouter.read_models(OPENROUTER, READ_AT), "anthropic/claude-haiku-5.5")
    built = as_card(offer, card)
    for key in (
        "model_id",
        "version",
        "name",
        "provider",
        "family",
        "variant",
        "is_router",
        "released",
        "listed",
        "retires",
        "knowledge_cutoff",
        "open_weight",
        "hosts",
        "scores",
        "read_on",
    ):
        assert built[key] == card[key], key
    assert built["limits"]["context_window"] == offer.limits.context
    assert built["limits"]["max_output"] == offer.limits.output


def test_unwanted_price_conditions_are_left_out_and_hours_and_lengths_are_kept() -> None:
    offer = make_offer(
        (
            Price(what="input", usd=Decimal("1")),
            Price(what="output", usd=Decimal("4")),
            Price(what="input", usd=Decimal("2"), when=When(tier="fast")),
            Price(what="input", usd=Decimal("3"), when=When(batch=True)),
            Price(what="input", usd=Decimal("4"), when=When(region="us")),
            Price(what="input", usd=Decimal("5"), when=When(detail="x")),
            Price(what="input", usd=Decimal("6"), when=When(hours=(Hours(start=90, end=120),))),
            Price(what="input", usd=Decimal("7"), when=When(above_tokens=100_000)),
            Price(
                what="input",
                usd=Decimal("8"),
                when=When(above_tokens=100_000, hours=(Hours(start=60, end=120),)),
            ),
            Price(what="cache_write", usd=Decimal("9"), when=When(kept_minutes=60)),
            Price(what="cache_write", usd=Decimal("10"), when=When(kept_minutes=5)),
            Price(
                what="input",
                usd=Decimal("9"),
                when=When(
                    hours=(
                        Hours(days=("mon", "tue"), start=90, end=120),
                        Hours(days=("fri",), start=0, end=1440),
                    )
                ),
            ),
            Price(what="reasoning", usd=Decimal("2")),
            Price(what="image_input", usd=Decimal("3")),
            Price(what="audio_input", usd=Decimal("4")),
            Price(what="audio_input_cache", usd=Decimal("5")),
            Price(what="request", usd=Decimal("0.01"), per="request"),
            Price(what="image_output", usd=Decimal("0.04"), per="image"),
        )
    )
    prices = as_card(offer, None)["price_usd_per_million"]
    assert prices["input"] == 1.0
    assert prices["output"] == 4.0
    assert prices["cache_read"] is None
    assert prices["cache_write"] is None
    assert prices["cache_write_1h"] == 9.0
    assert prices["long_prompt"] == [{"above_tokens": 100_000, "input": 8.0}]
    by_time = {tuple(entry.get("utc_days", [])): entry for entry in prices["by_time"]}
    assert set(by_time) == {(), ("monday", "tuesday"), ("friday",)}
    assert by_time[()] == {"input": 6.0, "utc_start": 130, "utc_end": 200}
    assert by_time[("monday", "tuesday")] == {
        "input": 9.0,
        "utc_start": 130,
        "utc_end": 200,
        "utc_days": ["monday", "tuesday"],
    }
    assert by_time[("friday",)] == {
        "input": 9.0,
        "utc_start": 0,
        "utc_end": 2400,
        "utc_days": ["friday"],
    }
    others = prices["other_usd_per_unit"]
    assert set(others) == {
        "internal_reasoning",
        "image",
        "audio",
        "input_audio_cache",
        "request",
        "image_output",
    }
    assert others["internal_reasoning"] == pytest.approx(2e-6)
    assert others["image"] == pytest.approx(3e-6)
    assert others["audio"] == pytest.approx(4e-6)
    assert others["input_audio_cache"] == pytest.approx(5e-6)
    assert others["request"] == 0.01
    assert others["image_output"] == 0.04


def test_opencode_multiplier_prices_all_arrive_in_by_time() -> None:
    offer = by_id(opencode.read_go(OPENCODE_GO, READ_AT), "deepseek-v4.1-flash")
    prices = as_card(offer, None)["price_usd_per_million"]
    assert prices["input"] == 0.15
    assert prices["output"] == 0.6
    assert prices["cache_read"] == 0.003
    assert len(prices["by_time"]) == 2
    assert [entry["utc_start"] for entry in prices["by_time"]] == [100, 600]
    assert [entry["utc_end"] for entry in prices["by_time"]] == [400, 1000]
    assert all(
        entry["utc_days"] == ["monday", "tuesday", "wednesday", "thursday", "friday"]
        for entry in prices["by_time"]
    )
    assert all(
        (entry["input"], entry["output"], entry["cache_read"]) == (0.3, 1.2, 0.006)
        for entry in prices["by_time"]
    )


def test_models_dev_tier_prices_are_left_out_and_context_prices_kept() -> None:
    offer = by_id(models_dev.read_models(MODELS_DEV, READ_AT), "openai/gpt-6-sol")
    prices = as_card(offer, None)["price_usd_per_million"]
    assert prices["input"] == 2.0
    # models.dev means strictly above, and a card holds the shortest prompt that pays.
    assert [entry["above_tokens"] for entry in prices["long_prompt"]] == [200_001, 272_001]
    assert all(entry["output"] == 15.0 for entry in prices["long_prompt"])
    assert prices["by_time"] == []


def test_the_router_functions_read_the_joined_card() -> None:
    card = {
        **shipped_cards()["anthropic/claude-haiku-5.5"],
        "scores": [
            {
                "area": "coding",
                "source": "test",
                "test": "one",
                "effort": "high",
                "value": 80.0,
            }
        ],
    }
    offer = by_id(openrouter.read_models(OPENROUTER, READ_AT), "anthropic/claude-haiku-5.5")
    built = as_card(offer, card)
    model = make_model(built, TODAY)
    assert (model.context_tokens, model.max_output_tokens) == (1_000_000, 128_000)
    assert model.tools is True
    assert model.json_schema is True
    assert offer.can.effort is not None
    assert model.efforts == frozenset(offer.can.effort.levels)
    assert model.prices[0].input == 100_000_000
    reasons = gates.reasons(
        built,
        gates.Needs(input_tokens=1_500_000, output_tokens=1000),
        gates.Rules(),
        gates.State(TODAY),
    )
    assert "too_long_for_it" in {reason.name for reason in reasons}
    scores = ranking.read_scores([built])
    assert len(scores) == 1
    assert scores[0].who.model == "anthropic/claude-haiku-5.5"
    assert (scores[0].area, scores[0].value) == ("coding", 80.0)


def test_the_openrouter_reader_agrees_with_the_scorecard_on_unchanged_models() -> None:
    cards = shipped_cards()
    offers = {offer.id: offer for offer in openrouter.read_models(OPENROUTER, READ_AT).offers}
    unchanged = (
        "anthropic/claude-haiku-5.5",
        "minimax/minimax-m3.1-flash",
        "deepseek/deepseek-v4-pro-0813",
    )
    for name in unchanged:
        old = make_model(cards[name], TODAY)
        new = make_model(as_card(offers[name], cards[name]), TODAY)
        assert (
            new.context_tokens,
            new.max_output_tokens,
            new.tools,
            new.efforts,
            new.prices,
        ) == (
            old.context_tokens,
            old.max_output_tokens,
            old.tools,
            old.efforts,
            old.prices,
        ), name

    changed = "openai/gpt-5.6-sol"
    old = make_model(cards[changed], TODAY)
    new = make_model(as_card(offers[changed], cards[changed]), TODAY)
    assert (
        new.context_tokens,
        new.max_output_tokens,
        new.tools,
        new.efforts,
    ) == (
        old.context_tokens,
        old.max_output_tokens,
        old.tools,
        old.efforts,
    )
    assert new.prices != old.prices
    assert (old.prices[0].input, new.prices[0].input) == (5_000_000_000, 5_500_000_000)
    assert (old.prices[1].above_tokens, new.prices[1].above_tokens) == (271_999, 271_999)
    assert (old.prices[1].input, new.prices[1].input) == (10_000_000_000, 11_000_000_000)
