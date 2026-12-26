"""Choose a model for a live request from the published evidence, and record why.

1. A named model is used as named, unless the customer's own rules forbid it.
2. A conversation stays on its model. It moves when that model is failing, or clearly too weak for
   a new task or risk. It moves to save money only once the task was seen twice, or its cache has
   expired, so that one odd reading cannot make it hop. It is never moved between a tool call and
   its result, unless its model may not or cannot take the request at all.
3. Otherwise the best-value rule picks from every model the customer allows.

There is always a choice while the customer's rules, and the request itself, allow any model.
"""

import copy
import time
import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime
from functools import lru_cache
from typing import Any

from .catalog import GENERAL, Catalog
from .choosing import ChoiceDiagnosis, PlanState, RequestFacts, diagnose_connections
from .connections import Connection
from .effort import FULL_THINKING, ROOM_TO_THINK, likely_output
from .errors import ApiError
from .gates import Needs, Rules, customer_refuses
from .lineup import OVER_CAP, Kind, Lineup, Lineups
from .model_identity import resolve_model_id
from .model_unavailable import ModelWaiting
from .money import nanos_to_usd
from .offer_catalog import (
    Built,
    OfferCatalog,
    diagnose_offer,
    kept_view,
    offer_backed_catalog,
    offer_problem,
)
from .pool import Choice, Model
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
    later,
)
from .shortlist import Place, Shortlist
from .value import CLOSENESS, MOST_BACKUPS, MOST_PRIVATE_BACKUPS, Pick, Setting, pick_from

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
ALWAYS_ROOM = max(ROOM_TO_THINK, FULL_THINKING + EXPECTED_OUTPUT_TOKENS)
"""An output limit above this changes nothing about the choice."""
NOT_PRIVATE_S = 3600
"""How long to remember that no host of a model promises not to train on prompts."""
MARGIN_TO_MOVE = 0.5
"""How much further behind than `close` a model must be before a conversation leaves it."""
REPAY = 2
"""With a warm cache a move must cost under 1/REPAY of staying: it may have to come back."""
CUSTOMER = {"not_on_the_customers_list", "blocked_by_the_customer", "not_open_weights"}
MOST_EXPLANATION = 1000
"""Longest 503 explanation returned to a caller, after which it is shortened."""
MAX_DIAGNOSED_MODELS = 5
"""How many ineligible models one 503 diagnoses before sharing the remaining text."""
MAX_EXPLANATIONS = 3
"""How many distinct explanations one multi-model 503 lists."""
VIEW_KINDS = 8
VIEW_LINEUPS = 16
"""How many kinds of request and line-ups a kept workspace view remembers."""


@dataclass(frozen=True)
class _OfferContext:
    """What the offer-backed view needs to explain why a known model has no choice."""

    offers: OfferCatalog
    request: RequestFacts
    connections: tuple[Connection, ...]
    plans: Mapping[uuid.UUID, PlanState] | None
    today: date


@dataclass(frozen=True)
class _View:
    """Everything worked out for one request."""

    ask: Ask
    task: Task
    basis: str
    setting: Setting
    rules: Rules
    resting: frozenset[str]
    lineup: Lineup
    best: Pick | None
    money: int | None
    """What the workspace could spend if nothing else were running."""
    free: frozenset[str] | None = None
    """Models no money rules out, as a plan serves them. None unless own keys are counted."""


