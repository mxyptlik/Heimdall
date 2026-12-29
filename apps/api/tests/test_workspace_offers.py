"""One workspace's own models, added to the shared ones without reaching anyone else."""

import asyncio
from collections.abc import Sequence
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import pytest

from heimdall_api.catalog import Catalog, load_catalog
from heimdall_api.discovery import Card, discover
from heimdall_api.offer import Abilities, Limits, Offer, Price
from heimdall_api.offer_matching import match_card
from heimdall_api.workspace_offers import WorkspaceOffers, add_cards, merge

NOW = datetime.now(UTC)
TODAY = NOW.date()
PRICES = (Price(what="input", usd=Decimal(1)), Price(what="output", usd=Decimal(2)))


@pytest.fixture(scope="module")
def base() -> Catalog:
    return load_catalog()


def offer(id: str, connection: str = "openai", maker: str = "openai", **over: Any) -> Offer:
    fields: dict[str, Any] = {
        "connection": connection,
        "id": id,
        "name": id,
        "kind": "chat",
        "read_at": NOW,
        "maker": maker,
        "reads": frozenset({"text"}),
        "writes": frozenset({"text"}),
        "limits": Limits(context=100_000, output=8_000),
        "can": Abilities(tools=True, structured_output=True),
        "paid_by": "use",
        "prices": PRICES,
    }
    return Offer(**{**fields, **over})


async def unchanged(connection: str, offers: Sequence[Offer]) -> list[Offer]:
    return list(offers)


def view(
    base: Catalog,
    shared: Sequence[Offer],
    own: Sequence[Offer],
    current: Sequence[Card] | None = None,
) -> WorkspaceOffers:
    cards = discover(base, shared, TODAY).matching if current is None else current
    return add_cards(base, cards, asyncio.run(merge(shared, own, unchanged)), TODAY)


def ids(offers: Sequence[Offer]) -> list[str]:
    return [o.id for o in offers]


def card_ids(result: WorkspaceOffers) -> set[str]:
    return {c["model_id"] for c in result.cards}


def test_the_shared_offer_wins_and_only_own_ids_are_filled(base: Catalog) -> None:
    shared = offer("gpt-zz-1", name="shared")
    asked: list[tuple[str, list[str]]] = []

    async def fill(connection: str, offers: Sequence[Offer]) -> list[Offer]:
        asked.append((connection, ids(offers)))
        return [o.model_copy(update={"prices": PRICES}) for o in offers]

    own = [offer("gpt-zz-1", name="own"), offer("gpt-zz-2", prices=()), offer("gpt-zz-2")]
    merged = asyncio.run(merge([shared], own, fill))
    assert asked == [("openai", ["gpt-zz-2"])]
    assert merged.shared == (shared,)
    assert ids(merged.added) == ["gpt-zz-2"]
    assert merged.added[0].prices == PRICES


def test_the_same_id_on_another_connection_is_its_own_offer(base: Catalog) -> None:
    shared = offer("openai/gpt-zz-1", connection="openrouter")
    result = view(base, [shared], [offer("gpt-zz-1")])
    assert ids(result.added) == ["gpt-zz-1"]
    assert result.cards == ()  # The shared model's card already fits.


def test_an_own_model_gets_a_card_that_only_matching_sees(base: Catalog) -> None:
    known, cards = base.known, base.cards
    shared = offer("gpt-zz-1")
    result = view(base, [shared], [offer("gpt-zz-2")])
    assert ids(result.offers) == ["gpt-zz-1", "gpt-zz-2"]
    assert card_ids(result) == {"openai/gpt-zz-2"}
    assert result.cards[0]["released"] is None
    assert (base.known, base.cards) == (known, cards)


def test_an_own_model_of_a_scorecard_card_needs_no_new_card(base: Catalog) -> None:
    card = next(c for c in base.cards if c["provider"] == "openai" and not c.get("variant"))
    own = offer(card["model_id"].partition("/")[2])
    result = view(base, [], [own])
    if match_card(own, base.cards) is None:
        pytest.fail("the chosen scorecard card must match its own name")
    assert result.added == (own,)
    assert result.cards == ()


