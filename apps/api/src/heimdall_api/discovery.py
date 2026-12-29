"""Cards for models that providers sell and the scorecard does not have yet.

Pure: the same catalog and offers always give the same result, and nothing is read or saved. A
new card holds only what an offer says, with gaps already filled by `sources.fill`. A model whose
price or limits are unknown, zero or absurd is only known by name, so it can be blocked and is
never used, listed or shown as free. Only a ":free" name may cost nothing. A scorecard card always
wins, and a new card takes its price, limits and sent name only from offers of that exact name.
"""

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from typing import Any

from .catalog import Catalog, Unusable, image_ceiling, make_model
from .gates import line_of
from .model_identity import offer_card_model
from .offer import Offer
from .offer_card import as_card
from .offer_catalog import NOT_CHAT_KINDS
from .offer_matching import match_card
from .pool import Model
from .score_file import apply
from .sources import fill, model_prices, models_dev

ROUTED = "openrouter"
"""Traffic without a connection goes here, so only its offers add models to the base router."""
REFERENCES = frozenset({model_prices.CONNECTION, models_dev.CONNECTION})
"""Lists to check facts against. Nothing is bought from them."""

_ID = re.compile(
    r"[a-z0-9][a-z0-9._-]*(/[A-Za-z0-9][A-Za-z0-9._-]*)+(:[A-Za-z0-9][A-Za-z0-9._-]*)?"
)
_DATE = re.compile(r"-(20\d\d-\d\d-\d\d|20\d{6})")
_BATCH = re.compile(r"[-:]batch($|[-:])")
"""Sold in batches only, so it gets no card."""
_BATCH_SPELLING = re.compile(r"[-:._]batch(es)?($|[-:._].*)")
"""Other spellings of it, and what follows them. These may be in use, so they are only hidden."""
_SAME_MODEL_VARIANTS = frozenset({"beta", "extended", "fast", "nitro", "thinking"})
_SUFFIX = re.compile(
    r"(-(20\d\d-\d\d-\d\d|20\d{6}|latest|preview|highspeed|ultrafast|fast|thinking)"
    r"|(?<=-preview)-\d\d-\d\d)$"
)
"""Endings, after normalising, that sell or name a model again."""
_KINDS = re.compile(r"[-:](thinking|preview|highspeed|ultrafast|fast)(?=$|[-:])")
"""Endings that tell newcomers apart from each other when none has the plain name."""
_PREVIEW_DAY = re.compile(r"-preview-(\d\d)-(\d\d)(?=$|[-:])")
_SOLD_OTHERWISE = re.compile(r"([-:](batch|fast|thinking))+$")
_CLAUDE_VERSION_FIRST = re.compile(
    r"^claude-(\d{1,2}(?:-\d{1,2})?)-(fable|haiku|opus|sonnet)(?=-|$)"
)
_MAKERS = {
    "alibaba": "qwen",
    "bytedance": "bytedance-seed",
    "meta": "meta-llama",
    "mistral": "mistralai",
    "particle": "particle-ai",
    "spacexai": "x-ai",
    "xai": "x-ai",
    "zai": "z-ai",
    "zhipuai": "z-ai",
}
"""Other names that provider lists give the scorecard's makers."""

NEW_DAYS = 14
"""A model is "New" for this many days after any source first had it."""

type Card = Mapping[str, Any]
type Sightings = Mapping[tuple[str, str], tuple[datetime, bool]]
"""By source and offer id: when it was first seen, and whether that was the source's first
reading, which says nothing about how old the model is."""


@dataclass(frozen=True)
class Discovered:
    routing: Catalog
    """The base catalog and the new models that can be reached without a connection."""
    listing: tuple[Card, ...]
    """Every model that is usable without a connection."""
    matching: tuple[Card, ...]
    """The cards to match offers with. New ones have no release date, so that a newcomer never
    marks a proven model as replaced."""
    public: tuple[Card, ...] = ()
    """`listing` for the public model list, without the repeats of models that are on it. Nothing
    else leaves them out: they are chosen and served like any other model. It also ends with
    the models whose details are pending, marked "pending". Those are for showing only."""
    choosable: tuple[Card, ...] = ()
    """What keys and routing settings can name, and the catalog tree shows: `listing` and the
    models that only a connection reaches."""


def names_of(offer: Offer) -> set[str]:
    """Every card id that `match_card` could tie this offer to."""
    found = {offer.id, offer.canonical_id, offer_card_model(offer.connection, offer.id)}
    if offer.maker is not None and "/" not in offer.id:
        found.add(f"{offer.maker}/{offer.id}")
    return {name for name in found if name}


