"""A workspace's own model lists deciding what its requests can use."""

from collections.abc import AsyncIterator, Sequence
from dataclasses import replace
from datetime import timedelta
from typing import Any

import httpx
import pytest

from heimdall_api import workspace_lists as wl
from heimdall_api.calls import _logged
from heimdall_api.catalog import load_catalog
from heimdall_api.config import ConfigError, load_settings
from heimdall_api.connection_policy import ConnectionPolicy
from heimdall_api.connection_service import ConnectionService
from heimdall_api.discovery import discover
from heimdall_api.errors import ApiError
from heimdall_api.gates import Rules
from heimdall_api.live import LiveRouter
from heimdall_api.offer import Offer
from heimdall_api.preferences import Preferences

from .test_connection_serving import asking, offer
from .test_workers import GOOD_ENV
from .test_workspace_lists import KEY_B, World, models, world

__all__ = ["world"]

BOTH, GONE, OWN = "gpt-zz-1", "gpt-zz-2", "gpt-zz-9"


def sold(model: str) -> Offer:
    return offer("openai", model=model).model_copy(update={"maker": "openai"})


class Shared:
    """The shared offers, and reference lists that know everything but `unpriced` models."""

    async def present(self, connection: str) -> list[Offer]:
        return [sold(BOTH), sold(GONE)] if connection == "openai" else []

    async def fill_gaps(self, connection: str, offers: Sequence[Offer]) -> list[Offer]:
        return [o if "unpriced" in o.id else sold(o.id) for o in offers]


@pytest.fixture
async def service(world: World) -> AsyncIterator[ConnectionService]:
    base = load_catalog()
    world.refresher = wl.WorkspaceListRefresher(
        world.pool,
        world.store,
        clock=lambda: world.now,
        random_fraction=lambda: 0.5,
        new_client=lambda: httpx.AsyncClient(transport=httpx.MockTransport(world._answer)),
        offers=Shared(),  # type: ignore[arg-type]
        base=base,
    )
    current = discover(base, [sold(BOTH), sold(GONE)], world.now.date()).matching
    yield ConnectionService(
        world.store,
        Shared(),  # type: ignore[arg-type]
        cards=current,
        clock=lambda: world.now,
        lists=world.refresher.lists,
        base=base,
    )


async def resolve(service: ConnectionService, workspace: str, model: str) -> Any:
    return await service.resolve(
        workspace, model=f"openai/{model}", format_name="chat", ask=asking()
    )


async def catalog(
    service: ConnectionService, workspace: str, model: str = "auto", pinned: str | None = None
) -> set[str]:
    found, *_ = await service.catalog_for(
        workspace,
        format_name="chat",
        ask=replace(asking(), model=model),
        pinned=pinned,
    )
    return set(found.models)


async def test_a_fresh_list_decides_until_it_is_seven_days_old(
    world: World, service: ConnectionService
) -> None:
    await world.connect("ws-a")
    assert await resolve(service, "ws-a", GONE) is not None
    world.handler = lambda request: models(BOTH)
    await world.tick()
    assert await resolve(service, "ws-a", BOTH) is not None
    with pytest.raises(ApiError):
        await resolve(service, "ws-a", GONE)
    assert await catalog(service, "ws-a") == {f"openai/{BOTH}"}
    world.now += timedelta(days=8)
    assert await resolve(service, "ws-a", GONE) is not None


async def test_a_model_only_the_list_shows_is_named_or_pinned_and_never_auto(
    world: World, service: ConnectionService
) -> None:
    mine, other = f"openai/{OWN}", "openai/gpt-zz-unpriced"
    await world.connect("ws-a")
    await world.connect("ws-b", key=KEY_B)
    world.handler = lambda request: (
        models(BOTH)
        if KEY_B in request.headers["authorization"]
        else models(BOTH, OWN, "gpt-zz-unpriced")
    )
    await world.tick()
    served = await resolve(service, "ws-a", OWN)
    assert served.own and served.choice.offer.id == OWN
    assert _logged(type("P", (), {"serving": served, "model": mine})()) != mine
    assert not (await resolve(service, "ws-a", BOTH)).own
    assert await catalog(service, "ws-a") == {f"openai/{BOTH}"}
    assert mine in await catalog(service, "ws-a", model=mine)
    assert mine in await catalog(service, "ws-a", pinned=mine)
    for workspace, model in (("ws-b", OWN), ("ws-a", "gpt-zz-unpriced")):
        with pytest.raises(ApiError):
            await resolve(service, workspace, model)
    assert other not in await catalog(service, "ws-a", model=other)
    assert mine not in await catalog(service, "ws-b", model=mine, pinned=mine)
    assert set(await service.own_models("ws-a")) == {mine}
    assert await service.own_models("ws-b") == {}
    assert mine not in {card["model_id"] for card in service._cards}


@pytest.mark.parametrize("how", ["named", "pinned", "saved list"])
async def test_the_router_serves_an_own_model(
    world: World, service: ConnectionService, how: str
) -> None:
    mine = f"openai/{OWN}"
    await world.connect("ws-a")
    world.handler = lambda request: models(BOTH, OWN)
    await world.tick()
    ask = replace(asking(), model="auto" if how == "pinned" else mine)
    wishes = Preferences(
        pinned_model=mine if how == "pinned" else None,
        models=frozenset() if how == "named" else frozenset({mine}),
    )
    found, connections, plans, facts = await service.catalog_for(
        "ws-a", format_name="chat", ask=ask, pinned=wishes.pinned_model
    )
    shared = LiveRouter(load_catalog())
    view = shared.with_offers(found, request=facts, connections=connections, plans=plans)
    assert view.decide(ask, None, wishes).choice.model == mine
    assert mine not in shared.allowed(Preferences().rules)


