"""Every model lined up for one kind of request, and remembered.

Judging all models again for each request is slow, and almost nothing changes between two requests.
What a request adds is its length, the price of that, and what the workspace has left to spend. So
the judging is done once for each kind of request, and only the prices are worked out every time.

Length matters only where it crosses a limit: a context window, or a step in a price. Between two
such limits, every length gives the same line-up.
"""

from bisect import bisect_left
from collections import Counter
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from datetime import date
from functools import cached_property, lru_cache
from typing import Any

from .catalog import GENERAL, Catalog
from .effort import LONG_THINKING, ROOM_TO_THINK, likely_output
from .gates import MARGIN, Needs, Reason, Rules, State, customer_refuses, how_far_back, reasons
from .money import token_cost_ceiling
from .ranking import Candidate, EffortRanker
from .shortlist import Place, Shortlist, in_order
from .value import Field, Setting, make_field

KINDS_KEPT = 256
"""How many kinds of request to remember. Each takes about a tenth of a megabyte."""
LINEUPS_KEPT = 1024
OVER_CAP = "over_the_spending_limit"


@dataclass(frozen=True)
class Kind:
    """What decides the line-up, besides which models are resting or too dear just now."""

    task: str | None
    needs: Needs
    """With a length that stands for all lengths between two limits."""
    media: frozenset[str]
    """As `Turns.needs`, which tells a document from a file."""
    effort: str | None
    limit: int | None
    """The caller's output limit, if it is short enough to matter."""
    rules: Rules
    today: date


@dataclass(frozen=True)
class Lineup:
    found: Shortlist
    fields: Callable[[Setting], Field]
    _price: Callable[[Candidate], tuple[int, int, int]]
    _prices: dict[Candidate, tuple[int, int, int]] = field(default_factory=dict)

    @cached_property
    def places(self) -> Mapping[Candidate, Place]:
        return {p.who: p for p in self.found.order}

    @cached_property
    def possible(self) -> int:
        return len({who.model for who in self.places})

    @cached_property
    def ruled_out(self) -> dict[str, int]:
        """How many models each reason ruled out. A model can have several."""
        found = self.found.out.values()
        names = (r.name for rs in found for r in rs if r.strength == "never")
        return dict(sorted(Counter(names).items()))

    def cost(self, who: Candidate, input_tokens: int, *, cached: bool = False) -> int:
        """What a request of this kind likely costs, in nanos."""
        if who not in self._prices:
            self._prices[who] = self._price(who)
        fresh, again, answer = self._prices[who]
        return token_cost_ceiling(input_tokens, again if cached else fresh) + answer