@pytest.mark.parametrize(
    "bad",
    [
        offer("gpt-zz-9", prices=()),
        offer("gpt-zz-9", limits=Limits()),
        offer("gpt-zz-9", kind="image"),
        offer("gpt-zz-9", alias_of="gpt-zz-1"),
    ],
)
def test_an_unpriced_or_unmatched_own_model_is_not_offered(base: Catalog, bad: Offer) -> None:
    result = view(base, [], [bad])
    assert result.offers == ()
    assert result.cards == ()


def test_an_unpriced_model_of_a_scorecard_card_is_not_offered(base: Catalog) -> None:
    card = next(c for c in base.cards if c["provider"] == "openai" and not c.get("variant"))
    result = view(base, [], [offer(card["model_id"].partition("/")[2], prices=())])
    assert result.added == ()


def test_a_card_that_only_blocks_a_name_stays_blocking(base: Catalog) -> None:
    blocker: Card = {
        "model_id": "openai/gpt-zz-2",
        "provider": "openai",
        "variant": None,
        "released": None,
        "scores": [],
    }
    result = view(base, [], [offer("gpt-zz-2")], current=(*base.cards, blocker))
    assert result.added == ()
    assert result.cards == ()


def test_a_new_card_never_takes_a_shared_offers_card_away(base: Catalog) -> None:
    shared = offer("openai/gpt-zz-long", connection="openrouter", canonical_id="openai/gpt-zz")
    current = discover(base, [shared], TODAY).matching
    before = match_card(shared, current)
    assert before is not None
    result = view(base, [shared], [offer("gpt-zz")])
    after = match_card(shared, (*current, *result.cards))
    assert result.cards == () and result.added == ()
    assert after is not None and after["model_id"] == before["model_id"]


def test_two_workspaces_never_see_each_others_ids(base: Catalog) -> None:
    shared = [offer("gpt-zz-1")]
    current = discover(base, shared, TODAY).matching
    first = view(base, shared, [offer("gpt-secret-a")], current)
    second = view(base, shared, [offer("gpt-secret-b")], current)
    again = view(base, shared, [], current)
    assert ids(first.offers) == ["gpt-zz-1", "gpt-secret-a"]
    assert ids(second.offers) == ["gpt-zz-1", "gpt-secret-b"]
    assert card_ids(first) == {"openai/gpt-secret-a"}
    assert card_ids(second) == {"openai/gpt-secret-b"}
    assert ids(again.offers) == ["gpt-zz-1"] and again.cards == ()
    assert not any("secret" in c["model_id"] for c in (*current, *base.cards))


@pytest.mark.parametrize("usd", [0, 1_000_000])
def test_an_own_model_never_unlocks_a_held_back_shared_offer(base: Catalog, usd: int) -> None:
    prices = (Price(what="input", usd=Decimal(usd)), Price(what="output", usd=Decimal(usd)))
    shared = offer("openai/gpt-zz-2", connection="openrouter", prices=prices)
    current = discover(base, [shared], TODAY).matching
    assert match_card(shared, current) is None
    result = view(base, [shared], [offer("gpt-zz-2")], current)
    assert result.cards == () and result.added == ()
    assert match_card(shared, (*current, *result.cards)) is None


def test_an_own_model_cannot_borrow_a_generated_cards_identity(base: Catalog) -> None:
    shared = offer("openai/gpt-zz-1", connection="openrouter")
    current = discover(base, [shared], TODAY).matching
    other = offer("other-model", canonical_id="openai/gpt-zz-1")
    assert match_card(other, current) is not None
    result = view(base, [shared], [other], current)
    assert result.added == () and result.cards == ()


def test_an_own_model_cannot_borrow_a_scorecard_card_through_its_canonical_id(
    base: Catalog,
) -> None:
    card = next(c for c in base.cards if c["provider"] == "openai" and not c.get("variant"))
    other = offer("other-model", canonical_id=card["model_id"])
    assert match_card(other, base.cards) is not None
    result = view(base, [], [other])
    assert result.offers == () and result.cards == ()


def test_an_own_model_with_its_own_canonical_id_is_still_offered(base: Catalog) -> None:
    card = next(c for c in base.cards if c["provider"] == "openai" and not c.get("variant"))
    own = offer(card["model_id"].partition("/")[2], canonical_id=card["model_id"])
    assert view(base, [], [own]).added == (own,)
