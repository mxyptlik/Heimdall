"""Matching offers to scorecard cards, and joining offers into one model."""

from collections.abc import Mapping
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, Literal

import pytest

from heimdall_api.catalog import SCORECARD, read_cards
from heimdall_api.offer import Allowance, Door, Limits, Offer, Price, Privacy
from heimdall_api.offer_card import as_card
from heimdall_api.offer_matching import OfferGroup, group_offers, match_card
from heimdall_api.sources import opencode, openrouter
from tests.test_sources import (
    OPENCODE_GO,
    OPENCODE_ZEN,
    OPENROUTER,
    by_id,
)
from tests.test_sources import (
    READ_AT as SOURCE_READ_AT,
)

READ_AT = datetime(2026, 12, 24, 12, 0, tzinfo=UTC)


def shipped_cards() -> dict[str, Mapping[str, Any]]:
    return {card["model_id"]: card for card in read_cards(SCORECARD)}


def make_card(
    model_id: str,
    *,
    provider: str = "anthropic",
    variant: str | None = None,
    is_router: bool = False,
) -> dict[str, Any]:
    return {
        "model_id": model_id,
        "provider": provider,
        "variant": variant,
        "is_router": is_router,
    }


def make_offer(
    *,
    connection: str = "openrouter",
    model_id: str = "anthropic/claude-haiku-5.5",
    maker: str | None = None,
    canonical_id: str | None = None,
    alias_of: str | None = None,
    limits: Limits | None = None,
    prices: tuple[Price, ...] = (),
    doors: tuple[Door, ...] = (),
    privacy: Privacy | None = None,
    paid_by: Literal["use", "plan"] | None = "use",
    allowances: tuple[Allowance, ...] = (),
) -> Offer:
    return Offer(
        connection=connection,
        id=model_id,
        name="Test Model",
        kind="chat",
        read_at=READ_AT,
        maker=maker,
        canonical_id=canonical_id,
        alias_of=alias_of,
        limits=limits if limits is not None else Limits(),
        prices=prices,
        doors=doors,
        privacy=privacy if privacy is not None else Privacy(),
        paid_by=paid_by,
        allowances=allowances,
    )


def test_exact_canonical_id_matches_the_one_provably_named_card() -> None:
    cards = shipped_cards()
    card = cards["anthropic/claude-haiku-5.5"]
    offer = make_offer(
        model_id="a-local-name-that-is-not-the-card-id",
        canonical_id="anthropic/claude-haiku-5.5",
    )
    assert match_card(offer, cards.values()) is card


def test_maker_and_short_id_match_only_the_exact_provider_qualified_card() -> None:
    cards = shipped_cards()
    card = cards["openai/gpt-5.4"]
    offer = make_offer(model_id="gpt-5.4", maker="openai")
    assert match_card(offer, cards.values()) is card

    wrong_maker = make_offer(model_id="gpt-5.4", maker="anthropic")
    assert match_card(wrong_maker, cards.values()) is None


def test_provider_prefixed_id_matches_only_when_provider_and_canonical_form_agree() -> None:
    card = make_card("anthropic/claude-haiku-5.5", provider="anthropic")
    offer = make_offer(model_id="anthropic/claude-haiku-5.5", maker="anthropic")
    assert match_card(offer, [card]) is card

    wrong_card_provider = make_card("anthropic/claude-haiku-5.5", provider="openai")
    assert match_card(offer, [wrong_card_provider]) is None

    wrong_offer_prefix = make_offer(model_id="openai/claude-haiku-5.5", maker="openai")
    assert match_card(wrong_offer_prefix, [card]) is None

    conflicting_maker = make_offer(
        model_id="anthropic/claude-haiku-5.5",
        maker="openai",
        canonical_id="anthropic/claude-haiku-5.5",
    )
    assert match_card(conflicting_maker, [card]) is None

    conflicting_canonical = make_offer(
        model_id="anthropic/claude-haiku-5.5",
        maker="anthropic",
        canonical_id="openai/claude-haiku-5.5",
    )
    assert match_card(conflicting_canonical, [card]) is None


def test_lookalike_models_do_not_match() -> None:
    card = make_card("anthropic/claude-haiku-5.5", provider="anthropic")
    shipped = shipped_cards()["anthropic/claude-haiku-5.5"]
    version = shipped["version"]
    assert isinstance(version, str)
    lookalikes = (
        "anthropic/claude-haiku-5.5-20261007",
        "anthropic/claude-haiku-5.6",
        "anthropic/claude-haiku-4.5",
        "anthropic/claude-sonnet-5.5",
        "anthropic/claude-haiku",
        version,
    )
    for model_id in lookalikes:
        offer = make_offer(model_id=model_id, maker="anthropic", canonical_id=model_id)
        assert match_card(offer, [card]) is None, model_id


