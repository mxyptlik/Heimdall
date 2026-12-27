"""Match provider offers to scorecard cards, only when identity is provable.

An offer is tied to a card by exact model identifiers only. Nothing here matches on a display
name, family, release date, version prefix, alias or case-folded spelling: a wrong match would
let Heimdall send a request to a different model than the one it chose, so no match is safer.

Matching rules
----------------
`match_card(offer, cards)` returns the one card in `cards` that `offer` provably names, or `None`.

Exact identity proofs, each an exact string comparison with `card["model_id"]`:

1. Canonical id: `offer.canonical_id` equals `card["model_id"]`.
2. Provider-qualified id: `offer.id`, when it contains ``/``, equals `card["model_id"]`.
3. Maker + id: `f"{offer.maker}/{offer.id}"` equals `card["model_id"]`, when `offer.id` has no
   ``/``.

Provider agreement is required for every proof. The card must have a non-empty string
`model_id` and `provider`. The offer must state a provider through its `maker`, the part before
``/`` in `offer.id`, or the part before ``/`` in `offer.canonical_id`; all provider names it
states must be identical to each other and to `card["provider"]`.

Variant guards:

- A card's suffix after ``:`` and its `variant` field must agree, and must equal the suffix of
  `offer.id` (which is absent when there is no colon). A free, batch or router listing therefore
  cannot match a differently sold card.
- A canonical id is used only when it has no variant suffix, or the same suffix as `offer.id`. A
  canonical id with a different suffix makes the offer unprovable. So a free offer whose
  canonical id drops ``:free`` cannot match the paid card, while its own exact id can still match
  the free card.
- Aliases never match: an offer with `alias_of` set, or an id or canonical id starting with
  ``~``, returns `None`. A name that moves on to newer models has no fixed identity.
- A provider may state two names for one offer. The more exact one wins in two cases only: the
  canonical id is the offer's own name with a date after it, or the offer's own name is the
  canonical id with ``-fast`` after it. So a list that says `x` is `x-1214` is believed.
- Ambiguity is no match, otherwise: if two or more card entries in `cards` match (including
  duplicate entries with the same model id), `match_card` returns `None`.
- No normalization is performed. Whitespace, letter case and punctuation must already be
  identical.

Join helper
------------
`group_offers(offers, cards)` groups offers by the matched card's `model_id`, or by
`(offer.connection, offer.id)` when unmatched. Each offer is kept whole and unchanged, so its
limits, prices, doors, privacy and connection remain its own facts and are never overwritten by
another offer for the same model. Groups come back in a deterministic order: matched groups by
`model_id`, then unmatched groups by `(connection, offer.id)`; offers inside a group by
`(connection, offer.id, read_at)` and their input position.
"""

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from .model_identity import offer_card_model
from .offer import Offer

type Card = Mapping[str, Any]

__all__ = [
    "CardIndex",
    "OfferGroup",
    "group_offers",
    "join_offers",
    "match_card",
    "match_offer",
    "offers_for_card",
]


@dataclass(frozen=True)
class OfferGroup:
    """Every offer for one matched model, or one unmatched offer's own group."""

    card: Card | None
    offers: tuple[Offer, ...]

    @property
    def model_id(self) -> str | None:
        """The matched card's model id, or None for an unmatched offer group."""
        if self.card is None:
            return None
        return _card_model_id(self.card)


def _card_model_id(card: Card) -> str | None:
    value = card.get("model_id")
    return value if isinstance(value, str) and value else None


def _provider(name: str) -> str | None:
    """The provider before the first slash, or None when the name is not qualified."""
    provider, slash, _ = name.partition("/")
    return provider if slash else None


def _variant(name: str) -> str | None:
    """The suffix after the first colon, or None when there is no colon."""
    _, colon, suffix = name.partition(":")
    return suffix if colon else None


def _stated_providers(offer: Offer) -> frozenset[str]:
    """Every provider name the offer's own identity fields state."""
    found: set[str] = set()
    if offer.maker is not None:
        found.add(offer.maker)
    for name in (offer.id, offer.canonical_id):
        if name is None:
            continue
        provider = _provider(name)
        if provider is not None:
            found.add(provider)
    return frozenset(found)


def _is_alias(offer: Offer) -> bool:
    if offer.alias_of is not None or offer.id.startswith("~"):
        return True
    return offer.canonical_id is not None and offer.canonical_id.startswith("~")


def _card_variant(card: Card, model_id: str) -> tuple[bool, str | None]:
    """(consistent, variant): whether the card's variant field and id suffix agree."""
    suffix = _variant(model_id)
    declared = card.get("variant")
    if declared is None:
        return True, suffix
    if not isinstance(declared, str):
        return False, None
    if suffix is not None and declared != suffix:
        return False, None
    return True, declared if suffix is None else suffix