def own_name(offer: Offer) -> str | None:
    """The card name that is this offer's own, not one it says it is also known by."""
    mapped = offer_card_model(offer.connection, offer.id)
    if mapped or "/" in offer.id:
        return mapped or offer.id
    return None if offer.maker is None else f"{offer.maker}/{offer.id}"


def _well_formed(name: str) -> bool:
    return _ID.fullmatch(name) is not None and ".." not in name


def _like(name: str) -> str:
    """Equal for a newcomer and the scored model that it is never offered beside."""
    maker, _, rest = name.lower().partition("/")
    rest = _SOLD_OTHERWISE.sub("", rest.replace(".", "-").replace("_", "-"))
    return f"{_MAKERS.get(maker, maker)}/{rest}"


def _spellings(name: str) -> tuple[list[str], bool, frozenset[str]]:
    """The name normalised, then with one more ending taken off each time, and whether a Claude
    name had its version before its family, and which `_KINDS` of ending were taken off.

    Equal spellings are likely one model. Only for hiding, never for joining them.
    """
    maker, _, rest = name.lower().partition("/")
    rest, _, variant = rest.partition(":")
    # "gpt5" is "gpt-5".
    rest = re.sub(r"(?<=[a-z]{2})(?=\d)", "-", rest.replace(".", "-").replace("_", "-"))
    prefix = f"{_MAKERS.get(maker, maker)}/"
    # Any other variant, such as ":free", is its own thing to pick.
    tail = "" if not variant or variant in _SAME_MODEL_VARIANTS else f":{variant}"
    stems = [rest]
    while (shorter := _SUFFIX.sub("", stems[-1])) != stems[-1]:
        stems.append(shorter)
    ordered = [_CLAUDE_VERSION_FIRST.sub(r"claude-\2-\1", stem) for stem in stems]
    found = [f"{prefix}{stem}{tail}" for stem in ordered]
    if variant in _SAME_MODEL_VARIANTS:
        found.insert(0, f"{prefix}{ordered[0]}:{variant}")
    kinds = _KINDS.findall(stems[0][len(stems[-1]) :] + (f":{variant}" if variant else ""))
    return found, ordered != stems, frozenset(kinds)


def _day(name: str) -> tuple[int, int]:
    """The year, if it says one, and the month and day of a dated name."""
    if date := _DATE.search(name):
        digits = date[1].replace("-", "")
        return int(digits[:4]), int(digits[4:])
    if short := _PREVIEW_DAY.search(name.lower()):
        return 0, int(short[1] + short[2])
    return 0, 0


def _repeats(names: Iterable[str], scored: Iterable[str]) -> dict[str, frozenset[str]]:
    """The names that repeat others, each with those it repeats, if there are any.

    They are other spellings of a scored model or of a newcomer, and batch names. A scored name
    is never shortened, so that "x" still shows when only "x-preview" is scored. Without a plain
    name, thinking, preview and fast ones are each offered.
    """
    taken: dict[str, set[str]] = {}
    for name in scored:
        taken.setdefault(_spellings(name)[0][0], set()).add(name)
    groups: dict[str, list[tuple[int, bool, int, int, str, frozenset[str]]]] = {}
    hidden: dict[str, frozenset[str]] = {}
    batches: list[str] = []
    for name in names:
        if _BATCH_SPELLING.search(name.lower()):
            batches.append(name)
            continue
        found, reordered, kinds = _spellings(name)
        if same := frozenset(n for spelling in found for n in taken.get(spelling, ())):
            hidden[name] = same
            continue
        year, day = _day(name)
        entry = len(found), reordered, -year, -day, name, kinds
        groups.setdefault(found[-1], []).append(entry)
    for group in groups.values():
        group.sort(key=lambda entry: entry[:5])
        plain = next((entry[4] for entry in group if not entry[5]), None)
        kept: dict[frozenset[str], str] = {}
        # The plainest spelling stays, then the latest date.
        for *_, name, kinds in group:
            if plain is None:
                first = kept.setdefault(kinds, name)
            else:
                first = plain
            if first != name:
                hidden[name] = frozenset({first})
        for stays in (plain, *kept.values()):
            if stays is not None:
                taken.setdefault(_spellings(stays)[0][0], set()).add(stays)
    for name in batches:
        found = _spellings(_BATCH_SPELLING.sub("", name.lower()))[0]
        hidden[name] = frozenset(n for spelling in found for n in taken.get(spelling, ()))
    return hidden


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
    name = own_name(offer)
    # A request sends the offer's id, so it must be as clean as the card's.
    sent = offer.id if "/" in offer.id else f"{offer.maker}/{offer.id}"
    if name is None or not _well_formed(name) or not _well_formed(sent):
        return None
    if _BATCH.search(name.lower()) or _BATCH.search(sent.lower()):
        return None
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


