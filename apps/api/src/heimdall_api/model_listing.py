"""The models a workspace's own connections could serve if a request named them, for `/v1/models`.

Only settings count: connections turned on, models turned off or refused by their provider, the
connection policy, and offers with known limits and prices. What passes by
itself (rate limits, used-up plans, resting connections) does not change the list. Nor does a
request's own size or tools.
"""

import asyncio
import copy
from collections.abc import Sequence
from datetime import datetime

from .choosing import RequestFacts
from .connection_policy import ConnectionPolicy
from .connection_service import ConnectionService, facts_for_request
from .connections import Connection
from .formats.base import Turns
from .gates import Rules, customer_refuses
from .offer import Offer
from .offer_card import as_card
from .routing import Ask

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
    now = service._now()
    raw = await service._stored_offers(stored)
    # Seconds of CPU on a big catalog would stall every other request, so it runs in a thread,
    # on a copy of what a refusal may change meanwhile.
    frozen = copy.copy(service)
    frozen._withdrawn = dict(service._withdrawn)
    frozen._model_resting = dict(service._model_resting)
    return await asyncio.to_thread(_named, frozen, stored, raw, now, rules, policy)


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
    asked: list[RequestFacts] = [
        facts_for_request(
            request_format=name,
            now=now,
            ask=_SMALLEST,
            no_training=rules.no_training,
            connection_policy=policy,
        )
        for name in _FORMATS
    ]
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
