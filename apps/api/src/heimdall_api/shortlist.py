"""Every model for one piece of work, in order, with the reason for its place.

There is always an answer while the customer's rules allow any model at all.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any

from .effort import likely_output
from .gates import Needs, Reason, Rules, State, how_far_back, most_it_could_cost, reasons
from .ranking import Candidate, Estimate, Ranker, Task


@dataclass(frozen=True)
class Place:
    who: Candidate
    estimate: Estimate
    against: tuple[Reason, ...]
    likely_usd: float | None
    """For one such request at this effort, at the dearest price that could apply."""


@dataclass(frozen=True)
class Shortlist:
    order: tuple[Place, ...]
    out: Mapping[str, tuple[Reason, ...]]
    """Models that may not be used, and every reason why."""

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
    limit: int | None = None,
) -> Shortlist:
    """`limit` is the most output the caller allows, thinking included."""
    places: list[tuple[int, Place]] = []
    out: dict[str, tuple[Reason, ...]] = {}
    for card in cards:
        found = tuple(reasons(card, needs, rules, state))
        back = how_far_back(found)
        if back is None:
            out[card["model_id"]] = found
            continue
        thinks = card["supports"].get("reasoning") is True
        for who in ranker.candidates(card["model_id"]):
            output = likely_output(needs.output_tokens, who.effort, thinks=thinks, limit=limit)
            cost = most_it_could_cost(card, replace(needs, output_tokens=output))
            places.append((back, Place(who, ranker.estimate(who, task), found, cost)))
    # The name comes last, so that a tie always falls the same way.
    places.sort(key=lambda p: (p[0], -p[1].estimate.cautious, str(p[1].who)))
    return Shortlist(tuple(p for _, p in places), out)
