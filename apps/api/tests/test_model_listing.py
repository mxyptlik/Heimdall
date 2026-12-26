"""`/v1/models` lists what a request naming each model could reach."""

import threading
from pathlib import Path
from typing import Any

import pytest
from fastapi.routing import APIRoute

from heimdall_api import rediscovery
from heimdall_api.connection_policy import ConnectionTarget
from heimdall_api.connection_service import ConnectionService
from heimdall_api.live import AUTO_NAMES

from .test_integration_e2e import KEYS, offer, running_app
from .test_policy_serving import (
    X,
    Y,
    ask,
    database_url,
    narrow_key,
    save_prefs,
    two_models,
)
from .test_rediscovery import until

__all__ = ["database_url"]


async def listed(world: Any) -> set[str]:
    reply = await world.client.get("/v1/models")
    assert reply.status_code == 200, reply.text
    body = reply.json()
    names = [item["id"] for item in body["data"]]
    assert names[: len(AUTO_NAMES)] == list(AUTO_NAMES)
    assert (body["first_id"], body["last_id"]) == (names[0], names[-1])
    return set(names) - set(AUTO_NAMES)


async def agrees(world: Any) -> set[str]:
    """The list, after checking it against what naming each model really does."""
    found = await listed(world)
    for name in (X, Y):
        reply = await ask(world, model=name)
        assert (reply.status_code == 200) == (name in found), (name, reply.text)
    return found


def both() -> list[Any]:
    return [
        offer("openrouter", model=X, maker="anthropic"),
        offer("openrouter", model=Y, maker="openai"),
    ]


async def test_no_connections_lists_as_before(database_url: str, tmp_path: Path) -> None:
    async with running_app(database_url, tmp_path, pool_file=False, catalog=two_models()) as world:
        assert await listed(world) == {X, Y}


async def test_only_what_a_connection_offers_and_is_turned_on(
    database_url: str, tmp_path: Path
) -> None:
    async with running_app(database_url, tmp_path, pool_file=False, catalog=two_models()) as world:
        await world.connect("openrouter", KEYS["openrouter"], label="O", offers=both()[:1])
        assert await agrees(world) == {X}


async def test_models_off_policy_and_disabled(database_url: str, tmp_path: Path) -> None:
    async with running_app(database_url, tmp_path, pool_file=False, catalog=two_models()) as world:
        await world.connect("openrouter", KEYS["openrouter"], label="O", offers=both())
        assert await agrees(world) == {X, Y}
        await world.pool.execute("UPDATE core.connections SET models_off = $1", [X])
        assert await agrees(world) == {Y}
        await world.pool.execute("UPDATE core.connections SET models_off = '{}'")
        await narrow_key(world, targets=[{"kind": "provider", "id": "openai"}])
        assert await listed(world) == set()
        await narrow_key(world, targets=[])
        await narrow_key(world, models=[Y])
        assert await agrees(world) == {Y}
        await narrow_key(world, models=[])
        await save_prefs(world, blocked=frozenset({Y}))
        assert await agrees(world) == {X}
        await save_prefs(world)
        await world.pool.execute("UPDATE core.connections SET enabled = false")
        assert await agrees(world) == set()


async def test_unknown_price_is_left_out(database_url: str, tmp_path: Path) -> None:
    async with running_app(database_url, tmp_path, pool_file=False, catalog=two_models()) as world:
        unpriced = offer("openrouter", model=Y, maker="openai").model_copy(update={"prices": ()})
        await world.connect(
            "openrouter", KEYS["openrouter"], label="O", offers=[both()[0], unpriced]
        )
        assert await agrees(world) == {X}


async def test_queries_do_not_grow_with_models(database_url: str, tmp_path: Path) -> None:
    async with running_app(database_url, tmp_path, pool_file=False, catalog=two_models()) as world:
        await world.connect("openrouter", KEYS["openrouter"], label="O", offers=both())
        service = world.app.state.connection_service
        asked: list[str] = []
        present = service._offers.present

        async def counting(provider: str) -> Any:
            asked.append(provider)
            return await present(provider)

        service._offers.present = counting
        assert await listed(world) == {X, Y}
        assert asked == ["openrouter"]


@pytest.mark.parametrize("connected", [False, True])
async def test_a_key_the_policy_excludes_gets_an_auto_only_list(
    connected: bool, database_url: str, tmp_path: Path
) -> None:
    async with running_app(database_url, tmp_path, pool_file=False, catalog=two_models()) as world:
        if connected:
            await world.connect("openrouter", KEYS["openrouter"], label="O", offers=both())
        await save_prefs(
            world,
            connection_mode="only",
            connection_targets=(ConnectionTarget("provider", "openrouter"),),
        )
        await narrow_key(world, targets=[{"kind": "provider", "id": "openai"}])
        assert await listed(world) == set()


async def test_a_model_its_provider_refused_is_dropped(database_url: str, tmp_path: Path) -> None:
    async with running_app(database_url, tmp_path, pool_file=False, catalog=two_models()) as world:
        await world.connect("openrouter", KEYS["openrouter"], label="O", offers=both())
        service = world.app.state.connection_service
        (stored,) = await service._connections.every(world.workspace)
        service.withdraw_model(stored.id, Y)
        assert await listed(world) == {X}


async def test_a_model_only_a_connection_reaches_is_in_the_catalog_tree(
    database_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(rediscovery, "CHECK_SECONDS", 0.05)
    env = {
        "HEIMDALL_GOOGLE_CLIENT_ID": "id",
        "HEIMDALL_GOOGLE_CLIENT_SECRET": "secret",
        "HEIMDALL_PUBLIC_URL": "http://localhost:3000",
    }
    new = "openai/brand-new-1"
    async with running_app(
        database_url, tmp_path, pool_file=False, env=env, catalog=two_models()
    ) as world:
        (tree,) = [
            r.endpoint
            for r in world.app.routes
            if isinstance(r, APIRoute) and r.path == "/v1/catalog/tree"
        ]
        offered = [offer("openai", model=new, maker="openai")]
        await world.connect("openai", KEYS["openai"], label="D", offers=offered)

        async def in_tree() -> bool:
            return new in (await tree(None))["leaf_ids"]

        await until(in_tree)
        assert new in await listed(world)
        # Built once for one reading of the providers' lists, not once for each request.
        assert await tree(None) is await tree(None)


async def test_the_heavy_work_is_off_the_event_loop(database_url: str, tmp_path: Path) -> None:
    async with running_app(database_url, tmp_path, pool_file=False, catalog=two_models()) as world:
        await world.connect("openrouter", KEYS["openrouter"], label="O", offers=both())
        service = world.app.state.connection_service
        usable = service._usable_offers.__func__
        threads: set[int] = set()

        def recording(self: Any, *args: Any, **kwargs: Any) -> Any:
            threads.add(threading.get_ident())
            return usable(self, *args, **kwargs)

        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(ConnectionService, "_usable_offers", recording)
            assert await listed(world) == {X, Y}
        assert threads and threading.get_ident() not in threads
