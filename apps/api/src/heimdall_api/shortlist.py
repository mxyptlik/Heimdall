"""Every model for one piece of work, in order, with the reason for its place.

There is always an answer while the customer's rules allow any model at all.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from .gates import Needs, Reason, Rules, State, how_far_back, most_it_could_cost, reasons
from .ranking import Candidate, Estimate, Ranker, Task

CLOSE = 0.5
"""How far below the best a model may be and still count as good at the task. A setting, not yet
tuned: it needs recorded work."""


@dataclass(frozen=True)
class Place:
    who: Candidate
    estimate: Estimate
    against: tuple[Reason, ...]
    most_usd: float | None
    close: bool = False
    """Good enough for the best-value rule to choose from."""


@dataclass(frozen=True)
class Shortlist:
    order: tuple[Place, ...]
    out: Mapping[str, tuple[Reason, ...]]
    """Models that may not be used, and every reason why."""

    @property
    def close(self) -> tuple[Place, ...]:
        return tuple(p for p in self.order if p.close)

    def rules_to_blame(self) -> list[str]:
        """If nothing is left: the reasons that ruled models out, most common first."""
        counts: dict[str, int] = {}
        for found in self.out.values():
            for r in found:
                if r.strength == "never":
                    counts[r.name] = counts.get(r.name, 0) + 1
        return sorted(counts, key=lambda name: (-counts[name], name))


def shortlist(
    task: Task,
    needs: Needs,
    rules: Rules,
    state: State,
    cards: Sequence[Mapping[str, Any]],
    ranker: Ranker,
) -> Shortlist:
    places: list[tuple[int, Place]] = []
    out: dict[str, tuple[Reason, ...]] = {}
    for card in cards:
        found = tuple(reasons(card, needs, rules, state))
        back = how_far_back(found)
        if back is None:
            out[card["model_id"]] = found
            continue
        cost = most_it_could_cost(card, needs)
        for who in ranker.candidates(card["model_id"]):
            places.append((back, Place(who, ranker.estimate(who, task), found, cost)))
    # The name comes last, so that a tie always falls the same way.
    places.sort(key=lambda p: (p[0], -p[1].estimate.cautious, str(p[1].who)))
    if not places:
        return Shortlist((), out)
    front, best = places[0][0], places[0][1].estimate.cautious
    order = tuple(
        Place(
            p.who,
            p.estimate,
            p.against,
            p.most_usd,
            close=back == front and p.estimate.cautious >= best - CLOSE,
        )
        for back, p in places
    )
    return Shortlist(order, out)
