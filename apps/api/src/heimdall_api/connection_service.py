"""Resolve a workspace's connections for a chosen model and build its ephemeral route.

Nothing here is used for a workspace that has no stored connections: :meth:`resolve` returns
``None`` then, so the original single provider path carries on unchanged.

For a workspace with stored connections the service:

1. reads every stored connection (disabled ones included, so the chooser can rule them out and
   explain why);
2. reads the offers of each connection's own provider and keeps only those that provably match the
   chosen model by card identity (never by a display name);
3. reads the workspace's plan snapshots and turns availability at request time into the chooser's
   plan state;
4. asks :func:`choosing.diagnose_connections` to pick the connection;
5. decrypts only the chosen connection's key, with that connection's own provider base URL.

The route is ephemeral and never placed on a decision, receipt or log line.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Any

import httpx

from .adapters import Adapter, Route, adapter_for
from .catalog import Unusable
from .choosing import (
    ChoiceDiagnosis,
    ConnectionChoice,
    RequestFacts,
    diagnose_connections,
    effective_output_tokens,
    failover_decision,
)
from .choosing import (
    PlanState as ChoosingPlanState,
)
from .connection_policy import ConnectionPolicy
from .connections import BY_ID, Connection, ConnectionStore, FormatName
from .errors import ApiError, invalid
from .live import DEFAULT_OUTPUT_TOKENS, LiveRouter
from .offer import Media, Offer
from .offer_catalog import OfferCatalog, build_offer_catalog, model_for_offer
from .offer_matching import group_offers
from .offer_store import OfferStore
from .plan_usage import (
    DEFAULT_BACKOFF,
    BackoffSchedule,
    PlanSnapshot,
    PlanUsageStore,
    availability_at,
    effective_at,
)
from .plan_usage import PlanState as UsagePlanState
from .routing import Ask

NAMED_CONNECTION_HEADER = "Heimdall-Connection"
"""Optional header naming one connection by its UUID. A malformed value is a 400."""
NO_SUITABLE_CONNECTION = "NO_SUITABLE_CONNECTION"
CONNECTION_NOT_ALLOWED = "CONNECTION_NOT_ALLOWED"
MOST_EXPLANATION = 1000

_FORMATS: Mapping[str, FormatName] = {
    "chat": "chat_completions",
    "chat_completions": "chat_completions",
    "messages": "messages",
    "responses": "responses",
}
_MEDIA: Mapping[str, Media] = {
    "image": "image",
    "audio": "audio",
    "video": "video",
    "file": "file",
    "document": "file",
}


def format_name(name: str) -> FormatName:
    """The provider format name for one of Heimdall's request formats."""
    found = _FORMATS.get(name)
    if found is None:
        raise ValueError(f"unknown request format: {name!r}")
    return found


def named_connection(value: str | None) -> uuid.UUID | None:
    """The connection id from the optional ``Heimdall-Connection`` header, or None.

    A non-empty value that is not a UUID is refused with a 400.
    """
    if value is None or not value.strip():
        return None
    try:
        return uuid.UUID(value.strip())
    except (ValueError, AttributeError) as exc:
        raise invalid(f"{NAMED_CONNECTION_HEADER} must be a valid connection id.") from exc


def media_needs(needs: Sequence[str] | frozenset[str]) -> frozenset[Media]:
    """What a request needs besides text, named as offers name it.

    Heimdall's Messages format calls files ``document``; offers use ``file``.
    """
    found: set[Media] = set()
    for need in needs:
        if need == "text":
            continue
        kind = _MEDIA.get(need)
        if kind is not None:
            found.add(kind)
    return frozenset(found)


