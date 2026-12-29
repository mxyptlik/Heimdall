"""Choose which connection serves one model for one request.

This is pure logic: no database, network, clock or randomness is read inside it.
The same arguments always produce the same choice, so the request path can wire this in later
without changing how a decision is made.

The order among eligible connections is:

1. a connection the caller or user named;
2. the connection the conversation is already on, because its cache is warm. The one exception:
   a conversation on a paid-by-use connection moves back to an eligible plan when the caller says
   this is a safe point (``may_move_back``);
3. a plan with allowance left, and of several the one that renews soonest;
4. the cheapest paid-by-use connection.

A named connection is used only if it is eligible. Naming one does not override being disabled,
refused, resting, used up, too small or against the privacy rule. It does override the
paid-by-use ``auto_switch`` switch and lets a priced-by-use connection with no known price be
tried. The documented switch on a paid connection starts on (`core.connections.auto_switch`
defaults to true); when it is off that connection is used only when named.

Privacy under ``no_training`` is deliberately strict. An offer passes only when both
``privacy.trains_on_data`` and ``privacy.keeps_data`` are explicitly ``"none"``. A value of
``"some"``, ``"all"`` or ``None`` (nobody said) is ruled out.

A door matches its provider only when both are plain https URLs with no credentials, query or
fragment, on the same host and port, with the same path (trailing slashes ignored). A bare-host
door also matches when that host belongs to only one provider, which covers Anthropic's reader
recording ``https://api.anthropic.com`` while the connection base is
``https://api.anthropic.com/v1``. A missing host (such as ``https://``), a shared host with no
path, or any other parent/nested path does not match. All connections passed together must
belong to one workspace.

Prices are compared as exact ``Decimal`` values from the token price lines, never as floats.
Only input/output lines priced per million tokens are used. Conditional lines for tiers, batch,
regions, details and cache durations are ignored. Long-prompt lines ("above_tokens") apply when
the request's input tokens reach ``offer.shortest_long_prompt`` (some providers count the
threshold itself, others only longer prompts); if several thresholds apply,
the largest threshold (the most specific one) is used. Hourly lines apply only when the request's
current time falls inside their window; for several matching lines the dearest is used, so a
choice is never made from a cheaper unusual price. Serving filters out offers whose input or
output price is unknown before calling this module (``ConnectionService._usable_offers``), so
unknown prices fail closed. If a request without a usable price reaches this function directly,
a paid-by-use connection is ranked after every known-price paid connection, never preferred.
"""

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from decimal import Decimal, localcontext
from typing import Literal
from urllib.parse import SplitResult, urlsplit

from .connection_policy import ConnectionPolicy, PolicyMatch
from .connections import BY_ID, Connection, FormatName, PaidBy, Provider
from .offer import Door, Hours, Media, Offer, Price, shortest_long_prompt

ChoiceReason = Literal[
    "named_connection",
    "same_conversation",
    "back_to_plan",
    "plan_renews_soonest",
    "cheapest_paid_by_use",
]
"""Why an eligible connection was chosen.

The order of these reasons is the preference order, exposed in :data:`ORDERING`.
"""

ORDERING: tuple[ChoiceReason, ...] = (
    "named_connection",
    "same_conversation",
    "back_to_plan",
    "plan_renews_soonest",
    "cheapest_paid_by_use",
)
"""The order in which connection choices are considered for one model."""

_FORMATS = frozenset({"chat_completions", "messages", "responses"})
_MILLION = Decimal(1_000_000)
_EPOCH = datetime.min.replace(tzinfo=UTC)
_DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
_PRECISION = 60
"""Digits kept by Decimal arithmetic when computing a cost. Never a float."""


