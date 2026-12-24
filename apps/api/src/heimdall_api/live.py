"""Choose a model for a live request from the published evidence, and record why.

1. A named model is used as named, unless the customer's own rules forbid it.
2. A conversation stays on its model. It moves when that model is failing, or clearly too weak for
   a new task or risk. It moves to save money only once the task was seen twice, or its cache has
   expired, so that one odd reading cannot make it hop. It is never moved between a tool call and
   its result, unless its model may not or cannot take the request at all.
3. Otherwise the best-value rule picks from every model the customer allows.

There is always a choice while the customer's rules, and the request itself, allow any model.
"""

import time
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime
from typing import Any

from .catalog import GENERAL, Catalog
from .effort import LONG_THINKING, ROOM_TO_THINK, likely_output
from .errors import ApiError
from .gates import Needs, Reason, Rules, State, customer_refuses, how_far_back
from .money import nanos_to_usd
from .pool import Choice
from .preferences import Preferences
from .ranking import Candidate, EffortRanker, Task
from .routing import (
    AUTO,
    CACHE_LIFETIME_S,
    COOLDOWN_S,
    EXPECTED_OUTPUT_TOKENS,
    Ask,
    Decision,
    Pin,
    SessionState,
)
from .shortlist import Place, Shortlist, shortlist
from .value import CLOSENESS, MOST_BACKUPS, MOST_PRIVATE_BACKUPS, Pick, Setting, pick

AUTO_NAMES: Mapping[str, Setting | None] = {
    AUTO: None,
    "auto:best": "best",
    "auto:balanced": "balanced",
    "auto:save": "save",
}
"""What an agent can give as its model. Plain `auto` uses the setting its workspace chose."""
DEFAULT_OUTPUT_TOKENS = 32_000
"""The most a request may use when it does not say."""
ADDED_BYTES = 3072
"""Room for what is added around the request before it is sent."""
OVER_CAP = "over_the_spending_limit"
NOT_PRIVATE_S = 3600
"""How long to remember that no host of a model promises not to train on prompts."""
MARGIN_TO_MOVE = 0.5
"""How much further behind than `close` a model must be before a conversation leaves it."""
REPAY = 2
"""With a warm cache a move must cost under 1/REPAY of staying: it may have to come back."""
CUSTOMER = {"not_on_the_customers_list", "blocked_by_the_customer", "not_open_weights"}


@dataclass(frozen=True)
class _View:
    """Everything worked out for one request."""

    ask: Ask
    task: Task
    basis: str
    setting: Setting
    rules: Rules
    state: State
    found: Shortlist
    best: Pick | None
    money: int | None
    """What the workspace could spend if nothing else were running."""


