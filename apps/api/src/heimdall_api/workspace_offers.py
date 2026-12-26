"""One workspace's offers: the shared ones and those only its own model lists hold.

Pure: nothing is read, kept or saved here, so one workspace's models cannot reach another. What
is returned is for that workspace alone. It must never be given to the shared router, price table,
model choices or offer store.
"""

from collections.abc import Awaitable, Callable, Iterable, Sequence
from dataclasses import dataclass, replace
from datetime import date

from .catalog import Catalog
from .discovery import Card, discover
from .model_identity import offer_card_model
from .offer import Offer
from .offer_catalog import offer_problem
from .offer_matching import CardIndex, match_card

type FillGaps = Callable[[str, Sequence[Offer]], Awaitable[list[Offer]]]
"""`OfferStore.fill_gaps`."""


@dataclass(frozen=True)
class Merged:
    shared: tuple[Offer, ...]
    added: tuple[Offer, ...]
    """What only the workspace's own lists hold, with its gaps filled."""


@dataclass(frozen=True)
class WorkspaceOffers:
    offers: tuple[Offer, ...]
    """The shared offers, then the workspace's own that can be used."""
    added: tuple[Offer, ...]
    cards: tuple[Card, ...]
    """New cards, to match offers with after the current ones, for this workspace only."""


async def merge(shared: Iterable[Offer], own: Iterable[Offer], fill_gaps: FillGaps) -> Merged:
    """`shared` as `OfferStore.present` gives them; `own` as the workspace's lists hold them.

    The shared offer wins when both have the same id on the same connection.
    """
    shared = tuple(shared)
    taken = {(offer.connection, offer.id) for offer in shared}
    fresh: dict[str, list[Offer]] = {}
    for offer in own:
        # Two connections of one provider may list the same model.
        if (offer.connection, offer.id) not in taken:
            taken.add((offer.connection, offer.id))
            fresh.setdefault(offer.connection, []).append(offer)
    added: list[Offer] = []
    for connection, offers in fresh.items():
        added.extend(await fill_gaps(connection, offers))
    return Merged(shared, tuple(added))


def _own_name(offer: Offer, model: str) -> bool:
    mapped = offer_card_model(offer.connection, offer.id)
    return model in (mapped, offer.id, f"{offer.maker}/{offer.id}")


def add_cards(
    base: Catalog, current: Sequence[Card], merged: Merged, today: date
) -> WorkspaceOffers:
    """`base` is the scorecard's own catalog and `current` the matching cards in use now.

    An own offer is left out when it matches no card, matches a generated card of another name,
    or cannot be priced or bounded. A new card that a shared offer would match is dropped along
    with the own offers that need it.
    """
    # A card without a family only blocks a name (see `discovery`), and discover cannot read it.
    carded = tuple(card for card in current if "family" in card)
    found = discover(replace(base, cards=carded), merged.added, today)
    existing = {card["model_id"] for card in current}
    new = [card for card in found.matching[len(carded) :] if card["model_id"] not in existing]

    # A shared offer with a card would be left with two, and one without is held back for a
    # reason, such as an absurd price, that a workspace's own model must not lift.
    newer = CardIndex(new)
    taken = {
        card["model_id"]
        for offer in merged.shared
        for card in newer.near(offer)
        if match_card(offer, [card]) is not None
    }
    dropped = CardIndex(card for card in new if card["model_id"] in taken)
    cards = tuple(card for card in new if card["model_id"] not in taken)

    usable: list[Offer] = []
    every = CardIndex((*current, *cards))
    for offer in merged.added:
        if any(match_card(offer, [card]) is not None for card in dropped.near(offer)):
            continue
        card = every.match(offer)
        if card is None or "family" not in card:
            continue
        # A generated card is one exact name: no other name borrows its identity.
        if card.get("generated") and not _own_name(offer, card["model_id"]):
            continue
        if offer_problem(offer, card, model_id=card["model_id"], today=today) is None:
            usable.append(offer)
    return WorkspaceOffers((*merged.shared, *usable), tuple(usable), cards)
