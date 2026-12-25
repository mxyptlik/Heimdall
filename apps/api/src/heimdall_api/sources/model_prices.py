"""model-prices.com: the labs' own prices, read daily from their official pricing pages.

It is a price list, not a provider connection. latest.json names the current snapshot by its hash.
"""

import re
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from ..offer import Offer, Price, When
from ._common import Reading, listing, mapping, money, positive

CONNECTION = "model-prices"
BASE_URL = "https://raw.githubusercontent.com/wakamex/model-prices/data/v2"
URL = f"{BASE_URL}/latest.json"
SCHEMA = 2
OLDEST = timedelta(days=2)
"""It confirms its prices every day, so an older snapshot means it has stopped."""

LOWEST_USD = Decimal("0.01")
HIGHEST_USD = Decimal(1000)
"""Per million tokens. Text prices outside these are far more likely to be mistakes."""

_CORE = ("input", "output", "cache_read", "cache_write")


def snapshot(latest: Any, now: datetime) -> tuple[str, str]:
    """The address and SHA-256 of the current snapshot."""
    found = mapping(latest)
    digest = found.get("sha256")
    if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise ValueError("the price list does not name a snapshot")
    published = _time(found.get("published_at"))
    if published is None or now - published > OLDEST:
        raise ValueError("the price list has not been confirmed for two days")
    return f"{BASE_URL}/{digest}.json", digest


def read_prices(data: Any, providers: frozenset[str], read_at: datetime) -> Reading:
    """Today's standard price of each model these providers sell."""
    if not isinstance(data, Mapping) or data.get("schema") != SCHEMA:
        raise ValueError("the price list has an unknown shape")
    offers: list[Offer] = []
    skipped: list[tuple[str, str]] = []
    for provider in sorted(providers):
        before = len(offers)
        for name, entry in mapping(mapping(data.get("prices")).get(provider)).items():
            item_id = f"{provider}/{name}"
            try:
                lines = _lines(provider, _current(mapping(entry).get("standard"), read_at))
                offers.append(
                    Offer(
                        connection=CONNECTION,
                        id=item_id,
                        name=item_id,
                        kind="other",
                        read_at=read_at,
                        prices=lines,
                    )
                )
            except ValueError as exc:
                skipped.append((item_id, " ".join(str(exc).split())[:200]))
        if len(offers) == before:
            raise ValueError(f"the price list has no prices for {provider}")
    return Reading(tuple(offers), tuple(skipped))


def _time(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        found = datetime.fromisoformat(value)
    except ValueError:
        return None
    return found.astimezone(UTC) if found.tzinfo else None


def _current(periods: Any, now: datetime) -> Mapping[str, Any]:
    """The rates of the latest period that has begun. Announced later prices wait their turn."""
    best: tuple[datetime, Any] | None = None
    for period in listing(periods):
        if not isinstance(period, Mapping):
            raise ValueError("a price period is not an object")
        raw = period.get("start")
        start = datetime.min.replace(tzinfo=UTC) if raw is None else _time(raw)
        if start is None:
            raise ValueError("a price period has no readable start")
        if start <= now and (best is None or start >= best[0]):
            best = start, period.get("rates")
    if best is None or not isinstance(best[1], Mapping):
        raise ValueError("no price applies today")
    return best[1]


def _usd(rates: Mapping[str, Any], name: str) -> Decimal | None:
    """None when it is not stated. A price that cannot be read is an error, not a gap."""
    if rates.get(name) is None:
        return None
    usd = money(rates[name])
    if usd is None or usd > HIGHEST_USD:
        raise ValueError(f"the {name} price is not believable")
    return usd


def _lines(provider: str, rates: Mapping[str, Any]) -> tuple[Price, ...]:
    base = {name: _usd(rates, name) for name in _CORE}
    text, answer = base["input"], base["output"]
    if text is None or answer is None or min(text, answer) < LOWEST_USD:
        raise ValueError("the input or output price is missing or too low")
    found = [Price(what=name, usd=usd) for name, usd in base.items() if usd is not None]
    times = _usd(rates, "cache_write_1h_multiple")
    # The list gives every provider this multiple, but only Anthropic sells hour-long writes.
    if times is not None and provider == "anthropic":
        found.append(Price(what="cache_write", usd=text * times, when=When(kept_minutes=60)))
    for tier in listing(rates.get("tiers")):
        above = positive(mapping(tier).get("above"))
        if above is None:
            raise ValueError("a long prompt price does not say when it applies")
        long = {name: _usd(tier, name) for name in _CORE}
        if long["input"] is None or long["output"] is None:
            raise ValueError("a long prompt price is incomplete")
        found += [
            Price(what=name, usd=usd, when=When(above_tokens=above))
            for name, usd in long.items()
            if usd is not None
        ]
    # Only where images or sound cost more than text, so that nobody mistakes them for text.
    for medium, prices in mapping(rates.get("modalities")).items():
        for name in ("input", "output"):
            usd, usual = _usd(mapping(prices), name), base[name]
            if medium != "text" and usd is not None and usual is not None and usd > usual:
                found.append(Price(what=f"{medium}_{name}", usd=usd))
    return tuple(found)
