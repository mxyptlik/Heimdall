"""Choose a model from a table written by hand, and record why.

Used when HEIMDALL_POOL_FILE names such a table, as the evaluation lab does. Otherwise `live.py`
chooses from published evidence.

Ordinary code decides, by fixed rules, so nothing written in a prompt can relax them:

1. A named model is used as named, and never swapped for another.
2. A conversation stays on its model. It is reconsidered only when it is new, its task or
   risk changes, it has been idle long enough to lose its cache, or its model cannot take
   the request. It is never moved between a tool call and its result, unless it must be.
3. Otherwise: the cheapest model listed as good enough for the task. If the task is unknown,
   the safe default. Never "whatever is left".
"""

import copy
import hashlib
import json
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any, Literal
from uuid import UUID

from .errors import ApiError
from .formats import Turns
from .money import nanos_to_usd
from .pool import Choice, Model, Pool

AUTO = "auto"
CACHE_LIFETIME_S = 3600
COOLDOWN_S = 30
# Rough sizes for comparing prices only. Holds use strict upper bounds instead.
BYTES_PER_TOKEN = 4
EXPECTED_OUTPUT_TOKENS = 1000
IMAGE_TOKENS = 1500
FILE_TOKENS = 10_000

SessionState = Literal["none", "new", "stayed", "locked", "switched"]


@dataclass(frozen=True)
class Pin:
    """The model a conversation was last on."""

    model: str
    effort: str | None
    task: str | None
    idle_seconds: float
    task_id: UUID | None = None
    """Its place in the log of tasks."""
    connection_id: UUID | None = None
    """The provider connection serving this conversation, if known."""


@dataclass(frozen=True)
class Ask:
    """What the router may consider about a request. No prompt text."""

    model: str
    task: str | None
    high_risk: bool
    input_bytes: int
    """Without the images, whose cost does not depend on their length."""
    output_limit: int | None
    turns: Turns
    hour_cache: bool = False
    """It asks for its prompt to be kept for an hour, which can cost more."""
    effort: str | None = None
    """How hard the caller wants the model to think, if it said."""

    @property
    def input_tokens(self) -> int:
        """A rough guess at the size of the prompt."""
        files = FILE_TOKENS if self.turns.needs & {"file", "document"} else 0
        return self.input_bytes // BYTES_PER_TOKEN + self.turns.images * IMAGE_TOKENS + files

    def features(self) -> dict[str, Any]:
        """The shape of the request, for the record. No prompt text."""
        turns = self.turns
        return {
            "input_bytes": self.input_bytes,
            "output_limit": self.output_limit,
            "images": turns.images,
            "needs": sorted(turns.needs),
            "tools": turns.tools,
            "assistant_turns": turns.assistant_turns,
            "tool_results": turns.tool_results,
            "tool_errors": turns.tool_errors,
            "tool_result_last": turns.tool_result_last,
        }


@dataclass(frozen=True)
class Decision:
    choice: Choice
    reason: str
    session: SessionState
    backups: tuple[Choice, ...]
    record: dict[str, Any] = field(default_factory=dict)


def _key(*about: str | None) -> bytes:
    return hashlib.sha256(json.dumps(about).encode()).digest()


def session_keys(own: str | None, ask_id: str | None, turns: Turns) -> list[bytes]:
    """What a conversation is remembered by. The first is the one to save it under.

    `own` is a name given for exactly this conversation, so nothing else is needed. Any other
    name may be shared by subagents, so the first message counts too: a subagent or a compacted
    conversation starts with a different one and is treated as new, which is exactly when
    changing model is cheap. The first answer then tells apart those that open the same way.
    """
    if own is not None:
        return [_key("own", own)]
    media = [turns.first_user_media] if turns.first_user_media else []
    opening = [ask_id, turns.first_user_text, *media]
    # The answer is not known yet when the first request is saved, so look under both.
    answered = [_key("answered", *opening, turns.first_reply)] if turns.first_reply else []
    return [*answered, _key(*opening)]


