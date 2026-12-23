"""Replay recorded results: would the router have beaten one good model?

Models and rules are chosen on one set of questions and scored on another. The router is the
gateway's own code. Nothing is sent to a provider.
"""

import json
import re
from collections import Counter, defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from statistics import fmean
from tempfile import TemporaryDirectory
from typing import Any

from heimdall_api.formats import Turns
from heimdall_api.money import NANOS
from heimdall_api.pool import Pool, load_pool
from heimdall_api.routing import AUTO, BYTES_PER_TOKEN, Ask, Router

from .embedllm import Question, Recorded
from .stats import (
    Interval,
    cost_per_success,
    cost_per_success_ratio,
    success_difference,
    success_rate,
)

MARGIN = 0.02
"""How much lower our success rate may be than the best single model's."""
OUTPUT_TOKENS = 200
USD_PER_BILLION_PARAMETERS = 0.01
"""Assumed price per million tokens, for each billion parameters. The dataset has no prices."""
SIZE_BANDS = (3, 8, 15, 40, 80)
"""Billions of parameters. The pool takes the best model from each band."""

Shares = Mapping[str, float]
"""How often each model is used for a question. The shares add up to 1."""


def billions(model: str) -> float | None:
    """The size a model gives in its name. None if it gives none, or mixes several models."""
    if re.search(r"moe|\dx\d|bx\d", model, re.IGNORECASE):
        return None
    found = re.findall(r"(?<![\d.])(\d+(?:\.\d+)?)b(?![a-z0-9])", model, re.IGNORECASE)
    return float(found[0]) if len(found) == 1 else None


def right_share(model: str, questions: Sequence[Question]) -> float:
    return sum([model in q.right for q in questions]) / len(questions)


def by_task(questions: Sequence[Question]) -> dict[str, list[Question]]:
    groups: dict[str, list[Question]] = defaultdict(list)
    for q in questions:
        groups[q.task].append(q)
    return groups


@dataclass(frozen=True)
class Plan:
    """Everything chosen from the first set of questions."""

    sizes: Mapping[str, float]
    best: str
    cheapest: str
    table: Mapping[str, str]
    """The cheapest model for each task that did nearly as well there as the best one."""
    pool_file: dict[str, Any]
    """The same knowledge in the form the gateway reads."""


def good_enough(
    ordered: Sequence[str], best: str, groups: Mapping[str, Sequence[Question]]
) -> dict[str, list[str]]:
    """For each group, the models that did nearly as well there as the best one."""
    good: dict[str, list[str]] = {}
    for group, questions in sorted(groups.items()):
        floor = right_share(best, questions) - MARGIN
        good[group] = [m for m in ordered if right_share(m, questions) >= floor]
    return good


def as_tasks(good: Mapping[str, Sequence[str]]) -> dict[str, Any]:
    return {task: [{"model": m} for m in names] for task, names in good.items()}


def plan(models: Sequence[str], fit: Sequence[Question]) -> Plan:
    known = {m: size for m in models if (size := billions(m)) is not None}
    sizes: dict[str, float] = {}
    for low, high in zip((0, *SIZE_BANDS), SIZE_BANDS, strict=False):
        band = [m for m in known if low < known[m] <= high]
        if band:
            pick = max(band, key=lambda m: (right_share(m, fit), -known[m], m))
            sizes[pick] = known[pick]
    ordered = sorted(sizes, key=lambda m: (sizes[m], m))
    best = max(ordered, key=lambda m: right_share(m, fit))  # The smaller one wins a tie.
    good = good_enough(ordered, best, by_task(fit))

    def entry(model: str) -> dict[str, Any]:
        price = f"{sizes[model] * USD_PER_BILLION_PARAMETERS:.6f}"
        return {
            "id": model,
            "input_usd_per_million": price,
            "output_usd_per_million": price,
            "context_tokens": 1_000_000,
            "max_output_tokens": 8000,
            "tools": False,
            "json_schema": False,
            "efforts": [],
        }

    return Plan(
        sizes=sizes,
        best=best,
        cheapest=ordered[0],
        table={task: names[0] for task, names in good.items()},
        pool_file={
            "version": "lab-embedllm",
            "basis": "measured",
            "safe_default": {"model": best},
            "high_risk": [{"model": best}],
            "tasks": as_tasks(good),
            "models": [entry(m) for m in ordered],
        },
    )


