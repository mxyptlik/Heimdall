"""One workspace's offers: the shared ones and those only its own model lists hold.

Pure: nothing is read, kept or saved here, so one workspace's models cannot reach another. What
is returned is for that workspace alone. It must never be given to the shared router, price table,
model choices or offer store.
"""

import json
from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date
from typing import Any, NamedTuple

from .catalog import Catalog, Unusable, image_ceiling, make_model
from .discovery import Card, discover, names_of, own_name
from .model_identity import offer_card_model
from .offer import Offer
from .offer_card import as_card
from .offer_catalog import NOT_CHAT_KINDS, offer_problem
from .offer_matching import CardIndex, match_card
from .score_file import Entry, _merged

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


type Scores = tuple[date, Mapping[str, Sequence[Entry]]]
"""The score file's date, and its scores by model id."""


def scored(card: Card, scores: Scores | None) -> Card:
    """A card made from a list's offer, with the score file's scores for its exact id."""
    if scores is None or not card.get("generated") or card.get("scores"):
        return card
    day, by_model = scores
    return _merged({**card, "scores": []}, by_model.get(card["model_id"], ()), day)


def _own_name(offer: Offer, model: str) -> bool:
    mapped = offer_card_model(offer.connection, offer.id)
    return model in (mapped, offer.id, f"{offer.maker}/{offer.id}")


def add_cards(
    base: Catalog, current: Sequence[Card], merged: Merged, today: date
) -> WorkspaceOffers:
    """`base` is the scorecard's own catalog and `current` the matching cards in use now.

    An own offer is left out when it matches no card, matches a card of another name,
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
    taken = _taken(new, merged.shared)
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
        # No other name borrows a card's identity and price, whatever its canonical id says.
        if not _own_name(offer, card["model_id"]):
            continue
        if offer_problem(offer, card, model_id=card["model_id"], today=today) is None:
            usable.append(offer)
    return WorkspaceOffers((*merged.shared, *usable), tuple(usable), cards)


def _taken(new: Sequence[Card], shared: Iterable[Any]) -> set[str]:
    """The names of new cards that a shared offer would match."""
    index = CardIndex(new)
    return {
        str(card["model_id"])
        for offer in shared
        for card in index.near(offer)
        if match_card(offer, [card]) is not None
    }


# --- The rows a list is listed from ---------------------------------------------------------------
#
# Listing builds no `Offer`: what it needs of one is derived when the list is read, and stored.

_IDENTITY = ("model_id", "provider", "family", "variant", "is_router", "released", "retires")
_NEW = (*_IDENTITY, "name", "open_weight")
"""What is kept of a new model's card while a list is looked through."""


@dataclass(frozen=True)
class Derived:
    """What is stored for one offer of one connection's list."""

    offer_id: str
    names: list[str]
    card_name: str | None
    card: Mapping[str, Any] | None
    offer: str
    """The filled offer as JSON."""


@dataclass(frozen=True, slots=True)
class Listed:
    """One stored row as listing reads it."""

    offer: Any
    """The fields of an `Offer` that matching and choosing a connection read, unvalidated."""
    card_name: str | None
    card: str | None
    """Kept as JSON, and read only while needed: thousands of dicts kept at once make Python's
    garbage collector stop every request."""


class Own(NamedTuple):
    """One usable offer that only a workspace's own list adds."""

    offer: Any
    stored: str
    identity: Card
    """Whose name, maker, family and dates the model has."""

    def card(self) -> dict[str, Any]:
        """The model's card: this offer's facts under `identity`."""
        return _facts(json.loads(self.stored), self.identity)

    def open_weight(self) -> bool:
        return bool(self.card().get("open_weight"))


def _facts(stored: dict[str, Any], identity: Card) -> dict[str, Any]:
    facts = {**stored, **{key: identity[key] for key in _IDENTITY if key in identity}}
    facts["name"] = identity.get("name", facts["name"])
    facts["scores"] = identity.get("scores", [])
    facts["open_weight"] = identity.get("open_weight", stored.get("open_weight"))
    return facts


def derive(base: Catalog | None, offers: Sequence[Offer], today: date) -> list[Derived]:
    """One row for each offer, already filled. Without `base` no offer gets a card."""
    built: dict[str, Card] = {}
    if base is not None:
        # No scorecard name is taken here: which of these names it has is asked when listing.
        empty = replace(base, cards=(), models={}, known=frozenset(), shared=None)
        built = {
            str(c["model_id"]): c for c in discover(empty, offers, today).matching if "family" in c
        }
    rows = []
    for offer in offers:
        name = own_name(offer)
        card_name = name if name in built else None
        identity = built[name] if card_name is not None and name is not None else None
        card: dict[str, Any] | None = None
        if base is not None and offer.kind not in NOT_CHAT_KINDS:
            card = as_card(offer, identity or {"model_id": name or offer.id, "scores": []})
            if _unusable(card, today):
                card = None
        rows.append(
            Derived(offer.id, sorted(names_of(offer)), card_name, card, offer.model_dump_json())
        )
    return rows


def _unusable(card: Mapping[str, Any], today: date) -> bool:
    try:
        make_model(card, today, image_ceiling(card["model_id"]))
    except (Unusable, KeyError, TypeError, ValueError, ArithmeticError, AttributeError):
        return True
    return False


def evaluate(
    rows: Sequence[Listed], shared: Sequence[Offer], current: Sequence[Card], today: date
) -> dict[str, list[Own]]:
    """By model name, the offers only these rows add that can be used, each with its card.

    The same rules as `merge` and `add_cards`, without building an `Offer`.
    """
    taken = {(offer.connection, offer.id) for offer in shared}
    rows = sorted(
        (r for r in rows if (r.offer.connection, r.offer.id) not in taken),
        key=lambda r: (r.offer.connection, r.offer.id),
    )
    existing = {card["model_id"] for card in current}
    new: dict[str, Card] = {}
    for row in rows:
        name = row.card_name
        if row.card is not None and name is not None and name not in existing and name not in new:
            stored = json.loads(row.card)
            kept = {key: stored[key] for key in _NEW if key in stored}
            new[name] = {**kept, "released": None, "generated": True}
    dropped_names = _taken(list(new.values()), shared)
    dropped = CardIndex(c for n, c in new.items() if n in dropped_names)
    every = CardIndex((*current, *(c for n, c in new.items() if n not in dropped_names)))
    found: dict[str, list[Own]] = {}
    for row in rows:
        offer = row.offer
        if row.card is None:
            continue
        if any(match_card(offer, [card]) is not None for card in dropped.near(offer)):
            continue
        card = every.match(offer)
        if card is None or "family" not in card or not _own_name(offer, card["model_id"]):
            continue
        if _unusable(_facts(json.loads(row.card), card), today):
            continue
        found.setdefault(str(card["model_id"]), []).append(Own(offer, row.card, card))
    return found
