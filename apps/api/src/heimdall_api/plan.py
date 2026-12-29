"""Turning a request and a chosen model into the exact call to send, and what to record."""

import json
import uuid
from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime
from typing import Any

from .adapters import Route
from .calls import Plan
from .catalog import Unusable
from .effort import that_fits
from .errors import ApiError, invalid
from .formats import Format, Json, Media
from .formats import bridge as bridge_of
from .formats.chat import Chat
from .guard import refuse_too_many_parts
from .ledger import ConnectionMemory, Session, Work
from .live import DEFAULT_OUTPUT_TOKENS
from .money import nanos_to_usd
from .offer import Offer
from .offer_catalog import model_for_offer
from .pool import Choice, Model
from .provider import data_rule, host_rules
from .provider_fields import fit_provider
from .routing import EXPECTED_OUTPUT_TOKENS, Ask, Pin
from .signs import COMPLAINT, signs

# Room for the template and tool instructions a provider wraps around the request.
OVERHEAD_TOKENS = 2048
_NO_SUITABLE_CONNECTION = "NO_SUITABLE_CONNECTION"


def _serving_day(serving: Any | None) -> date | None:
    facts = getattr(serving, "facts", None)
    now = getattr(facts, "now", None)
    if not isinstance(now, datetime):
        return None
    return (now.replace(tzinfo=UTC) if now.tzinfo is None else now).astimezone(UTC).date()


def _offer_model(
    offer: Offer,
    model_id: str,
    card: Mapping[str, Any] | None,
    *,
    today: date | None = None,
) -> Model:
    """The chosen offer's own limits, prices and abilities as a Model, or fail closed."""
    try:
        return model_for_offer(offer, card, model_id=model_id, today=today)
    except Unusable as exc:
        raise ApiError(
            503,
            _NO_SUITABLE_CONNECTION,
            f"The offer for {model_id} on {offer.connection} cannot hold this request: {exc}.",
        ) from exc
    except (KeyError, TypeError, ValueError, ArithmeticError, AttributeError) as exc:
        raise ApiError(
            503,
            _NO_SUITABLE_CONNECTION,
            f"The offer for {model_id} on {offer.connection} has unusable limits or prices.",
        ) from exc


def serving_fields(serving: Any | None) -> dict[str, Any]:
    """Plan rule fields for a chosen connection, or the legacy defaults."""
    if serving is None:
        return {
            "route": None,
            "sent_model": None,
            "connection_id": None,
            "connection_provider": None,
            "connection_reason": None,
            "connection_paid_by": None,
            "connection_fallback": False,
            "offer": None,
            "offer_card": None,
            "serving": None,
            "today": None,
            "translate": False,
        }
    choice = serving.choice
    return {
        "route": serving.route,
        "sent_model": choice.offer.id,
        "connection_id": choice.connection_id,
        "connection_provider": choice.provider_id,
        "connection_reason": choice.reason,
        "connection_paid_by": choice.paid_by,
        "connection_fallback": serving.fallback,
        "offer": choice.offer,
        "offer_card": serving.card,
        "serving": serving,
        "today": _serving_day(serving),
        "translate": choice.translated,
    }


def _no_constants(name: str) -> None:
    raise ValueError(f"{name} is not valid JSON")


def parse(raw: bytes, fmt: Format) -> tuple[Json, list[str]]:
    """The request, and the names of any fields left out of it."""
    refuse_too_many_parts(raw)
    try:
        body = json.loads(raw, parse_constant=_no_constants)
    except (ValueError, RecursionError) as exc:
        raise invalid("The body is not valid JSON.") from exc
    if not isinstance(body, dict):
        raise invalid("The body must be a JSON object.")
    return body, fmt.check(body)