class LiveRouter:
    def __init__(
        self,
        catalog: Catalog,
        clock: Callable[[], float] = time.monotonic,
        today: Callable[[], date] = lambda: datetime.now(UTC).date(),
    ) -> None:
        self._priced: dict[str, tuple[bool, Model]] = {}
        """Every model there has been, so that a request can still be priced after a reload."""
        self._take(catalog)
        self._dearest = lru_cache(1024)(self._find_dearest)
        self._clock = clock
        self._today = today
        self._resting: dict[str, float] = {}
        self._not_private: dict[str, float] = {}
        """Models that no host offered to customers who refuse training, and until when."""
        self._own: dict[str, dict[str, float]] = {}
        self._own_not_private: dict[str, dict[str, float]] = {}
        """The same two for one workspace only, because its own connection was refused."""
        self._offer_context: _OfferContext | None = None

    def _take(self, catalog: Catalog) -> None:
        cards = {c["model_id"]: c for c in catalog.cards}
        accepts = {name: model.efforts for name, model in catalog.models.items()}
        known = EffortRanker(catalog.ranker, accepts)
        lineups = Lineups(catalog, known)
        for name, model in catalog.models.items():
            self._priced[name] = (cards[name]["supports"]["reasoning"] is True, model)
        self._catalog, self._cards, self._known, self._lineups = catalog, cards, known, lineups

    def reload(self, catalog: Catalog) -> None:
        """Use a new catalog from the next choice on. Resting models stay resting.

        Call it on the event loop's thread, so that it does not land in the middle of a choice.
        """
        self._take(catalog)
        self._dearest.cache_clear()

    def rest(
        self,
        model: str,
        *,
        not_private: bool = False,
        workspace: str | None = None,
        for_s: int | None = None,
    ) -> None:
        """Put a model last for a while after it was unavailable.

        `not_private` means only for customers who refuse hosts that train on prompts.
        With a `workspace`, only that workspace is affected. `for_s` is how long the provider
        asked to wait: it can make the rest longer than usual, never shorter.
        """
        self._forget_old_rests()
        resting = self._not_private if not_private else self._resting
        if workspace is not None:
            own = self._own_not_private if not_private else self._own
            resting = own.setdefault(workspace, {})
        usual = NOT_PRIVATE_S if not_private else COOLDOWN_S
        until = self._clock() + max(usual, for_s or 0)
        resting[model] = max(resting.get(model, 0), until)

    def _forget_old_rests(self) -> None:
        """Drop the workspaces' rests that are over, so they do not pile up."""
        now = self._clock()
        for own in (self._own, self._own_not_private):
            for workspace, rests in list(own.items()):
                for model, until in list(rests.items()):
                    if until <= now:
                        del rests[model]
                if not rests:
                    del own[workspace]

    def for_workspace(self, workspace: str) -> "LiveRouter":
        """This router, also putting last what rests for this workspace alone."""
        own = self._own.get(workspace, {})
        not_private = self._own_not_private.get(workspace, {})
        if not own and not not_private:
            return self
        view = copy.copy(self)
        view._resting = later(self._resting, own)
        view._not_private = later(self._not_private, not_private)
        return view

    def with_offers(
        self,
        offers: OfferCatalog | None,
        *,
        request: RequestFacts,
        connections: Sequence[Connection],
        plans: Mapping[uuid.UUID, PlanState] | None = None,
        today: date | None = None,
    ) -> "LiveRouter":
        """An offer-backed view of this router for one request.

        The request path gathers the workspace's connections, its present stored offers and
        :class:`~heimdall_api.choosing.RequestFacts`, builds an
        :class:`~heimdall_api.offer_catalog.OfferCatalog` from those offers and the scorecard
        cards, and calls this method before :meth:`decide` or :meth:`expected_cost`.

        When ``offers`` is None, empty, or ``connections`` is empty, this returns the existing
        scorecard-only router unchanged. Otherwise the returned router uses only offers that
        ``offer_matching.group_offers`` provably matched to a card and that ``choosing`` finds
        eligible for this request; unmatched offers never attach to a model. Resting state is
        copied from this router. The view is for one request because its limits and cost come
        from the eligible offer for that request.
        """
        if offers is None or not (offers.has_offers or offers.busy) or not connections:
            return self
        now = request.now
        day = (
            today
            if today is not None
            else (now.replace(tzinfo=UTC) if now.tzinfo is None else now).astimezone(UTC).date()
        )
        made = kept_view(
            self._catalog,
            offers,
            request=request,
            connections=connections,
            plans=plans,
            today=day,
            make=_lasting_view,
        )
        # Its line-ups are kept for the next request; what follows is this request's own.
        view = copy.copy(made)
        view._clock, view._today = self._clock, lambda: day
        view._own, view._own_not_private = {}, {}
        view._resting = dict(self._resting)
        view._not_private = dict(self._not_private)
        view._offer_context = _OfferContext(
            offers=offers,
            request=request,
            connections=tuple(connections),
            plans=plans,
            today=day,
        )
        return view

    @property
    def offer_count(self) -> int | None:
        """How many models a workspace's view was built from, or None for the shared router."""
        context = self._offer_context
        return None if context is None else len(context.offers.matched)

    def _resting_now(self, no_training: bool) -> frozenset[str]:
        now = self._clock()
        found = [*self._resting.items(), *(self._not_private.items() if no_training else ())]
        return frozenset(m for m, until in found if until > now)

    def allowed(self, rules: Rules) -> list[str]:
        """The models this customer may name."""
        return [m for m in self._cards if not self._lineups.forbidden(m, rules)]

    def decide(
        self,
        ask: Ask,
        pin: Pin | None,
        chosen: Preferences,
        setting: Setting | None = None,
        left_nanos: int | None = None,
        busy_nanos: int = 0,
        free: frozenset[str] | None = None,
    ) -> Decision:
        """`left_nanos` is what the workspace may still spend, if that should count, and
        `busy_nanos` what its other running requests hold for the moment. No money rules out a
        model in `free`."""
        target = ask.model if ask.model != AUTO else chosen.pinned_model
        if left_nanos is not None and target is not None:
            self._refuse_if_never_fits(ask, chosen.rules, target, left_nanos + busy_nanos, free)
        if ask.model != AUTO:
            resolved = resolve_model_id(ask.model)
            if resolved.aliased:
                ask = replace(ask, model=resolved.resolved)
            named = self._named(
                ask, chosen.rules, requested=resolved.requested, alias_used=resolved.alias_used
            )
            if left_nanos is not None:
                self._wait_if_too_dear(ask, left_nanos + busy_nanos, left_nanos, free)
            return named
        if chosen.pinned_model is not None and chosen.pinned_model not in self._catalog.models:
            if chosen.pinned_model in self._catalog.known:
                if customer_refuses(chosen.pinned_model, chosen.rules) is not None:
                    raise ApiError(
                        403,
                        "MODEL_NOT_ALLOWED",
                        f"This workspace does not allow {chosen.pinned_model}.",
                    )
                raise self._unavailable(chosen.pinned_model)
            raise ApiError(
                404,
                "MODEL_NOT_FOUND",
                f"The pinned model {chosen.pinned_model} is no longer available.",
            )
        if not ask.turns.assistant_turns or pin is None or pin.model not in self._catalog.models:
            pin = None
        said = ask.task
        if pin is not None and said is None:
            ask = replace(ask, task=pin.task)  # Nothing new was said about the work.
        view = self._look(
            ask, chosen.rules, setting or chosen.setting, left_nanos, busy_nanos, free
        )
        if pin is not None:
            found = self._go_on(view, pin, seen_twice=said is not None and said == pin.task)
            if said is None and pin.task is not None:
                found.record["task_from"] = "earlier"
            return found
        if view.best is None:
            raise self._no_best(view)
        return self._done(view, view.best.place.who, view.best.reason, "new")

    def _look(
        self,
        ask: Ask,
        rules: Rules,
        setting: Setting,
        left_nanos: int | None,
        busy_nanos: int,
        free: frozenset[str] | None = None,
    ) -> _View:
        task = self._catalog.tasks.get(ask.task or "")
        basis = "task" if task else "unknown_task" if ask.task else "no_task_given"
        setting = "best" if ask.high_risk else setting
        limit = ask.output_limit
        kind = Kind(
            task=task.id if task else None,
            needs=_needs(ask),
            media=ask.turns.needs,
            effort=ask.effort,
            limit=limit if limit is not None and limit < ALWAYS_ROOM else None,
            rules=rules,
            today=self._today(),
        )
        resting = self._resting_now(rules.no_training)
        too_dear = self._too_dear(ask, left_nanos) - (free or frozenset())
        lineup = self._lineups.get(kind, ask.input_tokens, resting, too_dear)
        # The same price as on the receipt, so that the receipt explains the choice.
        backups = MOST_PRIVATE_BACKUPS if rules.no_training else MOST_BACKUPS
        tokens = ask.input_tokens
        best = pick_from(lineup.fields(setting), lambda p: lineup.cost(p.who, tokens), backups)
        money = None if left_nanos is None else left_nanos + busy_nanos
        return _View(
            ask, task or GENERAL, basis, setting, rules, resting, lineup, best, money, free
        )

    def _too_dear(self, ask: Ask, left_nanos: int | None) -> frozenset[str]:
        """The models whose hold would not fit in what is left."""
        if left_nanos is None:
            return frozenset()
        found = []
        size, images = _up(ask.input_bytes), _up(ask.turns.images)
        limit = None if ask.output_limit is None else _up(ask.output_limit)
        for most, name in self._dearest(size, images, ask.turns.needs, limit, ask.hour_cache):
            if most <= left_nanos:
                break  # All the others are cheaper still.
            if self._most(name, ask) > left_nanos:
                found.append(name)
        return frozenset(found)

    def _find_dearest(
        self, size: int, images: int, needs: frozenset[str], limit: int | None, hour_cache: bool
    ) -> list[tuple[int, str]]:
        """The most each model could cost for a request up to this size, dearest first."""
        holds = (
            (self._hold(name, size, images, needs, limit, hour_cache), name) for name in self._cards
        )
        return sorted(holds, reverse=True)

    def _most(self, name: str, ask: Ask) -> int:
        """What the ledger will hold for this request."""
        turns = ask.turns
        return self._hold(
            name, ask.input_bytes, turns.images, turns.needs, ask.output_limit, ask.hour_cache
        )

    def _hold(
        self,
        name: str,
        size: int,
        images: int,
        needs: frozenset[str],
        limit: int | None,
        hour_cache: bool,
    ) -> int:
        model = self._catalog.models[name]
        most = model.most_tokens(size + ADDED_BYTES, images, files=bool(needs - {"image"}))
        output = min(limit or DEFAULT_OUTPUT_TOKENS, model.max_output_tokens)
        return model.worst_case(most, output, hour_cache=hour_cache)

    def expected_cost(self, choice: Choice, ask: Ask) -> str:
        return nanos_to_usd(self._cost(Candidate(choice.model, choice.effort), ask))

    def _cost(self, who: Candidate, ask: Ask, *, cached: bool = False) -> int:
        thinks, model = self._priced[who.model]
        output = likely_output(
            _likely_answer(ask), who.effort, thinks=thinks, limit=ask.output_limit
        )
        return model.expected(ask.input_tokens, output, cached=cached)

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
            raise self._no_best(view)
        if pin.model in view.lineup.found.out:
            why = next(r.name for r in view.lineup.found.out[pin.model] if r.strength == "never")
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
        why = {r.name for r in view.lineup.found.out.get(model, ()) if r.strength == "never"}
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
        if kept.model in view.resting and to.who.model not in view.resting:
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
            stay = view.lineup.cost(kept, ask.input_tokens, cached=not idle)
            if view.lineup.cost(to.who, ask.input_tokens) * (1 if idle else REPAY) < stay:
                return "cache_expired" if idle else "cheaper_for_this_task"
        return None

    def _named(
        self,
        ask: Ask,
        rules: Rules,
        *,
        requested: str | None = None,
        alias_used: str | None = None,
    ) -> Decision:
        model = self._catalog.models.get(ask.model)
        if model is None:
            if ask.model in self._catalog.known:
                # A known model that this policy forbids is a policy refusal, even when the
                # offer-backed view left it out because no allowed connection could serve it.
                if customer_refuses(ask.model, rules):
                    message = f"This workspace does not allow {ask.model}."
                    raise ApiError(403, "MODEL_NOT_ALLOWED", message)
                raise self._unavailable(ask.model)
            raise ApiError(404, "MODEL_NOT_FOUND", "That model is not available.")
        if self._lineups.forbidden(ask.model, rules):
            message = f"This workspace does not allow {ask.model}."
            raise ApiError(403, "MODEL_NOT_ALLOWED", message)
        if missing := sorted(ask.turns.needs - model.reads):
            message = f"{ask.model} cannot read {missing[0]}s sent this way. Try 'auto'."
            raise ApiError(400, "MODEL_CANNOT_READ_THIS", message)
        record = {
            **self._basics(ask, Candidate(ask.model, ask.effort), "named_by_caller", "none"),
            "considered": [],
            "chosen_from": "named",
            "requested_model": requested or ask.model,
            "resolved_model": ask.model,
            "alias_used": alias_used,
        }
        return Decision(Choice(ask.model, None), "named_by_caller", "none", (), record)

    def _offer_diagnosis(self, model: str) -> tuple[ChoiceDiagnosis, tuple[str, ...]]:
        context = self._offer_context
        if context is None:
            return ChoiceDiagnosis(None, ()), ()
        group = context.offers.matched.get(model) or context.offers.models.get(model)
        if group is None:
            diagnosis = diagnose_connections(
                context.request, context.connections, (), context.plans
            )
            return diagnosis, context.offers.problems.get(model, ())
        diagnosis = diagnose_offer(
            context.offers, model, context.request, context.connections, context.plans
        )
        stored = context.offers.problems.get(model)
        if stored is not None:
            problems = stored
        else:
            problems = tuple(
                found
                for item in group.offers
                if (
                    found := offer_problem(
                        item, group.card, model_id=group.model_id, today=context.today
                    )
                )
                is not None
            )
        return diagnosis, problems

    def _no_best(self, view: _View) -> ApiError:
        """Explain a missing choice, preferring offer/connection reasons over the model list."""
        if waiting := self._busy_within_cap(view):
            return waiting
        context = self._offer_context
        if context is not None and view.money is not None:
            # No waiting model could ever fit: say so, as without the rest.
            for name, answer in context.offers.busy.items():
                rested = self._once_rested(context, name, answer)
                found = rested._look(view.ask, view.rules, view.setting, view.money, 0)
                if found.best is None and _only_over_cap(found):
                    return _nothing(found)
        if _only_over_cap(view):
            return _nothing(view)
        if context is not None:
            offered = (
                set(context.offers.matched)
                | set(context.offers.models)
                | set(context.offers.problems)
            )
            allowed_offered = sorted(
                (model for model in offered if customer_refuses(model, view.rules) is None),
                key=lambda model: (model not in context.offers.problems, model),
            )
            missing = [model for model in allowed_offered if model not in self._catalog.models]
            if missing:
                return self._unavailable_models(missing)
            if not allowed_offered:
                known = self._catalog.known
                if view.rules.models:
                    known = known & view.rules.models
                missing_known = [
                    model
                    for model in sorted(known)
                    if customer_refuses(model, view.rules) is None
                    and model not in self._catalog.models
                ]
                if missing_known:
                    return self._unavailable_models(missing_known)
        return _nothing(view)

    def _busy_within_cap(self, view: _View) -> ApiError | None:
        """The "busy" answer of a model that could take this once its rate limit is over.

        None when no waiting model is allowed, able and affordable.
        """
        context = self._offer_context
        if context is None:
            return None
        found = []
        for name, answer in context.offers.busy.items():
            rested = self._once_rested(context, name, answer)
            free = view.free
            if free is not None and self._plan_once_rested(context, view.ask, name, answer):
                free = free | {name}
            if rested._look(view.ask, view.rules, view.setting, view.money, 0, free).best:
                found.append(answer)
        return min(found, key=lambda answer: answer.retry_after or 0, default=None)

    def _plan_once_rested(
        self, context: _OfferContext, ask: Ask, name: str, answer: ApiError
    ) -> bool:
        """Whether a plan would serve this waiting model, so that no money rules it out."""
        group = answer.group if isinstance(answer, ModelWaiting) else None
        group = group or context.offers.models[name]
        resting = context.request.resting
        chosen = diagnose_connections(
            # As in `plan_served`: a conversation may move back to a plan.
            replace(
                context.request,
                resting=frozenset(),
                may_move_back=not ask.turns.tool_result_last,
            ),
            context.connections,
            group.offers,
            {k: v for k, v in (context.plans or {}).items() if k not in resting},
        ).choice
        return chosen is not None and chosen.paid_by == "plan"

    def _once_rested(self, context: _OfferContext, name: str, answer: ApiError) -> "LiveRouter":
        """A router over one waiting model, as if nothing were resting."""
        group = answer.group if isinstance(answer, ModelWaiting) else None
        group = group or context.offers.models[name]
        resting = context.request.resting
        catalog = offer_backed_catalog(
            self._catalog,
            # A `built` of its own: these offers are this request's, and must not be kept.
            replace(context.offers, models={name: group}, built=Built()),
            request=replace(context.request, resting=frozenset()),
            connections=context.connections,
            plans={k: v for k, v in (context.plans or {}).items() if k not in resting},
            today=context.today,
        )
        return LiveRouter(catalog, clock=self._clock, today=self._today)

    def _refuse_if_never_fits(
        self, ask: Ask, rules: Rules, model: str, money: int, free: frozenset[str] | None
    ) -> None:
        """A waiting model dearer than the whole cap is over the cap, not "busy"."""
        context = self._offer_context
        model = resolve_model_id(model).resolved
        answer = None if context is None else context.offers.busy.get(model)
        if context is None or answer is None or customer_refuses(model, rules) is not None:
            return
        if free is not None and self._plan_once_rested(context, ask, model, answer):
            return
        rested = self._once_rested(context, model, answer)
        if model in rested._catalog.models and rested._most(model, ask) > money:
            message = "What is left under the spending cap is too little for this request."
            raise ApiError(402, "BUDGET_EXCEEDED", message)

    def _wait_if_too_dear(
        self, ask: Ask, money: int, left: int, free: frozenset[str] | None
    ) -> None:
        """Say "busy", not "over the cap", when only a waiting connection is cheap enough."""
        context = self._offer_context
        answer = None if context is None else context.offers.busy.get(ask.model)
        if context is None or answer is None or self._most(ask.model, ask) <= left:
            return
        if free is not None:
            if ask.model in free:
                return  # A plan serves it now.
            if self._plan_once_rested(context, ask, ask.model, answer):
                raise answer
        rested = self._once_rested(context, ask.model, answer)
        if ask.model in rested._catalog.models and rested._most(ask.model, ask) <= money:
            raise answer

    def _unavailable(self, model: str) -> ApiError:
        context = self._offer_context
        if context is not None and (waiting := context.offers.busy.get(model)):
            return waiting
        diagnosis, problems = self._offer_diagnosis(model)
        parts: list[str] = []
        if diagnosis.choice is None:
            parts.append(diagnosis.explain())
        if problems:
            parts.append("Unusable offers: " + "; ".join(problems) + ".")
        explanation = " ".join(part for part in parts if part).strip()
        if not explanation:
            explanation = "No connection can serve this request."
        return ApiError(
            503,
            "NO_SUITABLE_CONNECTION",
            _bounded(f"No connection can serve {model}. {explanation}"),
        )

    def _unavailable_models(self, models: Sequence[str]) -> ApiError:
        chosen = list(dict.fromkeys(models))
        if len(chosen) == 1:
            return self._unavailable(chosen[0])
        explanations: list[str] = []
        seen: set[str] = set()
        diagnosed = 0
        for model in chosen:
            if diagnosed >= MAX_DIAGNOSED_MODELS or len(explanations) >= MAX_EXPLANATIONS:
                break
            diagnosis, problems = self._offer_diagnosis(model)
            diagnosed += 1
            parts: list[str] = []
            if diagnosis.choice is None:
                parts.append(diagnosis.explain())
            if problems:
                parts.append("Unusable offers: " + "; ".join(problems) + ".")
            text = " ".join(part for part in parts if part).strip()
            if not text or text in seen:
                continue
            seen.add(text)
            explanations.append(text)
        sample = ", ".join(chosen[:3])
        more = f" and {len(chosen) - 3} more" if len(chosen) > 3 else ""
        joined = " ".join(explanations).strip() or "No connection can serve this request."
        return ApiError(
            503,
            "NO_SUITABLE_CONNECTION",
            _bounded(
                f"No connection can serve any of the allowed models ({sample}{more}). {joined}"
            ),
        )

    def _done(self, view: _View, to: Candidate, reason: str, session: SessionState) -> Decision:
        best = view.best
        others = [] if best is None else [best.place, *best.backups]
        base = to.model.split(":")[0]
        backups = [
            Choice(p.who.model, p.who.effort)
            for p in others
            if p.who.model.split(":")[0] != base
            and customer_refuses(p.who.model, view.rules) is None
        ]
        record = {
            **self._basics(view.ask, to, reason, session),
            "considered": _considered(view, to, others),
            "chosen_from": view.basis,
            "setting": view.setting,
            "own_list": bool(view.rules.models),
            "counts": {
                "possible": view.lineup.possible,
                "good_enough": 0 if best is None else best.passed,
                "close": 0 if best is None else best.close,
                "ruled_out": view.lineup.ruled_out,
            },
        }
        return Decision(Choice(to.model, to.effort), reason, session, tuple(backups), record)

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


