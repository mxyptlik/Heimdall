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

from ..offer import Effort, Kind, Limits, Media, Offer, Price, When

DayName = Literal["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
Stage = Literal["preview", "active", "deprecated", "retired"]
MILLION = Decimal(1_000_000)
WORD = re.compile(r"^[a-z0-9][a-z0-9_.-]{0,63}$")
REMOVED_KINDS = frozenset({"embedding", "embeddings", "reranking", "rerank"})
KINDS: dict[str, Kind] = {
    "chat": "chat",
    "decision": "decision",
    "image": "image",
    "video": "video",
    "speech": "speech",
    "transcription": "transcription",
    "realtime": "realtime",
}
STAGES: dict[str, Stage] = {
    "active": "active",
    "beta": "preview",
    "preview": "preview",
    "deprecated": "deprecated",
    "retired": "retired",
}
_SHORT_DAYS: tuple[DayName, ...] = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
_FULL_DAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
DAYS: dict[str, DayName] = {
    **{s: s for s in _SHORT_DAYS},
    **{f: s for f, s in zip(_FULL_DAYS, _SHORT_DAYS, strict=True)},
}


def mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def listing(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def text(value: Any) -> str | None:
    return value.strip() or None if isinstance(value, str) else None


def flag(value: Any) -> bool | None:
    return value if isinstance(value, bool) else None


@dataclass(frozen=True)
class Reading:
    offers: tuple[Offer, ...]
    skipped: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class Paging:
    """How a list that comes in pages is asked for."""

    entries: str
    """The key that holds a page's entries."""
    size: tuple[str, int]
    """The query parameter and number that ask for large pages."""
    cursor_param: str
    cursor: Callable[[Mapping[str, Any]], str | None]
    """The cursor of the page after this one, or None at the end. Raises ValueError if unclear."""


class Skip(Exception):
    """One entry cannot become an offer, with a plain reason."""

    def __init__(self, model_id: str, reason: str) -> None:
        super().__init__(reason)
        self.id = model_id
        self.reason = reason


def model_id(entry: Mapping[str, Any]) -> str:
    raw = entry.get("id")
    if not isinstance(raw, str) or not raw.strip():
        raise Skip("<unknown>", "missing id")
    return raw.strip()


def reject_removed_kind(item_id: str, raw: Any) -> None:
    """Embedders and rerankers are outside Heimdall's chat-routing objective."""
    if isinstance(raw, str) and raw.strip().lower() in REMOVED_KINDS:
        raise Skip(item_id, "embedding and reranking models are not supported")


def identity(entry: Mapping[str, Any], name_key: str = "name") -> tuple[str, str]:
    item_id = model_id(entry)
    raw = entry.get(name_key)
    if not isinstance(raw, str) or not raw.strip():
        raise Skip(item_id, f"missing {name_key}")
    return item_id, raw.strip()


def unknown_paths(
    data: Any, known: Iterable[str], ignored: Mapping[str, str], prefix: str = ""
) -> tuple[str, ...]:
    accepted = set(known)
    names = accepted | set(ignored)
    found: list[str] = []

    def under(path: str) -> bool:
        if not path:
            return True
        return any(item.startswith(f"{path}.") or item.startswith(f"{path}[]") for item in names)

    def walk(node: Any, path: str) -> None:
        if path in ignored or path in accepted:
            return
        if isinstance(node, dict):
            if not under(path):
                found.append(path)
                return
            for key, value in node.items():
                walk(value, f"{path}.{key}" if path else str(key))
            return
        if isinstance(node, list):
            if not under(f"{path}[]"):
                found.append(path)
                return
            for item in node:
                walk(item, f"{path}[]")
            return
        if node is None and under(path):
            return
        found.append(path)

    walk(data, prefix)
    return tuple(sorted(set(found)))


def number(value: Any) -> Decimal | None:
    """A finite decimal from a JSON string, integer or Decimal. Floats are not accepted."""
    if isinstance(value, Decimal):
        found = value
    elif isinstance(value, int) and not isinstance(value, bool):
        found = Decimal(value)
    elif isinstance(value, str):
        try:
            found = Decimal(value.strip())
        except InvalidOperation:
            return None
    else:
        return None
    return found if found.is_finite() else None


def money(value: Any, *, per_token: bool = False) -> Decimal | None:
    found = number(value)
    if found is None or found < 0:
        return None
    return found * MILLION if per_token else found


def positive(value: Any, *, filler_one: bool = False) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value if value >= (2 if filler_one else 1) else None


def unix_day(value: Any, *, milliseconds: bool = False) -> str | None:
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
    if not isinstance(value, str):
        return None
    raw = value.strip().split("T", 1)[0]
    if not raw or not (len(raw) in (4, 7, 10) and raw.replace("-", "").isdigit()):
        return None
    return None if raw.startswith("1970") else raw


def word(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    raw = value.strip().lower().replace(" ", "_").replace(":", "_")
    cleaned = "".join(c if c.isalnum() or c in "_.-" else "_" for c in raw).lstrip("_.-")[:64]
    return cleaned if cleaned and WORD.fullmatch(cleaned) else None


def media(values: Iterable[Any]) -> frozenset[Media]:
    found: set[Media] = set()
    for item in values:
        if not isinstance(item, str):
            continue
        raw = item.strip().lower()
        if raw == "text":
            found.add("text")
        elif raw.startswith("image"):
            found.add("image")
        elif raw.startswith("audio"):
            found.add("audio")
        elif raw.startswith("video"):
            found.add("video")
        elif raw in {"file", "pdf", "document", "application/pdf"}:
            found.add("file")
    return frozenset(found)


def read_modalities(
    entry: Mapping[str, Any],
    node: Mapping[str, Any],
    input_key: str = "input",
    output_key: str = "output",
) -> tuple[frozenset[Media], frozenset[Media]]:
    inputs = listing(node.get(input_key))
    if entry.get("attachment") is True:
        inputs = [*inputs, "file"]
    return media(inputs), media(listing(node.get(output_key)))


def read_limits(node: Mapping[str, Any]) -> Limits:
    return Limits(
        context=positive(node.get("context")),
        input=positive(node.get("input")),
        output=positive(node.get("output"), filler_one=True),
    )


def stage(value: Any) -> Stage | None:
    return STAGES.get(value.strip().lower()) if isinstance(value, str) else None


def maker(canonical: Any, fallback: Any) -> str | None:
    if isinstance(canonical, str) and "/" in canonical:
        return word(canonical.split("/", 1)[0])
    return word(fallback)


def merge_when(first: When, second: When) -> When | None:
    values: dict[str, Any] = {}
    for name in ("above_tokens", "tier", "batch", "region", "kept_minutes", "detail"):
        a, b = getattr(first, name), getattr(second, name)
        if a is not None and b is not None and a != b:
            return None
        values[name] = a if a is not None else b
    if first.hours and second.hours and first.hours != second.hours:
        return None
    values["hours"] = first.hours or second.hours
    try:
        return When(**values)
    except ValidationError:
        return None


def dedupe_prices(lines: Iterable[Price]) -> tuple[Price, ...]:
    seen: set[tuple[str, str, When]] = set()
    unique: list[Price] = []
    for price in lines:
        key = (price.what, price.per, price.when)
        if key not in seen:
            seen.add(key)
            unique.append(price)
    return tuple(unique)


def effort_from_options(options: Any) -> Effort | None:
    if not isinstance(options, list) or not options:
        return None
    levels: dict[str, None] = {}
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
                if cleaned is not None:
                    levels[cleaned] = None
        elif kind == "toggle":
            toggle = True
        elif kind == "budget_tokens":
            low, high = option.get("min"), option.get("max")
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


def add_not_understood(offer: Offer, paths: Iterable[str]) -> Offer:
    extra = set(paths)
    if not extra:
        return offer
    names = tuple(sorted(set(offer.not_understood) | extra))
    return offer.model_copy(update={"not_understood": names})


def read_envelope(
    data: Mapping[str, Any],
    make: Callable[[Mapping[str, Any]], Offer],
    known: Iterable[str],
    ignored: Mapping[str, str],
) -> Reading:
    """Read a reply shaped as {"data": [entries], ...}, reporting unknown envelope fields too."""
    entries = data.get("data")
    if not isinstance(entries, list):
        return Reading((), (("<unknown>", "data is not a list"),))
    envelope = {key: value for key, value in data.items() if key != "data"}
    envelope_unknown = unknown_paths(envelope, known, ignored)
    reading = read_entries(entries, make)
    if not envelope_unknown:
        return reading
    return Reading(
        tuple(add_not_understood(offer, envelope_unknown) for offer in reading.offers),
        reading.skipped,
    )
