"""Checkpoint A, the free half: is there anything to gain from choosing a model for each task?

Each public test is hidden in turn. Every way of choosing then picks from what is left, and the
hidden scores show how good its pick really was. That is harsh, because in use Heimdall does see
them. Hiding nothing is too kind: the same scores then choose and judge. The truth is between.
Costs are list prices for one ordinary request, because tests do not say what they cost to run.
"""

import random
from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from statistics import mean, median, pstdev
from typing import Literal

from heimdall_api.catalog import Catalog
from heimdall_api.effort import likely_output
from heimdall_api.ranking import Candidate, Ranker, Score, Task
from heimdall_api.shortlist import Place, Shortlist
from heimdall_api.value import Setting, pick

FEWEST_MODELS = 20
"""Tests with fewer usable models say little about who is best."""
INPUT_TOKENS = 8000
ANSWER_TOKENS = 1000
RESAMPLES = 2000
NOTHING = Task("general", "", frozenset(), frozenset())

STRONG = "One strong model"
CHEAP = "One good-value model"
OURS = "Heimdall, balanced"
OURS_BEST = "Heimdall, best"
OURS_SAVE = "Heimdall, save"
PERFECT = "Perfect chooser"
SAVER = "Perfect saver"
Hide = Literal["test", "source", "nothing"]
"""`source` hides every test by the same people, who may share one taste."""
WAYS = (STRONG, CHEAP, OURS_BEST, OURS, OURS_SAVE, PERFECT, SAVER)


@dataclass(frozen=True)
class Choice:
    who: Candidate
    behind: float
    """How far under the best of the test. 1 is the usual spread between models."""
    cost: float


@dataclass(frozen=True)
class Gain:
    tests: Mapping[str, Mapping[str, Choice]]
    """By test, then by way of choosing."""

    def _range(self, way: str, of: Callable[[Mapping[str, Choice]], float]) -> tuple[float, float]:
        rows, rng = [of(c) for c in self.tests.values()], random.Random(1)  # noqa: S311
        means = sorted(mean(rng.choices(rows, k=len(rows))) for _ in range(RESAMPLES))
        return means[RESAMPLES // 40], means[-RESAMPLES // 40]

    def render(self) -> str:
        lines = [
            f"{len(self.tests)} public tests with at least {FEWEST_MODELS} usable models.",
            "",
            "| Way of choosing | Behind the best | Against one strong model (95% range)"
            " | Cost, middle test | Different models |",
            "| --- | --- | --- | --- | --- |",
        ]
        for way in WAYS:
            rows = [c[way] for c in self.tests.values()]
            better = [c[STRONG].behind - c[way].behind for c in self.tests.values()]
            low, high = self._range(way, lambda c, w=way: c[STRONG].behind - c[w].behind)  # type: ignore[misc]
            cost = median(c[way].cost / c[STRONG].cost for c in self.tests.values())
            lines.append(
                f"| {way} | {mean(r.behind for r in rows):.2f}"
                f" | {mean(better):+.2f} ({low:+.2f} to {high:+.2f})"
                f" | {cost:.0%} | {len({r.who.model for r in rows})} |"
            )
        return "\n".join(lines)


def _cost(catalog: Catalog, thinks: Mapping[str, bool], who: Candidate) -> float:
    output = likely_output(ANSWER_TOKENS, who.effort, thinks=thinks[who.model], limit=None)
    return float(catalog.models[who.model].expected(INPUT_TOKENS, output, cached=False))


def gain(
    scores: Sequence[Score],
    family: Mapping[str, str],
    catalog: Catalog,
    hide: Hide = "test",
) -> Gain:
    thinks = {c["model_id"]: c["supports"]["reasoning"] is True for c in catalog.cards}
    by_test: dict[str, dict[Candidate, float]] = defaultdict(dict)
    area = {s.test: s.area for s in scores}
    for s in scores:
        if s.who.model in catalog.models:
            by_test[s.test][s.who] = max(s.value, by_test[s.test].get(s.who, s.value))
    task_of = {a: t for t in reversed(list(catalog.tasks.values())) for a in t.tests}
    found = {}
    for test, results in sorted(by_test.items()):
        task = task_of.get(area[test])
        if task is None or len({w.model for w in results}) < FEWEST_MODELS:
            continue
        source = test.split("|")[1]

        def seen(s: Score, test: str = test, source: str = source) -> bool:
            if hide == "nothing":
                return True
            by_them = hide == "source" and s.test.split("|")[1] == source
            return s.area != area[test] and not by_them

        ranker = Ranker([s for s in scores if seen(s)], family)
        costs = {w: _cost(catalog, thinks, w) for w in results}

        def choose(
            task: Task,
            setting: Setting,
            ranker: Ranker = ranker,
            costs: Mapping[Candidate, float] = costs,
        ) -> Candidate:
            places = [Place(w, ranker.estimate(w, task), (), costs[w]) for w in costs]
            chosen = pick(Shortlist(tuple(places), {}), setting, lambda p: p.likely_usd)
            assert chosen is not None  # noqa: S101 - there is always a model in a test
            return chosen.place.who

        strong = choose(NOTHING, "best")
        picks = {
            STRONG: strong,
            CHEAP: choose(NOTHING, "balanced"),
            OURS_BEST: choose(task, "best"),
            OURS: choose(task, "balanced"),
            OURS_SAVE: choose(task, "save"),
            PERFECT: min(results, key=lambda w: (-results[w], costs[w], str(w))),
            SAVER: min(
                (w for w in results if results[w] >= results[strong]),
                key=lambda w: (costs[w], str(w)),
            ),
        }
        spread, best = pstdev(results.values()), max(results.values())
        found[test] = {
            way: Choice(w, (best - results[w]) / spread, costs[w]) for way, w in picks.items()
        }
    return Gain(found)