def _candidate(offer: Offer, card: Card) -> bool:
    model_id = _card_model_id(card)
    if model_id is None:
        return False
    provider = card.get("provider")
    if not isinstance(provider, str) or not provider:
        return False
    if _stated_providers(offer) != frozenset({provider}):
        return False

    offer_variant = _variant(offer.id)
    variant_ok, card_variant = _card_variant(card, model_id)
    if not variant_ok or card_variant != offer_variant:
        return False

    canonical = offer.canonical_id
    if canonical is not None:
        canonical_variant = _variant(canonical)
        if canonical_variant is not None and canonical_variant != offer_variant:
            return False
        if canonical_variant == offer_variant and canonical == model_id:
            return True

    if _provider(offer.id) is not None:
        return offer.id == model_id
    if offer.maker is not None:
        return f"{offer.maker}/{offer.id}" == model_id
    return False


_DATED = re.compile(r"-(\d{4}|\d{8}|20\d\d-\d\d-\d\d)")


def _more_exact(offer: Offer, matches: list[Card]) -> list[Card]:
    """Of the two names the offer states for itself, the one that says more, if one does."""
    canonical = offer.canonical_id
    literal = offer.id if "/" in offer.id else f"{offer.maker}/{offer.id}"
    if canonical is None or {_card_model_id(card) for card in matches} != {canonical, literal}:
        return matches
    if canonical.startswith(literal) and _DATED.fullmatch(canonical[len(literal) :]):
        wanted = canonical
    elif literal == f"{canonical}-fast":
        wanted = literal
    else:
        return matches
    return [card for card in matches if _card_model_id(card) == wanted]


def match_card(offer: Offer, cards: Iterable[Card]) -> Card | None:
    """The one card the offer provably names, or None when none or several could match."""
    if _is_alias(offer):
        return None
    if len(_stated_providers(offer)) != 1:
        return None
    # Strict identity rules apply everywhere. Only a reviewed exact
    # (connection provider, offer id) -> card model id entry may override the spelling.
    override = offer_card_model(offer.connection, offer.id)
    if override is not None:
        matches = [card for card in cards if _card_model_id(card) == override]
    else:
        matches = [card for card in cards if _candidate(offer, card)]
        if len(matches) > 1:
            matches = _more_exact(offer, matches)
    return matches[0] if len(matches) == 1 else None


class CardIndex:
    """Cards by model id, so that matching many offers does not compare each with every card."""

    def __init__(self, cards: Iterable[Card]) -> None:
        self._by_id: dict[str, list[Card]] = {}
        for card in cards:
            if (model_id := _card_model_id(card)) is not None:
                self._by_id.setdefault(model_id, []).append(card)

    def near(self, offer: Offer) -> list[Card]:
        """Every card `match_card` could tie this offer to: each proof names the model id."""
        override = offer_card_model(offer.connection, offer.id)
        if override is not None:
            return self._by_id.get(override, [])
        names = {offer.id, offer.canonical_id, f"{offer.maker}/{offer.id}"}
        return [card for name in names if name for card in self._by_id.get(name, ())]

    def match(self, offer: Offer) -> Card | None:
        """The same answer as `match_card` with all the cards."""
        return match_card(offer, self.near(offer))


def _ordered(items: list[tuple[int, Offer]]) -> tuple[Offer, ...]:
    return tuple(
        offer
        for _, offer in sorted(
            items,
            key=lambda item: (
                item[1].connection,
                item[1].id,
                item[1].read_at,
                item[0],
            ),
        )
    )


def _names(offer: Offer, model_id: str) -> bool:
    """Whether `match_card` could tie this offer to `model_id`; see `CardIndex.near`."""
    override = offer_card_model(offer.connection, offer.id)
    if override is not None:
        return override == model_id
    if model_id in (offer.id, offer.canonical_id):
        return True
    return offer.maker is not None and f"{offer.maker}/{offer.id}" == model_id


def offers_for_card(
    offers: Iterable[Offer], cards: Iterable[Card], model_id: str
) -> tuple[Offer, ...]:
    """The offers `group_offers` puts under `model_id`, without matching all the others."""
    index_of = CardIndex(cards)
    found = []
    for index, offer in enumerate(offers):
        if _names(offer, model_id):
            card = index_of.match(offer)
            if card is not None and _card_model_id(card) == model_id:
                found.append((index, offer))
    return _ordered(found)


def group_offers(offers: Iterable[Offer], cards: Iterable[Card]) -> tuple[OfferGroup, ...]:
    """Group offers by matched card model id, or by connection and id when unmatched."""
    index_of = CardIndex(cards)
    matched: dict[str, tuple[Card, list[tuple[int, Offer]]]] = {}
    unmatched: dict[tuple[str, str], list[tuple[int, Offer]]] = {}
    for index, offer in enumerate(offers):
        card = index_of.match(offer)
        if card is None:
            unmatched.setdefault((offer.connection, offer.id), []).append((index, offer))
            continue
        model_id = _card_model_id(card)
        if model_id is None:
            continue
        if model_id not in matched:
            matched[model_id] = (card, [])
        matched[model_id][1].append((index, offer))
    groups = [
        OfferGroup(card=matched[model_id][0], offers=_ordered(matched[model_id][1]))
        for model_id in sorted(matched)
    ]
    groups.extend(
        OfferGroup(card=None, offers=_ordered(unmatched[key])) for key in sorted(unmatched)
    )
    return tuple(groups)


match_offer = match_card
join_offers = group_offers
