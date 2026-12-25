"""models.dev: a metadata catalog of providers and their models, used only to fill gaps.

It is not a provider connection and is not in the refresh sources: it cannot serve a request.
"""

from collections.abc import Mapping, Sequence
from datetime import datetime
from decimal import Decimal, localcontext
from typing import Any, NamedTuple

from ..offer import Abilities, Media, Offer, Price, When
from ._common import (
    KINDS,
    Reading,
    add_not_understood,
    day,
    dedupe_prices,
    effort_from_options,
    identity,
    listing,
    maker,
    mapping,
    media,
    merge_when,
    money,
    positive,
    read_entries,
    read_limits,
    reject_removed_kind,
    stage,
    text,
    unknown_paths,
    word,
)

CONNECTION = "models-dev"
URL = "https://models.dev/api.json"
HIGHEST_USD = Decimal(1000)
"""Per million tokens. A larger models.dev price is far more likely to be a mistake."""

_PRICE_NAMES = {
    "input": "input",
    "output": "output",
    "cache_read": "cache_read",
    "cache_write": "cache_write",
    "input_audio": "audio_input",
    "output_audio": "audio_output",
    "reasoning": "reasoning",
}

IGNORED: dict[str, str] = {
    "provider.id": "provider name; not a model field",
    "provider.env": "API key environment variable name; not a model field",
    "provider.npm": "SDK package name",
    "provider.api": "provider base address; not in Offer",
    "provider.name": "provider display name; not a model field",
    "provider.doc": "documentation address; not a model field",
    "description": "description",
    "last_updated": "last update time; no Offer field",
    "interleaved.field": "interleaving detail; not in Offer",
    **{
        f"experimental.modes.{mode}.provider": "provider request details; not in Offer"
        for mode in ("fast", "flex", "pro", "ultrafast")
    },
}

_MODES = ("fast", "flex", "pro", "ultrafast")
_COST_KEYS = (
    "input",
    "output",
    "cache_read",
    "cache_write",
    "input_audio",
    "output_audio",
    "reasoning",
)
_READ_WORDS = (
    "attachment canonical_model_id family id knowledge name open_weights reasoning "
    "reasoning_options release_date status structured_output temperature tool_call type "
    "limit.context limit.input limit.output modalities.input modalities.output "
    "reasoning_options[].max reasoning_options[].min reasoning_options[].type "
    "reasoning_options[].values cost.tiers[].tier.size cost.tiers[].tier.type"
)
READ = (
    frozenset(_READ_WORDS.split())
    | {f"cost.{key}" for key in _COST_KEYS}
    | {f"cost.context_over_200k.{key}" for key in _COST_KEYS[:4]}
    | {f"cost.tiers[].{key}" for key in _COST_KEYS[:4]}
    | {f"experimental.modes.{mode}.cost.{key}" for mode in _MODES for key in _COST_KEYS}
)


class Filled(NamedTuple):
    offer: Offer
    disagreements: tuple[tuple[str, Any, Any], ...]


def _input_modalities(entry: Mapping[str, Any], modalities: Mapping[str, Any]) -> list[Any]:
    values = listing(modalities.get("input"))
    return [*values, "file"] if entry.get("attachment") is True else values


def _modalities(
    entry: Mapping[str, Any], modalities: Mapping[str, Any]
) -> tuple[frozenset[Media] | None, frozenset[Media] | None]:
    raw_reads = modalities.get("input")
    reads = media(_input_modalities(entry, modalities)) if isinstance(raw_reads, list) else None
    raw_writes = modalities.get("output")
    writes = media(listing(raw_writes)) if isinstance(raw_writes, list) else None
    return reads, writes


def _price(value: Any) -> Decimal | None:
    usd = money(value)
    if usd is None:
        return None
    try:
        with localcontext() as context:
            context.prec = 28
            context.Emax = 999_999
            context.Emin = -999_999
            if usd > HIGHEST_USD:
                return None
            if usd and usd.adjusted() < -100:
                return None
            return +usd
    except ArithmeticError:
        return None


