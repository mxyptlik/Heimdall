"""95% intervals for comparing ways of choosing a model on the same questions."""

from collections import defaultdict
from collections.abc import Hashable, Sequence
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


# Questions about one subject tend to go well or badly together, so many of them are weaker
# evidence than their number suggests. These count each subject as one piece of evidence.


def _clustered_spread(pulls: Sequence[float], groups: Sequence[Hashable]) -> float:
    totals: dict[Hashable, float] = defaultdict(float)
    sizes: dict[Hashable, int] = defaultdict(int)
    for pull, group in zip(pulls, groups, strict=True):
        totals[group] += pull
        sizes[group] += 1
    if len(totals) < 2:
        raise ValueError("one subject cannot show how much subjects differ")
    # A few large subjects count for less than many equal ones. Student's t covers the rest.
    freedom = len(pulls) ** 2 / sum(n * n for n in sizes.values()) - 1
    t = Z + (Z**3 + Z) / (4 * freedom) + (5 * Z**5 + 16 * Z**3 + 3 * Z) / (96 * freedom**2)
    scale = len(totals) / (len(totals) - 1)
    return t * sqrt(scale * sum(total**2 for total in totals.values())) / len(pulls)


def success_difference_by(
    ours: Sequence[float], theirs: Sequence[float], groups: Sequence[Hashable]
) -> Interval:
    """Never narrower than if every question were separate evidence."""
    plain = success_difference(ours, theirs)
    spread = _clustered_spread(
        [a - b - plain.value for a, b in zip(ours, theirs, strict=True)], groups
    )
    return Interval(
        plain.value,
        max(-1.0, min(plain.low, plain.value - spread)),
        min(1.0, max(plain.high, plain.value + spread)),
    )


def cost_per_success_ratio_by(
    ours: tuple[Sequence[float], Sequence[float]],
    theirs: tuple[Sequence[float], Sequence[float]],
    groups: Sequence[Hashable],
) -> Interval | None:
    plain = cost_per_success_ratio(ours, theirs)
    if plain is None:
        return None
    pulls = [a - b for a, b in zip(_pull(*ours), _pull(*theirs), strict=True)]
    spread = _clustered_spread(pulls, groups)
    return Interval(
        plain.value,
        min(plain.low, exp(log(plain.value) - spread)),
        max(plain.high, exp(log(plain.value) + spread)),
    )
