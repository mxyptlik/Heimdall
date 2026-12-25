"""model-prices.com: the labs' own prices, read daily from their official pricing pages.

It is a price list, not a provider connection. latest.json names the current snapshot by its hash.
"""

import re
from collections.abc import Iterable, Mapping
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
CHEAPEST_CACHE = 100
"""A cached token costs at least this part of a new one. The cheapest known is a twentieth."""

LONGEST_ID = 160
"""Leaves room for a start date within the length an offer id may have."""
AT = "@"
"""Between a model and the day an announced price of it begins."""
MOST_CONTEXT = 10_000_000
"""Tokens. Longer than any model takes, so a larger number is a mistake."""
MOST_ENTRIES = 1000
"""Several times what the list holds. Far more would slow the whole server down."""
MOST_PERIODS = 32
"""All price periods of one model, past and announced together."""
MOST_ANNOUNCED = 8
MOST_TIERS = 4
"""For one model. The list has had two and one at most."""
_CORE = ("input", "output", "cache_read", "cache_write")


def _confirmed(latest: Any, now: datetime) -> tuple[str, datetime]:
    found = mapping(latest)
    digest = found.get("sha256")
    if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise ValueError("the price list does not name a snapshot")
    published = _time(found.get("published_at"))
    if published is None or now - published > OLDEST:
        raise ValueError("the price list was not confirmed in the last two days")
    if published > now:
        raise ValueError("the price list is dated in the future")
    return digest, published


def snapshot(latest: Any, now: datetime) -> tuple[str, str]:
    """The address and SHA-256 of the current snapshot."""
    digest, _ = _confirmed(latest, now)
    return f"{BASE_URL}/{digest}.json", digest


def published_at(latest: Any, now: datetime) -> datetime:
    """When the snapshot named by this reply was confirmed."""
    _, published = _confirmed(latest, now)
    return published


def read_prices(data: Any, providers: frozenset[str], read_at: datetime) -> Reading:
    """The standard price of each model these providers sell, today and as already announced.

    An announced price is its own entry, `provider/model@start`. It is known before it begins, so
    it takes over on time even if the list cannot be read that day.
    """
    if not isinstance(data, Mapping) or data.get("schema") != SCHEMA:
        raise ValueError("the price list has an unknown shape")
    offers: list[Offer] = []
    skipped: list[tuple[str, str]] = []
    for provider in sorted(providers):
        priced = False
        for name, entry in mapping(mapping(data.get("prices")).get(provider)).items():
            if len(offers) + len(skipped) >= MOST_ENTRIES:
                raise ValueError("the list has too many entries")
            item_id = f"{provider}/{name}"
            if (
                AT in item_id
                or item_id != item_id.strip()
                or not item_id.isprintable()
                or len(item_id) > LONGEST_ID
            ):
                skipped.append((ascii(item_id)[:LONGEST_ID], "the name is not usable"))
                continue
            try:
                now, later = _periods(mapping(entry).get("standard"), read_at)
                offers.append(_offer(item_id, _lines(provider, now), read_at))
                priced = True
            except ValueError as exc:
                # Kept without a price, so that an older one does not stay in use.
                offers.append(_offer(item_id, (), read_at))
                skipped.append((item_id, " ".join(str(exc).split())[:200]))
                continue
            for start, rates in later.items():
                new_id = f"{item_id}{AT}{start.isoformat()}"
                try:
                    offers.append(_offer(new_id, _lines(provider, rates), read_at))
                except ValueError as exc:
                    # Today's price still ends then, so from that day there is none.
                    offers.append(_offer(new_id, (), read_at))
                    skipped.append((new_id, " ".join(str(exc).split())[:200]))
        if not priced:
            raise ValueError(f"the price list has no prices for {provider}")
    return Reading(tuple(offers), tuple(skipped))


def in_force(priced: Offer, announced: Iterable[Offer], now: datetime) -> Offer:
    """The price that applies now, given what the same reading announced for later."""
    begun = [
        (start, offer)
        for offer in announced
        if (start := _time(offer.id.rpartition(AT)[2])) is not None and start <= now
    ]
    if not begun:
        return priced
    return priced.model_copy(update={"prices": max(begun, key=lambda item: item[0])[1].prices})