def test_wrong_provider_with_the_same_short_id_does_not_match() -> None:
    card = shipped_cards()["anthropic/claude-haiku-5.5"]
    for maker in ("amazon", "openai", "google"):
        offer = make_offer(model_id="claude-haiku-5.5", maker=maker)
        assert match_card(offer, [card]) is None, maker

    prefixed = make_offer(model_id="amazon/claude-haiku-5.5", maker="amazon")
    assert match_card(prefixed, [card]) is None

    conflict = make_offer(
        model_id="claude-haiku-5.5",
        maker="amazon",
        canonical_id="anthropic/claude-haiku-5.5",
    )
    assert match_card(conflict, [card]) is None


def test_duplicate_or_ambiguous_cards_return_none() -> None:
    card = make_card("anthropic/claude-haiku-5.5", provider="anthropic")
    offer = make_offer(model_id="anthropic/claude-haiku-5.5", maker="anthropic")
    assert match_card(offer, [card, dict(card)]) is None

    one = make_card("anthropic/one", provider="anthropic")
    two = make_card("anthropic/two", provider="anthropic")
    one_by_id_two_by_canonical = make_offer(
        model_id="anthropic/one",
        maker="anthropic",
        canonical_id="anthropic/two",
    )
    assert match_card(one_by_id_two_by_canonical, [one, two]) is None

    shipped = shipped_cards()
    base = shipped["anthropic/claude-haiku-5.5"]
    batch = shipped["anthropic/claude-haiku-5.5:batch"]
    assert base["version"] == batch["version"]
    base_offer = make_offer(model_id="anthropic/claude-haiku-5.5", maker="anthropic")
    assert match_card(base_offer, [base, batch]) is base


def test_free_alias_and_router_variants_do_not_match_a_paid_card() -> None:
    shipped = shipped_cards()
    paid = shipped["z-ai/glm-5.3"]
    free = shipped["z-ai/glm-5.3:free"]
    free_offer = make_offer(
        model_id="z-ai/glm-5.3:free",
        maker="z-ai",
        canonical_id="z-ai/glm-5.3",
    )
    assert match_card(free_offer, [paid]) is None
    assert match_card(free_offer, [paid, free]) is free
    assert match_card(free_offer, shipped.values()) is free

    paid_offer = make_offer(model_id="z-ai/glm-5.3", maker="z-ai")
    assert match_card(paid_offer, [paid, free]) is paid

    alias_offer = make_offer(
        model_id="~google/gemini-helium-latest",
        maker="google",
        canonical_id="~google/gemini-helium-latest",
        alias_of="google/gemini-helium",
    )
    assert match_card(alias_offer, shipped.values()) is None

    exact_alias = make_offer(
        model_id="google/gemini-helium",
        maker="google",
        alias_of="google/gemini-helium",
    )
    assert match_card(exact_alias, shipped.values()) is None

    router = shipped["openrouter/auto"]
    assert router["is_router"] is True
    router_offer = make_offer(
        model_id="openrouter/auto",
        maker="openrouter",
        canonical_id="openrouter/auto",
    )
    assert match_card(router_offer, [router, paid]) is router
    assert match_card(router_offer, [paid]) is None


def test_no_matching_card_returns_none_and_the_offer_still_stands_alone() -> None:
    offer = make_offer(
        connection="openrouter",
        model_id="anthropic/claude-haiku-5.5",
        maker="anthropic",
        limits=Limits(context=1_000_000, output=128_000),
    )
    assert match_card(offer, []) is None
    assert match_card(offer, [make_card("openai/gpt-5.4", provider="openai")]) is None

    built = as_card(offer, None)
    assert built["model_id"] == offer.id
    assert built["provider"] == offer.maker
    assert built["limits"] == {"context_window": 1_000_000, "max_output": 128_000}


def test_whitespace_and_case_differences_are_not_normalized_into_a_match() -> None:
    offer = make_offer(
        model_id="anthropic/claude-haiku-5.5",
        maker="anthropic",
        canonical_id="anthropic/claude-haiku-5.5",
    )
    for model_id in (
        "Anthropic/claude-haiku-5.5",
        "anthropic/Claude-Haiku-5.5",
        " anthropic/claude-haiku-5.5",
        "anthropic/claude-haiku-5.5 ",
        "anthropic/claude-haiku-5.5\n",
    ):
        assert match_card(offer, [make_card(model_id, provider="anthropic")]) is None, model_id
    for provider in ("Anthropic", "anthropic "):
        card = make_card("anthropic/claude-haiku-5.5", provider=provider)
        assert match_card(offer, [card]) is None, provider

    canonical_case = make_offer(
        model_id="short",
        maker="anthropic",
        canonical_id="Anthropic/claude-haiku-5.5",
    )
    card = make_card("anthropic/claude-haiku-5.5", provider="anthropic")
    assert match_card(canonical_case, [card]) is None