@dataclass(frozen=True)
class RequestFacts:
    """What is known about one request when its connection is chosen.

    ``reads`` and ``writes`` are the media needs of the request: e.g. ``frozenset({"image"})``
    means the model must be able to read an image (or write one). An empty set means no media
    requirement was asked for. ``resting`` and ``refused`` hold connection ids.
    """

    format: FormatName
    now: datetime
    input_tokens: int = 0
    output_tokens: int = 0
    reads: frozenset[Media] = frozenset()
    writes: frozenset[Media] = frozenset()
    tools: bool = False
    structured_output: bool = False
    no_training: bool = False
    named_connection: uuid.UUID | None = None
    conversation_connection: uuid.UUID | None = None
    """The connection this conversation is already on, if it has one."""
    may_move_back: bool = False
    """Whether this request may leave a paid-by-use conversation connection for a plan.

    Never true while a tool call is open.
    """
    resting: frozenset[uuid.UUID] = frozenset()
    refused: frozenset[uuid.UUID] = frozenset()
    output_default: bool = False
    """Whether ``output_tokens`` is Heimdall's default limit rather than the caller's own."""
    connection_policy: ConnectionPolicy = field(default_factory=ConnectionPolicy)
    untranslatable: str | None = None
    """Why a model that only speaks Chat cannot serve this request."""

    def __post_init__(self) -> None:
        if self.format not in _FORMATS:
            raise ValueError(f"unknown request format: {self.format!r}")
        if self.input_tokens < 0 or self.output_tokens < 0:
            raise ValueError("token needs must not be negative")


@dataclass(frozen=True)
class PlanState:
    """What is known about a plan connection's allowance.

    ``remaining`` is optional; when it is a number, zero or less means used up. A connection with
    no entry in the plan map (or no fields set) is treated as a plan with allowance left and an
    unknown renewal time. ``renews_at`` orders plans among themselves; unknown renewal times come
    after every known one.
    """

    used_up: bool = False
    no_money: bool = False
    """Used up because the money or spending limit is gone, so what costs nothing still works."""
    remaining: Decimal | None = None
    renews_at: datetime | None = None

    def __post_init__(self) -> None:
        if self.remaining is not None and not self.remaining.is_finite():
            raise ValueError("plan remaining allowance must be a finite Decimal")

    @property
    def exhausted(self) -> bool:
        return self.used_up or (self.remaining is not None and self.remaining <= 0)


@dataclass(frozen=True)
class TokenPrice:
    """The applicable input and output prices for one request, and its exact cost in USD."""

    input_usd_per_million: Decimal
    output_usd_per_million: Decimal
    cost_usd: Decimal


@dataclass(frozen=True)
class ExcludedConnection:
    """A connection that cannot serve this request, with a machine and a human reason."""

    connection_id: uuid.UUID
    provider_id: str
    reason: str
    why: str


@dataclass(frozen=True)
class ConnectionChoice:
    """The chosen connection and why the receipt can show it."""

    connection_id: uuid.UUID
    provider_id: str
    offer: Offer
    base_url: str
    reason: ChoiceReason
    paid_by: PaidBy
    why: str
    policy_effect: str | None = None
    policy_rank: int | None = None
    policy_target: dict[str, str] | None = None
    translated: bool = False
    """Whether the request is sent as Chat because the model does not speak its format."""


@dataclass(frozen=True)
class ChoiceDiagnosis:
    """The choice (or None) and every excluded connection, for receipts and tests."""

    choice: ConnectionChoice | None
    excluded: tuple[ExcludedConnection, ...]

    def explain(self) -> str:
        """A short sentence that explains the choice, or every reason there is none."""
        if self.choice is not None:
            return self.choice.why
        if not self.excluded:
            return "No connection was given for this model."
        parts = []
        for entry in self.excluded:
            if entry.reason == "connection_policy":
                # Never name a provider or connection that a narrowed key cannot see.
                parts.append(
                    "connection_policy: A connection is not allowed by the connection policy"
                    " in force."
                )
            else:
                parts.append(
                    f"{entry.provider_id or str(entry.connection_id)} ({entry.reason}): {entry.why}"
                )
        return "No connection can serve this request: " + "; ".join(parts) + "."


@dataclass(frozen=True)
class FailoverDecision:
    """Whether a failed call may move to another connection, and where."""

    choice: ConnectionChoice | None
    allowed: bool
    reason: str


@dataclass(frozen=True)
class _Blocked:
    reason: str
    why: str


@dataclass(frozen=True)
class _Candidate:
    connection: Connection
    provider: Provider
    offer: Offer
    door: Door
    paid_by: PaidBy
    price: TokenPrice | None
    plan: PlanState
    translated: bool = False


