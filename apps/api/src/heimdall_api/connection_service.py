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

Where a connection has its own recent model list (`workspace_lists`), that list decides which
models it has. What only that list shows is built afresh for the one workspace on each request.

The route is ephemeral and never placed on a decision, receipt or log line.
"""

from __future__ import annotations

import asyncio
import math
import uuid
from collections import OrderedDict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta
from typing import Any

import httpx

from .adapters import Adapter, Route, adapter_for
from .catalog import Catalog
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
from .model_unavailable import ModelWaiting
from .offer import Media, Offer
from .offer_catalog import ModelOffers, OfferCatalog, offer_problem
from .offer_matching import CardIndex, group_offers
from .offer_store import OfferStore
from .plan_usage import (
    DEFAULT_BACKOFF,
    BackoffSchedule,
    PlanSnapshot,
    PlanUsageStore,
    availability_at,
    effective_at,
    proves_used_up,
)
from .plan_usage import PlanState as UsagePlanState
from .routing import Ask
from .workspace_lists import SOURCES as LISTED_PROVIDERS
from .workspace_lists import WorkspaceLists
from .workspace_offers import Merged, WorkspaceOffers, add_cards, merge

NAMED_CONNECTION_HEADER = "Heimdall-Connection"
"""Optional header naming one connection by its UUID. A malformed value is a 400."""
NO_SUITABLE_CONNECTION = "NO_SUITABLE_CONNECTION"
CONNECTION_NOT_ALLOWED = "CONNECTION_NOT_ALLOWED"
PROVIDER_BUSY = "PROVIDER_BUSY"
MOST_EXPLANATION = 1000
CONNECTION_COOLDOWN_S = 30
"""How long a refused or failed connection stays out of the chooser, unless it said how long.

The cooldown is held in memory on the shared ``ConnectionService`` instance so one request's
refusal is visible to the next request in the same process. A multi-worker deployment gives each
worker its own cooldown, which recovery simply waits out.
"""

MODEL_RETRY_S = 6 * 60 * 60
"""How long a model its provider refused as unavailable is not offered on that connection.

Held in memory like the cooldown, under the connection's id, so it never reaches another
workspace. After it the model is offered again, and one more refusal takes it away again. A new
key is a new connection, so it starts with every model; a restart also forgets.
"""

_NOT_CANDIDATES = frozenset({"no_offer", "disabled", "connection_policy", "auto_switch_off"})
"""Exclusions that mean a connection could never have served this request."""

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
        may_move_back=not ask.turns.tool_result_last,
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


def _without_off(
    stored: Sequence[Connection], model: str, offers: Sequence[Offer]
) -> tuple[tuple[Offer, ...], str | None]:
    """Drop offers on connections where ``model`` is turned off, and say which those were.

    ``model`` is the canonical card id, never the spelling a caller sent. A workspace has at
    most one connection per provider, so the offer's provider names its connection.
    """
    off = {item.provider for item in stored if model in item.models_off}
    kept = tuple(item for item in offers if item.connection not in off)
    dropped = sorted({item.connection for item in offers if item.connection in off})
    if not dropped:
        return kept, None
    return kept, f"{model} is turned off on: {', '.join(dropped)}"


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
    plan_ran_out: bool = False
    """A plan was skipped because it was proven to be used up."""
    """Whether the chosen paid connection serves because a plan connection was used up."""
    card: Mapping[str, Any] | None = None
    """The matched scorecard card for this model, when one exists."""
    own: bool = False
    """Only this workspace's own model lists show this model, so logs must not name it."""
    named: bool = True
    """Whether the caller asked for this model, rather than `auto` or a pin choosing it."""


MOST_KEPT_VIEWS = 64
"""Workspace views kept, the least lately used going first."""

type _ViewKey = tuple[str, tuple[uuid.UUID, ...]]
"""A workspace and which of its connections were looked at."""
type _ViewMade = tuple[tuple[Mapping[str, Any], ...], date, Merged]
"""All a view is made from: if any of it differs, the view is made again."""


def _is_added(offer: Offer, added: frozenset[tuple[str, str]]) -> bool:
    return (offer.connection, offer.id) in added