def as_pool(file: dict[str, Any]) -> Pool:
    with TemporaryDirectory() as folder:
        path = Path(folder) / "pool.json"
        path.write_text(json.dumps(file), encoding="utf-8")
        return load_pool(path)


def as_ask(question: Question) -> Ask:
    turns = Turns(
        first_user_text=question.id,
        assistant_turns=0,
        tool_results=0,
        tool_errors=0,
        tool_result_last=False,
        tools=0,
        json_schema=False,
    )
    return Ask(AUTO, question.task, False, question.input_bytes, OUTPUT_TOKENS, turns)


@dataclass(frozen=True)
class Score:
    name: str
    used: Shares
    success: Interval
    cost: float
    """Dollars for each question, at the assumed prices."""
    cost_per_success: Interval | None
    difference: Interval
    """Success rate minus the best single model's."""
    cost_ratio: Interval | None
    """Cost per success as a share of the best single model's."""

    @property
    def beats_best(self) -> bool:
        """Surely cheaper per success, and surely not more than the margin worse."""
        cheaper = self.cost_ratio is not None and self.cost_ratio.high < 1
        return cheaper and self.difference.low >= -MARGIN


@dataclass(frozen=True)
class Report:
    plan: Plan
    questions: int
    fit_questions: int
    tasks: int
    scores: tuple[Score, ...]
    perfect: Score
    """The cheapest model that was right each time. Nobody can know this beforehand."""


def replay(recorded: Recorded) -> Report:
    chosen = plan(recorded.models, recorded.fit)
    pool = as_pool(chosen.pool_file)
    router = Router(pool)
    test = recorded.test

    def cost(model: str, q: Question) -> float:
        tokens = q.input_bytes // BYTES_PER_TOKEN
        return pool.models[model].expected(tokens, OUTPUT_TOKENS, cached=False) / NANOS

    def outcome(pick: Callable[[Question], Shares]) -> tuple[list[float], list[float], Shares]:
        """Costs, successes and use. Shares give the exact average, so nothing is random."""
        costs: list[float] = []
        right: list[float] = []
        used: dict[str, float] = defaultdict(float)
        for q in test:
            shares = pick(q)
            costs.append(sum(share * cost(m, q) for m, share in shares.items()))
            right.append(sum(share for m, share in shares.items() if m in q.right))
            for m, share in shares.items():
                used[m] += share / len(test)
        return costs, right, used

    routed = {q.id: router.decide(as_ask(q), None).choice.model for q in test}
    mix = {m: n / len(test) for m, n in Counter(routed.values()).items()}
    ordered = list(chosen.sizes)
    baseline = outcome(lambda q: {chosen.best: 1})

    def score(name: str, pick: Callable[[Question], Shares]) -> Score:
        costs, right, used = outcome(pick)
        return Score(
            name=name,
            used=used,
            success=success_rate(right),
            cost=fmean(costs),
            cost_per_success=cost_per_success(costs, right),
            difference=success_difference(right, baseline[1]),
            cost_ratio=cost_per_success_ratio((costs, right), baseline[:2]),
        )

    return Report(
        plan=chosen,
        questions=len(test),
        fit_questions=len(recorded.fit),
        tasks=len({q.task for q in test}),
        scores=(
            score("Heimdall router", lambda q: {routed[q.id]: 1}),
            score("Best single model", lambda q: {chosen.best: 1}),
            score("Cheapest model", lambda q: {chosen.cheapest: 1}),
            score("Task table", lambda q: {chosen.table.get(q.task, chosen.best): 1}),
            score("Router choices, shuffled", lambda q: mix),
        ),
        perfect=score(
            "Perfect choice",
            lambda q: {next((m for m in ordered if m in q.right), chosen.cheapest): 1},
        ),
    )