def facts_for_request(
    *,
    request_format: str,
    now: datetime,
    ask: Ask,
    no_training: bool = False,
    named_connection: uuid.UUID | None = None,
    conversation_connection: uuid.UUID | None = None,
    refused: frozenset[uuid.UUID] = frozenset(),
    resting: frozenset[uuid.UUID] = frozenset(),
    connection_policy: ConnectionPolicy | None = None,
) -> RequestFacts:
    """What the chooser knows about one request."""
    return RequestFacts(
        format=format_name(request_format),
        now=now,
        input_tokens=ask.input_tokens,
        output_tokens=(ask.output_limit if ask.output_limit is not None else DEFAULT_OUTPUT_TOKENS),
        reads=media_needs(ask.turns.needs),
        writes=frozenset(),
        tools=ask.turns.tools > 0,
        structured_output=ask.turns.json_schema,
        no_training=no_training,
        named_connection=named_connection,
        conversation_connection=conversation_connection,
        refused=refused,
        resting=resting,
        output_default=ask.output_limit is None,
        connection_policy=connection_policy or ConnectionPolicy(),
    )


def plan_states(
    snapshots: Sequence[PlanSnapshot],
    now: datetime,
    *,
    backoff: BackoffSchedule = DEFAULT_BACKOFF,
) -> dict[uuid.UUID, ChoosingPlanState]:
    """Convert stored plan snapshots into the chooser's plan state at request time.

    UNKNOWN, LIMITED and EXHAUSTED connections are excluded until ``availability.available``
    (their due time, next check time or renewal time), for both plan and paid connections. An
    available plan keeps its remaining amount and renewal time. A plan with no stored snapshot
    stays absent and is treated by the chooser as having allowance left with an unknown renewal
    time, ordered after every known renewal.
    """
    found: dict[uuid.UUID, ChoosingPlanState] = {}
    for snapshot in snapshots:
        raw = snapshot.connection_id
        if raw is None:
            continue
        try:
            connection_id = raw if isinstance(raw, uuid.UUID) else uuid.UUID(str(raw))
        except (ValueError, AttributeError):
            continue
        availability = availability_at(snapshot, now, backoff=backoff)
        effective = effective_at(snapshot, now, backoff=backoff)
        found[connection_id] = ChoosingPlanState(
            used_up=not availability.available,
            remaining=(effective.remaining if availability.state is UsagePlanState.OK else None),
            renews_at=availability.renews_at,
        )
    return found


def _cards_from_offers(offers: Sequence[Offer], model: str) -> list[dict[str, Any]]:
    """Card identities built from each offer's own stated provider when no catalog cards exist.

    This is only for pool mode (no scorecard loaded). It still goes through offer matching's
    exact rules, so an offer that does not state one consistent provider, or has a different
    variant, does not match.
    """
    seen: set[tuple[str, str]] = set()
    cards: list[dict[str, Any]] = []
    for offer in offers:
        provider = offer.maker
        if provider is None:
            provider, slash, _ = offer.id.partition("/")
            if not slash:
                continue
        if not provider:
            continue
        key = (model, provider)
        if key in seen:
            continue
        seen.add(key)
        cards.append({"model_id": model, "provider": provider})
    return cards


def offers_for_model(
    offers: Sequence[Offer],
    model: str,
    cards: Sequence[Mapping[str, Any]] = (),
) -> tuple[Offer, ...]:
    """Only the offers that provably match ``model``, using offer matching's own rules."""
    if not offers:
        return ()
    card_list: Sequence[Mapping[str, Any]] = cards or _cards_from_offers(offers, model)
    if not card_list:
        return ()
    groups = group_offers(offers, card_list)
    return tuple(offer for group in groups if group.model_id == model for offer in group.offers)


def payload_for_offer(payload: bytes, offer: Offer) -> bytes:
    """The request body with the chosen offer's own model name, when it differs.

    The model choice stays the same card; only the provider's spelling of it changes.
    """
    try:
        data = json.loads(payload)
    except (ValueError, TypeError, RecursionError):
        return payload
    if not isinstance(data, dict) or data.get("model") == offer.id:
        return payload
    data["model"] = offer.id
    try:
        return json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()
    except (ValueError, TypeError, RecursionError):
        return payload


