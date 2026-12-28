"""The models a workspace's own connections could serve if a request named them, for `/v1/models`.

Only settings count: connections turned on, models turned off or refused by their provider, the
connection policy, and offers with known limits and prices. What passes by
itself (rate limits, used-up plans, resting connections) does not change the list. Nor does a
request's own size or tools. The NO_BACKUP_NOW warning asks what can serve `at_once`, which also
leaves out connections proven to be used up.

The names are kept until something they were worked out from changes, and are worked out on one
thread of their own: not the default pool, which DNS uses, nor those that serve requests.
"""

import asyncio
import copy
import hashlib
import uuid
from collections.abc import Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime
from typing import Any, NamedTuple
from weakref import WeakKeyDictionary

from .choosing import PlanState, RequestFacts, diagnose_connections
from .connection_policy import ConnectionPolicy
from .connection_service import ConnectionService, _without_off, facts_for_request
from .connections import Connection
from .formats.base import Turns
from .gates import Rules, customer_refuses
from .offer import Offer
from .offer_card import as_card
from .plan_usage import availability_at, effective_at, proves_used_up
from .routing import Ask
from .workspace_offers import Own

_FORMATS = ("chat", "messages", "responses")
_SMALLEST = Ask(
    model="auto",
    task=None,
    high_risk=False,
    input_bytes=1,
    output_limit=None,
    turns=Turns(
        first_user_text="",
        assistant_turns=0,
        tool_results=0,
        tool_errors=0,
        tool_result_last=False,
        tools=0,
        json_schema=False,
        needs=frozenset(),
    ),
)


KEPT_LISTS = 32
"""Listings kept for one service: one for each workspace, set of rules and policy."""
KEPT_NAMES = 20_000
"""And how many names they may hold between them."""


class _Kept(NamedTuple):
    cards: Sequence[Mapping[str, Any]]  # Compared by identity, as are the scores.
    scores: object
    read: bytes
    """A digest of all else the names were worked out from: the offers and rows themselves are
    too big to hold. The time of day is not one of them: an offer is usable only with a price
    for every hour, so hourly prices change no name."""
    names: frozenset[str]


def _digest(*parts: Sequence[object]) -> bytes:
    """One value for everything in `parts`; each must show all of itself in its `repr`."""
    found = hashlib.blake2b()
    for part in parts:
        found.update(f"{len(part)}:".encode())
        for item in part:
            text = item.model_dump_json() if isinstance(item, Offer) else repr(item)
            found.update(text.encode("utf-8", "surrogatepass"))
    return found.digest()


_WORK = ThreadPoolExecutor(max_workers=1, thread_name_prefix="listing")
_Key = tuple[str, Rules, ConnectionPolicy, bool]
_KEPT: WeakKeyDictionary[ConnectionService, dict[_Key, _Kept]] = WeakKeyDictionary()
"""Only `_WORK`'s one thread reads or writes it."""


async def servable(
    service: ConnectionService,
    workspace: str,
    rules: Rules,
    policy: ConnectionPolicy,
    *,
    at_once: bool = False,
) -> set[str] | None:
    """The names, or None when the workspace has no connections and nothing restricts it.

    The database is asked once for the connections and once for each provider, never once for
    each model.
    """
    # The service's own steps, so the list cannot differ from what serving does.
    stored = tuple(await service._connections.every(workspace))
    if not stored:
        return None if policy.allowed_providers is None else set()
    # A few at a time: each holds a list in memory.
    async with service._listing:
        now = service._now()
        spent: frozenset[uuid.UUID] = frozenset()
        if at_once and service._plans is not None:
            spent = frozenset(
                uuid.UUID(str(each.connection_id))
                for each in await service._plans.for_workspace(workspace, at=now)
                if proves_used_up(effective_at(each, now, backoff=service._backoff))
                and not availability_at(each, now, backoff=service._backoff).available
            )
        shared = await service._stored_offers(stored)
        listed: dict[str, set[str]] = {}
        rows: list[Any] = []
        if service._lists is not None:
            ids = [c.id for c in stored]
            listed = await service._lists.ids(workspace, ids, now)
            if service._base is not None:
                rows = await service._lists.entries(workspace, ids, now)
        # A copy of what a refusal may change while the thread reads it.
        frozen = copy.copy(service)
        frozen._withdrawn = dict(service._withdrawn)
        frozen._model_resting = dict(service._model_resting)
        # Temporary refusals affect availability now, never the durable model list.
        frozen._free_resting = dict(service._free_resting) if at_once else {}
        # What is left to spend changes no name, and would change with every paid request.
        rules = replace(rules, left_to_spend_usd=None)
        return await asyncio.get_running_loop().run_in_executor(
            _WORK,
            _listed,
            service,
            frozen,
            (workspace, rules, policy, at_once),
            spent,
            stored,
            shared,
            listed,
            rows,
            now,
        )


