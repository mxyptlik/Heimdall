"""Rank every model for a task from published tests, however few there are.

Tests differ in scale and in who took them: last place among the strongest can beat first place
among the weakest. So scores are never compared across tests directly. Each test is tied to one
common scale by the models it shares with the others, then each model is placed on that scale:

    strength for a task = overall strength + what this task's tests add

With little evidence, both parts lean on something broader: the task on overall strength, and
overall strength on the model's family, then on what is usual for a model without scores. So there
is always an answer, and `error` says how far to trust it.
"""

import copy
import json
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from math import sqrt
from pathlib import Path
from typing import Any, Literal

from .effort import LOWEST_UNTESTED, loss, step

TASKS = Path(__file__).parent / "tasks.json"
ROUNDS = 30
MIN_MODELS = 5
"""Fewer than this say too little to tie a test to the others."""
OTHER_EFFORT = 0.5
RELATED = 0.4
"""How much a related test counts beside one of the task itself."""
FAMILY_WEIGHT = 1.0
"""How many tests of its own a model needs before they outweigh its family."""
TASK_WEIGHT = 1.0
UNKNOWN = -1.2
"""Where a model with no scores and no family is placed. The average scored model is 0, but models
that almost nobody tested turned out weaker than that."""

Evidence = Literal["this task", "related tasks", "overall", "family", "none"]
# How far estimates of each kind missed real scores that were hidden from them, on the common
# scale. Measured by `python -m lab check-ranking`, and rounded.
ERROR: Mapping[Evidence, float] = {
    "this task": 0.35,
    "related tasks": 0.5,
    "overall": 0.5,
    "family": 1.4,
    "none": 1.4,
}


@dataclass(frozen=True)
class Task:
    id: str
    does: str
    tests: frozenset[str]
    related: frozenset[str]


@dataclass(frozen=True)
class Candidate:
    """A model at one thinking effort, or at its own default when that is None."""

    model: str
    effort: str | None


@dataclass(frozen=True)
class Score:
    who: Candidate
    area: str
    test: str
    """The area plus who ran it and how. Scores compare only within one of these."""
    value: float


@dataclass(frozen=True)
class Estimate:
    strength: float
    error: float
    evidence: Evidence
    tests: tuple[str, ...]
    """The tests of this task, or of related ones, that the model took."""

    @property
    def cautious(self) -> float:
        """What to choose on: a strong guess must not beat a strong result."""
        return self.strength - self.error


def load_tasks(path: Path = TASKS) -> dict[str, Task]:
    raw = json.loads(path.read_text(encoding="utf-8"))["tasks"]
    return {
        name: Task(name, t["does"], frozenset(t["tests"]), frozenset(t["related"]))
        for name, t in raw.items()
    }


# Published beside the others, but not about how well a model does a piece of work.
NOT_ABILITY = {"openness", "decision", "design_audiorealism", "design_text-to-speech"}
NOT_ABILITY |= {"design_image", "design_imageediting", "design_graphicdesign", "design_logo"}


def read_scores(cards: Iterable[Mapping[str, Any]]) -> list[Score]:
    found = []
    for card in cards:
        if card["variant"] is not None:
            continue  # The same model sold another way, listed with copies of the same scores.
        for s in card["scores"]:
            if s["area"] in NOT_ABILITY:
                continue
            test = "|".join(str(s.get(k) or "") for k in ("area", "source", "test", "framework"))
            who = Candidate(card["model_id"], s["effort"])
            found.append(Score(who, s["area"], test, float(s["value"])))
    return found


@dataclass(frozen=True)
class _Mark:
    area: str
    effort: str | None
    place: float
    """Where this score puts the model on the common scale."""


