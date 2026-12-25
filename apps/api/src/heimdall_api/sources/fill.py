"""Filling what a provider's own model list leaves out.

OpenAI, Anthropic and Google do not give prices there, and OpenAI gives no limits either. Prices
come from model-prices.com and other facts from models.dev. The provider's own word always wins,
and nothing here says which model an offer is.
"""

from collections.abc import Mapping
from datetime import datetime, timedelta
from decimal import Decimal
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
MOST_STEP = 10
"""Where models.dev has no long-prompt price to compare with, ours may be this many times its short
one. The steepest real step is five times."""
MOST_TIERS = 8
"""Of models.dev's long-prompt prices for one model. It has had one at most."""
_TEXT_PRICES = ("input", "output", "cache_read", "cache_write")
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
)
_USED_PARTS = {
    "modalities": ("input", "output"),
    "limit": ("context", "input", "output"),
    "cost": _TEXT_PRICES,
}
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
    offers = (
        offer.model_copy(update={"prices": ()})
        if any(price.usd > model_prices.HIGHEST_USD for price in offer.prices)
        else offer
        for offer in reading.offers
    )
    return Reading(tuple(offers), reading.skipped)


def _used(entry: Any) -> dict[str, Any]:
    """The part of a models.dev model that `fill` uses. The rest could only slow us down."""
    model = mapping(entry)
    found = {key: model[key] for key in _USED if key in model}
    for key, names in _USED_PARTS.items():
        part = mapping(model.get(key))
        found[key] = {name: part[name] for name in names if name in part}
    found["cost"] |= _long_cost(mapping(model.get("cost")))
    return found


def _long_cost(cost: Mapping[str, Any]) -> dict[str, Any]:
    """The long-prompt prices of a models.dev cost, which `fill` checks ours against."""

    def prices(of: Mapping[str, Any]) -> dict[str, Any]:
        return {name: of[name] for name in _TEXT_PRICES if name in of}

    found: dict[str, Any] = {}
    if over := prices(mapping(cost.get("context_over_200k"))):
        found["context_over_200k"] = over
    tiers: list[dict[str, Any]] = []
    listed = cost.get("tiers")
    for item in listed[:MOST_TIERS] if isinstance(listed, list) else ():
        tier = mapping(mapping(item).get("tier"))
        size = tier.get("size")
        # A tier without a length would pass for the short price.
        if type(size) is int and 0 < size <= model_prices.MOST_CONTEXT:
            if tier.get("type", "context") == "context":
                tiers.append({"tier": {"size": size}, **prices(mapping(item))})
    if tiers:
        found["tiers"] = tiers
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
    if priced is not None and not offer.prices and _believable(priced, facts):
        new["prices"] = priced.prices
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
            for name in ("tools", "structured_output", "reasoning", "effort")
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


def _usual(prices: tuple[Price, ...], what: str, above: int | None = None) -> Decimal | None:
    when = When(above_tokens=above)
    return next((p.usd for p in prices if p.what == what and p.when == when), None)


def _believable(priced: Offer, facts: Offer | None) -> bool:
    if facts is None:
        return False
    for what in ("input", "output"):
        ours = _usual(priced.prices, what)
        theirs = _usual(facts.prices, what)
        if not ours or not theirs or not _close(ours, theirs):
            return False
    for what in ("cache_read", "cache_write"):
        ours = _usual(priced.prices, what)
        theirs = _usual(facts.prices, what) or _usual(facts.prices, "input")
        if ours is not None and theirs is not None and not _close(ours, theirs):
            return False
    return all(_long_believable(price, facts) for price in priced.prices)


def _long_believable(price: Price, facts: Offer) -> bool:
    """A long-prompt price against models.dev's for the same length, else against its short one.

    It is never below our short price, which is already checked, so only the top needs a limit
    where models.dev has nothing for that length.
    """
    above = price.when.above_tokens
    if above is None or price.what not in _TEXT_PRICES or price.when != When(above_tokens=above):
        return True
    if theirs := _usual(facts.prices, price.what, above):
        return _close(price.usd, theirs)
    short = _usual(facts.prices, price.what) or _usual(facts.prices, "input")
    return short is not None and price.usd <= short * MOST_STEP


def _close(ours: Decimal, theirs: Decimal) -> bool:
    return theirs / MOST_APART <= ours <= theirs * MOST_APART