def _unless_named(
    matched: tuple[Offer, ...], view: WorkspaceOffers, named: bool
) -> tuple[Offer, ...]:
    """For a model the caller did not name, keep to the offers the shared list also has.

    A model only the workspace's own list shows has no others: `catalog_for` keeps `auto` away
    from it, so it is here only when the workspace pinned it.
    """
    if named:
        return matched
    added = frozenset((offer.connection, offer.id) for offer in view.added)
    return tuple(item for item in matched if not _is_added(item, added)) or matched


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
        cooldown_s: float = CONNECTION_COOLDOWN_S,
        lists: WorkspaceLists | None = None,
        base: Catalog | None = None,
    ) -> None:
        """`base` is the scorecard's own catalog, needed for models only a list shows."""
        self._lists = lists
        self._base = base
        self._views: OrderedDict[_ViewKey, tuple[_ViewMade, asyncio.Task[WorkspaceOffers]]] = (
            OrderedDict()
        )
        self._connections = connections
        self._offers = offers
        self._plans = plans
        self._cards = tuple(cards)
        self._clock = clock
        self._backoff = backoff
        self._cooldown_s = cooldown_s
        self._cooling: dict[uuid.UUID, datetime] = {}
        self._rate_limited: set[uuid.UUID] = set()
        """Which of the cooling connections are waiting out a rate limit."""
        self._withdrawn: dict[tuple[uuid.UUID, str], datetime] = {}
        self._model_resting: dict[tuple[uuid.UUID, str], datetime] = {}

    def set_cards(self, cards: Sequence[Mapping[str, Any]]) -> None:
        """Match offers with these cards from the next request on."""
        self._cards = tuple(cards)
        self._views.clear()

    def rest_connection(
        self,
        connection_id: uuid.UUID | None,
        *,
        for_s: int | None = None,
        rate_limited: bool = False,
    ) -> None:
        """Keep one connection out of the chooser.

        ``for_s`` is how long the provider asked to wait; without it the short shared cooldown
        applies. A rest already running is never cut short.
        """
        if connection_id is None:
            return
        wait = self._cooldown_s if for_s is None else for_s
        until = self._now() + timedelta(seconds=wait)
        running = self._cooling.get(connection_id)
        self._cooling[connection_id] = until if running is None else max(until, running)
        if rate_limited:
            self._rate_limited.add(connection_id)
        else:
            self._rate_limited.discard(connection_id)

    def withdraw_model(self, connection_id: uuid.UUID, model: str) -> None:
        """Stop offering one model on one connection; the connection goes on serving others."""
        until = self._now() + timedelta(seconds=MODEL_RETRY_S)
        self._withdrawn[(connection_id, model)] = until

    def rest_model(self, connection_id: uuid.UUID, model: str) -> None:
        """Keep one model off one connection for the short cooldown; its others go on."""
        until = self._now() + timedelta(seconds=self._cooldown_s)
        self._model_resting[(connection_id, model)] = until

    def not_offered(
        self, connections: Sequence[Connection]
    ) -> dict[uuid.UUID, list[tuple[str, datetime]]]:
        """For these connections only, the models not offered now and when each is tried again.

        It is what this process has seen: another worker may differ, and a restart forgets.
        """
        now = self._now()
        ids = {each.id for each in connections}
        found: dict[uuid.UUID, list[tuple[str, datetime]]] = {}
        for (connection_id, model), until in sorted(self._withdrawn.items()):
            if connection_id in ids and until > now:
                found.setdefault(connection_id, []).append((model, until))
        return found

    def _without_withdrawn(
        self,
        stored: Sequence[Connection],
        model: str,
        offers: Sequence[Offer],
        *,
        resting: bool = True,
    ) -> tuple[tuple[Offer, ...], str | None]:
        """Drop offers on connections that may not use ``model``, and say which those were."""
        now = self._now()
        self._withdrawn = {key: until for key, until in self._withdrawn.items() if until > now}
        withdrawn = {item.provider for item in stored if (item.id, model) in self._withdrawn}
        self._model_resting = {k: v for k, v in self._model_resting.items() if v > now}
        waiting = (
            {item.provider for item in stored if (item.id, model) in self._model_resting}
            if resting
            else set()
        )
        kept = tuple(item for item in offers if item.connection not in withdrawn | waiting)
        notes = [
            f"{model} {said}: {', '.join(dropped)}"
            for said, out in (
                ("is not available to the key on", withdrawn),
                ("is resting after a refusal on", waiting - withdrawn),
            )
            if (dropped := sorted({item.connection for item in offers if item.connection in out}))
        ]
        return kept, "; ".join(notes) or None

    def _model_wait(
        self,
        model: str,
        facts: RequestFacts,
        stored: Sequence[Connection],
        offers: Sequence[Offer],
        snapshots: Sequence[PlanSnapshot],
        group: ModelOffers | None = None,
    ) -> ApiError | None:
        """A 429 when a connection that could take ``model`` is only resting it.

        ``offers`` include those of the connections resting it.
        """
        rested = {
            item.id: until
            for item in stored
            if (until := self._model_resting.get((item.id, model))) is not None
            and until > facts.now
            and facts.named_connection in (None, item.id)
            and any(offer.connection == item.provider for offer in offers)
        }
        if not rested:
            return None
        relaxed, kept, _ = self._without_rate_limits(facts, stored, snapshots)
        diagnosis = diagnose_connections(
            relaxed, stored, offers, plan_states(kept, facts.now, backoff=self._backoff)
        )
        excluded = {entry.connection_id for entry in diagnosis.excluded}
        waits = [until for found, until in rested.items() if found not in excluded]
        if diagnosis.choice is None or not waits:
            return None
        return ModelWaiting(
            f"A connection that can serve {model} is resting it after a refusal. Try again"
            " shortly.",
            retry_after=max(1, math.ceil((min(waits) - facts.now).total_seconds())),
            group=group,
        )

    def resting_connections(self) -> frozenset[uuid.UUID]:
        """Connection ids currently cooling down after a refusal or transient failure."""
        now = self._now()
        self._cooling = {found: until for found, until in self._cooling.items() if until > now}
        return frozenset(self._cooling)

    def _without_rate_limits(
        self,
        facts: RequestFacts,
        stored: Sequence[Connection],
        snapshots: Sequence[PlanSnapshot],
    ) -> tuple[RequestFacts, list[PlanSnapshot], dict[uuid.UUID, datetime]]:
        """The request as if no rate limit were being waited out.

        Also the snapshots that are left, and until when each set-aside one marked its connection.
        """
        # The rests are process-wide; another workspace's must not set this one's wait.
        limited = facts.resting & self._rate_limited & {item.id for item in stored}
        marked: dict[uuid.UUID, datetime] = {}
        kept: list[PlanSnapshot] = []
        for snapshot in snapshots:
            found = uuid.UUID(str(snapshot.connection_id)) if snapshot.connection_id else None
            now_at = effective_at(snapshot, facts.now, backoff=self._backoff)
            if (
                found in limited
                and now_at.state is UsagePlanState.LIMITED
                and not proves_used_up(now_at)
            ):
                due = availability_at(snapshot, facts.now, backoff=self._backoff).next_check_at
                if due is not None:
                    marked[found] = due
                continue
            kept.append(snapshot)
        return replace(facts, resting=facts.resting - limited), kept, marked

    def _busy(
        self,
        model: str,
        facts: RequestFacts,
        stored: Sequence[Connection],
        offers: Sequence[Offer],
        snapshots: Sequence[PlanSnapshot],
    ) -> ApiError | None:
        """A 429 when only rate limits keep every candidate from serving, else None.

        The refusal that rested a connection also marks its allowance as limited, so that mark is
        set aside too. A connection that is used up, or resting for another reason, gives None.
        """
        relaxed_facts, kept, marked = self._without_rate_limits(facts, stored, snapshots)
        limited = facts.resting - relaxed_facts.resting
        if not limited:
            return None
        relaxed = diagnose_connections(
            relaxed_facts,
            stored,
            offers,
            plan_states(kept, facts.now, backoff=self._backoff),
        )
        if relaxed.choice is None:
            return None
        blocked = {
            entry.connection_id for entry in relaxed.excluded if entry.reason not in _NOT_CANDIDATES
        }
        if facts.named_connection is None and blocked:
            return None
        waits = [
            max(self._cooling[found], marked.get(found, self._cooling[found]))
            for found in limited - {entry.connection_id for entry in relaxed.excluded}
            if facts.named_connection in (None, found)
        ]
        if not waits:
            return None
        return ApiError(
            429,
            PROVIDER_BUSY,
            f"Every connection that can serve {model} is waiting out a rate limit. Try again"
            " shortly.",
            retry_after=max(1, math.ceil((min(waits) - facts.now).total_seconds())),
        )

    def _now(self) -> datetime:
        now = self._clock()
        return now.replace(tzinfo=UTC) if now.tzinfo is None else now.astimezone(UTC)

    def _card_for(
        self, model: str, own: Sequence[Mapping[str, Any]] = ()
    ) -> Mapping[str, Any] | None:
        cards = (*self._cards, *own)
        return next((card for card in cards if card.get("model_id") == model), None)

    def _offer_problem(
        self,
        offer: Offer,
        model: str,
        card: Mapping[str, Any] | None,
        *,
        today: date | None = None,
    ) -> str | None:
        day = self._now().date() if today is None else today
        return offer_problem(offer, card, model_id=model, today=day)

    def _usable_offers(
        self,
        offers: Sequence[Offer],
        model: str,
        card: Mapping[str, Any] | None,
        *,
        today: date | None = None,
    ) -> tuple[tuple[Offer, ...], tuple[str, ...]]:
        day = self._now().date() if today is None else today
        usable: list[Offer] = []
        problems: list[str] = []
        for offer in offers:
            problem = self._offer_problem(offer, model, card, today=day)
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
        today = now.date()
        facts = facts_for_request(
            request_format=format_name,
            now=now,
            ask=ask,
            no_training=no_training,
            named_connection=named_connection,
            conversation_connection=conversation_connection,
            resting=self.resting_connections(),
            connection_policy=policy,
        )
        view, _ = await self._view(stored, now)
        card = self._card_for(model, view.cards)
        named = ask.model == model
        matched = offers_for_model(view.offers, model, (*self._cards, *view.cards))
        matched = _unless_named(matched, view, named)
        allowed = tuple(item for item in matched if policy.allows(item.connection))
        allowed, off = _without_off(stored, model, allowed)
        every, _ = self._without_withdrawn(stored, model, allowed, resting=False)
        allowed, gone = self._without_withdrawn(stored, model, allowed)
        usable, problems = self._usable_offers(allowed, model, card, today=today)
        plans: Mapping[uuid.UUID, ChoosingPlanState] = {}
        snapshots: Sequence[PlanSnapshot] = ()
        if stored and self._plans is not None:
            snapshots = await self._plans.for_workspace(workspace, at=now)
            plans = plan_states(snapshots, now, backoff=self._backoff)
        diagnosis = diagnose_connections(facts, stored, usable, plans)
        if diagnosis.choice is None:
            busy = self._busy(model, facts, stored, usable, snapshots) or self._model_wait(
                model,
                facts,
                stored,
                self._usable_offers(every, model, card, today=today)[0],
                snapshots,
            )
            if busy is not None:
                raise busy
            if problems and not usable:
                raise _unusable_offers(model, problems)
            shown = problems if named_connection is not None else ()
            notes = tuple(note for note in (off, gone) if note is not None)
            raise _no_connection(model, diagnosis, (*notes, *shown))
        chosen = diagnosis.choice
        chosen_facts = replace(facts, output_tokens=effective_output_tokens(facts, chosen.offer))
        route = await self._route(workspace, chosen)
        fallback = chosen.paid_by == "use" and any(
            entry.reason == "plan_used_up" for entry in diagnosis.excluded
        )
        used_up = {
            str(s.connection_id)
            for s in snapshots
            if proves_used_up(effective_at(s, now, backoff=self._backoff))
        }
        # Every plan passed over must be proven used up: one resting after a failure, or used
        # up without proof, may be why a paid connection was tried.
        # A plan passed over because it refused the model did not run out either.
        plan_ran_out = (
            fallback
            and gone is None
            and all(
                str(entry.connection_id) in used_up
                for entry in diagnosis.excluded
                if entry.reason in {"plan_used_up", "resting"}
                and BY_ID[entry.provider_id].paid_by == "plan"
            )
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
            plan_ran_out=plan_ran_out,
            card=card,
            own=any(found["model_id"] == model for found in view.cards),
            named=named,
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
        eligibility are those of its best eligible connection. Shares the exact same assembly
        and usability filtering as :meth:`catalog_for`.
        """
        catalog, connections, plans, facts = await self.catalog_for(
            workspace,
            format_name=format_name,
            ask=ask,
            no_training=no_training,
            named_connection=named_connection,
            conversation_connection=conversation_connection,
            connection_policy=connection_policy,
        )
        day = facts.now.astimezone(UTC).date()
        return live.with_offers(
            catalog, request=facts, connections=connections, plans=plans, today=day
        )

    async def can_serve(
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
    ) -> bool:
        """Whether any current, policy-allowed connection can serve ``model`` now.

        Reads fresh connections, stored offers and plan snapshots without decrypting any key,
        so rechecking before failover or a backup never trusts a stale Serving snapshot.
        """
        policy = connection_policy or ConnectionPolicy()
        stored = tuple(await self._connections.every(workspace))
        try:
            _refuse_named_outside_policy(stored, policy, named_connection)
        except ApiError:
            return False
        if not stored and named_connection is None:
            return policy.allowed_providers is None
        now = self._now()
        facts = facts_for_request(
            request_format=format_name,
            now=now,
            ask=ask,
            no_training=no_training,
            named_connection=named_connection,
            conversation_connection=conversation_connection,
            resting=self.resting_connections(),
            connection_policy=policy,
        )
        view, _ = await self._view(stored, now)
        card = self._card_for(model, view.cards)
        matched = offers_for_model(view.offers, model, (*self._cards, *view.cards))
        matched = _unless_named(matched, view, ask.model == model)
        allowed = tuple(item for item in matched if policy.allows(item.connection))
        allowed, _ = _without_off(stored, model, allowed)
        allowed, _ = self._without_withdrawn(stored, model, allowed)
        usable, _ = self._usable_offers(allowed, model, card, today=now.date())
        plans: Mapping[uuid.UUID, ChoosingPlanState] = {}
        if stored and self._plans is not None:
            plans = plan_states(
                await self._plans.for_workspace(workspace, at=now), now, backoff=self._backoff
            )
        diagnosis = diagnose_connections(facts, stored, usable, plans)
        return diagnosis.choice is not None

    async def failover(
        self,
        serving: Serving,
        *,
        connection_policy: ConnectionPolicy | None = None,
        no_training: bool | None = None,
    ) -> Serving | None:
        """The next eligible connection for the same model, or None.

        Only used for a ``ProviderRefused`` before any answer bytes arrived, so the call is
        certainly unbilled. Never changes the model. Reloads fresh connections, offers, plan
        snapshots and the supplied current policy so a tightened policy, disabled connection
        or switched-off paid connection is respected after the first call started.
        """
        policy = connection_policy or serving.facts.connection_policy
        now = self._now()
        stored = tuple(await self._connections.every(serving.workspace))
        refused = frozenset({*serving.facts.refused, *serving.tried, serving.choice.connection_id})
        facts = replace(
            serving.facts,
            now=now,
            refused=refused,
            named_connection=None,
            resting=self.resting_connections(),
            no_training=serving.facts.no_training if no_training is None else no_training,
            connection_policy=policy,
        )
        if facts.output_default:
            facts = replace(facts, output_tokens=DEFAULT_OUTPUT_TOKENS)
        view, _ = await self._view(stored, now)
        card = serving.card or self._card_for(serving.model, view.cards)
        matched = offers_for_model(view.offers, serving.model, (*self._cards, *view.cards))
        matched = _unless_named(matched, view, serving.named)
        allowed = tuple(item for item in matched if policy.allows(item.connection))
        allowed, _ = _without_off(stored, serving.model, allowed)
        allowed, _ = self._without_withdrawn(stored, serving.model, allowed)
        usable, _ = self._usable_offers(allowed, serving.model, card, today=now.date())
        plans: Mapping[uuid.UUID, ChoosingPlanState] = {}
        if stored and self._plans is not None:
            plans = plan_states(
                await self._plans.for_workspace(serving.workspace, at=now),
                now,
                backoff=self._backoff,
            )
        decision = failover_decision(
            facts,
            stored,
            usable,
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
            connections=stored,
            offers=usable,
            plans=plans,
            choice=decision.choice,
            route=route,
            tried=refused,
            fallback=fallback,
            card=card,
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

    async def own_view(self, workspace: str) -> WorkspaceOffers:
        """What this workspace's enabled connections offer now, and the cards only it has.

        Built afresh each time. It is for this workspace alone: never give it to the shared
        router, price table or offer store, and never cache it for others.
        """
        stored = await self._connections.every(workspace)
        view, _ = await self._view([item for item in stored if item.enabled], self._now())
        return view

    async def own_cards(self, workspace: str) -> list[Mapping[str, Any]]:
        """The card of each model this workspace's own lists add to what is shared."""
        view = await self.own_view(workspace)
        index = CardIndex((*self._cards, *view.cards))
        found = (index.match(offer) for offer in view.added)
        cards = {str(card["model_id"]): card for card in found if card and "family" in card}
        return [cards[name] for name in sorted(cards)]

    async def _view(
        self, stored: Sequence[Connection], now: datetime
    ) -> tuple[WorkspaceOffers, bool]:
        """The shared offers, narrowed and widened by these connections' own lists.

        Also whether there were any offers or lists at all, even if nothing is left.
        """
        shared = await self._stored_offers(stored)
        own: list[Offer] = []
        listed = False
        if self._lists is not None and self._offers is not None:
            for connection in stored:
                if connection.provider not in LISTED_PROVIDERS:
                    continue
                found = await self._lists.offers_for(connection.workspace, connection.id, now)
                if found is None:
                    continue
                listed = True
                ids = {item.id for item in found}
                shared = tuple(
                    item
                    for item in shared
                    if item.connection != connection.provider or item.id in ids
                )
                own.extend(item for item in found if item.connection == connection.provider)
        known = bool(shared) or listed
        if not own or self._offers is None or self._base is None:
            return WorkspaceOffers(shared, (), ()), known
        merged = await merge(shared, own, self._offers.fill_gaps)
        key = (stored[0].workspace, tuple(item.id for item in stored))
        return await self._made(key, self._base, merged, now.date()), known

    async def _made(
        self, key: _ViewKey, base: Catalog, merged: Merged, today: date
    ) -> WorkspaceOffers:
        """`add_cards` off the event loop, once for the same input. Kept for this workspace."""
        given = (self._cards, today, merged)
        kept = self._views.get(key)
        if kept is None or kept[0] != given:
            task = asyncio.create_task(
                asyncio.to_thread(add_cards, base, self._cards, merged, today)
            )
            kept = self._views[key] = (given, task)
        self._views.move_to_end(key)
        while len(self._views) > MOST_KEPT_VIEWS:
            self._views.popitem(last=False)
        try:
            # Shielded: one caller giving up must not end the work others wait for.
            return await asyncio.shield(kept[1])
        except Exception:
            if self._views.get(key) is kept:
                del self._views[key]
            raise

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
        pinned: str | None = None,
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
            resting=self.resting_connections(),
            connection_policy=policy,
        )
        # This view picks the model. A plan must never change that, so only the connection
        # for the chosen model (`resolve`) may move back to one.
        facts = replace(facts, may_move_back=False)
        plans: Mapping[uuid.UUID, ChoosingPlanState] = {}
        snapshots: Sequence[PlanSnapshot] = ()
        if stored and self._plans is not None:
            snapshots = await self._plans.for_workspace(workspace, at=now)
            plans = plan_states(snapshots, now, backoff=self._backoff)
        view, known = await self._view(stored, now)
        # A model only this workspace's lists show is never one that `auto` picks by itself:
        # it is here only when the request names it or the workspace has pinned it.
        wanted = (ask.model, pinned)
        cards = (*self._cards, *(card for card in view.cards if card["model_id"] in wanted))
        # Nor does `auto` send a model to a connection only because its own list has it.
        offers = view.offers
        if view.added:
            added = frozenset((offer.connection, offer.id) for offer in view.added)
            asked = CardIndex(c for c in (*self._cards, *view.cards) if c["model_id"] in wanted)
            offers = tuple(
                item
                for item in offers
                if not _is_added(item, added) or asked.match(item) is not None
            )
        catalog = self._offer_catalog(stored, policy, offers, cards, known=known, today=now.date())
        # The router leaves out a model that is only waiting, or finds what is left too dear.
        # If its own rules then leave it nothing, it says "busy" for that model.
        busy: dict[str, ApiError] = {}
        mine = {item.id for item in stored}
        if facts.resting & mine:
            busy = {
                name: answer
                for name, found in catalog.models.items()
                if (answer := self._busy(name, facts, stored, found.offers, snapshots))
            }
        if any(connection in mine for connection, _ in self._model_resting):
            whole = self._offer_catalog(
                stored, policy, offers, cards, known=known, today=now.date(), resting=False
            )
            for name, group in whole.models.items():
                answer = self._model_wait(name, facts, stored, group.offers, snapshots, group)
                if answer is not None and name not in busy:
                    busy[name] = answer
        if busy:
            catalog = replace(catalog, busy=busy)
        return catalog, stored, plans, facts

    def _offer_catalog(
        self,
        stored: Sequence[Connection],
        policy: ConnectionPolicy,
        raw: Sequence[Offer],
        cards: Sequence[Mapping[str, Any]],
        *,
        known: bool,
        today: date | None = None,
        resting: bool = True,
    ) -> OfferCatalog:
        """Match and filter stored offers through the same per-model usability check as resolve."""
        allowed = tuple(item for item in raw if policy.allows(item.connection))
        day = self._now().date() if today is None else today
        models: dict[str, ModelOffers] = {}
        matched: dict[str, ModelOffers] = {}
        problems_by_model: dict[str, tuple[str, ...]] = {}
        unmatched = []
        for group in group_offers(allowed, cards):
            if group.card is None or group.model_id is None:
                unmatched.append(group)
                continue
            offers, off = _without_off(stored, group.model_id, group.offers)
            offers, gone = self._without_withdrawn(stored, group.model_id, offers, resting=resting)
            noted = tuple(note for note in (off, gone) if note is not None)
            if noted:
                problems_by_model[group.model_id] = noted
            if not offers:
                continue
            matched[group.model_id] = ModelOffers(group.model_id, group.card, offers)
            usable, problems = self._usable_offers(offers, group.model_id, group.card, today=day)
            if usable:
                models[group.model_id] = ModelOffers(group.model_id, group.card, usable)
            if problems:
                problems_by_model[group.model_id] = (*noted, *problems)
        return OfferCatalog(
            models=models,
            unmatched=tuple(unmatched),
            matched=matched,
            problems=problems_by_model,
            stored=known,
        )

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


