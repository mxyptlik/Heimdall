"""Best value: drop weak models, keep the ones close to the best, take the cheapest."""

from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from typing import Literal

from .effort import step
from .gates import how_far_back
from .shortlist import Place, Shortlist

Setting = Literal["best", "balanced", "save"]
DEFAULT: Setting = "balanced"
PASS_MARK = 1.0
"""The least cautious strength that counts as good. A starting guess, not yet tuned."""
CLOSENESS: dict[Setting, float] = {"best": 0.0, "balanced": 0.5, "save": 1.0}
"""How far below the best a model may be. Starting guesses, not yet tuned."""
MOST_BACKUPS = 3
MOST_PRIVATE_BACKUPS = 10
"""For customers who refuse training: which models have such a host is only found by asking."""


@dataclass(frozen=True)
class Pick:
    place: Place
    reason: Literal["strongest", "best_value", "strongest_below_pass_mark"]
    backups: tuple[Place, ...]
    """Other models to try, best first. Never the same model at another effort."""
    passed: int
    """How many models reached the pass mark in the group chosen from. 0 if none did."""
    close: int
    """How many of those were close enough to the best to be compared on cost."""


def pick(
    found: Shortlist,
    setting: Setting,
    likely_cost: Callable[[Place], float | None],
    backups: int = MOST_BACKUPS,
) -> Pick | None:
    """None only when the shortlist is empty."""
    if not found.order:
        return None

    def cheapest_first(p: Place) -> tuple[object, ...]:
        # Less thinking breaks a tie on cost: it uses fewer tokens.
        cost = likely_cost(p)
        effort = step(p.who.effort)
        name = (p.who.model, p.who.effort or "")
        return (cost is None, cost or 0.0, effort, -p.estimate.cautious, name)

    def strongest_first(p: Place) -> tuple[object, ...]:
        return (-p.estimate.cautious, len(p.against), *cheapest_first(p))

    failing = [p for p in found.order if how_far_back(p.against) == 2]
    usable = [p for p in found.order if how_far_back(p.against) != 2]
    passers = _passers(usable or failing)
    close = _close(passers, CLOSENESS[setting])
    first, *others = _one_per_model(
        [
            *sorted(close, key=cheapest_first),
            *sorted(passers, key=strongest_first),
            *sorted(usable, key=strongest_first),
            *sorted(failing, key=strongest_first),
        ]
    )
    reason: Literal["strongest", "best_value", "strongest_below_pass_mark"]
    if not passers:
        reason = "strongest_below_pass_mark"
    else:
        reason = "strongest" if setting == "best" else "best_value"
    return Pick(first, reason, tuple(others[:backups]), _models(passers), _models(close))


def _passers(places: Sequence[Place]) -> list[Place]:
    """The good ones without an objection. If there are none, the good ones that have one."""
    good = [p for p in places if p.estimate.cautious >= PASS_MARK]
    return [p for p in good if how_far_back(p.against) == 0] or good


def _close(passers: Sequence[Place], closeness: float) -> list[Place]:
    best = max((p.estimate.cautious for p in passers), default=0.0)
    return [p for p in passers if p.estimate.cautious >= best - closeness]


def _one_per_model(places: Iterable[Place]) -> list[Place]:
    first: dict[str, Place] = {}
    for p in places:
        first.setdefault(p.who.model.split(":")[0], p)  # Sold two ways, it fails twice.
    return list(first.values())


def _models(places: Iterable[Place]) -> int:
    return len({p.who.model for p in places})
