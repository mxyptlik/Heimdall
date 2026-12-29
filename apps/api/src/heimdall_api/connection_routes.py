"""Routes for connecting provider accounts to a workspace. Programs cannot use them."""

import uuid
from collections.abc import Callable, Collection
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from .access import MANAGES_PEOPLE, Access, Person, missing
from .connection_policy import public_provider_groups
from .connections import ConnectionStore, public_providers, show_connection
from .errors import ApiError
from .model_identity import canonical_model_id
from .plan_routes import show_connection_plan
from .plan_usage import PlanUsageStore
from .workspace_lists import WorkspaceLists
from .workspace_models import own_cards


class NewConnection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: str = Field(min_length=1, max_length=64)
    label: str = Field(default="", max_length=100)
    api_key: str = Field(min_length=8, max_length=1000)
    auto_switch: bool = True


class ConnectionChange(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label: str | None = Field(default=None, max_length=100)
    enabled: bool | None = None
    auto_switch: bool | None = None


class ModelSwitch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    model: str = Field(min_length=1, max_length=200)
    off: bool


class ConnectionOrder(BaseModel):
    model_config = ConfigDict(extra="forbid")

    connection_ids: list[uuid.UUID]


def connection_routes(
    me: Callable[..., Any],
    access: Callable[[], Access],
    store: Callable[[], ConnectionStore],
    plans: Callable[[], PlanUsageStore] | None = None,
    known_models: Collection[str] | None = None,
) -> APIRouter:
    from .people import _private, database

    routes = APIRouter(
        prefix="/v1/workspaces/{workspace}/connections", dependencies=[Depends(_private)]
    )
    Me = Annotated[Person, Depends(me)]

    @routes.get("")
    async def every(workspace: str, me: Me, request: Request) -> dict[str, Any]:
        async with database():
            await access().workspace(me, workspace)
            found = await store().every(workspace)
            lists = WorkspaceLists(store()._pool)  # The same database as the connections.
            read = await lists.states(workspace, datetime.now(UTC))
        service = getattr(request.app.state, "connection_service", None)
        refused = service.not_offered(found) if service is not None else {}
        return {
            "connections": [
                {
                    **show_connection(each),
                    "model_list": read.get(each.id),
                    "not_offered": [
                        {"model": model, "retry_at": until.isoformat()}
                        for model, until in refused.get(each.id, [])
                    ],
                }
                for each in found
            ],
            "providers": public_providers(),
            "provider_groups": public_provider_groups(),
            "available": store().available,
        }

    @routes.get("/usage")
    async def usage(workspace: str, me: Me) -> dict[str, Any]:
        """Plan usage and renewal for each connection. Any member may read it."""
        async with database():
            await access().workspace(me, workspace)
            found = await store().every(workspace)
            snapshots = await plans().for_workspace(workspace) if plans is not None else []
        by_id = {str(snapshot.connection_id): snapshot for snapshot in snapshots}
        return {
            "connections": [
                show_connection_plan(connection, by_id.get(str(connection.id)))
                for connection in found
            ]
        }

    @routes.post("", status_code=201)
    async def add(workspace: str, body: NewConnection, me: Me) -> dict[str, Any]:
        async with (
            database(),
            access().as_member(me, workspace, MANAGES_PEOPLE, grants=True) as (
                conn,
                _,
            ),
        ):
            made = await store().create(
                workspace,
                body.provider,
                body.label,
                body.api_key,
                me.account_id,
                auto_switch=body.auto_switch,
                conn=conn,
            )
        return show_connection(made)

    @routes.put("/order")
    async def reorder(
        workspace: str,
        body: ConnectionOrder,
        me: Me,
        seen: Annotated[list[uuid.UUID] | None, Query()] = None,
    ) -> dict[str, Any]:
        """Put every connection in the requested order. Only owners and admins may.

        `seen` is the order the client was looking at; if it is no longer the order, nothing
        changes. It is in the query, not the body, so that an older server ignores it.
        """
        async with (
            database(),
            access().as_member(me, workspace, MANAGES_PEOPLE, grants=True) as (
                conn,
                _,
            ),
        ):
            found = await store().reorder(workspace, body.connection_ids, seen=seen, conn=conn)
        return {"connections": [show_connection(each) for each in found]}

    @routes.put("/{connection}/models-off")
    async def switch_model(
        workspace: str, connection: uuid.UUID, body: ModelSwitch, me: Me, request: Request
    ) -> dict[str, Any]:
        """Turn one model off, or back on, for one connection. Only owners and admins may."""
        model = canonical_model_id(body.model)
        unknown = body.off and known_models is not None and model not in known_models
        if unknown:  # It may be one that only this workspace's own lists offer.
            async with database():
                await access().workspace(me, workspace)  # Before its models are looked at.
                unknown = all(
                    card["model_id"] != model for card in await own_cards(request, workspace, ())
                )
        async with (
            database(),
            access().as_member(me, workspace, MANAGES_PEOPLE, grants=True) as (
                conn,
                _,
            ),
        ):
            # A model that has since left the list can still be turned back on. A server with
            # a hand-written table has no model list to check against.
            if unknown:
                raise ApiError(404, "MODEL_NOT_FOUND", "That model is not available.")
            made = await store().set_model_off(workspace, connection, model, body.off, conn=conn)
        return show_connection(made)

    @routes.post("/{connection}/try-now")
    async def try_now(workspace: str, connection: uuid.UUID, me: Me) -> dict[str, Any]:
        """Let an owner/admin probe an unknown-renewal limit now. No key or body is used."""
        async with (
            database(),
            access().as_member(me, workspace, MANAGES_PEOPLE, grants=True) as (
                conn,
                _,
            ),
        ):
            if plans is None:
                raise ApiError(
                    503,
                    "PLAN_USAGE_UNAVAILABLE",
                    "Plan usage is not available on this server.",
                )
            found = await store().every(workspace, conn=conn)
            target = next((each for each in found if each.id == connection), None)
            if target is None:
                raise missing("connection")
            snapshot = await plans().request_probe(connection, workspace=workspace, conn=conn)
        return show_connection_plan(target, snapshot)

    @routes.patch("/{connection}")
    async def change(
        workspace: str, connection: uuid.UUID, body: ConnectionChange, me: Me
    ) -> dict[str, Any]:
        async with (
            database(),
            access().as_member(me, workspace, MANAGES_PEOPLE, grants=True) as (
                conn,
                _,
            ),
        ):
            made = await store().update(
                workspace,
                connection,
                label=body.label,
                enabled=body.enabled,
                auto_switch=body.auto_switch,
                conn=conn,
            )
        return show_connection(made)

    @routes.delete("/{connection}", status_code=204)
    async def remove(workspace: str, connection: uuid.UUID, me: Me) -> None:
        async with (
            database(),
            access().as_member(me, workspace, MANAGES_PEOPLE, grants=True) as (
                conn,
                _,
            ),
        ):
            await store().delete(workspace, connection, conn=conn)

    return routes
