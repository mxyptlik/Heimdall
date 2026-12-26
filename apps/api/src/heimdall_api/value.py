"""Best value: drop weak models, keep the ones close to the best, take the cheapest."""

from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from itertools import groupby
from math import inf
from typing import Literal

from .effort import step
from .gates import UNPROVEN, how_far_back
from .shortlist import Place, Shortlist

Setting = Literal["best", "balanced", "save"]
Reason = Literal["strongest", "best_value", "strongest_below_pass_mark"]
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
    reason: Reason
    backups: tuple[Place, ...]
    """Other models to try, best first. Never the same model at another effort."""
    passed: int
    """How many models reached the pass mark in the group chosen from. 0 if none did."""
    close: int
    """How many of those were close enough to the best to be compared on cost."""


@dataclass(frozen=True)
class Field:
    """A shortlist made ready to pick from. Only the costs are still missing."""

    close: tuple[Place, ...]
    """The good ones near enough to the best to be compared on cost."""
    others: tuple[tuple[Place, ...], ...]
    """Everything, strongest first, in groups that only cost can tell apart."""
    reason: Reason
    passed: int
    near: int


def make_field(order: Sequence[Place], setting: Setting) -> Field:
    failing = [p for p in order if how_far_back(p.against) == 2]
    usable = [p for p in order if how_far_back(p.against) != 2]
    passers = _passers(_without_outrated_newcomers(usable or failing))
    close = _close(passers, CLOSENESS[setting])
    reason: Reason
    if not passers:
        reason = "strongest_below_pass_mark"
    else:
        reason = "strongest" if setting == "best" else "best_value"
    groups = [g for stage in (passers, usable, failing) for g in _strongest_first(stage)]
    return Field(
        tuple(sorted(close, key=_same_cost)),
        tuple(groups),
        reason,
        _models(passers),
        _models(close),
    )


def pick(
    found: Shortlist,
    setting: Setting,
    likely_cost: Callable[[Place], float | None],
    backups: int = MOST_BACKUPS,
) -> Pick | None:
    """None only when the shortlist is empty."""
    return pick_from(make_field(found.order, setting), likely_cost, backups)


def pick_from(
    field: Field, likely_cost: Callable[[Place], float | None], backups: int = MOST_BACKUPS
) -> Pick | None:
    """None only when there is nothing to pick from."""

    def cost(p: Place) -> float:
        known = likely_cost(p)
        return inf if known is None else known

    first: dict[str, Place] = {}
    for group in (field.close, *field.others):
        # Sorting keeps the order of those that cost the same.
        for p in sorted(group, key=cost) if len(group) > 1 else group:
            first.setdefault(p.who.model.split(":")[0], p)  # Sold two ways, it fails twice.
        if len(first) > backups:
            break
    if not first:
        return None
    best, *others = first.values()
    return Pick(best, field.reason, tuple(others[:backups]), field.passed, field.near)


def _same_cost(p: Place) -> tuple[object, ...]:
    """Less thinking breaks a tie on cost: it uses fewer tokens."""
    return (step(p.who.effort), -p.estimate.cautious, p.who.model, p.who.effort or "")


def _strongest_first(places: Sequence[Place]) -> list[tuple[Place, ...]]:
    def strength(p: Place) -> tuple[float, int]:
        return (-p.estimate.cautious, len(p.against))

    ordered = sorted(sorted(places, key=_same_cost), key=strength)
    return [tuple(group) for _, group in groupby(ordered, key=strength)]


def _passers(places: Sequence[Place]) -> list[Place]:
    """The good ones without an objection. If there are none, the good ones that have one."""
    good = [p for p in places if p.estimate.cautious >= PASS_MARK]
    return [p for p in good if how_far_back(p.against) == 0] or good


def _close(passers: Sequence[Place], closeness: float) -> list[Place]:
    best = max((p.estimate.cautious for p in passers), default=0.0)
    return [p for p in passers if p.estimate.cautious >= best - closeness]


def _without_outrated_newcomers(places: Sequence[Place]) -> list[Place]:
    """An untested model competes on cost only if it is rated above every good tested one,
    those with an objection too."""
    untested = [p for p in places if any(r.name == UNPROVEN for r in p.against)]
    bar = max(
        (p.estimate.cautious for p in places if p not in untested),
        default=-inf,
    )
    return [p for p in places if p not in untested or bar < PASS_MARK or p.estimate.cautious > bar]


def _models(places: Iterable[Place]) -> int:
    return len({p.who.model for p in places})