def _cost_prices(cost: Mapping[str, Any], when: When | None = None) -> list[Price]:
    start = when if when is not None else When()
    lines: list[Price] = []
    for key, what in _PRICE_NAMES.items():
        if key not in cost:
            continue
        usd = _price(cost[key])
        if usd is not None:
            lines.append(Price(what=what, usd=usd, when=start))
    over = cost.get("context_over_200k")
    if isinstance(over, Mapping):
        above = merge_when(start, When(above_tokens=200_000))
        if above is not None:
            for key in ("input", "output", "cache_read", "cache_write"):
                usd = _price(over.get(key))
                if usd is not None:
                    lines.append(Price(what=_PRICE_NAMES[key], usd=usd, when=above))
    for item in listing(cost.get("tiers")):
        if not isinstance(item, Mapping):
            continue
        tier = mapping(item.get("tier"))
        size = positive(tier.get("size"))
        applicable = start if size is None else merge_when(start, When(above_tokens=size))
        if applicable is None:
            continue
        for key in ("input", "output", "cache_read", "cache_write"):
            usd = _price(item.get(key))
            if usd is not None:
                lines.append(Price(what=_PRICE_NAMES[key], usd=usd, when=applicable))
    return lines


def _all_prices(entry: Mapping[str, Any]) -> tuple[Price, ...]:
    lines = _cost_prices(mapping(entry.get("cost")))
    modes = mapping(mapping(entry.get("experimental")).get("modes"))
    for mode, node in modes.items():
        if not isinstance(node, Mapping):
            continue
        tier = word(mode)
        cost = node.get("cost")
        if tier is None or not isinstance(cost, Mapping):
            continue
        lines.extend(_cost_prices(cost, When(tier=tier)))
    return dedupe_prices(lines)


def _facts(entry: Mapping[str, Any], provider_id: str | None = None) -> dict[str, Any]:
    """Every Offer field that a models.dev model entry can tell us, by dotted name."""
    found: dict[str, Any] = {}
    canonical = text(entry.get("canonical_model_id"))
    made_by = maker(canonical, provider_id)
    if made_by is not None:
        found["maker"] = made_by
    family = word(entry.get("family"))
    if family is not None:
        found["family"] = family
    if canonical is not None:
        found["canonical_id"] = canonical
    open_weights = entry.get("open_weights")
    if isinstance(open_weights, bool):
        found["open_weights"] = open_weights
    found_stage = stage(entry.get("status"))
    if found_stage is not None:
        found["stage"] = found_stage
    released = day(entry.get("release_date"))
    if released is not None:
        found["released"] = released
    knowledge = day(entry.get("knowledge"))
    if knowledge is not None:
        found["knowledge_until"] = knowledge
    modalities = mapping(entry.get("modalities"))
    reads, writes = _modalities(entry, modalities)
    if reads is not None:
        found["reads"] = reads
    if writes is not None:
        found["writes"] = writes
    limit = mapping(entry.get("limit"))
    if limit:
        for name in ("context", "input", "output"):
            value = positive(limit.get(name), filler_one=name == "output")
            if value is not None:
                found[f"limits.{name}"] = value
    if isinstance(entry.get("tool_call"), bool):
        found["can.tools"] = entry["tool_call"]
    if isinstance(entry.get("structured_output"), bool):
        found["can.structured_output"] = entry["structured_output"]
    if isinstance(entry.get("reasoning"), bool):
        found["can.reasoning"] = entry["reasoning"]
    effort = effort_from_options(entry.get("reasoning_options"))
    if effort is not None:
        found["can.effort"] = effort
    if entry.get("temperature") is True:
        found["can.settings"] = ("temperature",)
    prices = _all_prices(entry)
    if prices:
        found["prices"] = prices
    return found


def _one(provider_id: str, entry: Mapping[str, Any], read_at: datetime) -> Offer:
    item_id, name = identity(entry)
    facts = _facts(entry, provider_id)
    raw_type = entry.get("type")
    reject_removed_kind(item_id, raw_type)
    kind = KINDS.get(raw_type.lower(), "other") if isinstance(raw_type, str) else "chat"
    reads, writes = _modalities(entry, mapping(entry.get("modalities")))
    return Offer(
        connection=CONNECTION,
        # models.dev lists every provider under one reply, and two providers may sell the same
        # model id. The provider prefix keeps the offer keys unique inside this connection.
        id=f"{provider_id}/{item_id}",
        name=name,
        kind=kind,
        read_at=read_at,
        maker=facts.get("maker"),
        family=facts.get("family"),
        canonical_id=facts.get("canonical_id"),
        open_weights=facts.get("open_weights"),
        stage=facts.get("stage"),
        released=facts.get("released"),
        knowledge_until=facts.get("knowledge_until"),
        reads=reads,
        writes=writes,
        limits=read_limits(mapping(entry.get("limit"))),
        can=Abilities(
            tools=facts.get("can.tools"),
            structured_output=facts.get("can.structured_output"),
            reasoning=facts.get("can.reasoning"),
            effort=facts.get("can.effort"),
            settings=facts.get("can.settings"),
        ),
        paid_by="use",
        prices=facts.get("prices", ()),
        not_understood=unknown_paths(entry, READ, IGNORED),
    )


