"""models.dev: a public map of providers and their models, with prices per million tokens."""

from collections.abc import Mapping
from datetime import datetime
from typing import Any, NamedTuple

from ..offer import Abilities, Effort, Kind, Limits, Offer, Price, When
from ._common import (
    Reading,
    Skip,
    Stage,
    day,
    listing,
    mapping,
    media,
    merge_when,
    money,
    positive,
    read_entries,
    unread_fields,
    word,
)

CONNECTION = "models-dev"
URL = "https://models.dev/api.json"

_KINDS: dict[str, Kind] = {
    "chat": "chat",
    "decision": "decision",
    "embedding": "embedding",
    "reranking": "reranking",
    "image": "image",
    "video": "video",
    "speech": "speech",
    "transcription": "transcription",
    "realtime": "realtime",
}
_STAGES: dict[str, Stage] = {
    "active": "active",
    "beta": "preview",
    "preview": "preview",
    "deprecated": "deprecated",
    "retired": "retired",
}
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
    "cost.tiers[].tier.size": "tier threshold; read as above_tokens",
    "cost.tiers[].tier.type": "tier type; only context tiers are sent",
    **{
        f"experimental.modes.{mode}.provider": "provider request details; not in Offer"
        for mode in ("fast", "flex", "pro", "ultrafast")
    },
}

_READ = {
    "attachment",
    "canonical_model_id",
    "family",
    "id",
    "knowledge",
    "name",
    "open_weights",
    "reasoning",
    "reasoning_options",
    "reasoning_options[].max",
    "reasoning_options[].min",
    "reasoning_options[].type",
    "reasoning_options[].values",
    "release_date",
    "status",
    "structured_output",
    "temperature",
    "tool_call",
    "type",
    "limit.context",
    "limit.input",
    "limit.output",
    "modalities.input",
    "modalities.output",
    "cost.input",
    "cost.output",
    "cost.cache_read",
    "cost.cache_write",
    "cost.input_audio",
    "cost.output_audio",
    "cost.reasoning",
    "cost.context_over_200k.input",
    "cost.context_over_200k.output",
    "cost.context_over_200k.cache_read",
    "cost.context_over_200k.cache_write",
    "cost.tiers[].input",
    "cost.tiers[].output",
    "cost.tiers[].cache_read",
    "cost.tiers[].cache_write",
    "cost.tiers[].tier.size",
    "cost.tiers[].tier.type",
} | {
    f"experimental.modes.{mode}.cost.{key}"
    for mode in ("fast", "flex", "pro", "ultrafast")
    for key in (
        "input",
        "output",
        "cache_read",
        "cache_write",
        "input_audio",
        "output_audio",
        "reasoning",
    )
}
READ = frozenset(_READ)


class Filled(NamedTuple):
    offer: Offer
    disagreements: tuple[tuple[str, Any, Any], ...]


def _cost_prices(cost: Mapping[str, Any], when: When | None = None) -> list[Price]:
    start = when if when is not None else When()
    lines: list[Price] = []
    for key, what in _PRICE_NAMES.items():
        if key not in cost:
            continue
        usd = money(cost[key])
        if usd is not None:
            lines.append(Price(what=what, usd=usd, when=start))
    over = cost.get("context_over_200k")
    if isinstance(over, Mapping):
        above = merge_when(start, When(above_tokens=200_000))
        if above is not None:
            for key in ("input", "output", "cache_read", "cache_write"):
                usd = money(over.get(key))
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
            usd = money(item.get(key))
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
    seen: set[tuple[str, str, When]] = set()
    unique: list[Price] = []
    for price in lines:
        key = (price.what, price.per, price.when)
        if key not in seen:
            seen.add(key)
            unique.append(price)
    return tuple(unique)


def _effort(entry: Mapping[str, Any]) -> Effort | None:
    if entry.get("reasoning") is False:
        return None
    options = entry.get("reasoning_options")
    if not isinstance(options, list) or not options:
        return None
    levels: list[str] = []
    least: int | None = None
    most: int | None = None
    toggle = False
    for option in options:
        if not isinstance(option, Mapping):
            continue
        kind = option.get("type")
        if kind == "effort":
            for value in listing(option.get("values")):
                cleaned = word(value)
                if cleaned is not None and cleaned not in levels:
                    levels.append(cleaned)
        elif kind == "toggle":
            toggle = True
        elif kind == "budget_tokens":
            low = option.get("min")
            high = option.get("max")
            if isinstance(low, int) and not isinstance(low, bool) and low >= 0:
                least = low if least is None else min(least, low)
            if isinstance(high, int) and not isinstance(high, bool) and high > 0:
                most = high if most is None else max(most, high)
    return Effort(
        levels=tuple(levels),
        can_turn_off=True if toggle else ("none" in levels if levels else None),
        least_tokens=least,
        most_tokens=most,
    )


def _maker(provider_id: str, entry: Mapping[str, Any]) -> str | None:
    canonical = entry.get("canonical_model_id")
    if isinstance(canonical, str) and "/" in canonical:
        return word(canonical.split("/", 1)[0])
    return word(provider_id)


