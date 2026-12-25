"""Filling what a provider's own model list leaves out.

OpenAI, Anthropic and Google do not give prices there, and OpenAI gives no limits either. Prices
come from model-prices.com and other facts from models.dev. The provider's own word always wins,
and nothing here says which model an offer is.
"""

from collections.abc import Mapping
from datetime import datetime, timedelta
from decimal import Decimal, localcontext
from typing import Any

from ..offer import Offer, Price, When
from . import model_prices, models_dev
from ._common import Reading, mapping

PROVIDERS: Mapping[str, str] = {
    "openai": "openai",
    "anthropic": "anthropic",
    "google-ai-studio": "google",
}
"""Our connection -> the name both lists give that provider. Resellers set their own prices."""

LONGEST = timedelta(days=7)
"""How long the last good copy is used when a list cannot be read."""
MOST_APART = 4
"""A price is used only if the other list has one too. Further apart, one is badly wrong."""
FORMATS = {"openai": frozenset({"responses"})}
"""OpenAI's newer models refuse the chat requests we send today, which use `max_tokens`."""
MOST_MODELS = 1000
MOST_TEXT = 500_000
"""Several times what these providers have there. Far more would slow the whole server down."""
_USED = (
    "id",
    "name",
    "type",
    "attachment",
    "tool_call",
    "structured_output",
    "reasoning",
    "reasoning_options",
    "temperature",
)
_USED_PARTS = {
    "modalities": ("input", "output"),
    "limit": ("context", "input", "output"),
}
_COST_KEYS = (
    "input",
    "output",
    "cache_read",
    "cache_write",
    "input_audio",
    "output_audio",
    "reasoning",
)
_CONDITIONAL_COST_KEYS = ("input", "output", "cache_read", "cache_write")
NO_EFFORT = frozenset({"google-ai-studio"})
"""Its requests do not carry an effort level in a form it accepts yet."""


def read_facts(data: Any, read_at: datetime) -> Reading:
    """models.dev, only for these providers."""
    if not isinstance(data, Mapping):
        raise ValueError("models.dev did not answer with an object")
    names = sorted(PROVIDERS.values())
    models = {name: mapping(mapping(data.get(name)).get("models")) for name in names}
    if sum(len(entries) for entries in models.values()) > MOST_MODELS:
        raise ValueError("the list has too many entries")
    needed = {
        name: {"models": {key: _used(entry) for key, entry in entries.items()}}
        for name, entries in models.items()
    }
    if len(repr(needed)) > MOST_TEXT:
        raise ValueError("the list is too large")
    reading = models_dev.read_models(needed, read_at)
    for name in names:
        if not any(offer.id.startswith(f"{name}/") for offer in reading.offers):
            raise ValueError(f"models.dev lists no models for {name}")
    return reading


def _used(entry: Any) -> dict[str, Any]:
    """The part of a models.dev model that `fill` uses. The rest could only slow us down."""
    model = mapping(entry)
    found = {key: model[key] for key in _USED if key in model}
    for key, names in _USED_PARTS.items():
        part = mapping(model.get(key))
        found[key] = {name: part[name] for name in names if name in part}
    cost = mapping(model.get("cost"))
    used_cost = {name: cost[name] for name in _COST_KEYS if name in cost}
    over = mapping(cost.get("context_over_200k"))
    if over:
        used_cost["context_over_200k"] = {
            name: over[name] for name in _CONDITIONAL_COST_KEYS if name in over
        }
    tiers = cost.get("tiers")
    if isinstance(tiers, list):
        kept_tiers: list[dict[str, Any]] = []
        for item in tiers[: model_prices.MOST_TIERS]:
            if not isinstance(item, Mapping):
                continue
            kept: dict[str, Any] = {}
            tier = item.get("tier")
            if isinstance(tier, Mapping):
                kept["tier"] = {key: tier[key] for key in ("type", "size") if key in tier}
            for name in _CONDITIONAL_COST_KEYS:
                if name in item:
                    kept[name] = item[name]
            kept_tiers.append(kept)
        if kept_tiers:
            used_cost["tiers"] = kept_tiers
    if used_cost:
        found["cost"] = used_cost
    return found


