"""95% intervals for comparing ways of choosing a model on the same questions."""

from collections.abc import Sequence
from dataclasses import dataclass
from math import exp, log, sqrt
from statistics import fmean, stdev

Z = 1.959964


@dataclass(frozen=True)
class Interval:
    value: float
    low: float
    high: float


def success_rate(right: Sequence[float]) -> Interval:
    """Wilson's interval, which stays sensible for small samples and rates near 0 or 1."""
    n, rate = len(right), fmean(right)
    middle = (rate + Z * Z / (2 * n)) / (1 + Z * Z / n)
    spread = Z * sqrt(rate * (1 - rate) / n + Z * Z / (4 * n * n)) / (1 + Z * Z / n)
    return Interval(rate, max(0.0, middle - spread), min(1.0, middle + spread))


def success_difference(ours: Sequence[float], theirs: Sequence[float]) -> Interval:
    """How much more often we succeed than they do, question by question.

    Bonett and Price's interval: one imagined win and one imagined loss are added, so a handful
    of questions with no disagreement cannot look like proof.
    """
    gaps = [a - b for a, b in zip(ours, theirs, strict=True)]
    n = len(gaps) + 2
    middle = sum(gaps) / n
    spread = Z * sqrt(((sum(g * g for g in gaps) + 2) / n - middle**2) / n)
    return Interval(fmean(gaps), max(-1.0, middle - spread), min(1.0, middle + spread))


def _pull(costs: Sequence[float], right: Sequence[float]) -> list[float]:
    """How far each question moves the logarithm of cost per success."""
    cost, rate = fmean(costs), fmean(right)
    return [c / cost - r / rate for c, r in zip(costs, right, strict=True)]


def _ratio(value: float, pulls: Sequence[float]) -> Interval:
    spread = Z * stdev(pulls) / sqrt(len(pulls))
    return Interval(value, exp(log(value) - spread), exp(log(value) + spread))


def cost_per_success(costs: Sequence[float], right: Sequence[float]) -> Interval | None:
    """Total cost over total successes. None when nothing succeeded."""
    if not any(right):
        return None
    return _ratio(sum(costs) / sum(right), _pull(costs, right))


def cost_per_success_ratio(
    ours: tuple[Sequence[float], Sequence[float]], theirs: tuple[Sequence[float], Sequence[float]]
) -> Interval | None:
    """Our cost per success as a share of theirs, from (costs, right) pairs. Below 1 is cheaper."""
    if not any(ours[1]) or not any(theirs[1]):
        return None
    value = sum(ours[0]) / sum(ours[1]) / (sum(theirs[0]) / sum(theirs[1]))
    pulls = [a - b for a, b in zip(_pull(*ours), _pull(*theirs), strict=True)]
    return _ratio(value, pulls)