class Lineups:
    def __init__(self, catalog: Catalog, ranker: EffortRanker) -> None:
        self._catalog = catalog
        self._ranker = ranker
        self._cards = {c["model_id"]: c for c in catalog.cards}
        self._judged = lru_cache(KINDS_KEPT)(self._judge)
        self._made = lru_cache(LINEUPS_KEPT)(self._make)
        self._limits = lru_cache(KINDS_KEPT)(self._find_limits)

    def get(
        self,
        kind: Kind,
        input_tokens: int,
        resting: frozenset[str] = frozenset(),
        too_dear: frozenset[str] = frozenset(),
    ) -> Lineup:
        """`kind.needs` may leave out the length, which is given apart."""
        limits = self._limits(kind.needs.output_tokens)
        at = bisect_left(limits, input_tokens)
        stands_for = limits[at] if at < len(limits) else limits[-1] + 1
        kind = replace(kind, needs=replace(kind.needs, input_tokens=stands_for))
        return self._made(kind, resting.intersection(self._cards), too_dear)

    def forbidden(self, model: str, rules: Rules) -> list[str]:
        """Which of the customer's own rules a model breaks."""
        refused = customer_refuses(model, rules)
        closed = rules.open_weights_only and not self._cards[model]["open_weight"]
        return [*([refused] if refused else []), *(["not_open_weights"] if closed else [])]

    def _find_limits(self, output_tokens: int) -> list[int]:
        """The lengths past which something changes."""
        windows = (c["limits"]["context_window"] for c in self._cards.values())
        found = {int(w * MARGIN) - output_tokens for w in windows if w is not None}
        for model in self._catalog.models.values():
            found |= {p.above_tokens for p in model.prices}
        for card in self._cards.values():
            longer = card["price_usd_per_million"]["long_prompt"]
            found |= {int(p["above_tokens"]) - 1 for p in longer}
        return sorted(found) or [0]

    def _cannot(self, model: str, kind: Kind, *, too_dear: bool) -> tuple[Reason, ...]:
        """What the gates cannot tell from a scorecard: the form of a file, and the exact hold."""
        missing = sorted(kind.media - self._catalog.models[model].reads)
        why = [*(f"cannot_read_{m}" for m in missing), *([OVER_CAP] if too_dear else [])]
        if why:
            why += self.forbidden(model, kind.rules)
        return tuple(Reason(w, "never") for w in why)

    def _against(
        self, model: str, kind: Kind, resting: frozenset[str], *, too_dear: bool
    ) -> tuple[Reason, ...]:
        if cannot := self._cannot(model, kind, too_dear=too_dear):
            return cannot
        state = State(kind.today, resting, self._catalog.replaced)
        return tuple(reasons(self._cards[model], kind.needs, kind.rules, state))

    def _judge(self, kind: Kind) -> dict[str, tuple[Reason, ...]]:
        """The reasons against each model, with none resting and enough to spend."""
        return {m: self._against(m, kind, frozenset(), too_dear=False) for m in self._cards}

    def _make(self, kind: Kind, resting: frozenset[str], too_dear: frozenset[str]) -> Lineup:
        # The reasons do not depend on the work, so all kinds of work share them.
        judged = self._judged(replace(kind, task=None, effort=None, limit=None))
        if changed := resting | too_dear:
            judged = judged | {
                m: self._against(m, kind, resting, too_dear=m in too_dear) for m in changed
            }
        task = self._catalog.tasks.get(kind.task or "", GENERAL)
        out: dict[str, tuple[Reason, ...]] = {}
        places: list[Place] = []
        for model, against in judged.items():
            if how_far_back(against) is None:
                out[model] = against
                continue
            if model in self._catalog.quiet and model not in kind.rules.models:
                continue  # A repeat of another model: chosen only by those who listed it.
            for who in self._ranker.candidates(model):
                places.append(Place(who, self._ranker.estimate(who, task), against, None))
        order = in_order(places)
        if kind.effort is not None:
            order = self._at(kind.effort, order, kind)
        elif kind.limit is not None and kind.limit < ROOM_TO_THINK:
            order = _quick(order)
        return Lineup(
            Shortlist(order, out),
            lru_cache(None)(lambda setting: make_field(order, setting)),
            lambda who: self._price(who, kind),
        )

    def _at(self, effort: str, order: tuple[Place, ...], kind: Kind) -> tuple[Place, ...]:
        """Every model at the effort the caller asked for, if any of them accepts it."""
        task = self._catalog.tasks.get(kind.task or "", GENERAL)
        models = {p.who.model: p for p in order}
        takes = [m for m in models if effort in self._catalog.models[m].efforts]
        wanted = [Candidate(m, effort) for m in takes or models]
        return in_order(
            replace(models[who.model], who=who, estimate=self._ranker.estimate(who, task))
            for who in wanted
        )

    def _price(self, who: Candidate, kind: Kind) -> tuple[int, int, int]:
        """Per million tokens read, the same once cached, and for the whole answer."""
        thinks = self._cards[who.model]["supports"]["reasoning"] is True
        answer = likely_output(
            kind.needs.output_tokens, who.effort, thinks=thinks, limit=kind.limit
        )
        price = self._catalog.models[who.model].price_at(kind.needs.input_tokens)
        return price.input, price.cache_read, token_cost_ceiling(answer, price.output)


def _quick(order: tuple[Place, ...]) -> tuple[Place, ...]:
    """Without the efforts that could think the whole answer away, where a model has others."""
    # A maker's own default has no name, and may be a long one.
    long: set[Any] = {None, *LONG_THINKING}
    quick = {p.who.model for p in order if p.who.effort not in long}
    return tuple(p for p in order if p.who.effort not in long or p.who.model not in quick)
