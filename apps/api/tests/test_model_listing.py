"""`/v1/models` lists what a request naming each model could reach."""

import threading
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.routing import APIRoute

from heimdall_api import model_listing, rediscovery
from heimdall_api.access import Person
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


NEW = "openai/brand-new-1"
ORIGIN = "http://localhost:3000"


async def test_a_model_only_a_connection_reaches_can_be_saved_wherever_it_is_listed(
    database_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(rediscovery, "CHECK_SECONDS", 0.05)
    env = {
        "HEIMDALL_GOOGLE_CLIENT_ID": "id",
        "HEIMDALL_GOOGLE_CLIENT_SECRET": "secret",
        "HEIMDALL_PUBLIC_URL": ORIGIN,
    }
    async with running_app(
        database_url, tmp_path, pool_file=False, env=env, catalog=two_models()
    ) as world:
        app, client = world.app, world.client
        routes = [r for r in app.routes if isinstance(r, APIRoute)]
        (tree,) = [r for r in routes if r.path == "/v1/catalog/tree"]
        account = await world.pool.fetchval(
            "INSERT INTO core.accounts (issuer, subject, email) VALUES ('t', $1, 'x') RETURNING id",
            world.workspace,
        )
        await world.pool.execute(
            "INSERT INTO core.members (workspace_id, account_id, role) VALUES ($1, $2, 'owner')",
            world.workspace,
            account,
        )
        (signed_in,) = [d.call for d in tree.dependant.dependencies if d.name == "_"]
        assert signed_in is not None
        app.dependency_overrides[signed_in] = lambda: Person(account, "x")
        home = f"/v1/workspaces/{world.workspace}"

        offered = [offer("openai", model=NEW, maker="openai")]
        await world.connect("openai", KEYS["openai"], label="D", offers=offered)
        await world.connect("openrouter", KEYS["openrouter"], label="O", offers=both())

        async def in_tree() -> bool:
            return NEW in (await tree.endpoint(None))["leaf_ids"]

        await until(in_tree)
        assert NEW in await listed(world)
        # Built once for one reading of the providers' lists, not once for each request.
        assert await tree.endpoint(None) is await tree.endpoint(None)
        public = await client.get("/v1/catalog", params={"search": NEW})
        assert public.json()["models"] == []  # The public list is as it was.
        offered_to_keys = (await client.get(f"{home}/keys/options")).json()
        assert NEW in offered_to_keys["leaf_ids"]

        made = await client.post(f"{home}/keys", json={"name": "a", "models": [NEW]})
        assert made.status_code == 201, made.text
        key, secret = made.json()["id"], made.json()["key"]
        renamed = await client.patch(f"{home}/keys/{key}", json={"name": "b", "models": [NEW]})
        assert renamed.status_code == 200, renamed.text
        headers = {"Authorization": f"Bearer {secret}"}
        served = await ask(world, model=NEW, headers=headers)
        assert served.status_code == 200, served.text
        assert (await ask(world, model=X, headers=headers)).status_code != 200

        # A model that has since gone stays on the key that holds it, and nowhere else.
        await world.pool.execute(
            "UPDATE core.api_keys SET models = $2 WHERE id = $1::uuid", key, [NEW, "acme/gone"]
        )
        kept = await client.patch(
            f"{home}/keys/{key}", json={"name": "c", "models": ["acme/gone", NEW]}
        )
        assert kept.status_code == 200, kept.text
        for unknown in ("acme/never", "acme/gone"):
            refused = await client.post(f"{home}/keys", json={"name": "d", "models": [unknown]})
            assert refused.status_code == 400, refused.text
        refused = await client.patch(f"{home}/keys/{key}", json={"models": ["acme/never"]})
        assert refused.status_code == 400, refused.text

        saved = await client.put(f"{home}/routing", json={"models": [NEW, X]})
        assert saved.status_code == 200, saved.text
        assert saved.json()["no_longer_available"] == []
        pinned = await client.put(f"{home}/routing", json={"models": [], "pinned_model": NEW})
        assert pinned.status_code == 200, pinned.text
        served = await ask(world, headers=headers)
        assert served.status_code == 200, served.text
        unpin = {"pinned_model": None}
        assert (await client.put(f"{home}/routing", json=unpin)).status_code == 200
        refused = await client.put(f"{home}/routing", json={"models": [NEW, "acme/never"]})
        assert refused.status_code == 400, refused.text
        # Kept off the list, the key cannot fall back to any model, but can still be renamed.
        assert (await client.put(f"{home}/routing", json={"models": [X, Y]})).status_code == 200
        assert (await ask(world, model=NEW, headers=headers)).status_code == 403
        renamed = await client.patch(f"{home}/keys/{key}", json={"name": "e", "models": [NEW]})
        assert renamed.status_code == 200, renamed.text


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


async def test_a_resting_model_stays_listed(database_url: str, tmp_path: Path) -> None:
    async with running_app(database_url, tmp_path, pool_file=False, catalog=two_models()) as world:
        await world.connect("openrouter", KEYS["openrouter"], label="O", offers=both())
        service = world.app.state.connection_service
        service.rest_model(await world.pool.fetchval("SELECT id FROM core.connections"), X)
        shared = service._model_resting
        without = service._without_withdrawn.__func__
        seen: list[bool] = []

        def recording(self: Any, *args: Any, **kwargs: Any) -> Any:
            # The thread works on its own copy, which serving may not change under it.
            seen.append(self._model_resting is shared)
            return without(self, *args, **kwargs)

        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(ConnectionService, "_without_withdrawn", recording)
            assert await listed(world) == {X, Y}
        assert seen and not any(seen)


def count_builds(service: Any) -> list[str]:
    """The thread of each catalog build from now on."""
    builds: list[str] = []
    real = service._offer_catalog

    def counting(*args: Any, **kwargs: Any) -> Any:
        builds.append(threading.current_thread().name)
        return real(*args, **kwargs)

    service._offer_catalog = counting
    return builds


async def test_a_repeat_listing_builds_nothing_and_any_change_shows(
    database_url: str, tmp_path: Path
) -> None:
    async with running_app(database_url, tmp_path, pool_file=False, catalog=two_models()) as world:
        await world.connect("openrouter", KEYS["openrouter"], label="O", offers=both())
        service = world.app.state.connection_service
        builds = count_builds(service)
        assert await listed(world) == {X, Y}
        assert await listed(world) == {X, Y}
        assert len(builds) == 1
        assert builds[0].startswith("listing")

        async def changed(expected: set[str]) -> None:
            before = len(builds)
            assert await listed(world) == expected
            assert await listed(world) == expected
            assert len(builds) == before + 1

        await world.pool.execute("UPDATE core.connections SET models_off = $1", [X])
        await changed({Y})
        await world.pool.execute("UPDATE core.connections SET models_off = '{}'")
        await narrow_key(world, models=[Y])
        await changed({Y})
        await narrow_key(world, models=[])
        await save_prefs(world, blocked=frozenset({Y}))
        await changed({X})
        await save_prefs(world)
        clock = service._clock
        service._clock = lambda: clock() + timedelta(days=1)
        await changed({X, Y})
        service._clock = clock
        await changed({X, Y})
        (stored,) = await service._connections.every(world.workspace)
        service.withdraw_model(stored.id, Y)
        await changed({X})
        present = service._offers.present

        async def unpriced(provider: str) -> Any:
            return [o.model_copy(update={"prices": ()}) for o in await present(provider)]

        service._offers.present = unpriced
        await changed(set())


async def test_what_is_kept_is_bounded(
    database_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(model_listing, "KEPT_LISTS", 1)
    async with running_app(database_url, tmp_path, pool_file=False, catalog=two_models()) as world:
        await world.connect("openrouter", KEYS["openrouter"], label="O", offers=both())
        builds = count_builds(world.app.state.connection_service)
        for blocked in (Y, X, Y):
            await save_prefs(world, blocked=frozenset({blocked}))
            await listed(world)
        assert len(builds) == 3