async def test_auto_never_uses_a_list_only_model_that_has_a_scorecard_card(
    world: World, service: ConnectionService
) -> None:
    carded = [
        str(card["model_id"])
        for card in load_catalog().cards
        if str(card["model_id"]).startswith("openai/") and ":" not in str(card["model_id"])
    ][:4]
    await world.connect("ws-a")
    ids = [name.partition("/")[2] for name in carded]
    world.handler = lambda request: models(BOTH, *ids)
    await world.tick()
    assert set(carded) <= set(await service.own_models("ws-a")), (
        "the list-only models have cards and could be served"
    )
    assert await catalog(service, "ws-a") == {f"openai/{BOTH}"}
    for name in carded:
        assert name in await catalog(service, "ws-a", model=name)
        assert name in await catalog(service, "ws-a", pinned=name)
        served = await service.resolve(
            "ws-a", model=name, format_name="chat", ask=replace(asking(), model=name)
        )
        assert served is not None and served.choice.offer.id == name.partition("/")[2]
    wishes = Preferences(models=frozenset(carded))
    found, connections, plans, facts = await service.catalog_for(
        "ws-a", format_name="chat", ask=asking()
    )
    view = LiveRouter(load_catalog()).with_offers(
        found, request=facts, connections=connections, plans=plans
    )
    with pytest.raises(ApiError):
        view.decide(asking(), None, wishes)


async def test_auto_uses_a_connection_whose_list_the_server_itself_cannot_read(
    world: World, service: ConnectionService, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A provider that needs a key to list, on a server without one: the user's is enough."""

    async def nothing(self: Shared, connection: str) -> list[Offer]:
        return []

    monkeypatch.setattr(Shared, "present", nothing)
    name = next(
        str(card["model_id"])
        for card in load_catalog().cards
        if str(card["model_id"]).startswith("openai/") and ":" not in str(card["model_id"])
    )
    await world.connect("ws-a")
    world.handler = lambda request: models(name.partition("/")[2], OWN)
    await world.tick()
    # A list-only model with no card of its own is still not one `auto` picks.
    assert await catalog(service, "ws-a") == {name}
    wishes = Preferences(models=frozenset({name}))
    found, connections, plans, facts = await service.catalog_for(
        "ws-a", format_name="chat", ask=asking()
    )
    view = LiveRouter(load_catalog()).with_offers(
        found, request=facts, connections=connections, plans=plans
    )
    assert view.decide(asking(), None, wishes).choice.model == name
    served = await service.resolve("ws-a", model=name, format_name="chat", ask=asking())
    assert served is not None and served.choice.provider_id == "openai"


async def test_a_changed_list_shows_at_once(world: World, service: ConnectionService) -> None:
    await world.connect("ws-a")
    mine = [BOTH, OWN]
    world.handler = lambda request: models(*mine)
    await world.tick()
    assert set(await service.own_models("ws-a")) == {f"openai/{OWN}"}
    mine.append("gpt-zz-8")
    await world.tick()
    assert set(await service.own_models("ws-a")) == {f"openai/{OWN}", "openai/gpt-zz-8"}


def test_the_off_switch() -> None:
    assert load_settings(GOOD_ENV).workspace_lists
    assert not load_settings(GOOD_ENV | {"HEIMDALL_WORKSPACE_LISTS": "0"}).workspace_lists
    with pytest.raises(ConfigError):
        load_settings(GOOD_ENV | {"HEIMDALL_WORKSPACE_LISTS": "no"})


async def test_the_app_starts_and_stops_the_hourly_reading(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import asyncio

    from heimdall_api.app import create_app

    from .conftest import new_database

    async def nothing(*args: Any, **kwargs: Any) -> None:
        await asyncio.sleep(3600)

    for name in ("keep_offers", "keep_plan_usage"):
        monkeypatch.setattr(f"heimdall_api.app.{name}", nothing)
    env = GOOD_ENV | {"HEIMDALL_CONNECTION_SECRET": "s" * 40}
    for switch, running in (("1", True), ("0", False)):
        async with new_database() as database:
            settings = load_settings(
                env | {"HEIMDALL_DATABASE_URL": database.url, "HEIMDALL_WORKSPACE_LISTS": switch}
            )
            app = create_app(settings)
            async with app.router.lifespan_context(app):
                names = {task.get_coro().__name__ for task in asyncio.all_tasks()}  # type: ignore[union-attr]
                assert ("keep_workspace_lists" in names) is running


async def test_a_refused_own_model_is_left_out_and_a_resting_one_stays_listed(
    world: World, service: ConnectionService
) -> None:
    mine = f"openai/{OWN}"
    connection = await world.connect("ws-a")
    world.handler = lambda request: models(BOTH, OWN)
    await world.tick()

    async def listed() -> bool:
        names = await service.reachable("ws-a", Rules(), ConnectionPolicy())
        assert names is not None
        return mine in names

    service.rest_model(connection.id, mine)
    assert await listed()
    with pytest.raises(ApiError):
        await resolve(service, "ws-a", OWN)
    service._model_resting.clear()

    # A refusal that another server saved.
    await world.store.withdraw(connection.id, mine, world.now + timedelta(hours=1))
    assert not await listed()
    with pytest.raises(ApiError) as refused:
        await resolve(service, "ws-a", OWN)
    assert "not available to the key" in refused.value.message