def _utc(when: datetime) -> datetime:
    return when.replace(tzinfo=UTC) if when.tzinfo is None else when.astimezone(UTC)


def _label(connection: Connection, provider: Provider) -> str:
    return connection.label.strip() or provider.name


def _url_parts(url: str) -> SplitResult | None:
    """The parsed https URL, or None when it is malformed or not a plain https address."""
    try:
        parts = urlsplit(url.strip())
        _ = parts.port  # Raises ValueError for a malformed port.
    except ValueError:
        return None
    if parts.scheme.lower() != "https" or not parts.hostname:
        return None
    if parts.username or parts.password or parts.query or parts.fragment:
        return None
    return parts


def _host_counts() -> dict[str, int]:
    counts: dict[str, int] = {}
    for provider in BY_ID.values():
        parts = _url_parts(provider.base_url)
        if parts is not None and parts.hostname is not None:
            host = parts.hostname.lower()
            counts[host] = counts.get(host, 0) + 1
    return counts


_HOST_COUNTS = _host_counts()


def _base_url_matches(door_url: str, provider_url: str) -> bool:
    """Whether a door points at this provider.

    Both URLs must be plain https addresses with a host, no credentials, query or fragment.
    Their hosts and ports must be equal and their paths must match exactly after trailing
    slashes are removed. A bare-host door is also allowed when that host belongs to only one
    provider in :data:`BY_ID`: Anthropic's reader records ``https://api.anthropic.com`` while
    the connection's request base is ``https://api.anthropic.com/v1``. A missing host, a
    different host, a shared host with no path, or a different/nested path does not match.
    """
    door = _url_parts(door_url)
    provider = _url_parts(provider_url)
    if door is None or provider is None:
        return False
    assert door.hostname is not None and provider.hostname is not None  # noqa: S101
    if door.hostname.lower() != provider.hostname.lower() or door.port != provider.port:
        return False
    door_path = door.path.rstrip("/")
    provider_path = provider.path.rstrip("/")
    if door_path == provider_path:
        return True
    return door_path == "" and _HOST_COUNTS.get(door.hostname.lower(), 0) == 1


def _hours_match(hours: Hours, now: datetime) -> bool:
    at = _utc(now)
    day_index = at.weekday()
    minute = at.hour * 60 + at.minute
    if hours.end > hours.start:
        inside = hours.start <= minute < hours.end
        day = _DAYS[day_index]
    elif hours.start == hours.end:
        # start == end covers the whole day.
        inside = True
        day = _DAYS[day_index]
    elif minute >= hours.start:
        inside = True
        day = _DAYS[day_index]
    elif minute < hours.end:
        # An end before its start is the next day, so this part belongs to yesterday's window.
        inside = True
        day = _DAYS[(day_index - 1) % 7]
    else:
        inside = False
        day = _DAYS[day_index]
    if not inside:
        return False
    return not hours.days or day in hours.days


def _usable_price_line(price: Price, now: datetime) -> bool:
    """Whether a price line is usable for ordinary comparison at this time.

    Lines under a tier, batch, region, detail or cache duration are left out, matching
    ``offer_card._left_out``. Lines whose hours do not include ``now`` are also left out.
    """
    when = price.when
    if price.per != "million_tokens":
        return False
    if (
        when.tier is not None
        or when.batch is True
        or when.region is not None
        or when.detail is not None
        or when.kept_minutes is not None
    ):
        return False
    if when.hours and not any(_hours_match(hours, now) for hours in when.hours):
        return False
    return True


def _price_for(offer: Offer, what: str, input_tokens: int, now: datetime) -> Decimal | None:
    """The USD per million tokens for ``what`` (input or output) for this request."""
    lines = [
        price for price in offer.prices if price.what == what and _usable_price_line(price, now)
    ]
    long_lines = [
        price
        for price in lines
        if price.when.above_tokens is not None
        and input_tokens >= shortest_long_prompt(offer.connection, price.when.above_tokens)
    ]
    if long_lines:
        highest = max(
            price.when.above_tokens for price in long_lines if price.when.above_tokens is not None
        )
        chosen = [price for price in long_lines if price.when.above_tokens == highest]
    else:
        base = [price for price in lines if price.when.above_tokens is None]
        if not base:
            return None
        timed = [price for price in base if price.when.hours]
        chosen = timed or base
    # More than one applicable line is unusual. Take the dearest so we never compare with a
    # cheaper unusual price.
    return max(price.usd for price in chosen)


