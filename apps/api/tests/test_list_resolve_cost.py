"""What a workspace's own list adds is worked out once, not on every named request."""

from typing import Any

import pytest

from heimdall_api import connection_service
from heimdall_api.connection_service import ConnectionService
from heimdall_api.workspace_offers import add_cards

from .test_workspace_lists import World, models, world
from .test_workspace_serving import BOTH, OWN, resolve, service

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
