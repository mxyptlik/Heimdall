"""What a workspace's own list adds is worked out once, not on every named request."""

from datetime import date
from typing import Any

import pytest

from heimdall_api import connection_service
from heimdall_api.connection_service import ConnectionService
from heimdall_api.score_file import Entry, ScoreFile
from heimdall_api.workspace_offers import add_cards

from .test_workspace_lists import World, models, world
from .test_workspace_serving import BOTH, OWN, resolve, service, sold

__all__ = ["service", "world"]


@pytest.mark.parametrize(("model", "most"), [(OWN, 1), (BOTH, 0)])
async def test_repeated_named_requests_do_not_run_discovery_again(
    world: World,
    service: ConnectionService,
    monkeypatch: pytest.MonkeyPatch,
    model: str,
    most: int,
) -> None:
    await world.connect("ws-a")
    world.handler = lambda request: models(BOTH, OWN)
    await world.tick()
    runs: list[None] = []

    def counted(*args: Any) -> Any:
        runs.append(None)
        return add_cards(*args)

    monkeypatch.setattr(connection_service, "add_cards", counted)
    for _ in range(5):
        served = await resolve(service, "ws-a", model)
        assert served.choice.offer.id == model
    # `BOTH` is sold by the shared offers, so the list adds nothing to work out.
    assert len(runs) <= most


async def test_new_cards_or_a_new_shared_offer_work_it_out_again(
    world: World, service: ConnectionService, monkeypatch: pytest.MonkeyPatch
) -> None:
    await world.connect("ws-a")
    world.handler = lambda request: models(BOTH, OWN)
    await world.tick()
    runs: list[None] = []

    def counted(*args: Any) -> Any:
        runs.append(None)
        return add_cards(*args)

    monkeypatch.setattr(connection_service, "add_cards", counted)
    await resolve(service, "ws-a", OWN)
    service.set_cards(tuple(list(service._cards)))
    await resolve(service, "ws-a", OWN)
    assert len(runs) == 2

    async def more(connection: str) -> list[Any]:
        named = sold(BOTH).model_copy(update={"canonical_id": f"openai/{BOTH}"})
        return [named] if connection == "openai" else []

    assert service._offers is not None
    monkeypatch.setattr(service._offers, "present", more)
    await resolve(service, "ws-a", OWN)
    await resolve(service, "ws-a", OWN)
    assert len(runs) == 3


async def test_an_own_model_the_score_file_names_carries_its_scores(
    world: World, service: ConnectionService
) -> None:
    mine = f"openai/{OWN}"
    await world.connect("ws-a")
    world.handler = lambda request: models(BOTH, OWN)
    await world.tick()
    served = await resolve(service, "ws-a", OWN)
    assert served.card is not None and served.card["scores"] == []
    entry = Entry(mine, "coding", "a-site", None, None, "high", 50.0)
    service.set_scores(ScoreFile(date(2026, 12, 1), (entry,)))
    served = await resolve(service, "ws-a", OWN)
    assert served.card is not None and [s["value"] for s in served.card["scores"]] == [50.0]
    listed = await service.own_models("ws-a")
    assert [s["value"] for s in listed[mine][0].card()["scores"]] == [50.0]
