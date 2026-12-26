"""The models only one workspace's own connection lists offer, so its people can pick them.

They are read afresh for each request of a member of that workspace, from the stored rows alone.
They are never added to the shared cards, the public list or the price table, so no other
workspace can see them, or tell their names from made-up ones.
"""

from collections.abc import Callable, Iterable, Mapping, Sequence
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request

from .access import Access, Person
from .gates import Rules
from .model_list import Can, Sort, matching, orders

type Card = Mapping[str, Any]


async def own_cards(request: Request, workspace: str, listed: Iterable[Card]) -> list[Card]:
    """This workspace's models that `listed` lacks. Check membership before asking.

    All of them, also those switched off or barred, so that they can be chosen and unblocked.
    """
    service = getattr(request.app.state, "connection_service", None)
    if service is None:
        return []
    names = {card["model_id"] for card in listed}
    found = await service.own_models(workspace)
    return [found[name][0].card() for name in sorted(found) if name not in names]


def workspace_model_routes(
    me: Callable[..., Any], access: Callable[[], Access], listed: Sequence[Card]
) -> APIRouter:
    # Here, so that people.py and preferences.py may import this file.
    from .people import _private, database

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
        """Only the models the public list lacks, shown as that list shows them.

        Those the workspace's connections could serve now, within its connection policy.
        """
        async with database():
            await access().workspace(me, workspace)
            cards = await own_cards(request, workspace, listed)
            if cards:
                service = request.app.state.connection_service
                chosen = await request.app.state.preferences.get(workspace)
                reachable = await service.reachable(workspace, Rules(), chosen.connection_policy)
                cards = [c for c in cards if reachable is None or c["model_id"] in reachable]
        found = matching(orders(cards)[sort], search, can)
        return {"models": found, "total": len(found)}

    return routes