class Ranker:
    def __init__(self, scores: Sequence[Score], family: Mapping[str, str]) -> None:
        self._family = family
        best: dict[str, dict[Candidate, float]] = defaultdict(dict)
        for s in scores:
            best[s.test][s.who] = max(s.value, best[s.test].get(s.who, s.value))
        self._area = {s.test: s.area for s in scores}
        self._marks: dict[str, list[_Mark]] = defaultdict(list)
        self._fit({t: _standard(v) for t, v in best.items() if len(v) >= MIN_MODELS})
        self._overall = {m: self._average(marks) for m, marks in self._marks.items()}
        kin: dict[str, list[float]] = defaultdict(list)
        for model, (place, _) in self._overall.items():
            kin[family.get(model, model)].append(place)
        # Half the usual gap, so that one brilliant relative does not vouch for a whole family.
        self._kin = {f: (sum(p) + UNKNOWN) / (len(p) + 1) for f, p in kin.items()}

    def _fit(self, tests: Mapping[str, Mapping[Candidate, float]]) -> None:
        """Find each test's difficulty and spread together with each model's strength."""
        strength: dict[str, float] = defaultdict(float)
        line = {t: (0.0, 1.0) for t in tests}
        for _ in range(ROUNDS):
            places: dict[str, list[float]] = defaultdict(list)
            for t, results in tests.items():
                start, spread = line[t]
                for who, value in results.items():
                    places[who.model].append((value - start) / spread)
            strength = defaultdict(float, {m: sum(p) / (len(p) + 0.5) for m, p in places.items()})
            middle = sum(strength.values()) / max(1, len(strength))
            size = sqrt(sum((s - middle) ** 2 for s in strength.values()) / max(1, len(strength)))
            strength = defaultdict(
                float, {m: (s - middle) / (size or 1) for m, s in strength.items()}
            )
            for t, results in tests.items():
                line[t] = _line([(strength[w.model], v) for w, v in results.items()])
        for t, results in tests.items():
            start, spread = line[t]
            for who, value in results.items():
                place = max(-4.0, min(4.0, (value - start) / spread))
                self._marks[who.model].append(_Mark(self._area[t], who.effort, place))

    @staticmethod
    def _average(marks: Sequence[_Mark]) -> tuple[float, int]:
        """The mean over areas, so that ten tests of one skill do not drown the others."""
        areas: dict[str, list[float]] = defaultdict(list)
        for mark in marks:
            areas[mark.area].append(mark.place)
        means = [sum(p) / len(p) for p in areas.values()]
        return sum(means) / len(means), len(means)

    def with_family(self, extra: Mapping[str, str]) -> "Ranker":
        """This ranking, also placing these unscored models by their family.

        Nothing is fitted again, so no model's standing changes. A family already given wins.
        """
        other = copy.copy(self)
        other._family = {**extra, **self._family}
        return other

    def candidates(self, model: str) -> list[Candidate]:
        """The efforts it was tested at. An untested effort has nothing to tell it apart."""
        efforts = {m.effort for m in self._marks.get(_plain(model), ())} or {None}
        return [Candidate(model, e) for e in sorted(efforts, key=str)]

    def estimate(self, who: Candidate, task: Task) -> Estimate:
        model = _plain(who.model)
        family = self._family.get(model, model)
        wider = self._kin.get(family, UNKNOWN)
        marks = self._marks.get(model, [])
        if not marks:
            kind: Evidence = "family" if family in self._kin else "none"
            return Estimate(wider, ERROR[kind], kind, ())
        # The same results, as they would likely be at this effort.
        marks = [_Mark(m.area, m.effort, m.place - loss(m.effort, who.effort)) for m in marks]
        average, count = self._average(marks)
        overall = (average * count + wider * FAMILY_WEIGHT) / (count + FAMILY_WEIGHT)
        total = weight = direct = 0.0
        for mark in marks:
            counts = 1.0 if mark.area in task.tests else RELATED if mark.area in task.related else 0
            counts *= 1.0 if mark.effort == who.effort else OTHER_EFFORT
            total += counts * (mark.place - overall)
            weight += counts
            direct += counts if mark.area in task.tests else 0
        kind = "this task" if direct else "related tasks" if weight else "overall"
        used = {m.area for m in marks} & (task.tests if direct else task.related)
        strength = overall + total / (weight + TASK_WEIGHT)
        # One result at another effort is weaker evidence than one at this effort.
        error = ERROR[kind]
        if direct:
            share = min(1.0, direct)
            error = share * error + (1 - share) * ERROR["overall"]
        return Estimate(strength, error, kind, tuple(sorted(used)))


class EffortRanker(Ranker):
    """A ranking that offers each model at the efforts it accepts, and remembers its answers."""

    def __init__(self, inner: Ranker, accepts: Mapping[str, frozenset[str]]) -> None:
        self._inner = inner
        self._offered = {model: self._offer(model, efforts) for model, efforts in accepts.items()}
        self._seen: dict[tuple[Candidate, str], Estimate] = {}

    def _offer(self, model: str, accepts: frozenset[str]) -> list[Candidate]:
        """The efforts it was tested at, and those below, down to low. Never more than tested."""
        tested = {c.effort for c in self._inner.candidates(model)}
        steps = {step(e) for e in tested}
        found = {e for e in tested if e is None or e in accepts}
        found |= {
            e
            for e in accepts
            if LOWEST_UNTESTED <= step(e) <= max(steps)
            # Not twice: once as its default and once by name.
            and not (None in tested and step(e) == step(None))
        }
        return [Candidate(model, e) for e in sorted(found or {None}, key=str)]

    def candidates(self, model: str) -> list[Candidate]:
        return self._offered[model]

    def estimate(self, who: Candidate, task: Task) -> Estimate:
        key = (who, task.id)
        if key not in self._seen:
            self._seen[key] = self._inner.estimate(who, task)
        return self._seen[key]


def _plain(model_id: str) -> str:
    """Without the way it is sold: a free or batch version is still the same model."""
    return model_id.split(":")[0]


def _standard(results: Mapping[Candidate, float]) -> dict[Candidate, float]:
    mean = sum(results.values()) / len(results)
    spread = sqrt(sum((v - mean) ** 2 for v in results.values()) / len(results)) or 1.0
    return {who: (v - mean) / spread for who, v in results.items()}


def _line(points: Sequence[tuple[float, float]]) -> tuple[float, float]:
    """The test's score for an average model, and how much it rises with strength."""
    n = len(points)
    x = sum(p[0] for p in points) / n
    y = sum(p[1] for p in points) / n
    across = sum((p[0] - x) ** 2 for p in points)
    together = sum((p[0] - x) * (p[1] - y) for p in points)
    # Lean towards an ordinary slope: few models, or a test unlike the others, prove little.
    slope = max(0.4, (together + 3.0) / (across + 3.0))
    return y - slope * x, slope