def serialise(body: Json) -> bytes:
    try:
        # Numbers such as 1e999 are read as infinity, which JSON cannot hold.
        text = json.dumps(body, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
        return text.encode()
    except (ValueError, RecursionError) as exc:
        raise invalid("The body has text or numbers that cannot be sent on.") from exc


@dataclass(frozen=True)
class PlanRules:
    models: Mapping[str, Model]
    no_training: bool
    """The customer's choice about hosts that store prompts or train on them."""
    record: dict[str, Any]
    session_key: bytes | None
    before: Pin | None
    """What is saved under that key now."""
    task: str | None
    quick_answers: bool
    """Whether to think less when the answer must be short."""
    media: Media
    input_tokens: int
    """A rough guess."""
    work: Work | None
    offer: Offer | None = None
    """The chosen connection's offer, when its facts should be used instead of the pool model."""
    offer_card: Mapping[str, Any] | None = None
    """The matched card for the offer, when known."""
    route: Route | None = None
    """Where to send the call, when a workspace connection was chosen."""
    sent_model: str | None = None
    """The provider's own model name, when a connection's offer spells it differently."""
    connection_id: uuid.UUID | None = None
    connection_provider: str | None = None
    connection_reason: str | None = None
    connection_paid_by: str | None = None
    connection_fallback: bool = False
    serving: Any = None
    """The connection service's resolution, kept for same-model failover."""
    connection_memory: ConnectionMemory | None = None
    """The conversation's sticky connection memory for this request, if any."""
    today: date | None = None
    """The effective request date for offer retirement and dated facts."""
    translate: bool = False
    """Whether to send this as Chat, because the model does not speak the caller's format."""


def make_plan(fmt: Format, body: Json, choice: Choice, asked: int | None, rules: PlanRules) -> Plan:
    """The exact call to send for one choice of model, and the most it could cost."""
    day = rules.today if rules.today is not None else _serving_day(rules.serving)
    model = (
        rules.models[choice.model]
        if rules.offer is None
        else _offer_model(rules.offer, choice.model, rules.offer_card, today=day)
    )
    limit = min(asked or DEFAULT_OUTPUT_TOKENS, model.max_output_tokens)
    # The prompt and the answer share one window. The size is a guess, so never squeeze to nothing.
    room = model.context_tokens - int(rules.input_tokens * 1.1)
    limit = max(min(limit, room), min(limit, EXPECTED_OUTPUT_TOKENS))
    original = body  # Every failover starts in the caller’s format.
    wire, bridge, wanted = fmt, None, None
    if rules.translate:
        wire = Chat()
        body, bridge, wanted = bridge_of.to_chat(fmt.name, body, rules.connection_provider)
    left = [] if bridge is None else list(bridge.left_out)
    if wanted is not None:
        fitted = bridge_of.fit_effort(wanted, model.efforts)
        if fitted != wanted:
            left.append("effort")
        if fitted is not None:
            body["reasoning_effort"] = fitted
    sent = {
        **body,
        wire.limit_field: limit,
        "model": rules.sent_model or model.id,
        "provider": host_rules(model, no_training=rules.no_training),
    }
    if bridge is not None and sent.get("stream"):
        sent["stream_options"] = {"include_usage": True}
    callers_effort = wire.has_effort(body)
    effort = wire.effort(body) if callers_effort else choice.effort
    if not callers_effort:
        if rules.quick_answers:
            effort = that_fits(effort, limit, model.efforts)
        if effort is not None:
            wire.set_effort(sent, effort)
    wire.fit_thinking(sent, limit)
    wire.prepare(sent, rules.media if bridge is None else wire.media(sent))
    left_out, effort_sent = fit_provider(rules.connection_provider, wire, sent)
    if not effort_sent:
        effort = None
    # Finalize the same fields the adapter accepts before measuring the body.
    if rules.connection_provider not in (None, "openrouter"):
        sent.pop("provider", None)
        sent.pop("plugins", None)
        if rules.connection_provider == "openai" and wire.name == "chat":
            Chat.for_openai(sent)
    media = wire.media(sent)
    payload = serialise(sent)
    most = model.most_tokens(
        len(payload) - media.sent_bytes + OVERHEAD_TOKENS,
        media.images,
        files=bool(media.needs - {"image"}),
    )
    held = model.worst_case(most, limit, hour_cache=b'"1h"' in payload)
    decision = {
        **rules.record,
        "model": model.id,
        "effort": effort,
        "effort_set_by": "caller" if callers_effort else "heimdall" if effort else "provider",
        "data_collection": data_rule(rules.no_training),
        "held": nanos_to_usd(held),
    }
    if bridge is not None:
        bridge = replace(bridge, left_out=tuple(sorted(left)))
        decision["translated"] = {"from": fmt.name, "to": "chat"}
        left_out = [*bridge.left_out, *left_out]
    if left_out:
        named = decision.get("ignored_fields") or []
        decision["ignored_fields"] = list(dict.fromkeys([*named, *left_out]))
    if rules.offer is not None:
        evidence = {
            "id": rules.offer.id,
            "connection": rules.offer.connection,
            "read_at": rules.offer.read_at.isoformat(),
        }
        decision["offer"] = evidence
        decision["offer_id"] = rules.offer.id
        decision["offer_read_at"] = rules.offer.read_at.isoformat()
    if getattr(rules.serving, "plan_ran_out", False):
        decision["plan_ran_out"] = True
    session = None
    if rules.session_key is not None:
        was = rules.before
        # The effort as chosen, so that one short answer does not lower the ones after it.
        session = Session(
            rules.session_key,
            model.id,
            choice.effort,
            rules.task,
            None if was is None else (was.model, was.effort, was.task, was.connection_id),
            rules.work,
            connection_id=rules.connection_id,
        )
    pricing: Model | Offer = model if rules.offer is None else rules.offer

    def replan(target: Any) -> Plan:
        return make_plan(fmt, original, choice, asked, replace(rules, **serving_fields(target)))

    return Plan(
        model.id,
        effort,
        payload,
        held,
        decision,
        session,
        connection_id=rules.connection_id,
        connection_provider=rules.connection_provider,
        connection_reason=rules.connection_reason,
        connection_paid_by=rules.connection_paid_by,
        connection_fallback=rules.connection_fallback,
        pricing=pricing,
        route=rules.route,
        serving=rules.serving,
        replan=replan,
        connection_memory=rules.connection_memory,
        bridge=bridge,
    )


def work_of(ask: Ask, pin: Pin | None, reading: Json) -> Work:
    """What this request adds to the log of tasks."""
    known = pin.task if pin else None
    current = pin.task_id if pin else None
    new = reading.get("new_task")
    changed = known is not None and ask.task is not None and ask.task != known
    starts = current is None or new is True or (new is None and changed)
    started_as = None
    if current is None:
        started_as = "first"
    elif starts and (uses := reading.get("uses_earlier_work")) is not None:
        started_as = "next" if uses else "unrelated"
    # Work goes on under its first kind. If that was not recognised, it may be later.
    kind = ask.task if starts or known is None else None
    by_reader = kind is not None and reading.get("task_from") == "reader"
    return Work(
        current=current,
        starts=starts,
        kind=kind,
        started_as=started_as,
        sure=reading["reader"]["share"] if by_reader else None,
        said=not ask.turns.tool_result_last,
        signs=_signs(ask, reading),
        turns=ask.turns.assistant_turns,
    )


def _signs(ask: Ask, reading: Json) -> tuple[str, ...] | None:
    """What this request shows about the answer before it."""
    if not ask.turns.assistant_turns:
        return None
    # A fault reported as new work, such as "now fix the login page", is not about that answer.
    complains = reading.get("complaint") and reading.get("new_task") is not True
    return (*signs(ask.turns.steps), *([COMPLAINT] if complains else []))
