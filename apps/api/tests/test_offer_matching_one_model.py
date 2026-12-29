"""`offers_for_card` answers for one model exactly as grouping every offer does, but matches
only the offers that name it."""

from collections.abc import Iterable
from datetime import timedelta
from itertools import product

import pytest

from heimdall_api import offer_matching
from heimdall_api.offer import Offer
from heimdall_api.offer_matching import group_offers, offers_for_card
from tests.test_offer_matching import READ_AT, make_card, make_offer, shipped_cards

NAMES = (
    None,
    "anthropic/claude-haiku-5.5",
    "claude-haiku-5.5",
    "claude-haiku-5-5",
    "openai/gpt-5.4",
    "gpt-5.4",
    "anthropic/claude-haiku-5.5:free",
    "~anthropic/claude-haiku-5.5",
    "nobody/nothing",
)


def every_shape() -> list[Offer]:
    """Every mix of connection, id, maker, canonical id and alias, with repeats out of order."""
    offers = [
        make_offer(
            connection=connection,
            model_id=name,
            maker=maker,
            canonical_id=canonical,
            alias_of=alias,
        )
        for connection, name, maker, canonical, alias in product(
            ("openrouter", "anthropic"),
            NAMES[1:],
            (None, "anthropic", "openai"),
            NAMES,
            (None, "older"),
        )
    ]
    later = [o.model_copy(update={"read_at": READ_AT + timedelta(1)}) for o in offers[::7]]
    return [*later, *reversed(offers), *offers[::5]]


def grouped(offers: list[Offer], cards: list[offer_matching.Card], model: str) -> tuple[Offer, ...]:
    return tuple(o for g in group_offers(offers, cards) if g.model_id == model for o in g.offers)


def test_same_offers_in_the_same_order_as_grouping() -> None:
    shipped = shipped_cards()
    cards = [
        *shipped.values(),
        make_card("anthropic/claude-haiku-5.5:free", variant="free"),
        make_card("openai/gpt-5.4", provider="openai"),  # A second card: ambiguous.
    ]
    offers = every_shape()
    found = 0
    for model in [c["model_id"] for c in cards] + ["nobody/nothing", ""]:
        expected = grouped(offers, cards, model)
        actual = offers_for_card(offers, cards, model)
        assert len(actual) == len(expected), model
        assert all(a is b for a, b in zip(actual, expected, strict=True)), model
        found += len(expected)
    assert found > 100


def test_only_offers_naming_the_model_are_matched(monkeypatch: pytest.MonkeyPatch) -> None:
    cards = shipped_cards()
    others = [make_offer(model_id=f"nobody/model-{n}") for n in range(1400)]
    wanted = make_offer()
    seen: list[Offer] = []
    real = offer_matching.match_card

    def noting(offer: Offer, cards: Iterable[offer_matching.Card]) -> offer_matching.Card | None:
        seen.append(offer)
        return real(offer, cards)

    monkeypatch.setattr(offer_matching, "match_card", noting)
    assert offers_for_card([*others, wanted], cards.values(), wanted.id) == (wanted,)
    assert seen == [wanted]
