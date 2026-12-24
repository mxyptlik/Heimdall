"""Shared pieces for reading a provider's model list into offers.

A reader is pure: it takes the parsed reply and the time it was read, and returns offers plus
the entries it had to skip. Money is read as Decimal from the provider's text, never as a float.
"""

import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from typing import Any, Literal

from pydantic import ValidationError

from ..offer import Media, Offer, Price, When

Json = Mapping[str, Any]
Millions = Decimal
DayName = Literal["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
Stage = Literal["preview", "active", "deprecated", "retired"]
MILLION = Decimal(1_000_000)
WORD = re.compile(r"^[a-z0-9][a-z0-9_.-]{0,63}$")


def mapping(value: Any) -> Mapping[str, Any]:
    """A JSON object, or an empty one when the value is absent or another type."""
    return value if isinstance(value, Mapping) else {}


def listing(value: Any) -> list[Any]:
    """A JSON array, or an empty one when the value is absent or another type."""
    return value if isinstance(value, list) else []


@dataclass(frozen=True)
class Reading:
    offers: tuple[Offer, ...]
    skipped: tuple[tuple[str, str], ...]


class Skip(Exception):
    """One entry cannot become an offer, with a plain reason."""

    def __init__(self, model_id: str, reason: str) -> None:
        super().__init__(reason)
        self.id = model_id
        self.reason = reason


def unknown_paths(
    data: Any,
    known: Iterable[str],
    ignored: Mapping[str, str],
    prefix: str = "",
) -> tuple[str, ...]:
    """Paths in `data` that are neither known nor deliberately ignored."""
    accepted = set(known)
    known_all = accepted | set(ignored)
    found: list[str] = []

    def understood_below(path: str) -> bool:
        if not path:
            return bool(known_all)
        return any(
            item.startswith(f"{path}.") or item.startswith(f"{path}[]") for item in known_all
        )

    def walk(node: Any, path: str) -> None:
        if path in ignored:
            return
        if path in accepted:
            return
        if isinstance(node, dict):
            if not node:
                if path not in ignored and path not in accepted and not understood_below(path):
                    found.append(path)
                return
            if not understood_below(path):
                found.append(path)
                return
            for key, value in node.items():
                child = f"{path}.{key}" if path else str(key)
                walk(value, child)
            return
        if isinstance(node, list):
            if not node:
                if (
                    path not in ignored
                    and path not in accepted
                    and not understood_below(f"{path}[]")
                ):
                    found.append(path)
                return
            if not understood_below(f"{path}[]"):
                found.append(path)
                return
            for item in node:
                walk(item, f"{path}[]")
            return
        if node is None and understood_below(path):
            return
        found.append(path)

    walk(data, prefix)
    return tuple(sorted(set(found)))


def number(value: Any) -> Decimal | None:
    """A decimal from a JSON string, integer or Decimal. A float is only a fallback for callers
    that parsed JSON without parse_float=Decimal."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, Decimal):
        return value
    if isinstance(value, int):
        return Decimal(value)
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        try:
            return Decimal(text)
        except InvalidOperation:
            return None
    if isinstance(value, float):
        return Decimal(str(value))
    return None


def money(value: Any, *, per_token: bool = False) -> Decimal | None:
    """Dollars, or dollars per million tokens. Negative prices mean unknown (OpenRouter uses -1)."""
    found = number(value)
    if found is None or found < 0:
        return None
    return found * MILLION if per_token else found


def positive(value: Any, *, filler_one: bool = False) -> int | None:
    """A whole number above zero; some providers use 0 or 1 to mean they do not say."""
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    least = 2 if filler_one else 1
    return value if value >= least else None


def unix_day(value: Any, *, milliseconds: bool = False) -> str | None:
    """A date from a Unix timestamp, without the 1970 placeholder."""
    if isinstance(value, bool) or not isinstance(value, (int, Decimal)):
        return None
    seconds = int(value / 1000) if milliseconds else int(value)
    if seconds <= 0:
        return None
    try:
        day = datetime.fromtimestamp(seconds, UTC).date()
    except (OverflowError, OSError, ValueError):
        return None
    return None if day.year <= 1970 else day.isoformat()


def day(value: Any) -> str | None:
    """A date exactly as given: 2026, 2026-12, 2026-12-14, or the date of an RFC 3339 time."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    if "T" in text:
        text = text.split("T", 1)[0]
    if not (len(text) in (4, 7, 10) and text.replace("-", "").isdigit()):
        return None
    if text.startswith("1970"):
        return None
    return text


def word(value: Any) -> str | None:
    """A lower-case word that fits `offer.Word`, or None."""
    if not isinstance(value, str):
        return None
    text = value.strip().lower().replace(" ", "_").replace(":", "_")
    cleaned = "".join(c if c.isalnum() or c in "_.-" else "_" for c in text)
    cleaned = cleaned.lstrip("_.-")[:64]
    return cleaned if cleaned and WORD.fullmatch(cleaned) else None


def media(values: Iterable[Any]) -> frozenset[Media]:
    """The media kinds in a provider's list, such as text, image/png or application/pdf."""
    found: set[Media] = set()
    for item in values:
        if not isinstance(item, str):
            continue
        text = item.strip().lower()
        if text == "text":
            found.add("text")
        elif text.startswith("image"):
            found.add("image")
        elif text.startswith("audio"):
            found.add("audio")
        elif text.startswith("video"):
            found.add("video")
        elif text in {"file", "pdf", "document", "application/pdf"}:
            found.add("file")
    return frozenset(found)


def merge_when(first: When, second: When) -> When | None:
    """Both conditions together, or None when they cannot be written as one When."""
    values: dict[str, Any] = {}
    for name in (
        "above_tokens",
        "tier",
        "batch",
        "region",
        "kept_minutes",
        "detail",
    ):
        a, b = getattr(first, name), getattr(second, name)
        if a is not None and b is not None and a != b:
            return None
        values[name] = a if a is not None else b
    hours = first.hours or second.hours
    if first.hours and second.hours and first.hours != second.hours:
        return None
    values["hours"] = hours
    try:
        return When(**values)
    except ValidationError:
        return None


def with_price(price: Price, when: When) -> Price:
    return Price(what=price.what, usd=price.usd, per=price.per, when=when)


def read_entries(entries: Sequence[Any], make: Callable[[Mapping[str, Any]], Offer]) -> Reading:
    offers: list[Offer] = []
    skipped: list[tuple[str, str]] = []
    for entry in entries:
        if not isinstance(entry, Mapping):
            skipped.append(("<unknown>", "entry is not an object"))
            continue
        try:
            offers.append(make(entry))
        except Skip as exc:
            skipped.append((exc.id, exc.reason))
        except ValidationError as exc:
            raw = entry.get("id")
            name = raw.strip() if isinstance(raw, str) and raw.strip() else "<unknown>"
            error = exc.errors()[0]
            where = ".".join(str(part) for part in error["loc"])
            skipped.append((name, f"{where}: {error['msg']}"))
    return Reading(tuple(offers), tuple(skipped))


def unread_fields(
    entry: Mapping[str, Any],
    known: Iterable[str],
    ignored: Mapping[str, str],
    envelope: Mapping[str, Any] | None = None,
) -> tuple[str, ...]:
    found = list(unknown_paths(entry, known, ignored))
    if envelope:
        found.extend(unknown_paths(envelope, known, ignored))
    return tuple(sorted(set(found)))
