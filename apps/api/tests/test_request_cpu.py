"""A workspace's offers are matched and built once, not for every request, and nothing kept can
change an answer: each one equals what a service that has kept nothing gives."""

import asyncio
import threading
from dataclasses import replace
from datetime import timedelta
from typing import Any, cast

import pytest

from heimdall_api import connection_service, offer_catalog
from heimdall_api.connection_service import SMALL_OFFERS, ConnectionService
from heimdall_api.connections import ConnectionStore
from heimdall_api.errors import ApiError
from heimdall_api.live import LiveRouter
from heimdall_api.offer import Offer
from heimdall_api.offer_store import OfferStore
from heimdall_api.preferences import Preferences

from .test_connection_serving import (
    NOW,
    FakeConnectionStore,
    FakeOfferStore,
    asking,
    cid,
    connection,
    offer,
)
from .test_offer_catalog import make_base_catalog, make_card

NAMES = [f"maker/model-{n}" for n in range(12)]


def counted(monkeypatch: pytest.MonkeyPatch, module: Any, name: str) -> list[int]:
    calls: list[int] = []
    real = getattr(module, name)

    def counting(*args: Any, **kwargs: Any) -> Any:
        calls.append(1)
        return real(*args, **kwargs)

    monkeypatch.setattr(module, name, counting)
    return calls


class Store(FakeOfferStore):
    """What is sold can change under a running service."""

    def __init__(self, sold: list[Offer]) -> None:
        super().__init__({})
        self.sold = sold

    async def present(self, connection: str) -> list[Offer]:
        return list(self.sold)


class Workspace:
    def __init__(self) -> None:
        self.cards = [make_card(name, provider="maker") for name in NAMES]
        self.sold = [offer("openrouter", model=name) for name in NAMES]
        self.connections = [connection("openrouter", id=cid(1))]
        self.now = NOW
        self.live = LiveRouter(make_base_catalog(*self.cards), today=lambda: NOW.date())

    def service(self) -> ConnectionService:
        return ConnectionService(
            cast(ConnectionStore, FakeConnectionStore(self.connections, {cid(1): "k"})),
            cast(OfferStore, Store(self.sold)),
            cards=self.cards,
            clock=lambda: self.now,
        )

    async def answer(
        self, service: ConnectionService, model: str = "auto", pinned: str | None = None, **ask: Any
    ) -> Any:
        # The stores hand out equal offers that are not the same objects, as the database does.
        self.sold[:] = [Offer.model_validate(o.model_dump()) for o in self.sold]
        said = asking(**ask)
        said = type(said)(**{**said.__dict__, "model": model})
        view = await service.with_offers(
            self.live, "ws", format_name="chat", ask=said, pinned=pinned
        )
        try:
            found = view.decide(said, None, Preferences(pinned_model=pinned))
        except ApiError as error:
            return error.code, error.message
        record = {k: v for k, v in found.record.items() if k != "features"}
        return found.choice, found.backups, record


async def test_the_next_request_does_not_match_or_build_the_offers_again(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace = Workspace()
    service = workspace.service()
    await workspace.answer(service)
    matched = counted(monkeypatch, connection_service, "group_offers")
    built = counted(monkeypatch, offer_catalog, "make_model")
    routers = counted(monkeypatch, LiveRouter, "_take")
    await workspace.answer(service, input_bytes=800)
    await workspace.answer(service, model=NAMES[3])
    assert (len(matched), len(built), len(routers)) == (0, 0, 0)


async def test_what_is_kept_never_changes_an_answer() -> None:
    workspace = Workspace()
    service = workspace.service()

    async def same(others: ConnectionService | None = None) -> Any:
        fresh = others or workspace.service()
        fresh._cooling = dict(service._cooling)
        fresh._model_resting = dict(service._model_resting)
        fresh._withdrawn = dict(service._withdrawn)
        fresh._rate_limited = set(service._rate_limited)
        found = []
        for ask in (
            {},
            {"input_bytes": 4_000_000},
            {"model": NAMES[2]},
            {"model": "maker/unknown"},
            {"pinned": NAMES[5]},
        ):
            warm = await workspace.answer(service, **ask)
            assert warm == await workspace.answer(fresh, **ask), ask
            found.append(warm)
        return found

    first = await same()
    assert await same() == first
    best = first[0][0].model
    service.rest_model(cid(1), best)
    assert (await same())[0][0].model != best
    workspace.now = NOW + timedelta(hours=1)  # The rest is over.
    assert (await same())[0][0].model == best
    service.withdraw_model(cid(1), best)
    assert (await same())[0][0].model != best
    workspace.now = NOW + timedelta(days=2)
    assert (await same())[0][0].model == best
    service.rest_connection(cid(1), rate_limited=True)
    await same()
    workspace.now += timedelta(hours=1)
    workspace.connections[0] = connection("openrouter", id=cid(1), enabled=False)
    assert (await same())[0][0] == "NO_SUITABLE_CONNECTION"
    workspace.connections[0] = connection("openrouter", id=cid(1))
    workspace.sold.pop(int(best.rsplit("-", 1)[1]))
    assert (await same())[0][0].model != best
    workspace.cards = [make_card(name, provider="maker") for name in NAMES[:4]]
    service.set_cards(workspace.cards)
    assert (await same())[0][0].model in NAMES[:4]


async def test_what_is_kept_is_bounded_and_per_workspace(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(connection_service, "KEPT_CATALOGS", 3)
    workspace = Workspace()
    workspace.connections = [
        connection("openrouter", id=cid(n + 1), workspace=name)
        for n, name in enumerate([*(f"ws-{n}" for n in range(8)), "ws-last"])
    ]
    service = workspace.service()
    found = []
    for n in range(8):
        catalog, *_ = await service.catalog_for(f"ws-{n}", format_name="chat", ask=asking())
        found.append(catalog)
    assert len(service._catalogs) == 3
    assert len({id(catalog.built) for catalog in found}) == 8
    monkeypatch.setattr(connection_service, "KEPT_OFFERS", len(NAMES))
    await service.catalog_for("ws-last", format_name="chat", ask=asking())
    assert [key[0] for key in service._catalogs] == ["ws-last"]


async def test_a_small_workspace_does_not_queue_behind_big_ones() -> None:
    release = threading.Event()
    busy = [connection_service._OFFER_WORK.submit(release.wait, 10) for _ in range(2)]
    try:
        assert len(NAMES) <= SMALL_OFFERS
        workspace = Workspace()
        await asyncio.wait_for(workspace.answer(workspace.service()), 5)
    finally:
        release.set()
        for each in busy:
            each.result()


async def test_a_resting_model_adds_nothing_to_what_is_kept() -> None:
    workspace = Workspace()
    service = workspace.service()
    service.rest_model(cid(1), NAMES[2])

    async def ask_for_it() -> int:
        workspace.sold[:] = [Offer.model_validate(o.model_dump()) for o in workspace.sold]
        said = replace(asking(), model=NAMES[2])
        view = await service.with_offers(workspace.live, "ws", format_name="chat", ask=said)
        # With money to count, the router looks at the model as if it were not resting.
        with pytest.raises(ApiError) as refused:
            view.decide(said, None, Preferences(), left_nanos=10**12)
        assert refused.value.code == "PROVIDER_BUSY" or refused.value.status == 429
        ((_, _, catalog),) = service._catalogs.values()
        return len(catalog.built.models)

    first = await ask_for_it()
    held = [workspace.sold[:]]  # Keeps the old offers alive, so their ids are not used again.
    for _ in range(20):
        assert await ask_for_it() == first
        held.append(workspace.sold[:])