def _offer(item_id: str, lines: tuple[Price, ...], read_at: datetime) -> Offer:
    return Offer(
        connection=CONNECTION,
        id=item_id,
        name=item_id,
        kind="other",
        read_at=read_at,
        prices=lines,
    )


def _time(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        found = datetime.fromisoformat(value)
        return found.astimezone(UTC) if found.tzinfo else None
    except (ValueError, OverflowError):
        return None


def _periods(periods: Any, now: datetime) -> tuple[Any, dict[datetime, Any]]:
    """The rates of the latest period that has begun, and those of each period still to come."""
    found = listing(periods)
    if len(found) > MOST_PERIODS:
        raise ValueError("too many price periods")
    best: tuple[datetime, Any] | None = None
    later: dict[datetime, Any] = {}
    seen: set[datetime] = set()
    for period in found:
        if not isinstance(period, Mapping):
            raise ValueError("a price period is not an object")
        raw = period.get("start")
        start = datetime.min.replace(tzinfo=UTC) if raw is None else _time(raw)
        if start is None:
            raise ValueError("a price period has no readable start")
        if start in seen:
            raise ValueError("a price period start is repeated")
        seen.add(start)
        if start > now:
            if len(later) >= MOST_ANNOUNCED:
                raise ValueError("too many announced prices")
            later[start] = period.get("rates")
        elif best is None or start >= best[0]:
            best = start, period.get("rates")
    if best is None:
        raise ValueError("no price applies today")
    return best[1], later


def _usd(rates: Mapping[str, Any], name: str) -> Decimal | None:
    """None when it is not stated. A price that cannot be read is an error, not a gap."""
    if rates.get(name) is None:
        return None
    usd = money(rates[name])
    if usd is None or usd > HIGHEST_USD:
        raise ValueError(f"the {name} price is not believable")
    return usd


def _core(rates: Mapping[str, Any]) -> dict[str, Decimal]:
    """The text prices, with input and output always there."""
    found = {name: usd for name in _CORE if (usd := _usd(rates, name)) is not None}
    if min(found.get("input", 0), found.get("output", 0)) < LOWEST_USD:
        raise ValueError("the input or output price is missing or too low")
    for name in ("cache_read", "cache_write"):
        if name in found and found[name] < found["input"] / CHEAPEST_CACHE:
            raise ValueError(f"the {name} price is too low")
    return found


def _lines(provider: str, rates: Any) -> tuple[Price, ...]:
    if not isinstance(rates, Mapping):
        raise ValueError("the model has no price")
    base = _core(rates)
    found = [Price(what=name, usd=usd) for name, usd in base.items()]
    times = _usd(rates, "cache_write_1h_multiple")
    # The list gives every provider this multiple, but only Anthropic sells hour-long writes.
    if times is not None and provider == "anthropic":
        if times < 1:
            raise ValueError("an hour-long cache write costs less than new text")
        found.append(
            Price(what="cache_write", usd=base["input"] * times, when=When(kept_minutes=60))
        )
    tiers = rates.get("tiers")
    if tiers is not None and not isinstance(tiers, list):
        raise ValueError("the long prompt prices are not a list")
    if len(tiers or ()) > MOST_TIERS:
        raise ValueError("too many long prompt prices")
    for tier in tiers or ():
        above = positive(mapping(tier).get("above"))
        if above is None or above > MOST_CONTEXT:
            raise ValueError("a long prompt price does not say when it applies")
        long = _core(tier)
        if not base.keys() <= long.keys():
            raise ValueError("a long prompt price is incomplete")
        if any(long[name] < usd for name, usd in base.items()):
            raise ValueError("a long prompt costs less than a short one")
        found += [
            Price(what=name, usd=usd, when=When(above_tokens=above)) for name, usd in long.items()
        ]
    # Only where images or sound cost more than text, so that nobody mistakes them for text.
    media = mapping(rates.get("modalities"))
    for medium in ("image", "audio", "video"):
        for name in ("input", "output"):
            usd = _usd(mapping(media.get(medium)), name)
            if usd is not None and usd > base[name]:
                found.append(Price(what=f"{medium}_{name}", usd=usd))
    return tuple(found)