def _listed(
    service: ConnectionService,
    frozen: ConnectionService,
    key: _Key,
    spent: frozenset[uuid.UUID],
    stored: tuple[Connection, ...],
    shared: tuple[Offer, ...],
    listed: Mapping[str, set[str]],
    rows: Sequence[Any],
    now: datetime,
) -> set[str]:
    """The kept names, or new ones when anything they were worked out from has changed."""
    mine = {c.id for c in stored}
    read = _digest(
        (now.date(), sorted(spent)),
        stored,
        shared,
        sorted((provider, sorted(ids)) for provider, ids in listed.items()),
        [tuple(row.values()) for row in rows],
        # Refusals still in force: saved ones, then what this process has seen.
        sorted((c.id, model) for c in stored for model, until in c.withdrawn if until > now),
        sorted(k for k, until in frozen._withdrawn.items() if until > now and k[0] in mine),
        sorted(k for k, until in frozen._model_resting.items() if until > now and k[0] in mine),
        sorted(k for k, until in frozen._free_resting.items() if until > now and k in mine),
    )
    kept_lists = _KEPT.setdefault(service, {})
    kept = kept_lists.pop(key, None)
    if (
        kept is None
        or kept.cards is not frozen._cards
        or kept.scores is not frozen._scores
        or kept.read != read
    ):
        _, rules, policy, _ = key
        raw = tuple(o for o in shared if o.connection not in listed or o.id in listed[o.connection])
        own: Mapping[str, Sequence[Own]] = {}
        if rows:
            assert frozen._base is not None  # noqa: S101 - no rows are read without it
            own = frozen._evaluate(rows, shared, frozen._cards, now.date(), frozen._scores)
        # A used-up connection paid by use gives only what costs nothing.
        plans = {found: PlanState(used_up=True, no_money=True) for found in spent}
        names = _named(frozen, stored, raw, now, rules, policy, plans)
        names |= _own(frozen, stored, own, now, rules, policy, plans)
        kept = _Kept(frozen._cards, frozen._scores, read, frozenset(names))
    kept_lists[key] = kept  # Newest last.
    held = sum(len(each.names) for each in kept_lists.values())
    while len(kept_lists) > 1 and (len(kept_lists) > KEPT_LISTS or held > KEPT_NAMES):
        held -= len(kept_lists.pop(next(iter(kept_lists))).names)
    return set(kept.names)


def _asked(now: datetime, rules: Rules, policy: ConnectionPolicy) -> list[RequestFacts]:
    """The smallest request in each format, since a client may use any of the three."""
    return [
        facts_for_request(
            request_format=name,
            now=now,
            ask=_SMALLEST,
            no_training=rules.no_training,
            connection_policy=policy,
        )
        for name in _FORMATS
    ]


def _own(
    service: ConnectionService,
    stored: Sequence[Connection],
    own: Mapping[str, Sequence[Own]],
    now: datetime,
    rules: Rules,
    policy: ConnectionPolicy,
    plans: Mapping[uuid.UUID, PlanState],
) -> set[str]:
    """The same checks as `_named` for what only the workspace's own lists hold.

    Its offers are the unvalidated ones of the stored rows, so none is built for listing.
    """
    asked = _asked(now, rules, policy)
    found = set()
    for model, offers in own.items():
        if customer_refuses(model, rules) is not None:
            continue
        allowed = tuple(o.offer for o in offers if policy.allows(o.offer.connection))
        allowed, _ = _without_off(stored, model, allowed)
        # A model resting after a refusal comes back by itself, so it stays listed.
        allowed, _ = service._without_withdrawn(stored, model, allowed, resting=False)
        if rules.open_weights_only:
            open_ = {o.offer.connection for o in offers if o.open_weight()}
            allowed = tuple(offer for offer in allowed if offer.connection in open_)
        if any(
            diagnose_connections(facts, stored, allowed, plans).choice is not None
            for facts in asked
        ):
            found.add(model)
    return found


def _named(
    service: ConnectionService,
    stored: Sequence[Connection],
    raw: Sequence[Offer],
    now: datetime,
    rules: Rules,
    policy: ConnectionPolicy,
    plans: Mapping[uuid.UUID, PlanState],
) -> set[str]:
    # A model resting after a refusal comes back by itself, so it stays listed.
    catalog = service._offer_catalog(stored, policy, raw, today=now.date(), resting=False)
    asked = _asked(now, rules, policy)
    found = set()
    for model, group in catalog.models.items():
        if customer_refuses(model, rules) is not None:
            continue
        for facts in asked:  # A client may use any of the three formats.
            choice = catalog.diagnose(model, facts, stored, plans).choice
            if choice is None:
                continue
            if not rules.open_weights_only or as_card(choice.offer, group.card)["open_weight"]:
                found.add(model)
                break
    return found