def _absurd(offer: Offer, free: bool) -> bool:
    """Whether a price or limit is there and cannot be true. A missing one is not absurd."""
    limits = offer.limits
    sizes = (limits.context, limits.input, limits.output)
    if any(n is not None and n > model_prices.MOST_CONTEXT for n in sizes):
        return True
    if limits.context is not None and (limits.output or 0) > limits.context:
        return True
    for price in offer.prices:
        when = price.when
        if when.tier or when.batch or when.region or when.detail:
            continue  # Never asked for, so never charged.
        if price.what not in ("input", "output"):
            continue
        if price.per != "million_tokens" or price.usd > model_prices.HIGHEST_USD:
            return True
        if price.usd < model_prices.LOWEST_USD and not (free and price.usd == 0):
            return True
    return False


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
        names = names_of(offer)
        if match_card(offer, [scored[n] for n in names if n in scored]) is not None:
            claimed |= names  # A second card with one of these names would make it ambiguous.
        elif (name := _own_id(offer)) is not None:
            unmatched.append((offer, name))
    found: dict[str, list[Offer]] = {}
    for offer, name in sorted(unmatched, key=lambda item: _rank(item[0])):
        if name not in claimed:
            found.setdefault(name, []).append(offer)
    return found


def _set_apart(offers: list[Offer], built: dict[str, Any], scored: set[str]) -> list[Card]:
    """Keep each new card to the offers of its own name.

    Matching also believes the other name an offer gives for itself, which would let a different
    model's price and id stand in for this one. A second card with the offer's own name makes such
    an offer match nothing. Some entries are dropped from `built` instead.
    """
    # A dated name that a listed model gives for itself is that model, so the listed one stays.
    for offer in offers:
        name, other = _own_id(offer), offer.canonical_id
        if name in built and other in built:
            start, _, variant = name.partition(":")
            longer, _, its = other.partition(":")
            if (
                variant == its
                and longer.startswith(start)
                and _DATE.fullmatch(longer[len(start) :])
            ):
                del built[other]
    # What an offer matching a scorecard card calls itself, which no second card may take.
    taken = set(scored)
    for offer in offers:
        names = names_of(offer)
        if names & scored:
            taken |= names
    blockers: dict[str, Card] = {}
    for offer in offers:
        if offer.connection in REFERENCES:
            continue
        near = [built[n][2] for n in names_of(offer) if n in built]
        reached = match_card(
            offer, [*near, *(blockers[n] for n in names_of(offer) if n in blockers)]
        )
        literal = own_name(offer)
        if reached is None or reached["model_id"] in (literal, None):
            continue
        if literal is None or literal in taken or reached["model_id"] not in built:
            built.pop(reached["model_id"], None)
        elif literal not in built:
            blockers[literal] = {
                "model_id": literal,
                "provider": literal.partition("/")[0],
                "variant": literal.partition(":")[2] or None,
                "released": None,
                "scores": [],
            }
    return list(blockers.values())


def _incomplete(offer: Offer) -> bool:
    """Whether a price or a limit that a model needs is unknown."""
    priced = {
        p.what
        for p in _priced(offer).prices
        if not (p.when.tier or p.when.batch or p.when.region or p.when.detail)
    }
    return (
        not {"input", "output"} <= priced
        or offer.limits.context is None
        or offer.limits.output is None
    )


def _pending_card(name: str, offer: Offer) -> Card:
    """What is shown of a model that cannot be used yet. No price, so it never looks free."""
    return {
        "model_id": name,
        "name": offer.name if offer.name.isprintable() else name,
        "provider": name.partition("/")[0],
        "pending": True,
    }


def _new(offers: Iterable[Offer], seen: Sightings, today: date) -> set[str]:
    """The names first seen lately. The earliest sighting of a name decides, and one from a
    source's first reading never makes it new."""
    earliest: dict[str, tuple[datetime, bool]] = {}
    for offer in offers:
        if (sighting := seen.get((offer.connection, offer.id))) is None:
            continue
        for name in names_of(offer):
            # At the same moment, a first reading wins.
            old = earliest.get(name)
            if old is None or (sighting[0], not sighting[1]) < (old[0], not old[1]):
                earliest[name] = sighting
    since = today - timedelta(days=NEW_DAYS)
    return {name for name, (at, first) in earliest.items() if not first and at.date() > since}


def _marked(cards: Iterable[Card], new: set[str]) -> tuple[Card, ...]:
    return tuple({**c, "new": True} if c["model_id"] in new else c for c in cards)