def read_models(data: Mapping[str, Any], read_at: datetime) -> Reading:
    offers: list[Offer] = []
    skipped: list[tuple[str, str]] = []
    for provider_id, provider in data.items():
        if not isinstance(provider, Mapping):
            skipped.append((str(provider_id), "provider is not an object"))
            continue
        models = provider.get("models")
        if not isinstance(models, Mapping):
            skipped.append((str(provider_id), "models is not an object"))
            continue
        metadata = {key: value for key, value in provider.items() if key != "models"}
        provider_unknown = unknown_paths({"provider": metadata}, READ, IGNORED)
        provider_name = str(provider_id)

        def make(entry: Mapping[str, Any], name: str = provider_name) -> Offer:
            return _one(name, entry, read_at)

        reading = read_entries([entry for entry in models.values()], make)
        skipped.extend(reading.skipped)
        offers.extend(add_not_understood(offer, provider_unknown) for offer in reading.offers)
    return Reading(tuple(offers), tuple(skipped))


read = read_models


def _missing(value: Any) -> bool:
    return value is None or value == "" or value == () or value == frozenset() or value == {}


def _price_key(price: Price) -> tuple[str, str, When]:
    return (price.what, price.per, price.when)


def _prices_disagree(ours: Sequence[Price], theirs: Sequence[Price]) -> bool:
    """Whether a shared price line costs different amounts; extra lines are not a clash."""
    mine = {_price_key(price): price.usd for price in ours}
    other = {_price_key(price): price.usd for price in theirs}
    return any(key in other and other[key] != usd for key, usd in mine.items())


_FILL_FIELDS = (
    "maker",
    "family",
    "canonical_id",
    "open_weights",
    "stage",
    "released",
    "knowledge_until",
    "reads",
    "writes",
)


def fill_gaps(offer: Offer, models_dev_entry: Mapping[str, Any]) -> Filled:
    """Fill what the provider did not say from a models.dev entry, and report disagreements."""
    facts = _facts(models_dev_entry)
    sources = dict(offer.sources)
    disagreements: list[tuple[str, Any, Any]] = []
    updates: dict[str, Any] = {}

    for name in _FILL_FIELDS:
        theirs = facts.get(name)
        if theirs is None:
            continue
        current = getattr(offer, name)
        if _missing(current):
            updates[name] = theirs
            sources[name] = "models.dev"
        elif current != theirs:
            disagreements.append((name, current, theirs))

    limit_updates: dict[str, Any] = {}
    for name in ("context", "input", "output"):
        theirs = facts.get(f"limits.{name}")
        if theirs is None:
            continue
        current = getattr(offer.limits, name)
        if current is None:
            limit_updates[name] = theirs
            sources[f"limits.{name}"] = "models.dev"
        elif current != theirs:
            disagreements.append((f"limits.{name}", current, theirs))
    if limit_updates:
        updates["limits"] = offer.limits.model_copy(update=limit_updates)

    ability_updates: dict[str, Any] = {}
    for name in ("tools", "structured_output", "reasoning"):
        theirs = facts.get(f"can.{name}")
        if theirs is None:
            continue
        current = getattr(offer.can, name)
        if current is None:
            ability_updates[name] = theirs
            sources[f"can.{name}"] = "models.dev"
        elif current != theirs:
            disagreements.append((f"can.{name}", current, theirs))
    theirs = facts.get("can.settings")
    if theirs is not None:
        current = offer.can.settings
        if _missing(current):
            ability_updates["settings"] = theirs
            sources["can.settings"] = "models.dev"
        elif current != theirs:
            disagreements.append(("can.settings", current, theirs))
    theirs = facts.get("can.effort")
    if theirs is not None:
        current = offer.can.effort
        if current is None or (
            not current.levels and current.least_tokens is None and current.most_tokens is None
        ):
            ability_updates["effort"] = theirs
            sources["can.effort"] = "models.dev"
        elif current != theirs:
            disagreements.append(("can.effort", current, theirs))
    if ability_updates:
        updates["can"] = offer.can.model_copy(update=ability_updates)

    theirs = facts.get("prices")
    if theirs is not None and offer.prices and _prices_disagree(offer.prices, theirs):
        disagreements.append(("prices", offer.prices, theirs))

    if updates or sources != offer.sources:
        updates["sources"] = sources
        offer = offer.model_copy(update=updates)
    return Filled(offer, tuple(disagreements))