def price_for_request(
    offer: Offer,
    input_tokens: int,
    output_tokens: int,
    now: datetime,
) -> TokenPrice | None:
    """The applicable input/output price lines and exact cost for this request.

    Returns None when either input or output price is unknown, so the offer cannot be compared
    by price. ``cost_usd`` is computed with exact Decimal arithmetic, never floats.
    """
    if input_tokens < 0 or output_tokens < 0:
        raise ValueError("token counts must not be negative")
    input_price = _price_for(offer, "input", input_tokens, now)
    output_price = _price_for(offer, "output", input_tokens, now)
    if input_price is None or output_price is None:
        return None
    with localcontext() as context:
        context.prec = _PRECISION
        cost = (
            Decimal(input_tokens) * input_price + Decimal(output_tokens) * output_price
        ) / _MILLION
    return TokenPrice(input_price, output_price, cost)


def effective_output_tokens(request: RequestFacts, offer: Offer) -> int:
    """The output the request may ask of this offer.

    When the caller did not give an output limit, the default is capped by the offer's own
    output limit, so a model with a smaller limit is not chosen for more than it can answer.
    """
    if request.output_default and offer.limits.output is not None:
        return min(request.output_tokens, offer.limits.output)
    return request.output_tokens


def costs_nothing(offer: Offer) -> bool:
    """Whether every price of an offer is zero, the prompt's and the answer's among them.

    A price the reader dropped or did not know is unknown, and unknown is never free.
    """
    if any(path.startswith(("pricing", "cost")) for path in offer.not_understood):
        return False
    named = {price.what for price in offer.prices}
    return {"input", "output"} <= named and all(price.usd == 0 for price in offer.prices)


def _privacy_blocked(request: RequestFacts, offer: Offer) -> _Blocked | None:
    if not request.no_training:
        return None
    trains = offer.privacy.trains_on_data
    keeps = offer.privacy.keeps_data
    if trains == "none" and keeps == "none":
        return None
    problems: list[str] = []
    if trains != "none":
        problems.append(f"trains_on_data={trains if trains is not None else 'unknown'}")
    if keeps != "none":
        problems.append(f"keeps_data={keeps if keeps is not None else 'unknown'}")
    return _Blocked(
        "privacy_rule",
        "The workspace refuses hosts that store prompts or train on them ("
        + ", ".join(problems)
        + ").",
    )


