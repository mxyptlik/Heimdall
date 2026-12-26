"""The models only one workspace's own lists offer, everywhere a member can choose a model."""

import uuid
from collections.abc import AsyncIterator, Mapping
from typing import Annotated, Any

import httpx
import pytest
from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

from heimdall_api import db
from heimdall_api.access import Access, Person
from heimdall_api.connection_policy import parse_targets
from heimdall_api.connection_routes import connection_routes
from heimdall_api.connection_service import ConnectionService
from heimdall_api.connections import ConnectionStore
from heimdall_api.errors import ApiError
from heimdall_api.gates import Rules
from heimdall_api.keys import key_routes
from heimdall_api.people import Wishes
from heimdall_api.preferences import Preferences, PreferenceStore, preference_routes
from heimdall_api.workspace_models import also_allowed, workspace_model_routes
from heimdall_api.workspace_offers import WorkspaceOffers

from .conftest import new_database
from .test_routing_controls import CARDS, GPT, SEED, SONNET, World, card
from .test_workspace_lists import World as ListWorld
from .test_workspace_lists import models, world
from .test_workspace_serving import BOTH, service
from .test_workspace_serving import OWN as OWN_ID

__all__ = ["service", "world"]

OWN, THEIRS, MADE_UP = "openai/gpt-zz-own", "openai/gpt-zz-theirs", "openai/gpt-zz-none"


class Lists:
    """What each workspace's own lists add."""

    def __init__(self) -> None:
        self.of: dict[str, list[Mapping[str, Any]]] = {}

    async def own_cards(self, workspace: str) -> list[Mapping[str, Any]]:
        return self.of.get(workspace, [])

    async def own_view(self, workspace: str) -> WorkspaceOffers:
        return WorkspaceOffers((), (), ())


@pytest.fixture(scope="module")
async def made() -> AsyncIterator[tuple[World, Lists, str, str]]:
    async with new_database() as database:
        pool = await db.connect(database.url)
        await db.migrate(pool)
        app, access, store, lists = FastAPI(), Access(pool), PreferenceStore(pool), Lists()
        app.state.connection_service = lists
        cards = list(CARDS)

        @app.exception_handler(ApiError)
        async def on_api_error(_: Request, exc: ApiError) -> JSONResponse:
            return JSONResponse({"code": exc.code, "message": exc.message}, exc.status)

        async def me(who: Annotated[str, Header()] = "") -> Person:
            return found.people[who]

        known = frozenset(str(item["model_id"]) for item in cards)
        connections = ConnectionStore(pool, SEED)
        app.include_router(preference_routes(me, lambda: access, Wishes(lambda: store, cards)))
        app.include_router(
            key_routes(me, lambda: access, known, preferences=lambda: store, cards=cards)
        )
        app.include_router(connection_routes(me, lambda: access, lambda: connections, None, known))
        app.include_router(workspace_model_routes(me, lambda: access, cards))
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            found = World(database, pool, access, store, client, cards)
            mine, other = await found.workspace(), await found.workspace()
            lists.of[mine] = [card(OWN, "gpt")]
            lists.of[other] = [card(THEIRS, "gpt")]
            yield found, lists, mine, other
        await pool.close()


async def listed(
    world: World, workspace: str, who: str = "viewer", **params: str
) -> httpx.Response:
    return await world.client.get(
        f"/v1/workspaces/{workspace}/models",
        params=params,
        headers=world.headers(workspace, who),
    )


async def test_every_member_sees_their_own_models_and_no_one_elses(
    made: tuple[World, Lists, str, str],
) -> None:
    world, _, mine, other = made
    for who in ("owner", "admin", "developer", "viewer"):
        reply = await listed(world, mine, who)
        assert [m["id"] for m in reply.json()["models"]] == [OWN], reply.text
    assert (await listed(world, mine, search="nothing")).json() == {"models": [], "total": 0}
    outsider = await listed(world, other, f"owner-{mine}")
    assert outsider.status_code >= 400 and THEIRS not in outsider.text
    options = (await world.options(mine)).json()
    assert OWN in options["leaf_ids"] and THEIRS not in options["leaf_ids"]
    keys = (await world.key_options(mine)).json()
    assert OWN in keys["leaf_ids"] and THEIRS not in keys["leaf_ids"]