def test_real_reader_offers_match_only_their_exact_card() -> None:
    cards = shipped_cards()

    haiku = by_id(openrouter.read_models(OPENROUTER, SOURCE_READ_AT), "anthropic/claude-haiku-5.5")
    assert match_card(haiku, cards.values()) is cards["anthropic/claude-haiku-5.5"]

    gpt = by_id(opencode.read_zen(OPENCODE_ZEN, SOURCE_READ_AT), "gpt-5.4")
    assert match_card(gpt, cards.values()) is cards["openai/gpt-5.4"]

    gemini = by_id(opencode.read_zen(OPENCODE_ZEN, SOURCE_READ_AT), "gemini-3.6-flash")
    assert match_card(gemini, cards.values()) is cards["google/gemini-3.6-flash"]

    # Its short id fits one card and its canonical id another, so ambiguity gives no match.
    deepseek = by_id(opencode.read_go(OPENCODE_GO, SOURCE_READ_AT), "deepseek-v4.1-flash")
    assert match_card(deepseek, cards.values()) is None

    hyphenated = by_id(opencode.read_go(OPENCODE_GO, SOURCE_READ_AT), "claude-haiku-5-5")
    assert match_card(hyphenated, cards.values()) is None

    alias = by_id(
        openrouter.read_models(OPENROUTER, SOURCE_READ_AT), "~google/gemini-helium-latest"
    )
    assert match_card(alias, cards.values()) is None


def test_join_keeps_two_offers_for_one_card_separate_and_unmatched_offers_separate() -> None:
    card = make_card(
        "anthropic/claude-haiku-5.5",
        provider="anthropic",
        variant=None,
        is_router=False,
    )
    openrouter_offer = make_offer(
        connection="openrouter",
        model_id="anthropic/claude-haiku-5.5",
        maker="anthropic",
        limits=Limits(context=1_000_000, output=64_000),
        prices=(
            Price(what="input", usd=Decimal("1")),
            Price(what="output", usd=Decimal("5")),
        ),
        doors=(Door(format="chat_completions", base_url="https://openrouter.ai/api/v1"),),
        privacy=Privacy(trains_on_data="none"),
        paid_by="use",
    )
    go_offer = make_offer(
        connection="opencode-go",
        model_id="claude-haiku-5.5",
        maker="anthropic",
        canonical_id="anthropic/claude-haiku-5.5",
        limits=Limits(context=200_000, output=32_000),
        prices=(
            Price(what="input", usd=Decimal("0.1")),
            Price(what="output", usd=Decimal("0.5")),
        ),
        doors=(Door(format="messages", base_url="https://opencode.ai/inference/anthropic/v1"),),
        privacy=Privacy(trains_on_data="none", keeps_data="none"),
        paid_by="plan",
        allowances=(Allowance(plan="go", amount=Decimal("15"), unit="usd", every="month"),),
    )
    unmatched_openrouter = make_offer(
        connection="openrouter",
        model_id="anthropic/claude-haiku-5.6",
        maker="anthropic",
        limits=Limits(context=500_000, output=16_000),
        prices=(Price(what="input", usd=Decimal("2")),),
    )
    unmatched_openai = make_offer(
        connection="openai",
        model_id="claude-haiku-5.5",
        maker="openai",
        limits=Limits(context=128_000, output=8_000),
        prices=(Price(what="input", usd=Decimal("3")),),
    )

    groups = group_offers(
        [openrouter_offer, unmatched_openai, go_offer, unmatched_openrouter],
        [card],
    )
    assert [group.card for group in groups] == [card, None, None]
    assert [group.model_id for group in groups] == [
        "anthropic/claude-haiku-5.5",
        None,
        None,
    ]

    joined = groups[0]
    assert joined.card is card
    assert joined.offers == (go_offer, openrouter_offer)
    assert joined.offers[0] is go_offer
    assert joined.offers[1] is openrouter_offer

    assert joined.offers[0].connection == "opencode-go"
    assert joined.offers[0].limits == Limits(context=200_000, output=32_000)
    assert joined.offers[0].prices == go_offer.prices
    assert joined.offers[0].doors == go_offer.doors
    assert joined.offers[0].privacy == go_offer.privacy
    assert joined.offers[0].paid_by == "plan"
    assert joined.offers[0].allowances == go_offer.allowances

    assert joined.offers[1].connection == "openrouter"
    assert joined.offers[1].limits == Limits(context=1_000_000, output=64_000)
    assert joined.offers[1].prices == openrouter_offer.prices
    assert joined.offers[1].doors == openrouter_offer.doors
    assert joined.offers[1].privacy == openrouter_offer.privacy
    assert joined.offers[1].paid_by == "use"

    unmatched = groups[1:]
    assert [group.offers for group in unmatched] == [
        (unmatched_openai,),
        (unmatched_openrouter,),
    ]
    assert all(group.card is None for group in unmatched)