def _lasting_view(catalog: Catalog) -> LiveRouter:
    """A router kept between one workspace's requests, so it remembers fewer kinds of request."""
    view = LiveRouter(catalog)
    lineups = view._lineups
    lineups._judged = lru_cache(VIEW_KINDS)(lineups._judge)
    lineups._made = lru_cache(VIEW_LINEUPS)(lineups._make)
    view._dearest = lru_cache(VIEW_KINDS)(view._find_dearest)
    return view


def _considered(view: _View, to: Candidate, others: list[Place]) -> list[dict[str, Any]]:
    """The choice, its backups and the strongest: enough to explain it on one screen."""
    chosen = view.lineup.places.get(to)
    first = [] if chosen is None else [chosen]
    shown = {p.who: p for p in [*first, *others, *view.lineup.found.order[:3]]}
    return [
        {
            "model": who.model,
            "effort": who.effort,
            "strength": round(p.estimate.cautious, 2),
            "based_on": p.estimate.evidence,
            "tests": list(p.estimate.tests),
            "expected_cost": nanos_to_usd(view.lineup.cost(who, view.ask.input_tokens)),
            "against": [r.name for r in p.against],
        }
        for who, p in shown.items()
    ]


def _bounded(text: str, limit: int = MOST_EXPLANATION) -> str:
    if len(text) <= limit:
        return text
    return text[: limit - 3].rstrip() + "..."


