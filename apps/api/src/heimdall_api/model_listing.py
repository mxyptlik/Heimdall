"""The models a workspace's own connections could serve if a request named them, for `/v1/models`.

Only settings count: connections turned on, models turned off or refused by their provider, the
connection policy, and offers with known limits and prices. What passes by
itself (rate limits, used-up plans, resting connections) does not change the list. Nor does a
request's own size or tools.
"""

import asyncio
import copy
from collections.abc import Mapping, Sequence
from datetime import datetime

from .choosing import RequestFacts, diagnose_connections
from .connection_policy import ConnectionPolicy
from .connection_service import ConnectionService, _without_off, facts_for_request
from .connections import Connection
from .formats.base import Turns
from .gates import Rules, customer_refuses
from .offer import Offer
from .offer_card import as_card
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


async def servable(
    service: ConnectionService,
    workspace: str,
    rules: Rules,
    policy: ConnectionPolicy,
) -> set[str] | None:
    """The names, or None when the workspace has no connections and nothing restricts it.

    The database is asked once for the connections and once for each provider, never once for
    each model.
    """
    # The service's own steps, so the list cannot differ from what serving does.
    stored = tuple(await service._connections.every(workspace))
    if not stored:
        return None if policy.allowed_providers is None else set()
    # A few at a time: the threads share one interpreter, and each holds a list in memory.
    async with service._listing:
        now = service._now()
        raw = await service._stored_offers(stored)
        listed = {}
        if service._lists is not None:
            listed = await service._lists.ids(workspace, [c.id for c in stored], now)
        raw = tuple(o for o in raw if o.connection not in listed or o.id in listed[o.connection])
        own = await service._own_models(workspace, stored, now)
        # Seconds of CPU on a big catalog would stall every other request, so it runs in a
        # thread, on a copy of what a refusal may change meanwhile.
        frozen = copy.copy(service)
        frozen._withdrawn = dict(service._withdrawn)
        frozen._model_resting = dict(service._model_resting)
        named = await asyncio.to_thread(_named, frozen, stored, raw, now, rules, policy)
        return named | await asyncio.to_thread(_own, frozen, stored, own, now, rules, policy)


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
            diagnose_connections(facts, stored, allowed, {}).choice is not None for facts in asked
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
) -> set[str]:
    # A model resting after a refusal comes back by itself, so it stays listed.
    catalog = service._offer_catalog(stored, policy, raw, today=now.date(), resting=False)
    asked = _asked(now, rules, policy)
    found = set()
    for model, group in catalog.models.items():
        if customer_refuses(model, rules) is not None:
            continue
        for facts in asked:  # A client may use any of the three formats.
            choice = catalog.diagnose(model, facts, stored).choice
            if choice is None:
                continue
            if not rules.open_weights_only or as_card(choice.offer, group.card)["open_weight"]:
                found.add(model)
                break
    return found
