"""The daily shared score file: read it, and put its scores on top of the shipped ones.

Pure but for `read`, and not yet used by the app. A file is taken whole or not at all, so that
the last good one stays. `apply` belongs before `discovery.discover`, which builds on the ranking.

    {"version": 1, "date": "2026-12-26",
     "scores": [{"model_id": "maker/one", "area": "coding", "source": "a-site",
                 "effort": null, "value": 41.5}]}

A score may also have a "test" and a "framework".
"""

import hashlib
import json
import math
import os
import stat
from collections import Counter
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date
from pathlib import Path
from typing import Any

from .catalog import EFFORTS, Catalog
from .gates import line_of
from .ranking import NOT_ABILITY, Candidate, Estimate, Ranker, Score, Task, read_scores

VERSION = 1
MAX_BYTES = 5_000_000
MOST_DROP = 0.10
LONGEST_TEXT = 200
LARGEST_VALUE = 1e9
"""Far above any real score, and small enough that the ranking's sums stay finite."""
_REQUIRED = frozenset({"model_id", "area", "source", "effort", "value"})
_OPTIONAL = frozenset({"test", "framework"})
_MALFORMED = (KeyError, TypeError, ValueError, ArithmeticError, AttributeError)


class Refused(ValueError):
    """Why the file was not taken. Never holds anything read from it."""


@dataclass(frozen=True)
class Entry:
    model_id: str
    area: str
    source: str
    test: str | None
    framework: str | None
    effort: str | None
    value: float


@dataclass(frozen=True)
class ScoreFile:
    date: date
    scores: tuple[Entry, ...]


def _unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    found = dict(pairs)
    if len(found) != len(pairs):
        raise Refused("duplicate")
    return found


def _not_finite(_: str) -> float:
    raise Refused("not_finite")


def _text(value: Any, *, part_of_test: bool = True) -> str:
    """`|` joins the parts of a test's name in the ranking, so it may not be inside one."""
    if (
        not isinstance(value, str)
        or not 0 < len(value) <= LONGEST_TEXT
        or (part_of_test and "|" in value)
        or any("\ud800" <= c <= "\udfff" for c in value)
    ):
        raise Refused("wrong_shape")
    return value


def _entry(item: Any) -> Entry:
    if not isinstance(item, dict) or not _REQUIRED <= item.keys() <= _REQUIRED | _OPTIONAL:
        raise Refused("wrong_shape")
    effort, value = item["effort"], item["value"]
    if effort is not None and (not isinstance(effort, str) or effort not in EFFORTS):
        raise Refused("unknown_effort")
    if type(value) not in (int, float):
        raise Refused("wrong_shape")
    # Compared before converting: an integer may be too long for a float.
    if not -LARGEST_VALUE <= value <= LARGEST_VALUE:
        infinite = isinstance(value, float) and not math.isfinite(value)
        raise Refused("not_finite" if infinite else "too_large_value")
    test, framework = item.get("test"), item.get("framework")
    return Entry(
        model_id=_text(item["model_id"], part_of_test=False),
        area=_text(item["area"]),
        source=_text(item["source"]),
        test=None if test is None else _text(test),
        framework=None if framework is None else _text(framework),
        effort=effort,
        value=float(value),
    )


def _counted(
    entries: Sequence[Entry], known: Collection[str] | None
) -> Counter[tuple[str, str, str]]:
    """How many scores `apply` would use, by model, area and source.

    It uses none for a variant (the ids with a `:`), and none in an area that says nothing
    about ability.
    """
    return Counter(
        (e.model_id, e.area, e.source)
        for e in entries
        if ":" not in e.model_id
        and e.area not in NOT_ABILITY
        and (known is None or e.model_id in known)
    )


def parse(
    data: bytes,
    today: date,
    current: ScoreFile | None = None,
    known: Collection[str] | None = None,
) -> ScoreFile:
    """Raises Refused. `current` is the last good file, if there is one.

    `known` are the models that exist. Only scores that `apply` would use count towards how
    many the new file may drop, and none makes up for one lost by another model, area or
    source: more tests or efforts than the current file had there do not count.
    """
    try:
        return _parse(data, today, current, known)
    except Refused as error:
        why = str(error)
    except (ValueError, RecursionError):
        why = "wrong_shape"
    # Raised outside the handlers: their errors hold the file's content.
    raise Refused(why)


def _parse(
    data: bytes,
    today: date,
    current: ScoreFile | None,
    known: Collection[str] | None,
) -> ScoreFile:
    if len(data) > MAX_BYTES:
        raise Refused("too_large")
    raw = json.loads(data.decode("utf-8"), object_pairs_hook=_unique, parse_constant=_not_finite)
    if not isinstance(raw, dict) or raw.keys() != {"version", "date", "scores"}:
        raise Refused("wrong_shape")
    if type(raw["version"]) is not int or raw["version"] != VERSION:
        raise Refused("wrong_version")
    if not isinstance(raw["scores"], list):
        raise Refused("wrong_shape")
    if not isinstance(raw["date"], str):
        raise Refused("wrong_shape")
    day = date.fromisoformat(raw["date"])
    if day.isoformat() != raw["date"]:
        raise Refused("wrong_shape")
    if day > today:
        raise Refused("in_the_future")
    if current is not None and day < current.date:
        raise Refused("older_than_current")
    entries: list[Entry] = []
    seen: set[tuple[str | None, ...]] = set()
    for item in raw["scores"]:
        e = _entry(item)
        key = (e.model_id, e.area, e.source, e.test, e.framework, e.effort)
        if key in seen:
            raise Refused("duplicate")
        seen.add(key)
        entries.append(e)
    if current is not None:
        before = _counted(current.scores, known)
        kept = _counted(entries, known) & before  # The smaller count of the two, for each.
        if kept.total() < before.total() * (1 - MOST_DROP):
            raise Refused("too_few_scores")
    return ScoreFile(day, tuple(entries))