async def test_another_workspaces_name_is_refused_like_a_made_up_one(
    made: tuple[World, Lists, str, str],
) -> None:
    world, _, mine, _ = made

    async def refusals(name: str) -> list[tuple[int, str]]:
        connection = f"/v1/workspaces/{mine}/connections/{uuid.uuid4()}/models-off"
        replies = [
            await world.put(mine, {"pinned_model": name}),
            await world.put(mine, {"models": [name, GPT, SONNET]}),
            await world.put(mine, {"blocked": [name]}),
            await world.create_key(mine, {"models": [name]}),
            await world.client.put(
                connection,
                json={"model": name, "off": True},
                headers=world.headers(mine, "owner"),
            ),
        ]
        return [(r.status_code, r.text.replace(name, "NAME")) for r in replies]

    theirs = await refusals(THEIRS)
    assert theirs == await refusals(MADE_UP)
    assert all(status >= 400 for status, _ in theirs)


async def test_own_models_can_be_chosen_and_stay_when_their_list_goes(
    made: tuple[World, Lists, str, str],
) -> None:
    world, lists, mine, _ = made
    for body in ({"pinned_model": OWN}, {"pinned_model": None, "blocked": [OWN]}):
        assert (await world.put(mine, body)).status_code == 200
    alone = await world.put(mine, {"blocked": [], "models": [OWN, GPT]})
    assert alone.status_code == 400 and "do not count" in alone.json()["message"]
    saved = await world.put(mine, {"blocked": [], "models": [OWN, GPT, SONNET]})
    assert saved.status_code == 200, saved.text
    assert saved.json()["models_left"] == 2 and not saved.json()["no_longer_available"]
    key = await world.create_key(mine, {"models": [OWN]})
    assert key.status_code == 201, key.text

    kept, lists.of[mine] = lists.of[mine], []
    try:
        shown = (await world.get(mine)).json()
        assert OWN in shown["models"] and shown["no_longer_available"] == [OWN]
        assert (await world.put(mine, {"setting": "balanced"})).status_code == 200
        again = await world.patch_key(mine, key.json()["id"], {"models": [OWN]})
        assert again.status_code == 200, again.text
    finally:
        lists.of[mine] = kept


async def test_v1_models_adds_only_what_the_rules_allow() -> None:
    lists = Lists()
    lists.of["a"] = [card(OWN, "gpt"), card(GPT, "gpt")]
    assert await also_allowed(lists, "a", Rules(), [GPT]) == [OWN]
    assert await also_allowed(lists, "a", Rules(blocked=frozenset({OWN})), []) == [GPT]
    assert await also_allowed(lists, "b", Rules(), []) == []


async def test_own_models_switched_off_or_barred_by_policy_are_not_offered(
    world: ListWorld, service: ConnectionService
) -> None:
    mine = f"openai/{OWN_ID}"
    connection = await world.connect("ws-a")
    world.handler = lambda request: models(BOTH, OWN_ID)
    await world.tick()
    preferences = PreferenceStore(world.pool)

    class Anyone:
        async def workspace(self, person: Person, workspace: str) -> None:
            return None

    app = FastAPI()
    app.state.connection_service = service
    app.state.connections = world.store
    app.state.preferences = preferences

    async def me() -> Person:
        return Person(uuid.uuid4(), "x")

    app.include_router(workspace_model_routes(me, Anyone, []))  # type: ignore[arg-type]
    transport = httpx.ASGITransport(app=app)

    async def offered() -> tuple[bool, bool]:
        """In /v1/models, and in the workspace's listing."""
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            found = (await client.get("/v1/workspaces/ws-a/models")).json()["models"]
        named = await also_allowed(service, "ws-a", Rules(), [])
        return mine in named, mine in [item["id"] for item in found]

    async def policy(provider: str | None) -> None:
        chosen = Preferences()
        if provider is not None:
            targets = parse_targets([{"kind": "provider", "id": provider}])
            chosen = Preferences(connection_mode="only", connection_targets=targets)
        async with preferences.changing("ws-a") as conn:
            await preferences.save("ws-a", chosen, None, conn)

    assert await offered() == (True, True)
    await world.store.set_model_off("ws-a", connection.id, mine, True)
    assert await offered() == (False, False)
    await world.store.set_model_off("ws-a", connection.id, mine, False)
    await policy("anthropic")
    assert await offered() == (False, False)
    await policy("openai")
    assert await offered() == (True, True)
    await policy(None)
    assert await offered() == (True, True)