class LiveRouter:
    def __init__(
        self,
        catalog: Catalog,
        clock: Callable[[], float] = time.monotonic,
        today: Callable[[], date] = lambda: datetime.now(UTC).date(),
    ) -> None:
        self._catalog = catalog
        self._cards = {c["model_id"]: c for c in catalog.cards}
        accepts = {name: model.efforts for name, model in catalog.models.items()}
        self._known = EffortRanker(catalog.ranker, accepts)
        self._clock = clock
        self._today = today
        self._resting: dict[str, float] = {}
        self._not_private: dict[str, float] = {}
        """Models that no host offered to customers who refuse training, and until when."""

    def rest(self, model: str, *, not_private: bool = False) -> None:
        """Put a model last for a while after it was unavailable.

        `not_private` means only for customers who refuse hosts that train on prompts.
        """
        if not_private:
            self._not_private[model] = self._clock() + NOT_PRIVATE_S
        else:
            self._resting[model] = self._clock() + COOLDOWN_S

    def _state(self, no_training: bool) -> State:
        now = self._clock()
        found = [*self._resting.items(), *(self._not_private.items() if no_training else ())]
        resting = frozenset(m for m, until in found if until > now)
        return State(self._today(), resting, self._catalog.replaced)

    def allowed(self, rules: Rules) -> list[str]:
        """The models this customer may name."""
        return [m for m in self._cards if not self._forbidden(m, rules)]

    def _forbidden(self, model: str, rules: Rules) -> list[str]:
        refused = customer_refuses(model, rules)
        closed = rules.open_weights_only and not self._cards[model]["open_weight"]
        return [*([refused] if refused else []), *(["not_open_weights"] if closed else [])]

    def decide(
        self,
        ask: Ask,
        pin: Pin | None,
        chosen: Preferences,
        setting: Setting | None = None,
        left_nanos: int | None = None,
        busy_nanos: int = 0,
    ) -> Decision:
        """`left_nanos` is what the workspace may still spend, if that should count, and
        `busy_nanos` what its other running requests hold for the moment."""
        if ask.model != AUTO:
            return self._named(ask, chosen.rules)
        if not ask.turns.assistant_turns or pin is None or pin.model not in self._catalog.models:
            pin = None
        said = ask.task
        if pin is not None and said is None:
            ask = replace(ask, task=pin.task)  # Nothing new was said about the work.
        view = self._look(ask, chosen.rules, setting or chosen.setting, left_nanos, busy_nanos)
        if pin is not None:
            found = self._go_on(view, pin, seen_twice=said is not None and said == pin.task)
            if said is None and pin.task is not None:
                found.record["task_from"] = "earlier"
            return found
        if view.best is None:
            raise _nothing(view)
        return self._done(view, view.best.place.who, view.best.reason, "new")

    def _look(
        self,
        ask: Ask,
        rules: Rules,
        setting: Setting,
        left_nanos: int | None,
        busy_nanos: int,
    ) -> _View:
        task = self._catalog.tasks.get(ask.task or "")
        basis = "task" if task else "unknown_task" if ask.task else "no_task_given"
        setting = "best" if ask.high_risk else setting
        state = self._state(rules.no_training)
        cannot = self._cannot(ask, rules, left_nanos)
        cards = [card for name, card in self._cards.items() if name not in cannot]
        needs = _needs(ask)
        limit = ask.output_limit
        found = shortlist(task or GENERAL, needs, rules, state, cards, self._known, limit)
        if ask.effort is not None:
            found = replace(found, order=self._at(ask.effort, found.order, task or GENERAL))
        elif limit is not None and limit < ROOM_TO_THINK:
            found = replace(found, order=_quick(found.order))
        found = replace(found, out={**found.out, **cannot})
        # The same price as on the receipt, so that the receipt explains the choice.
        backups = MOST_PRIVATE_BACKUPS if rules.no_training else MOST_BACKUPS
        best = pick(found, setting, lambda place: self._cost(place.who, ask), backups)
        money = None if left_nanos is None else left_nanos + busy_nanos
        return _View(ask, task or GENERAL, basis, setting, rules, state, found, best, money)

    def _at(self, effort: str, order: Sequence[Place], task: Task) -> tuple[Place, ...]:
        """Every model at the effort the caller asked for, if any of them accepts it."""
        models = {p.who.model: p for p in order}
        takes = [m for m in models if effort in self._catalog.models[m].efforts]
        places = [
            replace(
                models[m],
                who=Candidate(m, effort),
                estimate=self._known.estimate(Candidate(m, effort), task),
            )
            for m in takes or models
        ]
        return tuple(
            sorted(
                places,
                key=lambda p: (how_far_back(p.against), -p.estimate.cautious, p.who.model),
            )
        )

    def _cannot(
        self, ask: Ask, rules: Rules, left_nanos: int | None
    ) -> dict[str, tuple[Reason, ...]]:
        """What the gates cannot tell from a scorecard: the form of a file, and the exact hold."""
        found: dict[str, tuple[Reason, ...]] = {}
        for name, model in self._catalog.models.items():
            why = [f"cannot_read_{kind}" for kind in sorted(ask.turns.needs - model.reads)]
            if left_nanos is not None and self._most(name, ask) > left_nanos:
                why.append(OVER_CAP)
            if why:
                why += self._forbidden(name, rules)
                found[name] = tuple(Reason(w, "never") for w in why)
        return found

    def _most(self, name: str, ask: Ask) -> int:
        """What the ledger will hold for this request."""
        model = self._catalog.models[name]
        files = bool(ask.turns.needs - {"image"})
        most = model.most_tokens(ask.input_bytes + ADDED_BYTES, ask.turns.images, files=files)
        output = min(ask.output_limit or DEFAULT_OUTPUT_TOKENS, model.max_output_tokens)
        return model.worst_case(most, output, hour_cache=ask.hour_cache)

    def expected_cost(self, choice: Choice, ask: Ask) -> str:
        return nanos_to_usd(self._cost(Candidate(choice.model, choice.effort), ask))

    def _cost(self, who: Candidate, ask: Ask, *, cached: bool = False) -> int:
        thinks = self._cards[who.model]["supports"]["reasoning"] is True
        output = likely_output(
            _likely_answer(ask), who.effort, thinks=thinks, limit=ask.output_limit
        )
        return self._catalog.models[who.model].expected(ask.input_tokens, output, cached=cached)

    def _go_on(self, view: _View, pin: Pin, *, seen_twice: bool) -> Decision:
        """The next request of a conversation that already has a model."""
        efforts = self._catalog.models[pin.model].efforts
        kept = Candidate(
            pin.model, view.ask.effort or (pin.effort if pin.effort in efforts else None)
        )
        best = view.best
        if view.ask.turns.tool_result_last and self._only_waiting(view, pin.model):
            raise ApiError(
                429,
                "BUDGET_BUSY",
                "Other running requests hold the rest of the budget. Try again shortly.",
                retry_after=5,
            )
        if best is None:
            raise _nothing(view)
        if pin.model in view.found.out:
            why = next(r.name for r in view.found.out[pin.model] if r.strength == "never")
            return self._done(view, best.place.who, why, "switched")
        if view.ask.turns.tool_result_last:
            return self._done(view, kept, "tool_call_open", "locked")
        move = self._worth_moving(view, best, kept, pin, seen_twice)
        if move is None:
            return self._done(view, kept, "same_conversation", "stayed")
        to = best.place.who
        return self._done(view, to, move, "stayed" if to.model == kept.model else "switched")

    def _only_waiting(self, view: _View, model: str) -> bool:
        """Whether nothing stands in this model's way but money that is held for a moment."""
        why = {r.name for r in view.found.out.get(model, ()) if r.strength == "never"}
        return (
            why == {OVER_CAP}
            and view.money is not None
            and self._most(model, view.ask) <= view.money
        )

    def _worth_moving(
        self, view: _View, best: Pick, kept: Candidate, pin: Pin, seen_twice: bool
    ) -> str | None:
        """A reason to leave the current model, or None to stay."""
        ask, to = view.ask, best.place
        if kept.model in view.state.resting and to.who.model not in view.state.resting:
            return "unavailable"
        strength = self._known.estimate(kept, view.task).cautious
        good = strength >= to.estimate.cautious - CLOSENESS[view.setting] - MARGIN_TO_MOVE
        if ask.high_risk and not good:
            return "high_risk"
        if ask.task != pin.task and not good:
            return "task_changed"
        idle = pin.idle_seconds > CACHE_LIFETIME_S
        if ask.task is not None and (idle or seen_twice):
            # Staying is cheaper than it looks: the current model has the history cached.
            stay = self._cost(kept, ask, cached=not idle)
            if self._cost(to.who, ask) * (1 if idle else REPAY) < stay:
                return "cache_expired" if idle else "cheaper_for_this_task"
        return None

    def _named(self, ask: Ask, rules: Rules) -> Decision:
        model = self._catalog.models.get(ask.model)
        if model is None:
            raise ApiError(404, "MODEL_NOT_FOUND", "That model is not available.")
        if self._forbidden(ask.model, rules):
            message = f"This workspace does not allow {ask.model}."
            raise ApiError(403, "MODEL_NOT_ALLOWED", message)
        if missing := sorted(ask.turns.needs - model.reads):
            message = f"{ask.model} cannot read {missing[0]}s sent this way. Try 'auto'."
            raise ApiError(400, "MODEL_CANNOT_READ_THIS", message)
        record = {
            **self._basics(ask, Candidate(ask.model, ask.effort), "named_by_caller", "none"),
            "considered": [],
            "chosen_from": "named",
        }
        return Decision(Choice(ask.model, None), "named_by_caller", "none", (), record)

    def _done(self, view: _View, to: Candidate, reason: str, session: SessionState) -> Decision:
        best = view.best
        others = [] if best is None else [best.place, *best.backups]
        base = to.model.split(":")[0]
        backups = [
            Choice(p.who.model, p.who.effort) for p in others if p.who.model.split(":")[0] != base
        ]
        record = {
            **self._basics(view.ask, to, reason, session),
            "considered": self._considered(view, to, others),
            "chosen_from": view.basis,
            "setting": view.setting,
            "own_list": bool(view.rules.models),
            "counts": {
                "possible": len({p.who.model for p in view.found.order}),
                "good_enough": 0 if best is None else best.passed,
                "close": 0 if best is None else best.close,
                "ruled_out": _ruled_out(view.found),
            },
        }
        return Decision(Choice(to.model, to.effort), reason, session, tuple(backups), record)

    def _considered(self, view: _View, to: Candidate, others: list[Place]) -> list[dict[str, Any]]:
        """The choice, its backups and the strongest: enough to explain it on one screen."""
        chosen = [p for p in view.found.order if p.who == to]
        shown = {p.who: p for p in [*chosen, *others, *view.found.order[:3]]}
        return [
            {
                "model": who.model,
                "effort": who.effort,
                "strength": round(p.estimate.cautious, 2),
                "based_on": p.estimate.evidence,
                "tests": list(p.estimate.tests),
                "expected_cost": nanos_to_usd(self._cost(who, view.ask)),
                "against": [r.name for r in p.against],
            }
            for who, p in shown.items()
        ]

    def _basics(
        self, ask: Ask, to: Candidate, reason: str, session: SessionState
    ) -> dict[str, Any]:
        return {
            "model": to.model,
            "effort": to.effort,
            "reason": reason,
            "session": session,
            "expected_cost": nanos_to_usd(self._cost(to, ask)),
            "task": ask.task,
            "high_risk": ask.high_risk,
            "evidence": "published tests",
            "pool": self._catalog.version,
            # Fixed rules, so the choice was certain. Later experiments will record less.
            "selection_probability": 1,
            "features": ask.features(),
        }