@dataclass(frozen=True)
class Serving:
    """One chosen connection with everything needed to fail over to another for the same model."""

    workspace: str
    model: str
    facts: RequestFacts
    connections: tuple[Connection, ...]
    offers: tuple[Offer, ...]
    plans: Mapping[uuid.UUID, ChoosingPlanState]
    choice: ConnectionChoice
    route: Route
    tried: frozenset[uuid.UUID] = frozenset()
    fallback: bool = False
    """Whether the chosen paid connection serves because a plan connection was used up."""
    card: Mapping[str, Any] | None = None
    """The matched scorecard card for this model, when one exists."""


class ConnectionService:
    """Workspace connections for the request path, with the stores injectable for tests."""

    def __init__(
        self,
        connections: ConnectionStore,
        offers: OfferStore | None = None,
        plans: PlanUsageStore | None = None,
        *,
        cards: Sequence[Mapping[str, Any]] = (),
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        backoff: BackoffSchedule = DEFAULT_BACKOFF,
    ) -> None:
        self._connections = connections
        self._offers = offers
        self._plans = plans
        self._cards = tuple(cards)
        self._clock = clock
        self._backoff = backoff

    def _now(self) -> datetime:
        now = self._clock()
        return now.replace(tzinfo=UTC) if now.tzinfo is None else now.astimezone(UTC)

    def _card_for(self, model: str) -> Mapping[str, Any] | None:
        return next((card for card in self._cards if card.get("model_id") == model), None)

    def _offer_problem(
        self, offer: Offer, model: str, card: Mapping[str, Any] | None
    ) -> str | None:
        try:
            model_for_offer(offer, card, model_id=model)
        except Unusable as exc:
            return f"{offer.connection}/{offer.id}: {exc}"
        except (KeyError, TypeError, ValueError, ArithmeticError, AttributeError) as exc:
            return f"{offer.connection}/{offer.id}: {type(exc).__name__}"
        return None

    def _usable_offers(
        self, offers: Sequence[Offer], model: str, card: Mapping[str, Any] | None
    ) -> tuple[tuple[Offer, ...], tuple[str, ...]]:
        usable: list[Offer] = []
        problems: list[str] = []
        for offer in offers:
            problem = self._offer_problem(offer, model, card)
            if problem is None:
                usable.append(offer)
            else:
                problems.append(problem)
        return tuple(usable), tuple(problems)

    async def resolve(
        self,
        workspace: str,
        *,
        model: str,
        format_name: str,
        ask: Ask,
        no_training: bool = False,
        named_connection: uuid.UUID | None = None,
        conversation_connection: uuid.UUID | None = None,
        connection_policy: ConnectionPolicy | None = None,
    ) -> Serving | None:
        """The connection to serve ``model``, or None when the workspace has none stored."""
        policy = connection_policy or ConnectionPolicy()
        stored = tuple(await self._connections.every(workspace))
        _refuse_named_outside_policy(stored, policy, named_connection)
        if not stored and named_connection is None:
            if policy.allowed_providers is not None:
                raise ApiError(
                    503,
                    NO_SUITABLE_CONNECTION,
                    f"No connection can serve {model}: no stored connection is allowed by the"
                    " connection policy.",
                )
            return None
        now = self._now()
        facts = facts_for_request(
            request_format=format_name,
            now=now,
            ask=ask,
            no_training=no_training,
            named_connection=named_connection,
            conversation_connection=conversation_connection,
            connection_policy=policy,
        )
        card = self._card_for(model)
        usable, problems = self._usable_offers(
            await self._offers_of_workspace(stored, model), model, card
        )
        plans: Mapping[uuid.UUID, ChoosingPlanState] = {}
        if stored and self._plans is not None:
            plans = plan_states(
                await self._plans.for_workspace(workspace, at=now), now, backoff=self._backoff
            )
        diagnosis = diagnose_connections(facts, stored, usable, plans)
        if diagnosis.choice is None:
            if problems and not usable:
                raise _unusable_offers(model, problems)
            raise _no_connection(model, diagnosis)
        chosen = diagnosis.choice
        chosen_facts = replace(facts, output_tokens=effective_output_tokens(facts, chosen.offer))
        route = await self._route(workspace, chosen)
        fallback = chosen.paid_by == "use" and any(
            entry.reason == "plan_used_up" for entry in diagnosis.excluded
        )
        return Serving(
            workspace=workspace,
            model=model,
            facts=chosen_facts,
            connections=stored,
            offers=usable,
            plans=plans,
            choice=chosen,
            route=route,
            fallback=fallback,
            card=card,
        )

    async def with_offers(
        self,
        live: LiveRouter,
        workspace: str,
        *,
        format_name: str,
        ask: Ask,
        no_training: bool = False,
        named_connection: uuid.UUID | None = None,
        conversation_connection: uuid.UUID | None = None,
        connection_policy: ConnectionPolicy | None = None,
    ) -> LiveRouter:
        """The router view for this workspace's connections, or ``live`` when it has none.

        Stored offers are matched to catalog cards by exact identity, so a model's cost and
        eligibility are those of its best eligible connection.
        """
        policy = connection_policy or ConnectionPolicy()
        stored = tuple(await self._connections.every(workspace))
        _refuse_named_outside_policy(stored, policy, named_connection)
        if not stored:
            return live
        now = self._now()
        facts = facts_for_request(
            request_format=format_name,
            now=now,
            ask=ask,
            no_training=no_training,
            named_connection=named_connection,
            conversation_connection=conversation_connection,
            connection_policy=policy,
        )
        offers = await self._stored_offers(stored)
        catalog = build_offer_catalog(offers, self._cards)
        plans: Mapping[uuid.UUID, ChoosingPlanState] = {}
        if self._plans is not None:
            plans = plan_states(
                await self._plans.for_workspace(workspace, at=now), now, backoff=self._backoff
            )
        return live.with_offers(catalog, request=facts, connections=stored, plans=plans)

    async def failover(self, serving: Serving) -> Serving | None:
        """The next eligible connection for the same model, or None.

        Only used for a ``ProviderRefused`` before any answer bytes arrived, so the call is
        certainly unbilled. Never changes the model.
        """
        refused = frozenset({*serving.facts.refused, *serving.tried, serving.choice.connection_id})
        facts = replace(serving.facts, refused=refused)
        plans = serving.plans
        if self._plans is not None:
            now = self._now()
            plans = plan_states(
                await self._plans.for_workspace(serving.workspace, at=now),
                now,
                backoff=self._backoff,
            )
        if facts.output_default:
            facts = replace(facts, output_tokens=DEFAULT_OUTPUT_TOKENS)
        decision = failover_decision(
            facts,
            serving.connections,
            serving.offers,
            failed_connection=serving.choice.connection_id,
            answer_bytes_arrived=False,
            certainly_unbilled=True,
            plans=plans,
        )
        if decision.choice is None:
            return None
        route = await self._route(serving.workspace, decision.choice)
        fallback = serving.fallback or (
            serving.choice.paid_by == "plan" and decision.choice.paid_by == "use"
        )
        next_facts = replace(
            facts,
            output_tokens=effective_output_tokens(facts, decision.choice.offer),
        )
        return replace(
            serving,
            facts=next_facts,
            plans=plans,
            choice=decision.choice,
            route=route,
            tried=refused,
            fallback=fallback,
            card=serving.card or self._card_for(serving.model),
        )

    async def _stored_offers(self, stored: Sequence[Connection]) -> tuple[Offer, ...]:
        if self._offers is None:
            return ()
        seen: set[str] = set()
        found: list[Offer] = []
        for connection in stored:
            provider = connection.provider
            if provider in seen or provider not in BY_ID:
                continue
            seen.add(provider)
            found.extend(
                found_offer
                for found_offer in await self._offers.present(provider)
                if found_offer.connection == provider
            )
        return tuple(found)

    async def _offers_of_workspace(
        self, stored: Sequence[Connection], model: str
    ) -> tuple[Offer, ...]:
        return offers_for_model(await self._stored_offers(stored), model, self._cards)

    async def catalog_for(
        self,
        workspace: str,
        *,
        format_name: str,
        ask: Ask,
        no_training: bool = False,
        named_connection: uuid.UUID | None = None,
        conversation_connection: uuid.UUID | None = None,
        connection_policy: ConnectionPolicy | None = None,
    ) -> tuple[
        OfferCatalog,
        tuple[Connection, ...],
        Mapping[uuid.UUID, ChoosingPlanState],
        RequestFacts,
    ]:
        """Every stored offer and plan state, with this request's facts, for model choice."""
        policy = connection_policy or ConnectionPolicy()
        stored = tuple(await self._connections.every(workspace))
        _refuse_named_outside_policy(stored, policy, named_connection)
        now = self._now()
        facts = facts_for_request(
            request_format=format_name,
            now=now,
            ask=ask,
            no_training=no_training,
            named_connection=named_connection,
            conversation_connection=conversation_connection,
            connection_policy=policy,
        )
        plans: Mapping[uuid.UUID, ChoosingPlanState] = {}
        if stored and self._plans is not None:
            plans = plan_states(
                await self._plans.for_workspace(workspace, at=now), now, backoff=self._backoff
            )
        catalog = build_offer_catalog(await self._stored_offers(stored), self._cards)
        return catalog, stored, plans, facts

    async def lookup_adapter(
        self,
        workspace: str,
        connection_id: uuid.UUID,
        provider_name: str,
        client: httpx.AsyncClient,
        idle_timeout_s: float,
    ) -> Adapter:
        """Build the adapter that can look up a past call's cost on its own connection."""
        provider = BY_ID.get(provider_name)
        if provider is None:
            raise ApiError(
                503,
                NO_SUITABLE_CONNECTION,
                f"Connection provider {provider_name!r} is not known.",
            )
        secret = await self._connections.secret_for(workspace, connection_id)
        route = Route(
            connection_id=connection_id,
            provider=provider.id,
            base_url=provider.base_url,
            api_key=secret,
        )
        return adapter_for(client, route, idle_timeout_s)

    async def _route(self, workspace: str, choice: ConnectionChoice) -> Route:
        provider = BY_ID.get(choice.provider_id)
        if provider is None:
            raise ApiError(
                503,
                NO_SUITABLE_CONNECTION,
                f"Connection provider {choice.provider_id!r} is not known.",
            )
        secret = await self._connections.secret_for(workspace, choice.connection_id)
        return Route(
            connection_id=choice.connection_id,
            provider=provider.id,
            base_url=provider.base_url,
            api_key=secret,
        )