def test_unmatched_offers_with_the_same_id_stay_separate_across_connections() -> None:
    card = make_card("anthropic/claude-haiku-5.5", provider="anthropic")
    first = make_offer(connection="openrouter", model_id="mystery", maker="mystery")
    second = make_offer(connection="opencode-go", model_id="mystery", maker="mystery")
    groups = group_offers([first, second], [card])
    assert [(group.card, group.offers) for group in groups] == [
        (None, (second,)),
        (None, (first,)),
    ]


def test_join_is_deterministic_for_any_input_order() -> None:
    cards = [make_card("anthropic/claude-haiku-5.5", provider="anthropic")]
    a = make_offer(
        connection="openrouter",
        model_id="anthropic/claude-haiku-5.5",
        maker="anthropic",
    )
    b = make_offer(
        connection="vercel",
        model_id="anthropic/claude-haiku-5.5",
        maker="anthropic",
    )
    c = make_offer(connection="openrouter", model_id="unknown/model", maker="unknown")
    d = make_offer(connection="openai", model_id="other/model", maker="openai")

    def shape(
        groups: tuple[OfferGroup, ...],
    ) -> list[tuple[str | None, tuple[tuple[str, str], ...]]]:
        return [
            (
                group.model_id,
                tuple((offer.connection, offer.id) for offer in group.offers),
            )
            for group in groups
        ]

    first = shape(group_offers([a, b, c, d], cards))
    second = shape(group_offers([d, c, b, a], cards))
    assert first == second
    assert first == [
        (
            "anthropic/claude-haiku-5.5",
            (
                ("openrouter", "anthropic/claude-haiku-5.5"),
                ("vercel", "anthropic/claude-haiku-5.5"),
            ),
        ),
        (None, (("openai", "other/model"),)),
        (None, (("openrouter", "unknown/model"),)),
    ]
    assert group_offers([], cards) == ()


def test_anthropic_override_keeps_provider_variant_and_exact_one_card_guards() -> None:
    card = make_card("anthropic/claude-opus-5.6", provider="anthropic")
    offer = make_offer(
        connection="anthropic",
        model_id="claude-opus-5-6",
        maker="anthropic",
    )
    assert match_card(offer, [card]) is card

    missing_provider = make_card("anthropic/claude-opus-5.6")
    del missing_provider["provider"]
    for bad in (
        make_card("anthropic/claude-opus-5.6", provider="evil"),
        missing_provider,
        make_card("anthropic/claude-opus-5.6", provider=None),  # type: ignore[arg-type]
        make_card("anthropic/claude-opus-5.6", provider="anthropic", variant="batch"),
    ):
        assert match_card(offer, [bad]) is None

    evil_maker = make_offer(
        connection="anthropic",
        model_id="claude-opus-5-6",
        maker="evil",
    )
    assert match_card(evil_maker, [card]) is None
    evil_canonical = make_offer(
        connection="anthropic",
        model_id="claude-opus-5-6",
        maker="anthropic",
        canonical_id="evil/claude-opus-5.6",
    )
    assert match_card(evil_canonical, [card]) is None
    assert match_card(offer, [card, dict(card)]) is None

    dated = make_offer(
        connection="anthropic",
        model_id="claude-opus-5-6-20260101",
        maker="anthropic",
    )
    assert match_card(dated, [card]) is None
    batch = make_offer(
        connection="anthropic",
        model_id="claude-opus-5-6:batch",
        maker="anthropic",
    )
    assert (
        match_card(
            batch,
            [
                card,
                make_card("anthropic/claude-opus-5.6:batch", provider="anthropic", variant="batch"),
            ],
        )
        is None
    )
    assert offer.id == "claude-opus-5-6"


def test_an_explicit_offer_alias_uses_the_same_guards(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from heimdall_api import model_identity

    monkeypatch.setitem(
        model_identity.OFFER_MODEL_ALIASES,
        ("anthropic", "reviewed-alias"),
        "anthropic/claude-opus-5.6",
    )
    card = make_card("anthropic/claude-opus-5.6", provider="anthropic")
    offer = make_offer(
        connection="anthropic",
        model_id="reviewed-alias",
        maker="anthropic",
    )
    assert match_card(offer, [card]) is card
    assert match_card(offer, [make_card("anthropic/claude-opus-5.6", provider="evil")]) is None
    evil = make_offer(connection="anthropic", model_id="reviewed-alias", maker="evil")
    assert match_card(evil, [card]) is None