def _ruled_out(found: Shortlist) -> dict[str, int]:
    """How many models each reason ruled out. A model can have several."""
    names = (r.name for rs in found.out.values() for r in rs if r.strength == "never")
    return dict(sorted(Counter(names).items()))


def _nothing(view: _View) -> ApiError:
    """Say what stood in the way of the models the customer does allow."""
    allowed = {
        model: found
        for model, found in view.found.out.items()
        if not any(r.name in CUSTOMER for r in found)
    }
    only = ({r.name for r in found if r.strength == "never"} for found in allowed.values())
    if {OVER_CAP} in only:  # Some model could do it, and only the money is missing.
        message = "What is left under the spending cap is too little for this request."
        return ApiError(402, "BUDGET_EXCEEDED", message)
    blame = Shortlist((), allowed or view.found.out).rules_to_blame()[:3]
    whose = "No model" if view.rules == Rules() else "None of the models this workspace allows"
    message = f"{whose} can take this request: {', '.join(blame)}."
    return ApiError(400, "NO_SUITABLE_MODEL", message)


def _quick(order: Sequence[Place]) -> tuple[Place, ...]:
    """Without the efforts that could think the whole answer away, where a model has others."""
    # A maker's own default has no name, and may be a long one.
    long = {None, *LONG_THINKING}
    quick = {p.who.model for p in order if p.who.effort not in long}
    return tuple(p for p in order if p.who.effort not in long or p.who.model not in quick)


def _likely_answer(ask: Ask) -> int:
    return min(ask.output_limit or EXPECTED_OUTPUT_TOKENS, EXPECTED_OUTPUT_TOKENS)


def _needs(ask: Ask) -> Needs:
    """The output is a likely amount. Agents often allow far more, and a model that allows less
    is simply sent its own limit."""
    reads = {"file" if kind == "document" else kind for kind in ask.turns.needs}
    return Needs(
        input_tokens=ask.input_tokens,
        output_tokens=_likely_answer(ask),
        reads=frozenset({"text", *reads}),
        tools=ask.turns.tools > 0,
        json_schema=ask.turns.json_schema,
    )