def _only_over_cap(view: _View) -> bool:
    allowed = (
        found
        for found in view.lineup.found.out.values()
        if not any(r.name in CUSTOMER for r in found)
    )
    return any({r.name for r in found if r.strength == "never"} == {OVER_CAP} for found in allowed)


def _nothing(view: _View) -> ApiError:
    """Say what stood in the way of the models the customer does allow."""
    allowed = {
        model: found
        for model, found in view.lineup.found.out.items()
        if not any(r.name in CUSTOMER for r in found)
    }
    if _only_over_cap(view):  # Some model could do it, and only the money is missing.
        message = "What is left under the spending cap is too little for this request."
        return ApiError(402, "BUDGET_EXCEEDED", message)
    blame = Shortlist((), allowed or view.lineup.found.out).rules_to_blame()[:3]
    whose = "No model" if view.rules == Rules() else "None of the models this workspace allows"
    message = f"{whose} can take this request: {', '.join(blame)}."
    return ApiError(400, "NO_SUITABLE_MODEL", message)


def _up(size: int) -> int:
    """The next power of two, so that requests of about the same size share one answer."""
    return 1 << max(0, size - 1).bit_length() if size else 0


def _likely_answer(ask: Ask) -> int:
    return min(ask.output_limit or EXPECTED_OUTPUT_TOKENS, EXPECTED_OUTPUT_TOKENS)


def _needs(ask: Ask) -> Needs:
    """All but the length. The output is a likely amount: agents often allow far more, and a model
    that allows less is simply sent its own limit."""
    reads = {"file" if kind == "document" else kind for kind in ask.turns.needs}
    return Needs(
        output_tokens=_likely_answer(ask),
        reads=frozenset({"text", *reads}),
        tools=ask.turns.tools > 0,
        json_schema=ask.turns.json_schema,
    )