def _check_offer(
    request: RequestFacts,
    connection: Connection,
    provider: Provider,
    offer: Offer,
    *,
    named: bool,
) -> tuple[Door, TokenPrice | None] | _Blocked:
    wanted = request.format
    native = wanted in provider.formats and any(door.format == wanted for door in offer.doors)
    if (
        not native
        and wanted != "chat_completions"
        and "chat_completions" in provider.formats
        and any(door.format == "chat_completions" for door in offer.doors)
    ):
        if request.untranslatable is not None:
            return _Blocked(
                "cannot_translate",
                f"{provider.name} takes this model only as chat, and {request.untranslatable}.",
            )
        request = replace(request, format="chat_completions")
    if request.format not in provider.formats:
        return _Blocked(
            "format_not_supported",
            f"{provider.name} does not answer in {request.format}.",
        )
    matching_format = [door for door in offer.doors if door.format == request.format]
    if not matching_format:
        return _Blocked(
            "no_door_for_format",
            f"The offer has no door for {request.format}.",
        )
    door = next(
        (
            door
            for door in matching_format
            if _base_url_matches(door.base_url, provider.url_for(request.format))
        ),
        None,
    )
    if door is None:
        return _Blocked(
            "door_base_url_mismatch",
            f"The offer's {request.format} door does not point at"
            f" {provider.url_for(request.format)}.",
        )

    privacy = _privacy_blocked(request, offer)
    if privacy is not None:
        return privacy

    limits = offer.limits
    output = effective_output_tokens(request, offer)
    if limits.context is None:
        return _Blocked("context_window_unknown", "The offer does not give a context window.")
    total = request.input_tokens + output
    if total > limits.context:
        return _Blocked(
            "too_long_for_context",
            f"The request needs {total} tokens but the context window is {limits.context}.",
        )
    if limits.input is not None and request.input_tokens > limits.input:
        return _Blocked(
            "input_too_long",
            f"The request has {request.input_tokens} input tokens but the input limit is"
            f" {limits.input}.",
        )
    if limits.output is None:
        return _Blocked("output_limit_unknown", "The offer does not give an output limit.")
    if output > limits.output:
        return _Blocked(
            "output_too_long",
            f"The request asks for {output} output tokens but the limit is {limits.output}.",
        )

    if request.tools:
        if offer.can.tools is None:
            return _Blocked("tools_unknown", "The offer does not say whether tools are supported.")
        if not offer.can.tools:
            return _Blocked("no_tools", "The offer does not support tools.")
    if request.structured_output:
        if offer.can.structured_output is None:
            return _Blocked(
                "structured_output_unknown",
                "The offer does not say whether structured output is supported.",
            )
        if not offer.can.structured_output:
            return _Blocked("no_structured_output", "The offer does not support structured output.")

    for kind in sorted(request.reads):
        if offer.reads is None or kind not in offer.reads:
            return _Blocked(
                f"cannot_read_{kind}",
                f"The offer cannot read {kind} input.",
            )
    for kind in sorted(request.writes):
        if offer.writes is None or kind not in offer.writes:
            return _Blocked(
                f"cannot_write_{kind}",
                f"The offer cannot write {kind} output.",
            )

    price: TokenPrice | None = None
    if provider.paid_by == "use":
        if not connection.auto_switch and not named:
            return _Blocked(
                "auto_switch_off",
                f"{_label(connection, provider)} is paid by use, its auto-switch is off and it"
                " was not named, so it is not used automatically.",
            )
        price = price_for_request(offer, request.input_tokens, output, request.now)
    return door, price


def _model_names(offer: Offer) -> frozenset[str]:
    """Every exact name that proves which model an offer is for."""
    names = {offer.id}
    if "/" not in offer.id and offer.maker:
        names.add(f"{offer.maker}/{offer.id}")
    if offer.canonical_id:
        names.add(offer.canonical_id)
    return frozenset(names)


def _one_model(offers: Sequence[Offer]) -> None:
    if not offers:
        return
    common = _model_names(offers[0])
    for offer in offers[1:]:
        common = common & _model_names(offer)
    if not common:
        models = {offer.id for offer in offers}
        raise ValueError("offers must all be for one model, got: " + ", ".join(sorted(models)))


def _excluded(connection: Connection, blocked: _Blocked) -> ExcludedConnection:
    return ExcludedConnection(
        connection_id=connection.id,
        provider_id=connection.provider,
        reason=blocked.reason,
        why=blocked.why,
    )