def _named_not_allowed() -> ApiError:
    return ApiError(
        403,
        CONNECTION_NOT_ALLOWED,
        "The named connection is not allowed for this request.",
    )


def _refuse_named_outside_policy(
    stored: Sequence[Connection],
    policy: ConnectionPolicy,
    named_connection: uuid.UUID | None,
) -> None:
    """Refuse an explicit header naming an unknown, foreign or disallowed connection.

    The same generic refusal is used in every case, so a workspace or narrowed key never learns
    whether an id exists somewhere else or which provider another workspace uses.
    """
    if named_connection is None:
        return
    found = next((item for item in stored if item.id == named_connection), None)
    if found is None:
        raise _named_not_allowed()
    allowed = policy.allowed_providers
    if allowed is not None and found.provider not in allowed:
        raise _named_not_allowed()


def _no_connection(
    model: str,
    diagnosis: ChoiceDiagnosis,
    problems: Sequence[str] = (),
) -> ApiError:
    explanation = diagnosis.explain()
    if problems:
        explanation = f"{explanation} Unusable offers: {'; '.join(problems)}."
    if len(explanation) > MOST_EXPLANATION:
        explanation = explanation[: MOST_EXPLANATION - 3] + "..."
    return ApiError(
        503,
        NO_SUITABLE_CONNECTION,
        f"No connection can serve {model}. {explanation}",
    )
