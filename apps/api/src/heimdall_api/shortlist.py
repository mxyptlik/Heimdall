"""Every model for one piece of work, in order, with the reason for its place.

There is always an answer while the customer's rules allow any model at all.
"""

from collections.abc import Iterable, Mapping, Sequence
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
    """For one such request at this effort, at the dearest price that could apply. None if that is
    not known, or was not asked."""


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
    places: list[Place] = []
    out: dict[str, tuple[Reason, ...]] = {}
    for card in cards:
        found = tuple(reasons(card, needs, rules, state))
        if how_far_back(found) is None:
            out[card["model_id"]] = found
            continue
        thinks = card["supports"].get("reasoning") is True
        for who in ranker.candidates(card["model_id"]):
            output = likely_output(needs.output_tokens, who.effort, thinks=thinks, limit=limit)
            cost = most_it_could_cost(card, replace(needs, output_tokens=output))
            places.append(Place(who, ranker.estimate(who, task), found, cost))
    return Shortlist(in_order(places), out)


def in_order(places: Iterable[Place]) -> tuple[Place, ...]:
    """Those without an objection first, and the strongest first among them."""

    def key(p: Place) -> tuple[object, ...]:
        # The name comes last, so that a tie always falls the same way.
        return (how_far_back(p.against), -p.estimate.cautious, str(p.who))

    return tuple(sorted(places, key=key))