def later(shared: Mapping[str, float], own: Mapping[str, float]) -> dict[str, float]:
    """Two sets of resting models as one, each resting until the later time."""
    return {m: max(shared.get(m, 0), own.get(m, 0)) for m in shared.keys() | own.keys()}


class Router:
    def __init__(self, pool: Pool, clock: Callable[[], float] = time.monotonic) -> None:
        self._pool = pool
        self._clock = clock
        self._resting: dict[str, float] = {}
        self._own: dict[str, dict[str, float]] = {}
        """What rests for one workspace only, because its own connection was refused."""

    def rest(
        self,
        model: str,
        *,
        not_private: bool = False,
        workspace: str | None = None,
        for_s: int | None = None,
    ) -> None:
        """Avoid a model for a short while after it was unavailable.

        With a `workspace`, only that workspace avoids it. `for_s` is how long the provider
        asked to wait: it can make the rest longer than usual, never shorter.
        """
        if not_private:
            return  # It still works for customers who chose otherwise.
        resting = self._resting if workspace is None else self._own.setdefault(workspace, {})
        until = self._clock() + max(COOLDOWN_S, for_s or 0)
        resting[model] = max(resting.get(model, 0), until)

    def for_workspace(self, workspace: str) -> "Router":
        """This router, also avoiding what rests for this workspace alone."""
        own = self._own.get(workspace)
        if not own:
            return self
        view = copy.copy(self)
        view._resting = later(self._resting, own)
        return view

    def _blocked(self, model: Model, ask: Ask) -> str | None:
        """Why a model cannot take this request, whatever its price."""
        if ask.turns.tools and not model.tools:
            return "no_tools"
        if ask.turns.json_schema and not model.json_schema:
            return "no_json_schema"
        if missing := sorted(ask.turns.needs - model.reads):
            return f"no_{missing[0]}s"
        if (
            ask.input_tokens + min(ask.output_limit or 0, model.max_output_tokens)
            > model.context_tokens
        ):
            return "too_long"
        if ask.output_limit is not None and ask.output_limit > model.max_output_tokens:
            return "output_too_long"
        return None

    def _unavailable(self, model: str) -> bool:
        return self._resting.get(model, 0) > self._clock()

    def _cost(self, choice: Choice, ask: Ask, *, cached: bool = False) -> int:
        output = min(ask.output_limit or EXPECTED_OUTPUT_TOKENS, EXPECTED_OUTPUT_TOKENS)
        model = self._pool.models[choice.model]
        return model.expected(ask.input_tokens, output, cached=cached)

    def decide(self, ask: Ask, pin: Pin | None) -> Decision:
        if ask.model != AUTO:
            return self._named(ask)
        good_enough, basis = self._good_enough(ask)
        considered = [
            {
                "model": c.model,
                "effort": c.effort,
                "expected_cost": nanos_to_usd(self._cost(c, ask)),
                "excluded": self._blocked(self._pool.models[c.model], ask)
                or ("unavailable" if self._unavailable(c.model) else None),
            }
            for c in good_enough
        ]
        usable = [
            c for c, seen in zip(good_enough, considered, strict=True) if not seen["excluded"]
        ]
        if basis in ("task", "high_risk"):
            usable.sort(key=lambda c: self._cost(c, ask))

        def done(choice: Choice, reason: str, session: SessionState) -> Decision:
            # Mid tool call, another model could not make sense of the conversation.
            backups = () if ask.turns.tool_result_last and session != "new" else usable
            return Decision(
                choice=choice,
                reason=reason,
                session=session,
                backups=tuple(c for c in backups if c.model != choice.model)[:1],
                record=self._record(ask, choice, reason, session, basis, considered),
            )

        current = pin if ask.turns.assistant_turns else None
        if current is not None and current.model in self._pool.models:
            kept = Choice(current.model, current.effort)
            must_move = self._blocked(self._pool.models[kept.model], ask)
            if must_move is None:
                if ask.turns.tool_result_last:
                    return done(kept, "tool_call_open", "locked")
                move = self._worth_moving(ask, current, kept, good_enough, usable)
                if move is None:
                    return done(kept, "same_conversation", "stayed")
                if not usable or usable[0].model == kept.model:
                    return done(usable[0] if usable else kept, move, "stayed")
                return done(usable[0], move, "switched")
            if usable:
                return done(usable[0], must_move, "switched")
        elif usable:
            reason = "cheapest_good_enough" if basis == "task" else basis
            return done(usable[0], reason, "new")
        reasons = sorted({str(seen["excluded"]) for seen in considered})
        if reasons == ["unavailable"]:
            raise ApiError(
                503, "MODELS_UNAVAILABLE", "Suitable models are busy. Try again shortly."
            )
        raise ApiError(
            400, "NO_SUITABLE_MODEL", f"No approved model can take this: {', '.join(reasons)}."
        )

    def _named(self, ask: Ask) -> Decision:
        if ask.model not in self._pool.models:
            raise ApiError(404, "MODEL_NOT_FOUND", "That model is not available.")
        if missing := sorted(ask.turns.needs - self._pool.models[ask.model].reads):
            message = f"{ask.model} cannot read {missing[0]}s sent this way. Try 'auto'."
            raise ApiError(400, "MODEL_CANNOT_READ_THIS", message)
        choice = Choice(ask.model, None)
        record = self._record(ask, choice, "named_by_caller", "none", "named", [])
        return Decision(choice, "named_by_caller", "none", (), record)

    def _good_enough(self, ask: Ask) -> tuple[list[Choice], str]:
        """The models listed for this work, in order of preference when price does not decide."""
        if ask.high_risk:
            return list(self._pool.high_risk), "high_risk"
        default = self._pool.safe_default
        listed = self._pool.tasks.get(ask.task or "")
        if listed is not None:
            return [*listed, *([] if default in listed else [default])], "task"
        # Unknown work goes to the safe default. If that is down, only to the strongest.
        others = [c for c in self._pool.high_risk if c.model != default.model]
        return [default, *others], "unknown_task" if ask.task else "no_task_given"

    def _worth_moving(
        self, ask: Ask, pin: Pin, kept: Choice, good_enough: list[Choice], usable: list[Choice]
    ) -> str | None:
        """A reason to leave the current model, or None to stay."""
        if ask.high_risk and kept not in good_enough:
            return "high_risk"
        allowed = kept.model in {c.model for c in good_enough}
        if self._unavailable(kept.model) and usable:
            return "unavailable"
        changed = ask.task is not None and ask.task != pin.task
        if changed and not allowed:
            return "task_changed"
        idle = pin.idle_seconds > CACHE_LIFETIME_S
        if usable and (changed or (idle and ask.task is not None)):
            # Staying is cheaper than it looks: the current model has the history cached.
            stay = self._cost(kept, ask, cached=not idle)
            if self._cost(usable[0], ask) < stay:
                return "task_changed" if changed else "cache_expired"
        return None

    def _record(
        self,
        ask: Ask,
        choice: Choice,
        reason: str,
        session: SessionState,
        basis: str,
        considered: list[dict[str, Any]],
    ) -> dict[str, Any]:
        return {
            "model": choice.model,
            "effort": choice.effort,
            "reason": reason,
            "session": session,
            "expected_cost": nanos_to_usd(self._cost(choice, ask)),
            "task": ask.task,
            "high_risk": ask.high_risk,
            "considered": considered,
            "chosen_from": basis,
            "evidence": self._pool.basis,
            "pool": self._pool.version,
            # Fixed rules, so the choice was certain. Later experiments will record less.
            "selection_probability": 1,
            "features": ask.features(),
        }