def read_prices(data: Any, read_at: datetime) -> Reading:
    return model_prices.read_prices(data, frozenset(PROVIDERS.values()), read_at)


def fill(offer: Offer, priced: Offer | None, facts: Offer | None) -> Offer:
    """The offer with its gaps filled, naming in `sources` who said each filled fact."""
    provider = PROVIDERS.get(offer.connection)
    if provider is None:
        return offer
    for other in (priced, facts):
        if other is not None and other.id != f"{provider}/{offer.id}":
            raise ValueError(f"{other.id!r} does not describe {offer.connection}/{offer.id}")
    new: dict[str, Any] = {}
    sources = dict(offer.sources)
    if priced is not None and not offer.prices:
        trusted = _trusted_prices(priced, facts)
        if trusted:
            new["prices"] = trusted
            sources["prices"] = model_prices.CONNECTION
            if (formats := FORMATS.get(offer.connection)) is not None:
                new["doors"] = tuple(door for door in offer.doors if door.format in formats)
    if facts is not None:
        for name in ("reads", "writes"):
            if getattr(offer, name) is None and getattr(facts, name) is not None:
                new[name] = getattr(facts, name)
                sources[name] = models_dev.CONNECTION
        limits = _limits(offer, facts)
        abilities = {
            name: getattr(facts.can, name)
            for name in ("tools", "structured_output", "reasoning", "effort", "settings")
            if getattr(offer.can, name) is None
            and getattr(facts.can, name) is not None
            and not (name == "effort" and offer.connection in NO_EFFORT)
        }
        if limits:
            new["limits"] = offer.limits.model_copy(update=limits)
        if abilities:
            new["can"] = offer.can.model_copy(update=abilities)
        sources |= {f"limits.{name}": models_dev.CONNECTION for name in limits}
        sources |= {f"can.{name}": models_dev.CONNECTION for name in abilities}
    return offer.model_copy(update={**new, "sources": sources}) if new else offer


def _limits(offer: Offer, facts: Offer) -> dict[str, int]:
    found = {
        name: value
        for name in ("context", "input", "output")
        if getattr(offer.limits, name) is None
        and (value := getattr(facts.limits, name)) is not None
        and value <= model_prices.MOST_CONTEXT
    }
    # One that is smaller than what the provider accepts would make the money held too small.
    if found.get("context", model_prices.MOST_CONTEXT) < (offer.limits.input or 0):
        del found["context"]
    context = offer.limits.context or found.get("context")
    if context is not None and found.get("output", 0) > context:
        del found["output"]
    return found


def _usual(prices: tuple[Price, ...], what: str) -> Decimal | None:
    return next((p.usd for p in prices if p.what == what and p.when == When()), None)


def _price_key(price: Price) -> tuple[str, str, When]:
    return (price.what, price.per, price.when)


def _agrees(ours: Decimal, theirs: Decimal) -> bool:
    if theirs <= 0:
        return False
    try:
        with localcontext() as context:
            context.prec = 28
            context.Emax = 999_999
            context.Emin = -999_999
            return theirs / MOST_APART <= ours <= theirs * MOST_APART
    except ArithmeticError:
        return False


def _trusted_prices(priced: Offer, facts: Offer | None) -> tuple[Price, ...]:
    if facts is None:
        return ()
    theirs = {_price_key(price): price.usd for price in facts.prices}
    trusted: list[Price] = []
    for line in priced.prices:
        other = theirs.get(_price_key(line))
        base = (
            line.what in ("input", "output")
            and line.per == "million_tokens"
            and line.when == When()
        )
        if other is None or not _agrees(line.usd, other):
            if base or line.when.above_tokens is not None:
                return ()
            continue
        trusted.append(line)
    required = {("input", "million_tokens", When()), ("output", "million_tokens", When())}
    found = {_price_key(price) for price in trusted}
    if not required <= found:
        return ()
    return tuple(trusted)


def _believable(priced: Offer, facts: Offer | None) -> bool:
    trusted = _trusted_prices(priced, facts)
    return bool(priced.prices) and len(trusted) == len(priced.prices)
