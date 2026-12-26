"""Done criteria for listing and picking from a workspace's own model lists.

1. Listing 500 own models never stalls the event loop for 100 ms; 20 workspaces at once, 200 ms.
2. Listing builds no `Offer`.
3. Nothing is kept: memory does not grow with the number of workspaces listed.
4. What is listed is what can be served: workspace and key connection targets, switched-off
   models and the no-training rule all apply. A model resting after a refusal stays listed.
5. A list saved by an older server is read again; an older server can still read what is saved.
6. One workspace never sees or serves another's models.
7. A pinned own model that cannot be used answers 404, not 503.
"""

import asyncio
import gc
import time
import tracemalloc
from collections.abc import Awaitable, Sequence
from dataclasses import replace
from datetime import timedelta
from typing import Any

import pytest

from heimdall_api import workspace_lists as wl
from heimdall_api.catalog import load_catalog
from heimdall_api.connection_policy import ConnectionPolicy, parse_targets
from heimdall_api.connection_service import ConnectionService
from heimdall_api.connections import Connection
from heimdall_api.errors import ApiError
from heimdall_api.gates import Rules
from heimdall_api.live import LiveRouter
from heimdall_api.offer import Offer
from heimdall_api.preferences import Preferences

from .test_connection_serving import asking
from .test_workspace_lists import KEY_B, World, models, world
from .test_workspace_serving import OWN, resolve, service

__all__ = ["service", "world"]

MINE = f"openai/{OWN}"
ANY = ConnectionPolicy()


class Unshared:
    """No shared offers, so whatever is listed comes from the stored rows."""

    async def present(self, connection: str) -> list[Offer]:
        return []

    async def fill_gaps(self, connection: str, offers: Sequence[Offer]) -> list[Offer]:
        raise AssertionError("listing fills nothing")


def listing_service(world: World) -> ConnectionService:
    return ConnectionService(
        world.store,
        Unshared(),  # type: ignore[arg-type]
        cards=load_catalog().cards,
        clock=lambda: world.now,
        lists=world.refresher.lists,
        base=load_catalog(),
    )


async def listed(
    service: ConnectionService, workspace: str, policy: ConnectionPolicy = ANY, **rules: Any
) -> set[str]:
    found = await service.reachable(workspace, Rules(**rules), policy)
    assert found is not None
    return found


async def stall(work: Awaitable[Any]) -> tuple[float, Any]:
    """The longest the event loop was held while `work` ran, in seconds.

    A gap counts no longer than the processor time this process used in it, so that a busy
    machine setting the process aside is not taken for work holding the loop.
    """
    worst, done = 0.0, False

    async def heartbeat() -> None:
        nonlocal worst
        before, used = time.perf_counter(), time.process_time()
        while not done:
            await asyncio.sleep(0.002)
            now, spent = time.perf_counter(), time.process_time()
            worst = max(worst, min(now - before, spent - used))
            before, used = now, spent

    gc.collect()
    beat = asyncio.create_task(heartbeat())
    await asyncio.sleep(0)
    try:
        found = await work
    finally:
        done = True
        await beat
    return worst, found


async def many(world: World, workspaces: int, size: int) -> list[Connection]:
    """Workspaces with `size` own models each: one is read, and its rows copied to the rest."""
    first = await world.connect("ws-0")
    world.handler = lambda request: models(*(f"gpt-zz-{n}" for n in range(size)))
    await world.tick()
    found = [first]
    for n in range(1, workspaces):
        made = await world.connect(f"ws-{n}")
        await world.pool.execute(
            "INSERT INTO core.connection_model_lists (connection_id, offers, last_success,"
            " derived_from) SELECT $1, offers, last_success, derived_from"
            " FROM core.connection_model_lists WHERE connection_id = $2",
            made.id,
            first.id,
        )
        await world.pool.execute(
            "INSERT INTO core.connection_models SELECT $1, offer_id, names, card_name, card, offer"
            " FROM core.connection_models WHERE connection_id = $2",
            made.id,
            first.id,
        )
        found.append(made)
    return found


async def test_listing_500_models_and_20_workspaces_does_not_stall(
    world: World, service: ConnectionService
) -> None:
    await many(world, 20, 500)
    lister = listing_service(world)
    one, found = await stall(listed(lister, "ws-0"))
    assert len(found) == 500
    twenty, every = await stall(asyncio.gather(*(listed(lister, f"ws-{n}") for n in range(20))))
    assert all(len(each) == 500 for each in every)
    print(f"\nstall: one={one * 1000:.0f} ms, twenty={twenty * 1000:.0f} ms")
    assert one < 0.1
    assert twenty < 0.2


