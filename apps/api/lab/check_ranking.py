"""Hide real scores, rank without them, and see how far off the ranking was.

A model's scores in one area are hidden together, so no near-copy of the answer is left behind.
"""

import random
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from math import sqrt
from statistics import mean

from heimdall_api.ranking import MIN_MODELS, Candidate, Ranker, Score, Task

FOLDS = 10


@dataclass(frozen=True)
class Report:
    hidden: int
    order: Mapping[str, float]
    """Share of pairs put in the right order, by method."""
    top_order: Mapping[str, float]
    """The same among the strongest fifth, or five, of each test."""
    pick: Mapping[str, float]
    """Where the first choice really stood: 1 is the best in the test, 0 the worst."""
    error: Mapping[str, float]
    """Typical miss on the common scale, by the evidence that was left."""

    def render(self) -> str:
        lines = [f"{self.hidden} results hidden (one model in one area), a tenth at a time.", ""]
        lines += ["| Method | Pairs in order | Among the strongest | Standing of first choice |"]
        lines += ["| --- | --- | --- | --- |"]
        for method, share in self.order.items():
            top, pick = self.top_order[method], self.pick[method]
            lines.append(f"| {method} | {share:.1%} | {top:.1%} | {pick:.2f} |")
        lines += ["", "Typical miss by evidence left (1 is the spread between models):"]
        return "\n".join([*lines, *(f"- {k}: {v:.2f}" for k, v in sorted(self.error.items()))])


def _pairs(guess: Sequence[float], truth: Sequence[float], only: set[int]) -> tuple[float, int]:
    right, n = 0.0, 0
    for a in only:
        for b in only:
            if a < b and truth[a] != truth[b]:
                n += 1
                same = guess[a] == guess[b]
                right += 0.5 if same else (guess[a] > guess[b]) == (truth[a] > truth[b])
    return right, n


def check(scores: Sequence[Score], family: Mapping[str, str], tasks: Sequence[Task]) -> Report:
    cells = sorted({(s.who.model, s.area) for s in scores})
    random.Random(1).shuffle(cells)  # noqa: S311
    full = Ranker(scores, family)
    places = {
        (model, mark.area): mark.place for model, marks in full._marks.items() for mark in marks
    }
    # Guess at the effort the hidden score was made with.
    tested = {(s.who.model, s.area): s.who.effort for s in sorted(scores, key=str)}
    guesses: dict[tuple[str, str], dict[str, float]] = {}
    misses: dict[str, list[float]] = defaultdict(list)
    nothing = Task("none", "", frozenset(), frozenset())
    # A task whose own tests include this area; the area itself is hidden, its relatives are not.
    by_area = {area: t for t in reversed(tasks) for area in t.tests}
    for fold in range(FOLDS):
        hide = set(cells[fold::FOLDS])
        ranker = Ranker([s for s in scores if (s.who.model, s.area) not in hide], family)
        for model, area in hide:
            who = Candidate(model, tested[model, area])
            with_task = ranker.estimate(who, by_area.get(area, nothing))
            overall = ranker.estimate(who, nothing)
            guesses[model, area] = {
                "overall strength only": overall.strength,
                "with related tests": with_task.strength,
                "cautious": with_task.cautious,
            }
            if (model, area) in places:
                misses[with_task.evidence].append(places[model, area] - with_task.strength)
    return Report(
        len(cells),
        *_marks(scores, guesses),
        {k: sqrt(mean(x * x for x in v)) for k, v in misses.items()},
    )


def _marks(
    scores: Sequence[Score], guesses: Mapping[tuple[str, str], Mapping[str, float]]
) -> tuple[dict[str, float], dict[str, float], dict[str, float]]:
    tests: dict[str, dict[tuple[str, str], float]] = defaultdict(dict)
    for s in scores:
        key = (s.who.model, s.area)
        tests[s.test][key] = max(s.value, tests[s.test].get(key, s.value))
    whole: dict[str, list[float]] = defaultdict(lambda: [0.0, 0])
    top: dict[str, list[float]] = defaultdict(list)
    pick: dict[str, list[float]] = defaultdict(list)
    for results in tests.values():
        if len(results) < MIN_MODELS:
            continue
        keys = sorted(results)
        truth = [results[k] for k in keys]
        ranked = sorted(truth)
        best = sorted(range(len(keys)), key=lambda i: -truth[i])[: max(5, len(keys) // 5)]
        for method in guesses[keys[0]]:
            guess = [guesses[k][method] for k in keys]
            right, n = _pairs(guess, truth, set(range(len(keys))))
            whole[method][0] += right
            whole[method][1] += n
            right, n = _pairs(guess, truth, set(best))
            if n:
                top[method].append(right / n)
            chosen = truth[max(range(len(keys)), key=lambda i: (guess[i], keys[i]))]
            pick[method].append(ranked.index(chosen) / (len(ranked) - 1))
    return (
        {m: v[0] / v[1] for m, v in whole.items()},
        {m: mean(v) for m, v in top.items()},
        {m: mean(v) for m, v in pick.items()},
    )
