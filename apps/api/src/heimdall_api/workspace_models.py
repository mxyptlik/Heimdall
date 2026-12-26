"""The models only one workspace's own connection lists offer, so its people can pick them.

They are read afresh for each request of a member of that workspace. They are never added to the
shared cards, the public list or the price table, so no other workspace can see them, or tell their
names from made-up ones.
"""

from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request

from .access import Access, Person
from .gates import Rules, customer_refuses
from .model_list import Can, Sort, matching, orders
from .offer_matching import CardIndex

type Card = Mapping[str, Any]


async def own_cards(request: Request, workspace: str, listed: Iterable[Card]) -> list[Card]:
    """This workspace's models that `listed` lacks. Check membership before asking."""
    service = getattr(request.app.state, "connection_service", None)
    if service is None:
        return []
    names = {card["model_id"] for card in listed}
    return [card for card in await service.own_cards(workspace) if card["model_id"] not in names]


async def also_allowed(
    service: Any, workspace: str, rules: Rules, listed: Collection[str]
) -> list[str]:
    """The workspace's own model names that `rules` allow and `listed` lacks, for `/v1/models`."""
    return [
        name
        for card in await _reachable(service, workspace, await service.own_cards(workspace))
        if (name := str(card["model_id"])) not in listed and customer_refuses(name, rules) is None
    ]


async def _reachable(service: Any, workspace: str, cards: list[Card]) -> list[Card]:
    """Leaves out a model that every connection listing it has switched off, or that the
    workspace's connection policy bars.

    Only for what is offered. Choices already saved keep their names (see `own_cards`).
    """
    added = (await service.own_view(workspace)).added
    if not added:
        return cards
    from .preferences import PreferenceStore  # here, so that preferences.py may import this file

    connections = service._connections
    off = {item.provider: item.models_off for item in await connections.every(workspace)}
    policy = (await PreferenceStore(connections._pool).get(workspace)).connection_policy
    index = CardIndex(cards)
    open_to: set[str] = set()
    for offer in added:
        card = index.match(offer)
        if card is None or not policy.allows(offer.connection):
            continue
        if card["model_id"] not in off.get(offer.connection, ()):
            open_to.add(str(card["model_id"]))
    return [card for card in cards if card["model_id"] in open_to]


def workspace_model_routes(
    me: Callable[..., Any], access: Callable[[], Access], listed: Sequence[Card]
) -> APIRouter:
    from .people import _private, database  # here, so that people.py may import this file

    routes = APIRouter(dependencies=[Depends(_private)])
    Me = Annotated[Person, Depends(me)]

    @routes.get("/v1/workspaces/{workspace}/models")
    async def own(
        workspace: str,
        me: Me,
        request: Request,
        search: Annotated[str, Query(max_length=100)] = "",
        can: Annotated[list[Can] | None, Query(max_length=4)] = None,
        sort: Sort = "newest",
    ) -> dict[str, Any]:
        """Only the models the public list lacks, shown as that list shows them."""
        async with database():
            await access().workspace(me, workspace)
            cards = await own_cards(request, workspace, listed)
            if cards:
                service = request.app.state.connection_service
                cards = await _reachable(service, workspace, cards)
        found = matching(orders(cards)[sort], search, can)
        return {"models": found, "total": len(found)}

    return routes