async def test_listing_builds_no_offer_and_keeps_nothing(
    world: World, service: ConnectionService, monkeypatch: pytest.MonkeyPatch
) -> None:
    await many(world, 20, 2000)
    lister = listing_service(world)

    def refuse(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("listing built an Offer")

    for name in ("__init__", "model_validate", "model_validate_json"):
        monkeypatch.setattr(Offer, name, refuse)
    monkeypatch.setattr(wl, "_OFFERS", None)
    assert len(await listed(lister, "ws-0")) == 2000
    assert len(await lister.own_models("ws-0")) == 2000
    gc.collect()
    tracemalloc.start()
    try:
        before = tracemalloc.get_traced_memory()[0]
        for n in range(20):
            assert len(await listed(lister, f"ws-{n}")) == 2000
        gc.collect()
        after, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    print(f"\nmemory: kept={(after - before) / 1e6:.1f} MB, peak={(peak - before) / 1e6:.0f} MB")
    assert after - before < 5e6
    assert peak - before < 100e6


async def test_what_is_listed_is_what_can_be_served(
    world: World, service: ConnectionService
) -> None:
    connection = await world.connect("ws-a")
    world.handler = lambda request: models("gpt-zz-1", OWN, "gpt-zz-unpriced")
    await world.tick()
    narrowed = ConnectionPolicy("any", (), parse_targets([{"kind": "provider", "id": "anthropic"}]))
    only = ConnectionPolicy("only", parse_targets([{"kind": "provider", "id": "openai"}]))

    async def serves(model: str, policy: ConnectionPolicy, no_training: bool) -> bool:
        try:
            return (
                await service.resolve(
                    "ws-a",
                    model=model,
                    format_name="chat",
                    ask=replace(asking(), model=model),
                    connection_policy=policy,
                    no_training=no_training,
                )
                is not None
            )
        except ApiError:
            return False

    async def check() -> set[str]:
        for policy in (ANY, only, narrowed):
            for no_training in (False, True):
                found = await listed(service, "ws-a", policy, no_training=no_training)
                for model in (MINE, "openai/gpt-zz-1", "openai/gpt-zz-2", "openai/gpt-zz-unpriced"):
                    assert (model in found) == await serves(model, policy, no_training), (
                        model,
                        policy,
                        no_training,
                        found,
                    )
        return await listed(service, "ws-a")

    assert await check() == {MINE, "openai/gpt-zz-1"}
    assert await listed(service, "ws-a", narrowed) == set()
    service.rest_model(connection.id, MINE)
    assert MINE in await listed(service, "ws-a"), "resting models stay listed"
    service._model_resting.clear()
    service.withdraw_model(connection.id, MINE)
    assert await check() == {"openai/gpt-zz-1"}
    service._withdrawn.clear()
    await world.store.set_model_off("ws-a", connection.id, MINE, True)
    assert await check() == {"openai/gpt-zz-1"}


async def test_a_list_saved_by_an_older_server_is_read_again(
    world: World, service: ConnectionService
) -> None:
    connection = await world.connect("ws-a")
    world.handler = lambda request: models("gpt-zz-1", OWN)
    await world.tick()
    assert MINE in await listed(service, "ws-a")
    # What a server without rows writes: the list and its time, nothing else.
    await world.pool.execute(
        "UPDATE core.connection_model_lists SET last_success = $2, next_due = $3"
        " WHERE connection_id = $1",
        connection.id,
        world.now + timedelta(minutes=1),
        world.now.replace(year=world.now.year + 1),
    )
    assert MINE in await listed(service, "ws-a"), "the older rows still serve until read again"
    world.handler = lambda request: models("gpt-zz-1")
    assert await world.tick() == 1
    assert MINE not in await listed(service, "ws-a")
    assert await world.tick(timedelta(minutes=2)) == 0, "and only once"
    assert await world.ids(connection) == ["gpt-zz-1"], "the older shape is still written"
    await world.store.delete("ws-a", connection.id)
    assert await world.pool.fetchval("SELECT count(*) FROM core.connection_models") == 0


async def test_no_workspace_reaches_anothers_models(
    world: World, service: ConnectionService
) -> None:
    mine = await world.connect("ws-a")
    await world.connect("ws-b", key=KEY_B)
    world.handler = lambda request: models(
        *(["gpt-zz-1"] if KEY_B in request.headers["authorization"] else ["gpt-zz-1", OWN])
    )
    await world.tick()
    assert MINE not in await listed(service, "ws-b")
    assert await service.own_models("ws-b") == {}
    lists = world.refresher.lists
    assert await lists.entries("ws-b", [mine.id], world.now) == []
    assert await lists.ids("ws-b", [mine.id], world.now) == {}
    assert await lists.offers_named("ws-b", [mine.id], world.now, {MINE}) == []
    with pytest.raises(ApiError):
        await resolve(service, "ws-b", OWN)


@pytest.mark.parametrize("why", ["unpriced", "switched off", "barred", "list gone"])
async def test_a_pinned_own_model_that_cannot_be_used_is_not_found(
    world: World, service: ConnectionService, why: str
) -> None:
    name = "gpt-zz-unpriced" if why == "unpriced" else OWN
    pinned = f"openai/{name}"
    connection = await world.connect("ws-a")
    world.handler = lambda request: models("gpt-zz-1", name)
    await world.tick()
    policy = ANY
    if why == "switched off":
        await world.store.set_model_off("ws-a", connection.id, pinned, True)
    if why == "barred":
        policy = ConnectionPolicy("only", parse_targets([{"kind": "provider", "id": "anthropic"}]))
    if why == "list gone":
        world.handler = lambda request: models("gpt-zz-1")
        await world.tick()
    found, connections, plans, facts = await service.catalog_for(
        "ws-a", format_name="chat", ask=asking(), pinned=pinned, connection_policy=policy
    )
    view = LiveRouter(load_catalog()).with_offers(
        found, request=facts, connections=connections, plans=plans
    )
    with pytest.raises(ApiError) as refused:
        view.decide(asking(), None, Preferences(pinned_model=pinned))
    assert (refused.value.status, refused.value.code) == (404, "MODEL_NOT_FOUND")