def _candidate_for(
    request: RequestFacts,
    connection: Connection,
    offers: Sequence[Offer],
    plans: Mapping[uuid.UUID, PlanState],
) -> _Candidate | ExcludedConnection:
    provider = BY_ID.get(connection.provider)
    if provider is None:
        return _excluded(
            connection,
            _Blocked("unknown_provider", f"Provider {connection.provider!r} is not known."),
        )
    label = _label(connection, provider)
    if not connection.enabled:
        return _excluded(
            connection,
            _Blocked("disabled", f"{label} is turned off."),
        )
    if connection.id in request.refused:
        return _excluded(
            connection,
            _Blocked("refused", f"{label} was refused for this request."),
        )
    if connection.id in request.resting:
        return _excluded(
            connection,
            _Blocked("resting", f"{label} is resting after a recent failure."),
        )

    plan = plans.get(connection.id, PlanState())
    matching = [offer for offer in offers if offer.connection == connection.provider]
    # Money ran out: an empty balance, or a refusal that proved it. It stops only what costs.
    no_money = plan.no_money or not plan.used_up
    if plan.exhausted and no_money and provider.paid_by == "use":
        free = [offer for offer in matching if costs_nothing(offer)]
        matching, plan = (free, PlanState()) if free else (matching, plan)
    if plan.exhausted:
        when = "" if plan.renews_at is None else f" until {_utc(plan.renews_at).isoformat()}"
        if provider.paid_by == "plan":
            return _excluded(
                connection,
                _Blocked(
                    "plan_used_up",
                    f"{label} has no plan allowance left{when}.",
                ),
            )
        return _excluded(
            connection,
            _Blocked(
                "connection_used_up",
                f"{label} has no allowance left{when}.",
            ),
        )

    if not matching:
        return _excluded(
            connection,
            _Blocked(
                "no_offer",
                f"There is no offer of this model through {provider.name}.",
            ),
        )

    named = request.named_connection == connection.id
    first_block: _Blocked | None = None
    for offer in sorted(matching, key=lambda o: all(d.format != request.format for d in o.doors)):
        checked = _check_offer(request, connection, provider, offer, named=named)
        if isinstance(checked, _Blocked):
            if first_block is None:
                first_block = checked
            continue
        door, price = checked
        return _Candidate(
            translated=door.format != request.format,
            connection=connection,
            provider=provider,
            offer=offer,
            door=door,
            paid_by=provider.paid_by,
            price=price,
            plan=plan,
        )
    assert first_block is not None  # noqa: S101 - matching is non-empty and every try blocked
    return _excluded(connection, first_block)


def _connection_key(candidate: _Candidate) -> tuple[int, str, str]:
    return (
        candidate.connection.position,
        str(candidate.connection.id),
        candidate.offer.id,
    )


def _plan_key(candidate: _Candidate) -> tuple[int, datetime, bool, int, str, str]:
    when = candidate.plan.renews_at
    return (
        0 if when is not None else 1,
        _utc(when) if when is not None else _EPOCH,
        candidate.translated,
        candidate.connection.position,
        str(candidate.connection.id),
        candidate.offer.id,
    )


def _paid_key(candidate: _Candidate) -> tuple[int, Decimal, bool, int, str, str]:
    cost = None if candidate.price is None else candidate.price.cost_usd
    return (
        0 if cost is not None else 1,
        cost if cost is not None else Decimal(0),
        candidate.translated,
        candidate.connection.position,
        str(candidate.connection.id),
        candidate.offer.id,
    )


def _why_named(candidate: _Candidate) -> str:
    return f"{_label(candidate.connection, candidate.provider)} was named for this request."


def _why_conversation(candidate: _Candidate) -> str:
    return (
        f"{_label(candidate.connection, candidate.provider)} is already serving this"
        " conversation, keeping its cache."
    )


def _why_back(candidate: _Candidate) -> str:
    return (
        f"{_label(candidate.connection, candidate.provider)} is a plan that can serve again, so"
        " this conversation moved back to it."
    )


def _why_plan(candidate: _Candidate) -> str:
    label = _label(candidate.connection, candidate.provider)
    if candidate.plan.renews_at is None:
        return f"{label} is a plan with allowance left; its renewal time is unknown."
    return (
        f"{label} is a plan with allowance left that renews soonest, at"
        f" {_utc(candidate.plan.renews_at).isoformat()}."
    )


def _why_paid(candidate: _Candidate) -> str:
    label = _label(candidate.connection, candidate.provider)
    if candidate.price is None:
        return (
            f"{label} is a paid-by-use connection with a price that is unknown; no known-price"
            " paid-by-use connection was available."
        )
    return (
        f"{label} is the cheapest paid-by-use connection at ${_usd(candidate.price.cost_usd)}"
        f" for this request (${candidate.price.input_usd_per_million} input and"
        f" ${candidate.price.output_usd_per_million} output per million tokens)."
    )


def _usd(amount: Decimal) -> str:
    return format(amount.normalize(), "f")


def _choice(
    candidate: _Candidate,
    reason: ChoiceReason,
    why: str,
    policy: ConnectionPolicy | None = None,
    *,
    named: bool = False,
) -> ConnectionChoice:
    effect: str | None = None
    rank: int | None = None
    target: dict[str, str] | None = None
    if policy is not None:
        found = policy.match(candidate.provider.id)
        if named:
            found = PolicyMatch("named", found.rank, found.target)
        effect, rank, target = found.effect, found.rank, found.target
    return ConnectionChoice(
        translated=candidate.translated,
        connection_id=candidate.connection.id,
        provider_id=candidate.provider.id,
        offer=candidate.offer,
        base_url=candidate.door.base_url,
        reason=reason,
        paid_by=candidate.paid_by,
        why=why,
        policy_effect=effect,
        policy_rank=rank,
        policy_target=target,
    )