def read(
    path: Path,
    today: date,
    current: ScoreFile | None = None,
    known: Collection[str] | None = None,
) -> ScoreFile:
    """Raises Refused. Takes only a regular file, and never reads much over the limit."""
    data = None
    try:
        with open(path, "rb", opener=_without_waiting) as file:
            if stat.S_ISREG(os.fstat(file.fileno()).st_mode):
                data = file.read(MAX_BYTES + 1)
    except (OSError, ValueError):  # ValueError: a path that holds a NUL byte.
        pass
    if data is None:
        raise Refused("unreadable")
    return parse(data, today, current, known)


def _without_waiting(path: str, flags: int) -> int:
    """Opening a pipe that nothing writes to would otherwise block for ever."""
    return os.open(path, flags | os.O_NONBLOCK)


def _merged(card: Mapping[str, Any], found: Sequence[Entry], day: date) -> Mapping[str, Any]:
    """The card with the file's scores in place of its own from the same sources."""
    if not found or card.get("variant") is not None:
        return card
    sources = {e.source for e in found}
    kept = [s for s in card["scores"] if s["source"] not in sources]
    added = [
        {
            "area": e.area,
            "source": e.source,
            "test": e.test,
            "framework": e.framework,
            "effort": e.effort,
            "value": e.value,
            "read_on": day.isoformat(),
        }
        for e in found
    ]
    return {**card, "scores": [*kept, *added]}


class _WithUnplaced(Ranker):
    """A ranking that also places the file's models that have no card here.

    Only a workspace's own list may hold such a model. It is ranked apart, so that it moves no
    other model's standing, and from the file and the scorecard alone, never from any list.
    """

    def __init__(
        self,
        scores: Sequence[Score],
        family: Mapping[str, str],
        apart: Ranker,
        unplaced: Collection[str],
    ) -> None:
        super().__init__(scores, family)
        self._apart, self._unplaced = apart, frozenset(unplaced)

    def _of(self, model: str) -> Ranker | None:
        return self._apart if model.split(":")[0] in self._unplaced else None

    def candidates(self, model: str) -> list[Candidate]:
        apart = self._of(model)
        return super().candidates(model) if apart is None else apart.candidates(model)

    def estimate(self, who: Candidate, task: Task) -> Estimate:
        apart = self._of(who.model)
        return super().estimate(who, task) if apart is None else apart.estimate(who, task)


def _ranker(
    ranked: list[Score],
    family: Mapping[str, str],
    by_model: Mapping[str, Sequence[Entry]],
    day: date,
) -> Ranker:
    # As `discovery` does for a shared newcomer: a model of a known line joins that family.
    lines = {line_of(name): kin.partition("/")[2] for name, kin in family.items()}
    # A variant shares its plain name's standing, so a carded variant's name is placed here too.
    carded = {name.split(":")[0] for name in family}
    stubs = []
    for name, found in by_model.items():
        if ":" in name or name in carded:
            continue
        maker = name.partition("/")[0]
        kin = lines.get(line_of(name))
        stub = _merged({"model_id": name, "variant": None, "scores": []}, found, day)
        stubs.append((stub, name if kin is None else f"{maker}/{kin}"))
    if not stubs:
        return Ranker(ranked, family)
    apart = Ranker(
        [*ranked, *read_scores(stub for stub, _ in stubs)],
        {**family, **{stub["model_id"]: kin for stub, kin in stubs}},
    )
    return _WithUnplaced(ranked, family, apart, [stub["model_id"] for stub, _ in stubs])


def apply(base: Catalog, scores: ScoreFile, cards: Sequence[Mapping[str, Any]]) -> Catalog:
    """A new catalog ranked with the file's scores. The same models at the same prices.

    `cards` are all of the scorecard's (`catalog.read_cards`): models that cannot be used still
    help to place the ones that can, and the base catalog does not keep them. For a model and a
    source that the file names, its scores replace the card's. Everything else stays. Scores for
    a model without a card change no card, but the ranking can still place it under that exact
    id. Scores for a variant are ignored.
    """
    by_model: dict[str, list[Entry]] = {}
    for e in scores.scores:
        by_model.setdefault(e.model_id, []).append(e)
    merged: dict[str, Mapping[str, Any]] = {}
    ranked: list[Score] = []
    family: dict[str, str] = {}
    for card in cards:
        name = card["model_id"]
        try:
            # The same cards are passed over as in `catalog.load_catalog`.
            date.fromisoformat(card["read_on"])
            if card["released"] is not None:
                date.fromisoformat(card["released"])
            read_scores([card])
            kin = f"{card['provider']}/{card['family']}"
            new = _merged(card, by_model.get(name, []), scores.date)
            own = read_scores([new])
        except _MALFORMED:
            continue
        ranked += own
        family[name], merged[name] = kin, new
    digest = hashlib.sha256(repr(scores.scores).encode()).hexdigest()[:8]
    return replace(
        base,
        version=f"{base.version}+scores-{scores.date.isoformat()}-{digest}",
        cards=tuple(merged.get(c["model_id"], c) for c in base.cards),
        ranker=_ranker(ranked, family, by_model, scores.date),
        shared=(scores, cards),
    )