def _one(provider_id: str, entry: Mapping[str, Any], read_at: datetime) -> Offer:
    raw_id = entry.get("id")
    if not isinstance(raw_id, str) or not raw_id.strip():
        raise Skip("<unknown>", "missing id")
    model_id = raw_id.strip()
    raw_name = entry.get("name")
    if not isinstance(raw_name, str) or not raw_name.strip():
        raise Skip(model_id, "missing name")

    raw_type = entry.get("type")
    kind: Kind = _KINDS.get(raw_type.lower(), "other") if isinstance(raw_type, str) else "chat"
    modalities = mapping(entry.get("modalities"))
    raw_inputs = listing(modalities.get("input"))
    if entry.get("attachment") is True:
        raw_inputs = [*raw_inputs, "file"]
    limit = mapping(entry.get("limit"))
    status = entry.get("status")
    stage: Stage | None = _STAGES.get(status.lower()) if isinstance(status, str) else None
    tools = entry.get("tool_call")
    structured = entry.get("structured_output")
    reasoning = entry.get("reasoning")
    canonical = entry.get("canonical_model_id")
    open_weights = entry.get("open_weights")
    return Offer(
        connection=CONNECTION,
        id=model_id,
        name=raw_name.strip(),
        kind=kind,
        read_at=read_at,
        maker=_maker(provider_id, entry),
        family=word(entry.get("family")),
        canonical_id=(
            canonical.strip() if isinstance(canonical, str) and canonical.strip() else None
        ),
        open_weights=open_weights if isinstance(open_weights, bool) else None,
        stage=stage,
        released=day(entry.get("release_date")),
        knowledge_until=day(entry.get("knowledge")),
        reads=media(raw_inputs),
        writes=media(listing(modalities.get("output"))),
        limits=Limits(
            context=positive(limit.get("context")),
            input=positive(limit.get("input")),
            output=positive(limit.get("output"), filler_one=True),
        ),
        can=Abilities(
            tools=tools if isinstance(tools, bool) else None,
            structured_output=structured if isinstance(structured, bool) else None,
            reasoning=reasoning if isinstance(reasoning, bool) else None,
            effort=_effort(entry),
            settings=("temperature",) if entry.get("temperature") is True else None,
        ),
        paid_by="use",
        prices=_all_prices(entry),
        not_understood=unread_fields(entry, READ, IGNORED),
    )


def read_models(data: Mapping[str, Any], read_at: datetime) -> Reading:
    offers: list[Offer] = []
    skipped: list[tuple[str, str]] = []
    for provider_id, provider in data.items():
        if not isinstance(provider, Mapping):
            skipped.append((str(provider_id), "provider is not an object"))
            continue
        metadata = {key: value for key, value in provider.items() if key != "models"}
        provider_unknown = unread_fields({"provider": metadata}, READ, IGNORED)
        models = provider.get("models")
        if not isinstance(models, Mapping):
            skipped.append((str(provider_id), "models is not an object"))
            continue
        provider_name = str(provider_id)

        def make(entry: Mapping[str, Any], name: str = provider_name) -> Offer:
            return _one(name, entry, read_at)

        listed = [entry for entry in models.values()]
        reading = read_entries(listed, make)
        skipped.extend(reading.skipped)
        for offer in reading.offers:
            if provider_unknown:
                offer = offer.model_copy(
                    update={
                        "not_understood": tuple(
                            sorted(set(offer.not_understood) | set(provider_unknown))
                        )
                    }
                )
            offers.append(offer)
    return Reading(tuple(offers), tuple(skipped))


read = read_models


def _facts(entry: Mapping[str, Any], provider_id: str | None = None) -> dict[str, Any]:
    """Every Offer field that a models.dev model entry can tell us, by dotted name."""
    found: dict[str, Any] = {}
    canonical = entry.get("canonical_model_id")
    maker = (
        word(canonical.split("/", 1)[0])
        if isinstance(canonical, str) and "/" in canonical
        else word(provider_id)
        if provider_id
        else None
    )
    if maker is not None:
        found["maker"] = maker
    family = word(entry.get("family"))
    if family is not None:
        found["family"] = family
    if isinstance(canonical, str) and canonical.strip():
        found["canonical_id"] = canonical.strip()
    open_weights = entry.get("open_weights")
    if isinstance(open_weights, bool):
        found["open_weights"] = open_weights
    status = entry.get("status")
    if isinstance(status, str) and status.lower() in _STAGES:
        found["stage"] = _STAGES[status.lower()]
    released = day(entry.get("release_date"))
    if released is not None:
        found["released"] = released
    knowledge = day(entry.get("knowledge"))
    if knowledge is not None:
        found["knowledge_until"] = knowledge
    modalities = mapping(entry.get("modalities"))
    if isinstance(modalities.get("input"), list):
        raw_inputs = listing(modalities.get("input"))
        if entry.get("attachment") is True:
            raw_inputs = [*raw_inputs, "file"]
        reads = media(raw_inputs)
        if reads:
            found["reads"] = reads
    if isinstance(modalities.get("output"), list):
        writes = media(listing(modalities.get("output")))
        if writes:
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
    effort = _effort(entry)
    if effort is not None:
        found["can.effort"] = effort
    if entry.get("temperature") is True:
        found["can.settings"] = ("temperature",)
    prices = _all_prices(entry)
    if prices:
        found["prices"] = prices
    return found


def _missing(value: Any) -> bool:
    return value is None or value == "" or value == () or value == frozenset() or value == {}


def fill_gaps(offer: Offer, models_dev_entry: Mapping[str, Any]) -> Filled:
    """Fill what the provider did not say from a models.dev entry, and report disagreements."""
    facts = _facts(models_dev_entry)
    sources = dict(offer.sources)
    disagreements: list[tuple[str, Any, Any]] = []
    updates: dict[str, Any] = {}

    for name in (
        "maker",
        "family",
        "canonical_id",
        "open_weights",
        "stage",
        "released",
        "knowledge_until",
        "reads",
        "writes",
    ):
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
    if theirs is not None:
        if not offer.prices:
            updates["prices"] = theirs
            sources["prices"] = "models.dev"
        elif tuple(offer.prices) != tuple(theirs):
            disagreements.append(("prices", offer.prices, theirs))

    if updates or sources != offer.sources:
        updates["sources"] = sources
        offer = offer.model_copy(update=updates)
    return Filled(offer, tuple(disagreements))