def diagnose_connections(
    request: RequestFacts,
    connections: Sequence[Connection],
    offers: Sequence[Offer],
    plans: Mapping[uuid.UUID, PlanState] | None = None,
) -> ChoiceDiagnosis:
    """Choose a connection for one model and list every connection that was ruled out.

    ``offers`` must all be for the same model; their ``offer.connection`` is matched against
    ``connection.provider``. If several offers for one connection exist, the first eligible one
    in the sequence is used. All connections must belong to one workspace; mixing workspaces
    raises ``ValueError`` so one workspace can never be served by another's connection.
    """
    _one_model(offers)
    workspaces = {connection.workspace for connection in connections}
    if len(workspaces) > 1:
        raise ValueError("connections must all belong to one workspace")
    plan_states: Mapping[uuid.UUID, PlanState] = plans or {}
    policy = request.connection_policy
    allowed = policy.allowed_providers
    excluded: list[ExcludedConnection] = []
    candidates: list[_Candidate] = []
    policy_blocked: set[uuid.UUID] = set()
    for connection in connections:
        if allowed is not None and connection.provider not in allowed:
            provider = BY_ID.get(connection.provider)
            label = provider.name if provider is not None else connection.provider
            excluded.append(
                ExcludedConnection(
                    connection_id=connection.id,
                    provider_id=connection.provider,
                    reason="connection_policy",
                    why=f"{label} is not allowed by the workspace's connection policy.",
                )
            )
            policy_blocked.add(connection.id)
            continue
        found = _candidate_for(request, connection, offers, plan_states)
        if isinstance(found, ExcludedConnection):
            excluded.append(found)
        else:
            candidates.append(found)

    named_id = request.named_connection
    if named_id is not None:
        # An explicit name is never silently replaced by another connection: it is either
        # eligible and chosen, or this request has no choice.
        if not any(connection.id == named_id for connection in connections):
            excluded.append(
                ExcludedConnection(
                    connection_id=named_id,
                    provider_id="",
                    reason="named_connection_not_found",
                    why="The named connection is not one of this workspace's connections.",
                )
            )
            return ChoiceDiagnosis(None, tuple(excluded))
        if named_id in policy_blocked:
            return ChoiceDiagnosis(None, tuple(excluded))
        named = [c for c in candidates if c.connection.id == named_id]
        if named:
            best = min(named, key=_connection_key)
            return ChoiceDiagnosis(
                _choice(best, "named_connection", _why_named(best), policy, named=True),
                tuple(excluded),
            )
        return ChoiceDiagnosis(None, tuple(excluded))

    # prefer is a ranking tier, not an allowlist. If any preferred connection is eligible, only
    # the best preferred rank competes; otherwise every eligible connection is the fallback tier.
    if policy.mode == "prefer":
        preferred = [
            (policy.preferred[c.provider.id][0], c)
            for c in candidates
            if c.provider.id in policy.preferred
        ]
        if preferred:
            best_rank = min(rank for rank, _ in preferred)
            candidates = [candidate for rank, candidate in preferred if rank == best_rank]

    conversation_id = request.conversation_connection
    if conversation_id is not None:
        sticky = [c for c in candidates if c.connection.id == conversation_id]
        if sticky:
            best = min(sticky, key=_connection_key)
            plans_open = [c for c in candidates if c.paid_by == "plan"]
            if request.may_move_back and best.paid_by == "use" and plans_open:
                renewed = min(plans_open, key=_plan_key)
                return ChoiceDiagnosis(
                    _choice(renewed, "back_to_plan", _why_back(renewed), policy),
                    tuple(excluded),
                )
            return ChoiceDiagnosis(
                _choice(best, "same_conversation", _why_conversation(best), policy),
                tuple(excluded),
            )

    plan_candidates = [c for c in candidates if c.paid_by == "plan"]
    if plan_candidates:
        best_plan = min(plan_candidates, key=_plan_key)
        return ChoiceDiagnosis(
            _choice(best_plan, "plan_renews_soonest", _why_plan(best_plan), policy),
            tuple(excluded),
        )

    paid_candidates = [c for c in candidates if c.paid_by == "use"]
    if paid_candidates:
        best_paid = min(paid_candidates, key=_paid_key)
        return ChoiceDiagnosis(
            _choice(best_paid, "cheapest_paid_by_use", _why_paid(best_paid), policy),
            tuple(excluded),
        )

    return ChoiceDiagnosis(None, tuple(excluded))


