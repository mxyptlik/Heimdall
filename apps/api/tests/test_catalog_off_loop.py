"""The per-request catalog is built off the event loop, once, and one model's offers are matched
without matching all the others."""

import threading
from collections.abc import Iterable
from typing import Any

import pytest

from heimdall_api import offer_matching
from heimdall_api.connection_service import ConnectionService, offers_for_model
from heimdall_api.offer import Offer

from .test_connection_serving import (
    CARDS,
    MODEL,
    FakeConnectionStore,
    FakeOfferStore,
    asking,
    cid,
    connection,
    make_service,
    offer,
)

OTHER = "maker/other"
BOTH = (*CARDS, {"model_id": OTHER, "provider": "maker"})


def built(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, bool]]:
    """Each usability check: the model and whether it ran on the event loop's thread."""
    seen: list[tuple[str, bool]] = []
    real = ConnectionService._offer_problem

    def counted(self: ConnectionService, item: Any, model: str, *args: Any, **kwargs: Any) -> Any:
        seen.append((model, threading.current_thread() is threading.main_thread()))
        return real(self, item, model, *args, **kwargs)

    monkeypatch.setattr(ConnectionService, "_offer_problem", counted)
    return seen


def serving() -> ConnectionService:
    store = FakeConnectionStore([connection("openrouter", id=cid(1))], {cid(1): "k"})
    offers = FakeOfferStore({"openrouter": [offer("openrouter"), offer("openrouter", model=OTHER)]})
    return make_service(store, offers, cards=BOTH)


async def catalog(service: ConnectionService) -> Any:
    found, *_ = await service.catalog_for("ws", format_name="chat", ask=asking())
    return found


async def test_the_catalog_is_built_off_the_event_loop(monkeypatch: pytest.MonkeyPatch) -> None:
    seen = built(monkeypatch)
    assert set((await catalog(serving())).models) == {MODEL, OTHER}
    assert seen and not any(on_loop for _, on_loop in seen)


async def test_a_resting_model_does_not_build_the_others_again(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = serving()
    service.rest_model(cid(1), OTHER)
    seen = built(monkeypatch)
    found = await catalog(service)
    assert set(found.models) == {MODEL}
    assert set(found.busy) == {OTHER}
    assert [group.model_id for group in (found.busy[OTHER].group,)] == [OTHER]
    assert sorted(model for model, _ in seen) == sorted([MODEL, OTHER])


def test_one_models_offers_are_found_without_matching_the_rest(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    wanted = offer("openrouter")
    others = [offer("openrouter", model=f"nobody/model-{n}") for n in range(50)]
    matched: list[Any] = []
    real = offer_matching.match_card

    def noting(offer: Offer, cards: Iterable[offer_matching.Card]) -> offer_matching.Card | None:
        matched.append(offer)
        return real(offer, cards)

    monkeypatch.setattr(offer_matching, "match_card", noting)
    assert offers_for_model([*others, wanted], MODEL, CARDS) == (wanted,)
    assert matched == [wanted]


async def test_the_router_view_is_built_off_the_event_loop() -> None:
    on_loop: list[bool] = []

    class Live:
        def with_offers(self, *args: Any, **kwargs: Any) -> "Live":
            on_loop.append(threading.current_thread() is threading.main_thread())
            return self

    live: Any = Live()
    assert await serving().with_offers(live, "ws", format_name="chat", ask=asking()) is live
    assert on_loop == [False]
