"""Cards for models that providers sell and the scorecard does not have yet.

Pure: the same catalog and offers always give the same result, and nothing is read or saved. A
new card holds only what an offer says, with gaps already filled by `sources.fill`. A model whose
price or limits are unknown is only known by name, so it can be blocked and is never used, listed
or shown as free. A scorecard card always wins.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import date
from typing import Any

from .catalog import Catalog, Unusable, image_ceiling, make_model
from .gates import line_of
from .model_identity import offer_card_model
from .offer import Offer
from .offer_card import as_card
from .offer_catalog import NOT_CHAT_KINDS
from .offer_matching import match_card
from .pool import Model
from .sources import fill, model_prices, models_dev

ROUTED = "openrouter"
"""Traffic without a connection goes here, so only its offers add models to the base router."""
REFERENCES = frozenset({model_prices.CONNECTION, models_dev.CONNECTION})
"""Lists to check facts against. Nothing is bought from them."""

type Card = Mapping[str, Any]


@dataclass(frozen=True)
class Discovered:
    routing: Catalog
    """The base catalog and the new models that can be reached without a connection."""
    listing: tuple[Card, ...]
    """Every usable model, for people to see and pick."""
    matching: tuple[Card, ...]
    """The cards to match offers with. New ones have no release date, so that a newcomer never
    marks a proven model as replaced."""


def _names(offer: Offer) -> set[str]:
    """Every card id that `match_card` could tie this offer to."""
    found = {offer.id, offer.canonical_id, offer_card_model(offer.connection, offer.id)}
    if offer.maker is not None and "/" not in offer.id:
        found.add(f"{offer.maker}/{offer.id}")
    return {name for name in found if name}


def _own_id(offer: Offer) -> str | None:
    """The id a new card for this offer would have, or None when it must not have one."""
    if (
        offer.connection in REFERENCES
        or offer.alias_of is not None
        or offer.maker is None
        or offer.kind in NOT_CHAT_KINDS
        or offer.stage == "retired"
        or offer.id.startswith(("~", "ft:", "auto"))
        or (offer.canonical_id or "").startswith("~")
    ):
        return None
    mapped = offer_card_model(offer.connection, offer.id)
    name = mapped or (offer.id if "/" in offer.id else f"{offer.maker}/{offer.id}")
    # The same identity that matching will ask for, or the card would never get its offer.
    stated = {offer.maker}
    stated |= {n.partition("/")[0] for n in (offer.id, offer.canonical_id) if n and "/" in n}
    if stated != {name.partition("/")[0]} or name.startswith("auto"):
        return None
    return name


def _rank(offer: Offer) -> tuple[int, str, str]:
    """The maker's own word first, then the route used without a connection."""
    own = fill.PROVIDERS.get(offer.connection, offer.connection) == offer.maker
    return (0 if own else 1 if offer.connection == ROUTED else 2), offer.connection, offer.id


def _priced(offer: Offer) -> Offer:
    """Direct prices may come only from the price list, never from the list of facts."""
    if offer.connection in fill.PROVIDERS and offer.sources.get("prices") == models_dev.CONNECTION:
        return offer.model_copy(update={"prices": ()})
    return offer


def _build(
    offers: Iterable[Offer], identity: Mapping[str, Any], today: date
) -> tuple[dict[str, Any], Model] | None:
    """The card and model from the first offer that can be used."""
    for offer in offers:
        try:
            card = as_card(_priced(offer), identity)
            model = make_model(card, today, image_ceiling(card["model_id"]))
        except (Unusable, KeyError, TypeError, ValueError, ArithmeticError, AttributeError):
            continue
        return {**card, "generated": True}, model
    return None


def _groups(base: Catalog, offers: Iterable[Offer]) -> dict[str, list[Offer]]:
    """The offers of each model that needs a new card, best first."""
    scored = {str(c["model_id"]): c for c in base.cards}
    claimed = set(base.known) | set(scored)
    unmatched: list[tuple[Offer, str]] = []
    for offer in offers:
        names = _names(offer)
        if match_card(offer, [scored[n] for n in names if n in scored]) is not None:
            claimed |= names  # A second card with one of these names would make it ambiguous.
        elif (name := _own_id(offer)) is not None:
            unmatched.append((offer, name))
    ids = {name for _, name in unmatched}
    found: dict[str, list[Offer]] = {}
    for offer, name in sorted(unmatched, key=lambda item: _rank(item[0])):
        # A provider that says which other listed model this is, is believed, as matching does.
        other = offer.canonical_id
        if other in ids and other.partition(":")[2] == name.partition(":")[2]:
            name = other
        if name not in claimed:
            found.setdefault(name, []).append(offer)
    return found


def discover(base: Catalog, offers: Iterable[Offer], today: date) -> Discovered:
    """`offers` are what is sold now, as `OfferStore.present` gives them.

    Always start from the scorecard's own catalog, not from an earlier result.
    """
    lines = {line_of(c["model_id"]): str(c["family"]) for c in base.cards}
    cards: list[Card] = list(base.cards)
    listing: list[Card] = list(base.cards)
    matching: list[Card] = list(base.cards)
    models = dict(base.models)
    known = set(base.known)
    family: dict[str, str] = {}
    for name, group in sorted(_groups(base, offers).items()):
        known.add(name)
        maker, _, rest = name.partition("/")
        best = group[0]
        kin = lines.get(line_of(name)) or best.family
        identity: dict[str, Any] = {
            "model_id": name,
            "name": best.name,
            "provider": maker,
            "family": kin or maker,
            "variant": rest.partition(":")[2] or None,
            "is_router": maker == ROUTED,
            "scores": [],
        }
        routed = _build((o for o in group if o.connection == ROUTED), identity, today)
        built = routed or _build(group, identity, today)
        if built is None:
            continue
        card, model = built
        unreleased = {**card, "released": None}
        listing.append(card)
        matching.append(unreleased)
        if routed is not None:
            cards.append(unreleased)
            models[name] = model
        # Without a family it stays unplaced: its maker's name is not evidence.
        if kin:
            family[name.split(":")[0]] = f"{maker}/{kin}"
    routing = replace(
        base,
        cards=tuple(cards),
        models=models,
        ranker=base.ranker.with_family(family),
        known=frozenset(known),
    )
    return Discovered(routing, tuple(listing), tuple(matching))
