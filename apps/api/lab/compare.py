"""Does a decision model help choose, on kinds of work it was never tuned on?

Each subject is hidden in turn. The rules for it are learned only from other subjects, by the
same method as the gateway's task table, and applied by the gateway's own router. The table
itself has nothing to say about a hidden subject, so there it means the safe default.

The models and the safe default stay the same throughout, chosen with every subject in view, as
they would be in use. Choosing them again without the hidden subject would leave a default that
is bad at it, and anything would look good beside that.

The best decision model is picked on one set of questions and judged once on another. Judging
all of them and keeping the best score would reward luck.

Two controls show what the test itself can tell. If even perfect recognition of the kind of work
fails, a failure says nothing about the decision models. Random answers show where zero is.
"""

import hashlib
import re
from collections import Counter, defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from functools import cache
from statistics import fmean, median
from typing import Any

from heimdall_api.money import NANOS
from heimdall_api.pool import Choice
from heimdall_api.routing import BYTES_PER_TOKEN, Router

from .ask import Answers
from .embedllm import Question, Recorded
from .replay import (
    MARGIN,
    OUTPUT_TOKENS,
    Shares,
    as_ask,
    as_pool,
    as_tasks,
    good_enough,
    plan,
)
from .stats import Interval, cost_per_success_ratio_by, success_difference_by

LEAST = 30
"""Questions needed before a rule is learned from them."""

Labels = Callable[[Question], Sequence[str]]
"""Names for a question, the most exact first."""


@cache
def subject(task: str) -> str:
    """Tasks that are nearly the same, such as school and college physics, share a subject."""
    if task.startswith("gpqa"):
        return "gpqa"  # One set of questions, asked in six ways.
    level = r"^(elementary|high-school|college|professional|conceptual)-"
    return re.sub(level, "", task.removeprefix("mmlu-"))


@dataclass(frozen=True)
class Way:
    """A way of describing questions, from which rules can be learned."""

    name: str
    learn: Callable[[Sequence[Question]], Labels]
    """Sees only the questions that rules may be learned from."""
    least: int = LEAST
    fee: Callable[[Question], float] = lambda q: 0.0
    """Dollars paid to describe the question."""


