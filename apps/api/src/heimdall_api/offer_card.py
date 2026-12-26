"""Put an offer together with a scorecard card in the shape the router reads today.

Identity and scores come from the card (or from the offer when there is no card); limits,
abilities and prices come from the offer. Prices under a tier, batch or region that Heimdall
never asks for are left out. Hour and prompt-length prices are kept in by_time and long_prompt.
In a card, long_prompt's above_tokens is the shortest prompt that pays that price, whatever the
provider counts, as in the scorecard.
"""

from collections.abc import Mapping
from decimal import Decimal
from typing import Any

from .offer import Hours, Offer, Price, shortest_long_prompt

_MILLION = Decimal(1_000_000)
_CORE = frozenset({"input", "output", "cache_read", "cache_write", "cache_write_1h"})
_NAMES = {
    "reasoning": "internal_reasoning",
    "image_input": "image",
    "audio_input": "audio",
    "audio_input_cache": "input_audio_cache",
}
_FULL_DAYS = {
    "mon": "monday",
    "tue": "tuesday",
    "wed": "wednesday",
    "thu": "thursday",
    "fri": "friday",
    "sat": "saturday",
    "sun": "sunday",
}


def _card_name(price: Price) -> str:
    if price.what == "cache_write" and price.when.kept_minutes == 60:
        return "cache_write_1h"
    return _NAMES.get(price.what, price.what)


def _left_out(price: Price) -> bool:
    when = price.when
    if when.tier is not None or when.batch is True or when.region is not None:
        return True
    if when.detail is not None:
        return True
    return price.what == "cache_write" and when.kept_minutes not in (None, 60)


def _for_others(price: Price) -> float:
    """The old card keeps other prices in the provider's own unit, per token for tokens."""
    if price.per == "million_tokens":
        return float(price.usd / _MILLION)
    return float(price.usd)


def _hhmm(minutes: int) -> int:
    hour, minute = divmod(minutes, 60)
    return hour * 100 + minute


def _time_keys(hours: Hours) -> dict[str, Any]:
    keys: dict[str, Any] = {"utc_start": _hhmm(hours.start), "utc_end": _hhmm(hours.end)}
    if hours.days:
        keys["utc_days"] = [_FULL_DAYS[day] for day in hours.days]
    return keys


def _keep_dearest(entry: dict[str, Any], name: str, value: float) -> None:
    current = entry.get(name)
    entry[name] = value if current is None else max(current, value)


def _prices(offer: Offer) -> dict[str, Any]:
    base: dict[str, Any] = {
        "input": None,
        "output": None,
        "cache_read": None,
        "cache_write": None,
    }
    others: dict[str, float] = {}
    by_time: dict[Hours, dict[str, Any]] = {}
    long_prompt: dict[int, dict[str, Any]] = {}
    for price in offer.prices:
        if _left_out(price):
            continue
        name = _card_name(price)
        value = float(price.usd) if name in _CORE else _for_others(price)
        when = price.when
        if when.above_tokens is not None:
            shortest = shortest_long_prompt(offer.connection, when.above_tokens)
            entry = long_prompt.setdefault(shortest, {"above_tokens": shortest})
            _keep_dearest(entry, name, value)
        elif when.hours:
            for hours in when.hours:
                entry = by_time.setdefault(hours, {})
                _keep_dearest(entry, name, value)
        elif name in _CORE:
            base[name] = value
        else:
            others[name] = value
    timed = []
    for hours, entry in by_time.items():
        entry.update(_time_keys(hours))
        timed.append(entry)
    result: dict[str, Any] = {
        "input": base["input"],
        "output": base["output"],
        "cache_read": base["cache_read"],
        "cache_write": base["cache_write"],
    }
    if "cache_write_1h" in base:
        result["cache_write_1h"] = base["cache_write_1h"]
    result["long_prompt"] = [long_prompt[key] for key in sorted(long_prompt)]
    result["by_time"] = timed
    result["other_usd_per_unit"] = others
    return result


def as_card(offer: Offer, card: Mapping[str, Any] | None) -> dict[str, Any]:
    """The old router's card for this offer, with identity and scores from `card` if given."""
    source = card or {}
    model_id = source.get("model_id", offer.id)
    provider = source.get("provider", offer.maker or offer.connection)
    family = source.get("family", offer.family or offer.maker or offer.connection)
    read_on = source.get("read_on", offer.read_at.date().isoformat())
    effort = offer.can.effort
    return {
        "model_id": model_id,
        "version": source.get("version"),
        "name": source.get("name", offer.name),
        "provider": provider,
        "family": family,
        "variant": source.get("variant"),
        "is_router": source.get("is_router", False),
        "released": source.get("released", offer.released),
        "listed": source.get("listed"),
        "retires": source.get("retires", offer.retires),
        "knowledge_cutoff": source.get("knowledge_cutoff", offer.knowledge_until),
        "open_weight": source.get("open_weight", offer.open_weights),
        "limits": {
            "context_window": offer.limits.context,
            "max_output": offer.limits.output,
        },
        "modality": {
            "input": sorted(offer.reads or frozenset()),
            "output": sorted(offer.writes or frozenset()),
        },
        "supports": {
            "tools": offer.can.tools,
            "structured_output": offer.can.structured_output,
            "reasoning": offer.can.reasoning,
            "effort_levels": list(effort.levels) if effort is not None else [],
        },
        "price_usd_per_million": _prices(offer),
        "hosts": source.get("hosts"),
        "scores": source.get("scores", []),
        "read_on": read_on,
        # The view made for one connection must treat a newcomer as one too.
        **({"generated": True} if source.get("generated") else {}),
    }
