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

import asyncio
import copy
import logging
import math
import threading
import uuid
from collections.abc import Callable, Collection, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta
from functools import partial
from typing import Any

import httpx

from .adapters import Adapter, Route, adapter_for
from .catalog import Catalog
from .choosing import (
    ChoiceDiagnosis,
    ConnectionChoice,
    RequestFacts,
    costs_nothing,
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
from .gates import Rules
from .live import DEFAULT_OUTPUT_TOKENS, LiveRouter
from .model_unavailable import ModelWaiting
from .offer import Media, Offer
from .offer_catalog import ModelOffers, OfferCatalog, offer_problem
from .offer_matching import group_offers, offers_for_card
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
from .routing import AUTO, Ask
from .score_file import Entry, ScoreFile
from .workspace_lists import WorkspaceLists, listed_rows
from .workspace_offers import (
    Listed,
    Merged,
    Own,
    Scores,
    WorkspaceOffers,
    add_cards,
    evaluate,
    merge,
    scored,
)

log = logging.getLogger(__name__)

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

FREE_RETRY_S = 900
"""How long free offers rest after a 402 to one of them."""
MODEL_RETRY_S = 6 * 60 * 60
"""How long a model its provider refused as unavailable is not offered on that connection.

Saved under the connection's id, so it survives a restart, reaches every server and never
reaches another workspace. After it the model is offered again, and one more refusal takes it away
again. A new key is a new connection, so it starts with every model.
"""

_NOT_CANDIDATES = frozenset({"no_offer", "disabled", "connection_policy", "auto_switch_off"})
"""Exclusions that mean a connection could never have served this request."""

LISTINGS_AT_ONCE = 4
"""Own lists read and looked through at once, to bound memory and CPU."""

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
        untranslatable=ask.turns.untranslatable,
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
            no_money=not availability.available and proves_used_up(effective),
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


KEPT_OWN = 256
KEPT_CATALOGS = 64
"""How many workspaces' matched offers are kept, so that the next request need not match them."""
KEPT_OFFERS = 20_000
"""And how many offers they may hold between them, which is what takes the memory."""
SMALL_OFFERS = 200
"""Work on no more offers than this does not queue behind bigger work."""
_OFFER_WORK = ThreadPoolExecutor(max_workers=2, thread_name_prefix="offers")
"""Two: the work holds the interpreter's lock, so more threads would not finish sooner."""
_SMALL_WORK = ThreadPoolExecutor(max_workers=1, thread_name_prefix="offers-small")
"""Its own thread, so that a small workspace takes turns with the big ones."""


async def _run[T](size: int | None, work: Callable[[], T]) -> T:
    """Run offer work in the thread for its size."""
    pool = _SMALL_WORK if size is not None and size <= SMALL_OFFERS else _OFFER_WORK
    return await asyncio.get_running_loop().run_in_executor(pool, work)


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
    return offers_for_card(offers, card_list, model)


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


@dataclass(frozen=True)
class _View:
    """What one request may use: the shared offers, narrowed by the workspace's own lists, and
    what only those lists hold for the models asked about."""

    offers: tuple[Offer, ...]
    cards: tuple[Mapping[str, Any], ...] = ()
    """New cards, for this workspace only."""
    added: frozenset[tuple[str, str]] = frozenset()
    """By connection and id, the offers only its own lists hold."""
    known: bool = False
    """Whether there were any offers or lists at all."""


def _unless_named(matched: tuple[Offer, ...], view: _View, named: bool) -> tuple[Offer, ...]:
    """For a model the caller did not name, keep to the offers the shared list also has.

    A model only the workspace's own list shows has no others: it is only here when the
    workspace pinned it.
    """
    if named:
        return matched
    return tuple(o for o in matched if (o.connection, o.id) not in view.added) or matched


async def _as_read(_: str, offers: Sequence[Offer]) -> list[Offer]:
    """Stored rows were filled when their list was read."""
    return list(offers)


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
        self._scores: Scores | None = None
        # Its shared scores would be applied again for every request; own models have none.
        self._base = None if base is None else replace(base, shared=None)
        self._listing = asyncio.Semaphore(LISTINGS_AT_ONCE)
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
        self._free_resting: dict[uuid.UUID, datetime] = {}
        """Connections whose provider asked money even for a free call."""
        self._worked_out: dict[
            tuple[str, tuple[tuple[str, str], ...]],
            tuple[Any, Any, tuple[Offer, ...], tuple[Mapping[str, Any], ...]],
        ] = {}
        """What a workspace's own offers add, at most `KEPT_OWN` of them."""
        self._catalogs: dict[
            tuple[str, ConnectionPolicy, frozenset[tuple[str, str]]],
            tuple[Any, tuple[Any, ...], OfferCatalog],
        ] = {}
        """By workspace, matched offers with all they were matched from; see `_kept_catalog`."""
        self._catalogs_lock = threading.Lock()

    def set_cards(self, cards: Sequence[Mapping[str, Any]]) -> None:
        """Match offers with these cards from the next request on."""
        self._cards = tuple(cards)

    def set_scores(self, scores: ScoreFile) -> None:
        """Give models that only a workspace's lists hold this file's scores."""
        by_model: dict[str, list[Entry]] = {}
        for entry in scores.scores:
            by_model.setdefault(entry.model_id, []).append(entry)
        self._scores = scores.date, by_model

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

    def rest_free(self, connection_id: uuid.UUID) -> None:
        """Keep a connection's free offers out for a while, after it refused one for money."""
        self._free_resting[connection_id] = self._now() + timedelta(seconds=FREE_RETRY_S)

    def withdraw_model(self, connection_id: uuid.UUID, model: str) -> None:
        """Stop offering one model on one connection; the connection goes on serving others."""
        until = self._now() + timedelta(seconds=MODEL_RETRY_S)
        self._withdrawn[(connection_id, model)] = until

    async def keep_withdrawn(self, connection_id: uuid.UUID, model: str) -> None:
        """Save what `withdraw_model` noted. If it cannot be saved, this server still knows."""
        if (until := self._withdrawn.get((connection_id, model))) is None:
            return
        try:
            await self._connections.withdraw(connection_id, model, until)
        except Exception as error:
            log.warning("saving a model refusal failed: %s", type(error).__name__)

    def rest_model(self, connection_id: uuid.UUID, model: str, *, for_s: int | None = None) -> None:
        """Keep one model off one connection; its others go on.

        For the short cooldown, or longer if the provider asked for a longer wait.
        """
        until = self._now() + timedelta(seconds=max(self._cooldown_s, for_s or 0))
        self._model_resting[(connection_id, model)] = until

    def not_offered(
        self, connections: Sequence[Connection]
    ) -> dict[uuid.UUID, list[tuple[str, datetime]]]:
        """For these connections only, the models not offered now and when each is tried again.

        What was saved with them, and what this process has seen.
        """
        now = self._now()
        ids = {each.id for each in connections}
        known = {(each.id, model): until for each in connections for model, until in each.withdrawn}
        for key, until in self._withdrawn.items():
            if key[0] in ids:
                known[key] = max(until, known.get(key, until))
        found: dict[uuid.UUID, list[tuple[str, datetime]]] = {}
        for (connection_id, model), until in sorted(known.items()):
            if until > now:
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
        withdrawn = {
            item.provider
            for item in stored
            if (item.id, model) in self._withdrawn
            or any(name == model and until > now for name, until in item.withdrawn)
        }
        self._model_resting = {k: v for k, v in self._model_resting.items() if v > now}
        waiting = (
            {item.provider for item in stored if (item.id, model) in self._model_resting}
            if resting
            else set()
        )
        owing = {
            item.provider
            for item in stored
            if (until := self._free_resting.get(item.id)) is not None and until > now
        }
        kept = tuple(
            item
            for item in offers
            if item.connection not in withdrawn | waiting
            and not (item.connection in owing and costs_nothing(item))
        )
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

    async def _view(
        self,
        workspace: str,
        stored: Sequence[Connection],
        now: datetime,
        wanted: Sequence[str | None] = (),
    ) -> _View:
        """`wanted` are the models asked about. An `Offer` is built from a list for these only."""
        shared = await self._stored_offers(stored)
        if self._lists is None or self._offers is None or not stored:
            return _View(shared, known=bool(shared))
        # Some lists need a key, which the server may not have. The user's own is then the
        # only source, so `auto` picks from it too: the models that have a card.
        read = {o.connection for o in shared}
        unread = [c.id for c in stored if c.enabled and c.provider not in read]
        ids = [item.id for item in stored]
        listed = await self._lists.ids(workspace, ids, now)
        shared = tuple(
            o for o in shared if o.connection not in listed or o.id in listed[o.connection]
        )
        known = bool(shared) or bool(listed)
        names = {name for name in wanted if name is not None and name != AUTO}
        any_carded = AUTO in wanted and bool(unread)
        if not listed or not (names or any_carded) or self._base is None:
            return _View(shared, known=known)
        own = await self._lists.offers_named(workspace, ids, now, names) if names else []
        if any_carded:
            carded = {str(card["model_id"]) for card in self._cards}
            own += await self._lists.offers_named(workspace, unread, now, carded)
        if not own:
            return _View(shared, known=known)
        merged = await merge(shared, own, _as_read)
        found = self._with_own(workspace, merged, now.date())
        added = frozenset((o.connection, o.id) for o in found.added)
        cards = tuple(scored(card, self._scores) for card in found.cards)
        return _View(found.offers, cards, added, known)

    def _with_own(self, workspace: str, merged: Merged, today: date) -> WorkspaceOffers:
        """`add_cards`, worked out again only when something it reads has changed."""
        if not merged.added:
            return WorkspaceOffers(merged.shared, (), ())
        key = (workspace, tuple((o.connection, o.id) for o in merged.added))
        # All that `add_cards` reads of a shared offer is what names it.
        read = (
            today,
            tuple(o.model_dump_json() for o in merged.added),
            tuple((o.connection, o.id, o.maker, o.canonical_id, o.alias_of) for o in merged.shared),
        )
        cards = self._cards
        kept = self._worked_out.pop(key, None)
        if kept is not None and kept[0] is cards and kept[1] == read:
            _, _, usable, new = kept
        else:
            assert self._base is not None  # noqa: S101 - the caller asked
            found = add_cards(self._base, cards, merged, today)
            usable, new = found.added, found.cards
        self._worked_out[key] = (cards, read, usable, new)  # Newest last.
        while len(self._worked_out) > KEPT_OWN:
            del self._worked_out[next(iter(self._worked_out))]
        return WorkspaceOffers((*merged.shared, *usable), usable, new)

    async def reachable(
        self, workspace: str, rules: Rules, policy: ConnectionPolicy
    ) -> set[str] | None:
        """The names `/v1/models` would show, or None when nothing restricts them."""
        from .model_listing import servable  # which imports this file

        return await servable(self, workspace, rules, policy)

    async def own_models(self, workspace: str) -> dict[str, list[Own]]:
        """By name, what only this workspace's enabled connections' own lists add.

        No `Offer` is built from a row, and nothing is kept: it is for this workspace only.
        """
        stored = [c for c in await self._connections.every(workspace) if c.enabled]
        async with self._listing:
            return await self._own_models(workspace, stored, self._now())

    async def _own_models(
        self, workspace: str, stored: Sequence[Connection], now: datetime
    ) -> dict[str, list[Own]]:
        """Hold `_listing` while calling."""
        if self._lists is None or self._base is None or not stored:
            return {}
        rows = await self._lists.entries(workspace, [c.id for c in stored], now)
        if not rows:
            return {}
        shared = await self._stored_offers(stored)
        return await asyncio.to_thread(
            self._evaluate, rows, shared, self._cards, now.date(), self._scores
        )

    @staticmethod
    def _evaluate(
        rows: Sequence[Any],
        shared: Sequence[Offer],
        cards: Sequence[Mapping[str, Any]],
        today: date,
        scores: Scores | None = None,
    ) -> dict[str, list[Own]]:
        listed: list[Listed] = listed_rows(rows)
        found = evaluate(listed, shared, cards, today)
        if scores is None:
            return found
        return {
            name: [own._replace(identity=scored(own.identity, scores)) for own in offers]
            for name, offers in found.items()
        }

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
        view = await self._view(workspace, stored, now, (model,))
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
            bad = await self._bad_keys(workspace, diagnosis, named_connection, now)
            raise _no_connection(model, diagnosis, (*notes, *shown), bad)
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

    async def _bad_keys(
        self,
        workspace: str,
        diagnosis: ChoiceDiagnosis,
        named: uuid.UUID | None,
        now: datetime,
    ) -> tuple[str, ...]:
        """Which connections have no offer because the provider refused their key."""
        lacking = [
            entry
            for entry in diagnosis.excluded
            if entry.reason == "no_offer" and named in (None, entry.connection_id)
        ]
        if self._lists is None or not lacking:
            return ()
        states = await self._lists.states(workspace, now)
        return tuple(
            f"{BY_ID[entry.provider_id].name} refused the key of this connection when its models"
            " were listed. Check the key, or remove the connection and add it again."
            for entry in lacking
            if states.get(entry.connection_id, {}).get("error") == "key_refused"
        )

    async def off_loop[T](self, work: Callable[..., T], *args: Any, **kwargs: Any) -> T:
        """Run CPU work on the offers in its own few threads.

        The loop's shared pool also does name lookups, which must not wait behind this.
        """
        # A router's view says how big it is; see `LiveRouter.offer_count`.
        owner = getattr(getattr(work, "func", None), "__self__", None)
        size = getattr(owner, "offer_count", None)
        return await _run(size, partial(work, *args, **kwargs))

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
        pinned: str | None = None,
    ) -> LiveRouter:
        """The router view of :meth:`view_for`, without the models a plan would serve."""
        view, _ = await self.view_for(
            live,
            workspace,
            format_name=format_name,
            ask=ask,
            no_training=no_training,
            named_connection=named_connection,
            conversation_connection=conversation_connection,
            connection_policy=connection_policy,
            pinned=pinned,
        )
        return view

    async def view_for(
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
        pinned: str | None = None,
        find_plan_served: bool = False,
    ) -> tuple[LiveRouter, frozenset[str] | None]:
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
            pinned=pinned,
        )
        day = facts.now.astimezone(UTC).date()
        # Building a model for each name is CPU work too, so it also stays off the event loop.
        view = await _run(
            len(catalog.matched),
            partial(
                live.with_offers,
                catalog,
                request=facts,
                connections=connections,
                plans=plans,
                today=day,
            ),
        )
        if not find_plan_served:
            return view, None
        served = await _run(
            len(catalog.matched),
            partial(self.plan_served, catalog, connections, plans, facts, ask),
        )
        return view, served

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
        view = await self._view(workspace, stored, now, (model,))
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

    async def plan_wait(
        self,
        workspace: str,
        *,
        models: Sequence[str],
        format_name: str,
        ask: Ask,
        no_training: bool = False,
        named_connection: uuid.UUID | None = None,
        conversation_connection: uuid.UUID | None = None,
        connection_policy: ConnectionPolicy | None = None,
    ) -> ApiError | None:
        """The "busy" answer of the plan that would serve one of ``models`` soonest.

        For a request that could not be paid for. None when no plan is only resting.
        """
        policy = connection_policy or ConnectionPolicy()
        stored = tuple(await self._connections.every(workspace))
        plans = [
            item
            for item in stored
            if (provider := BY_ID.get(item.provider)) and provider.paid_by == "plan"
        ]
        if not plans:
            return None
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
        snapshots: Sequence[PlanSnapshot] = ()
        if self._plans is not None:
            snapshots = await self._plans.for_workspace(workspace, at=now)
        view = await self._view(workspace, stored, now, models)
        found = []
        for model in models:
            matched = offers_for_model(view.offers, model, (*self._cards, *view.cards))
            matched = _unless_named(matched, view, ask.model == model)
            allowed = tuple(item for item in matched if policy.allows(item.connection))
            allowed, _ = _without_off(stored, model, allowed)
            allowed, _ = self._without_withdrawn(stored, model, allowed, resting=False)
            usable, _ = self._usable_offers(
                allowed, model, self._card_for(model, view.cards), today=now.date()
            )
            answer = self._busy(model, facts, plans, usable, snapshots) or self._model_wait(
                model, facts, plans, usable, snapshots
            )
            if answer is not None:
                found.append(answer)
        return min(found, key=lambda answer: answer.retry_after or 0, default=None)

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
        view = await self._view(serving.workspace, stored, now, (serving.model,))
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
        # A model only this workspace's lists show is never one that `auto` picks by itself:
        # it is loaded only when the request names it or the workspace has pinned it. A provider
        # whose list the server cannot read at all is the exception (see `_view`).
        view = await self._view(workspace, stored, now, (ask.model, pinned))
        # A big catalog would stall every other request, so it is built in a thread, on a copy
        # of what a refusal may change meanwhile.
        frozen = copy.copy(self)
        frozen._withdrawn = dict(self._withdrawn)
        frozen._model_resting = dict(self._model_resting)
        frozen._free_resting = dict(self._free_resting)
        frozen._cooling = dict(self._cooling)
        frozen._rate_limited = set(self._rate_limited)
        catalog = await _run(
            len(view.offers),
            partial(frozen._requested_catalog, workspace, stored, policy, view, facts, snapshots),
        )
        return catalog, stored, plans, facts

    def _kept_catalog(
        self,
        workspace: str,
        stored: Sequence[Connection],
        policy: ConnectionPolicy,
        view: _View,
        today: date,
    ) -> OfferCatalog:
        """`_offer_catalog`, worked out again only when something it reads has changed."""
        now = self._now()
        mine = {item.id for item in stored}
        out = (
            {k for k, until in self._withdrawn.items() if until > now and k[0] in mine},
            {k for k, until in self._model_resting.items() if until > now and k[0] in mine},
            {(c.id, name) for c in stored for name, until in c.withdrawn if until > now},
            {k for k, until in self._free_resting.items() if until > now and k in mine},
        )
        cards = self._cards
        read = (today, view.known, tuple(stored), out, view.cards, view.offers)
        key = (workspace, policy, view.added)
        with self._catalogs_lock:
            kept = self._catalogs.pop(key, None)
        if kept is None or kept[0] is not cards or kept[1] != read:
            catalog = self._offer_catalog(
                stored, policy, view.offers, today=today, cards=view.cards, known=view.known
            )
            kept = (cards, read, catalog)
        with self._catalogs_lock:
            self._catalogs[key] = kept  # Newest last.
            held = sum(len(read[-1]) for _, read, _ in self._catalogs.values())
            while len(self._catalogs) > 1 and (
                len(self._catalogs) > KEPT_CATALOGS or held > KEPT_OFFERS
            ):
                held -= len(self._catalogs.pop(next(iter(self._catalogs)))[1][-1])
        return kept[2]

    def _requested_catalog(
        self,
        workspace: str,
        stored: Sequence[Connection],
        policy: ConnectionPolicy,
        view: _View,
        facts: RequestFacts,
        snapshots: Sequence[PlanSnapshot],
    ) -> OfferCatalog:
        """The catalog for one request, with the models it may only wait for marked busy."""
        today = facts.now.date()
        catalog = self._kept_catalog(workspace, stored, policy, view, today)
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
        resting = {model for connection, model in self._model_resting if connection in mine}
        if resting:
            # Only these can be waiting, so only these are checked again.
            whole = self._offer_catalog(
                stored,
                policy,
                view.offers,
                today=today,
                resting=False,
                cards=view.cards,
                only=resting,
            )
            for name, group in whole.models.items():
                answer = self._model_wait(name, facts, stored, group.offers, snapshots, group)
                if answer is not None and name not in busy:
                    busy[name] = answer
        return replace(catalog, busy=busy) if busy else catalog

    def plan_served(
        self,
        catalog: OfferCatalog,
        connections: Sequence[Connection],
        plans: Mapping[uuid.UUID, ChoosingPlanState],
        facts: RequestFacts,
        ask: Ask,
    ) -> frozenset[str]:
        """The models that :meth:`resolve` would serve through a plan for this request."""
        # `resolve` may move a conversation back to a plan, unlike the choice of model.
        facts = replace(facts, may_move_back=not ask.turns.tool_result_last)
        return frozenset(
            name
            for name, found in catalog.models.items()
            if (chosen := diagnose_connections(facts, connections, found.offers, plans).choice)
            and chosen.paid_by == "plan"
        )

    def _offer_catalog(
        self,
        stored: Sequence[Connection],
        policy: ConnectionPolicy,
        raw: Sequence[Offer],
        *,
        today: date | None = None,
        resting: bool = True,
        cards: Sequence[Mapping[str, Any]] = (),
        known: bool | None = None,
        only: Collection[str] | None = None,
    ) -> OfferCatalog:
        """Match and filter stored offers through the same per-model usability check as resolve."""
        allowed = tuple(item for item in raw if policy.allows(item.connection))
        day = self._now().date() if today is None else today
        models: dict[str, ModelOffers] = {}
        matched: dict[str, ModelOffers] = {}
        problems_by_model: dict[str, tuple[str, ...]] = {}
        unmatched = []
        for group in group_offers(allowed, (*self._cards, *cards)):
            if group.card is None or group.model_id is None:
                unmatched.append(group)
                continue
            if only is not None and group.model_id not in only:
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
            stored=bool(raw) if known is None else known,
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
    first: Sequence[str] = (),
) -> ApiError:
    explanation = " ".join((*first, diagnosis.explain()))
    if problems:
        explanation = f"{explanation} Unusable offers: {'; '.join(problems)}."
    if len(explanation) > MOST_EXPLANATION:
        explanation = explanation[: MOST_EXPLANATION - 3] + "..."
    return ApiError(
        503,
        NO_SUITABLE_CONNECTION,
        f"No connection can serve {model}. {explanation}",
    )