def _unusable_offers(model: str, problems: Sequence[str]) -> ApiError:
    explanation = "; ".join(problems)
    if len(explanation) > MOST_EXPLANATION:
        explanation = explanation[: MOST_EXPLANATION - 3] + "..."
    return ApiError(
        503,
        NO_SUITABLE_CONNECTION,
        f"No connection can hold {model}: {explanation}.",
    )


def _refuse_named_outside_policy(
    stored: Sequence[Connection],
    policy: ConnectionPolicy,
    named_connection: uuid.UUID | None,
) -> None:
    """Refuse an explicit header outside the workspace/key connection policy.

    Unknown or foreign ids are not in ``stored`` and keep the normal not-found diagnosis, so
    another workspace's existence is never leaked.
    """
    if named_connection is None:
        return
    allowed = policy.allowed_providers
    if allowed is None:
        return
    found = next((item for item in stored if item.id == named_connection), None)
    if found is None or found.provider in allowed:
        return
    provider = BY_ID.get(found.provider)
    label = provider.name if provider is not None else found.provider
    raise ApiError(
        403,
        CONNECTION_NOT_ALLOWED,
        f"The named connection ({label}) is not allowed by the connection policy in force"
        " for this request.",
    )


def _no_connection(model: str, diagnosis: ChoiceDiagnosis) -> ApiError:
    explanation = diagnosis.explain()
    if len(explanation) > MOST_EXPLANATION:
        explanation = explanation[: MOST_EXPLANATION - 3] + "..."
    return ApiError(
        503,
        NO_SUITABLE_CONNECTION,
        f"No connection can serve {model}. {explanation}",
    )