def _cuts(values: Sequence[float], parts: int) -> list[float]:
    ordered = sorted(values)
    return [ordered[len(ordered) * i // parts] for i in range(1, parts)] if ordered else []


def _band(value: float, cuts: Sequence[float]) -> int:
    return sum(value >= cut for cut in cuts)


def by_answers(answers: Answers) -> Way:
    readings = {key: answer.reading for key, answer in answers.found.items()}

    def learn(questions: Sequence[Question]) -> Labels:
        # Models use the scale differently, so "hard" means hard compared with other questions.
        hard = [r.difficulty for q in questions if (r := readings[q.id]).difficulty is not None]
        cuts = _cuts(hard, 3)

        def labels(q: Question) -> list[str]:
            r = readings[q.id]
            level = None if r.difficulty is None else f"level-{_band(r.difficulty, cuts)}"
            return [
                *([f"{r.kind}-{level}"] if r.kind and level else []),
                *([r.kind] if r.kind else []),
                *([level] if level else []),
            ]

        return labels

    def fee(q: Question) -> float:
        return (readings[q.id].cost_nanos or 0) / NANOS

    return Way(answers.asked, learn, fee=fee)


def _by_length(questions: Sequence[Question]) -> Labels:
    cuts = _cuts([q.input_bytes for q in questions], 4)
    return lambda q: [f"length-{_band(q.input_bytes, cuts)}"]


SUBJECTS_OF_KIND = {
    "arithmetic": "asdiv mathqa",
    "mathematics": "mathematics abstract-algebra statistics econometrics",
    "science": "gpqa physics chemistry biology astronomy electrical-engineering",
    "medicine": "medmcqa anatomy clinical-knowledge medicine medical-genetics nutrition virology "
    "human-aging",
    "law": "law international-law jurisprudence government-and-politics us-foreign-policy "
    "security-studies",
    "business": "business-ethics macroeconomics microeconomics accounting management marketing "
    "public-relations",
    "humanities": "european-history us-history world-history geography philosophy prehistory "
    "world-religions sociology psychology human-sexuality global-facts",
    "ethics": "moral-disputes moral-scenarios",
    "everyday": "piqa social-iqa",
    "logic": "logiqa formal-logic logical-fallacies",
    "computing": "computer-science computer-security machine-learning",
}
"""Sorted by hand, for the control only. The rest are "other"."""
_KIND_OF = {name: kind for kind, names in SUBJECTS_OF_KIND.items() for name in names.split()}


def true_kind(q: Question) -> str:
    return _KIND_OF.get(subject(q.task), "other")


def _at_random(q: Question) -> str:
    kinds = [*SUBJECTS_OF_KIND, "other"]
    return kinds[int(hashlib.sha256(f"random {q.id}".encode()).hexdigest(), 16) % len(kinds)]


PERFECT = Way("Control: kind always right", lambda questions: lambda q: [true_kind(q)])
RANDOM = Way("Control: kind at random", lambda questions: lambda q: [_at_random(q)])
ONE_MODEL = Way("Nothing: one cheaper model", lambda questions: lambda q: ["everything"])
TABLE = Way("Task table", lambda questions: lambda q: [q.task], least=1)
LENGTH = Way("Length of the question", _by_length)


@dataclass(frozen=True)
class Row:
    name: str
    used: Shares
    success: float
    difference: Interval
    """Success rate minus the best single model's."""
    cost_ratio: Interval | None
    """Cost per success, fees included, as a share of the best single model's."""
    lift: Interval
    """Success rate minus the same choices on random questions."""
    fee_share: float

    @property
    def beats_table(self) -> bool:
        """On hidden subjects the table alone means the best single model."""
        cheaper = self.cost_ratio is not None and self.cost_ratio.high < 1
        return cheaper and self.difference.low >= -MARGIN

    @property
    def beats_shuffled(self) -> bool:
        return self.lift.low > 0


@dataclass(frozen=True)
class Asked:
    """What a decision model was like to use."""

    name: str
    version: str
    typical_ms: float
    slow_ms: float
    """Nineteen in twenty were faster."""
    cost: float
    declined: int
    kinds: Mapping[str, int]


@dataclass(frozen=True)
class Comparison:
    fit_questions: int
    questions: int
    subjects: int
    asked: tuple[Asked, ...]
    unfinished: Mapping[str, int]
    """Decision models left out, and how many questions each has answered."""
    picked: str | None
    """The best decision model on the first set of questions."""
    hidden: tuple[Row, ...]
    known: tuple[Row, ...]

    def _passes(self, name: str | None) -> bool:
        return any(r.beats_table and r.beats_shuffled for r in self.hidden if r.name == name)

    @property
    def passes(self) -> bool:
        return self._passes(self.picked)

    @property
    def can_tell(self) -> bool:
        """Whether this data lets even perfect recognition of the kind pass."""
        return self._passes(PERFECT.name)


class Trial:
    def __init__(self, recorded: Recorded) -> None:
        self._fit = recorded.fit
        self._plan = plan(recorded.models, recorded.fit)
        self._pool = as_pool(self._plan.pool_file)

    def _cost(self, model: str, q: Question) -> float:
        tokens = q.input_bytes // BYTES_PER_TOKEN
        return self._pool.models[model].expected(tokens, OUTPUT_TOKENS, cached=False) / NANOS

    def rules(self, way: Way, hidden: str | None) -> tuple[Labels, dict[str, list[str]]]:
        """How to describe a question, and the models good enough for each description."""
        learn = [q for q in self._fit if subject(q.task) != hidden]
        labels = way.learn(learn)
        groups: dict[str, list[Question]] = defaultdict(list)
        for q in learn:
            for label in labels(q):
                groups[label].append(q)
        enough = {label: found for label, found in groups.items() if len(found) >= way.least}
        good = good_enough(list(self._plan.sizes), self._plan.best, enough)

        def usable(q: Question) -> list[str]:
            return [label for label in labels(q) if label in good][:1]

        return usable, good

    def pool_file(self, good: Mapping[str, Sequence[str]]) -> dict[str, Any]:
        """The same rules in the form the gateway reads."""
        return {**self._plan.pool_file, "tasks": as_tasks(good)}

    def choose_all(
        self, way: Way, hidden: str | None, questions: Sequence[Question]
    ) -> dict[str, str]:
        labels, good = self.rules(way, hidden)
        tasks = {label: tuple(Choice(m, None) for m in names) for label, names in good.items()}
        router = Router(replace(self._pool, tasks=tasks))

        def choose(q: Question) -> str:
            asked = as_ask(replace(q, task="".join(labels(q))))
            return router.decide(asked, None).choice.model

        return {q.id: choose(q) for q in questions}

    def score(self, way: Way, questions: Sequence[Question], *, hide: bool) -> Row:
        parts: dict[str | None, list[Question]] = defaultdict(list)
        for q in questions:
            parts[subject(q.task) if hide else None].append(q)
        chosen: dict[str, str] = {}
        for hidden, part in parts.items():
            chosen |= self.choose_all(way, hidden, part)
        best = self._plan.best
        used = {m: n / len(questions) for m, n in Counter(chosen.values()).items()}
        # When subjects are hidden, the question is how we do on another subject, so each counts
        # once. When all are known, it is how we do on more questions about the same ones.
        subjects = [subject(q.task) if hide else q.id for q in questions]
        fees = [way.fee(q) for q in questions]
        costs = [self._cost(chosen[q.id], q) + f for q, f in zip(questions, fees, strict=True)]
        right = [float(chosen[q.id] in q.right) for q in questions]
        best_right = [float(best in q.right) for q in questions]
        shuffled = [sum(s for m, s in used.items() if m in q.right) for q in questions]
        return Row(
            name=way.name,
            used=used,
            success=fmean(right),
            difference=success_difference_by(right, best_right, subjects),
            cost_ratio=cost_per_success_ratio_by(
                (costs, right),
                ([self._cost(best, q) for q in questions], best_right),
                subjects,
            ),
            lift=success_difference_by(right, shuffled, subjects),
            fee_share=sum(fees) / sum(costs),
        )


def _merit(row: Row) -> tuple[bool, float]:
    """Cheapest among those that seem good enough. If none is, the most successful."""
    ratio = row.cost_ratio.value if row.cost_ratio else float("inf")
    fine = row.difference.value >= -MARGIN and ratio < 1
    return fine, -ratio if fine else row.difference.value


def _about(answers: Answers) -> Asked:
    found = list(answers.found.values())
    times = sorted(a.ms for a in found)
    readings = [a.reading for a in found]
    return Asked(
        name=answers.asked,
        version=answers.model or "",
        typical_ms=median(times),
        slow_ms=times[len(times) * 19 // 20],
        cost=sum(r.cost_nanos or 0 for r in readings) / NANOS,
        declined=sum(r.kind is None or r.difficulty is None for r in readings),
        kinds=Counter(r.kind or "declined" for r in readings),
    )


def compare(recorded: Recorded, everyone: Sequence[Answers]) -> Comparison:
    needed = {q.id for q in (*recorded.fit, *recorded.test)}
    whole = [a for a in everyone if needed <= a.found.keys()]
    trial = Trial(recorded)
    ways = [by_answers(a) for a in whole]
    trials = {w.name: trial.score(w, recorded.fit, hide=True) for w in ways}
    all_ways = [*ways, LENGTH, ONE_MODEL, TABLE, PERFECT, RANDOM]
    return Comparison(
        fit_questions=len(recorded.fit),
        questions=len(recorded.test),
        subjects=len({subject(q.task) for q in recorded.test}),
        asked=tuple(_about(a) for a in whole),
        unfinished={a.asked: len(a.found) for a in everyone if a not in whole},
        picked=max(trials, key=lambda name: _merit(trials[name]), default=None),
        hidden=tuple(trial.score(w, recorded.test, hide=True) for w in all_ways),
        known=tuple(trial.score(w, recorded.test, hide=False) for w in all_ways),
    )