def choose_connection(
    request: RequestFacts,
    connections: Sequence[Connection],
    offers: Sequence[Offer],
    plans: Mapping[uuid.UUID, PlanState] | None = None,
) -> ConnectionChoice | None:
    """The chosen connection, or None when no connection can serve this request."""
    return diagnose_connections(request, connections, offers, plans).choice


def excluded_connections(
    request: RequestFacts,
    connections: Sequence[Connection],
    offers: Sequence[Offer],
    plans: Mapping[uuid.UUID, PlanState] | None = None,
) -> tuple[ExcludedConnection, ...]:
    """Every connection ruled out for this request, with its reason."""
    return diagnose_connections(request, connections, offers, plans).excluded


def as_new_conversation(request: RequestFacts) -> RequestFacts:
    """The same request with no conversation to stay on.

    A plan is preferred over paid-by-use for a new conversation. An ongoing conversation keeps
    its sticky connection when the caller still passes ``conversation_connection``, unless it is
    paid by use and ``may_move_back`` lets it return to a plan. ``ORDERING`` exposes that order.
    """
    return replace(request, conversation_connection=None)


def failover_blocked_reason(
    *,
    answer_bytes_arrived: bool,
    certainly_unbilled: bool,
) -> str | None:
    """Why failover is not allowed, or None when it is allowed.

    Failover is allowed only before any answer bytes arrived and only when the failed call is
    certainly unbilled. Unknown billing is treated as billed.
    """
    if answer_bytes_arrived:
        return "answer_bytes_arrived"
    if not certainly_unbilled:
        return "billing_uncertain"
    return None


def failover_decision(
    request: RequestFacts,
    connections: Sequence[Connection],
    offers: Sequence[Offer],
    *,
    failed_connection: uuid.UUID,
    answer_bytes_arrived: bool,
    certainly_unbilled: bool,
    plans: Mapping[uuid.UUID, PlanState] | None = None,
) -> FailoverDecision:
    """The next eligible connection for the same model after one failed.

    Never switches model: ``offers`` must all be for the model already chosen. Returns no
    choice after any answer bytes arrived, when billing is uncertain, or when no other
    connection can serve this request.
    """
    blocked = failover_blocked_reason(
        answer_bytes_arrived=answer_bytes_arrived,
        certainly_unbilled=certainly_unbilled,
    )
    if blocked is not None:
        return FailoverDecision(None, False, blocked)
    # After a named connection is certainly refused, same-model failover may try the next
    # eligible connection for that model.
    request = replace(request, named_connection=None)
    others = [connection for connection in connections if connection.id != failed_connection]
    diagnosis = diagnose_connections(request, others, offers, plans)
    if diagnosis.choice is None:
        return FailoverDecision(None, False, "no_other_connection")
    return FailoverDecision(diagnosis.choice, True, diagnosis.choice.reason)


def failover_connection(
    request: RequestFacts,
    connections: Sequence[Connection],
    offers: Sequence[Offer],
    *,
    failed_connection: uuid.UUID,
    answer_bytes_arrived: bool,
    certainly_unbilled: bool,
    plans: Mapping[uuid.UUID, PlanState] | None = None,
) -> ConnectionChoice | None:
    """The next eligible connection, or None when failover is not allowed or possible."""
    return failover_decision(
        request,
        connections,
        offers,
        failed_connection=failed_connection,
        answer_bytes_arrived=answer_bytes_arrived,
        certainly_unbilled=certainly_unbilled,
        plans=plans,
    ).choice