def _ranked(
    base: Catalog,
    built: Mapping[str, tuple[dict[str, Any], Model | None, dict[str, Any]]],
    family: Mapping[str, str],
) -> tuple[Catalog, dict[str, tuple[dict[str, Any], Model | None, dict[str, Any]]]]:
    """`base` and the new cards with the score file's scores, and one ranking over both.

    A score is a new model's only if it names that model's exact id.
    """
    assert base.shared is not None  # noqa: S101 - the caller asked
    scores, scorecard = base.shared
    # A new model without a known family is alone in one, so its scores vouch for no other.
    stubs = [
        card if name.split(":")[0] in family else {**card, "family": name}
        for name, (card, _, _) in built.items()
    ]
    every = (*base.cards, *(card for card, _, _ in built.values()))
    ranked = apply(replace(base, cards=every), scores, [*scorecard, *stubs])
    found = {c["model_id"]: c["scores"] for c in ranked.cards}
    built = {
        name: ({**card, "scores": found[name]}, model, identity)
        for name, (card, model, identity) in built.items()
    }
    return replace(base, ranker=ranked.ranker), built


def discover(
    base: Catalog, offers: Iterable[Offer], today: date, seen: Sightings | None = None
) -> Discovered:
    """`offers` are what is sold now, as `OfferStore.present` gives them. Without `seen`,
    nothing is marked new. A `base` from `score_file.apply` also scores the new models.

    Always start from the scorecard's own catalog, not from an earlier result.
    """
    lines = {line_of(c["model_id"]): str(c["family"]) for c in base.cards}
    scored = {str(c["model_id"]) for c in base.cards}
    offers = list(offers)
    known = set(base.known)
    built: dict[str, tuple[dict[str, Any], Model | None, dict[str, Any]]] = {}
    family: dict[str, str] = {}
    pending: dict[str, Card] = {}
    for name, group in sorted(_groups(base, offers).items()):
        known.add(name)
        maker, _, rest = name.partition("/")
        variant = rest.partition(":")[2] or None
        # One offer of nothing or of nonsense could be the one chosen, so the model waits.
        best = group[0]
        shown = best.writes is None or "text" in best.writes
        if any(_absurd(offer, variant == "free") for offer in group):
            if shown:
                pending[name] = _pending_card(name, best)
            continue
        kin = lines.get(line_of(name)) or best.family
        identity: dict[str, Any] = {
            "model_id": name,
            "name": best.name if best.name.isprintable() else name,
            "provider": maker,
            "family": kin or maker,
            "variant": variant,
            "is_router": maker == ROUTED,
            "scores": [],
        }
        routed = _build((o for o in group if o.connection == ROUTED), identity, today)
        usable = routed or _build(group, identity, today)
        if usable is None:
            if shown and all(map(_incomplete, group)):
                pending[name] = _pending_card(name, best)
            continue
        built[name] = usable[0], None if routed is None else routed[1], identity
        # Without a family it stays unplaced: its maker's name is not evidence.
        if kin:
            family[name.split(":")[0]] = f"{maker}/{kin}"
    blockers = _set_apart(offers, built, scored)
    if base.shared is not None:
        base, built = _ranked(base, built, family)

    cards: list[Card] = list(base.cards)
    listing: list[Card] = list(base.cards)
    matching: list[Card] = list(base.cards)
    models = dict(base.models)
    hidden = _repeats((n for n, (_, model, _) in built.items() if model is not None), scored)
    alike = {_like(name) for name in scored}
    public: list[Card] = list(base.cards)
    for name, (card, model, _) in built.items():
        unreleased = {**card, "released": None}
        matching.append(unreleased)
        # One that only a connection reaches, or that is a model we have sold otherwise, is
        # only reached through a connection.
        same = hidden.get(name)
        if model is None or (same is not None and _like(name) in alike):
            continue
        listing.append(card)
        if not same:
            public.append(card)
        cards.append(unreleased)
        models[name] = model
    # A pending model that repeats one already known is not shown twice.
    repeats = _repeats(pending, [*scored, *built])
    public += (
        card for name, card in pending.items() if name not in repeats and _like(name) not in alike
    )
    new = _new(offers, seen or {}, today)
    routing = replace(
        base,
        cards=tuple(cards),
        models=models,
        ranker=base.ranker.with_family(family),
        known=frozenset(known),
    )
    listed = {c["model_id"] for c in listing}
    choosable = [*listing, *(card for name, (card, _, _) in built.items() if name not in listed)]
    return Discovered(
        routing,
        _marked(listing, new),
        (*matching, *blockers),
        _marked(public, new),
        _marked(choosable, new),
    )
