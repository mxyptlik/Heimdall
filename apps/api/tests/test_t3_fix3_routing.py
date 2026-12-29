"""Regression tests for Task 3 round-3 routing verification fixes."""

from datetime import UTC, date, datetime
from typing import Any, cast

import pytest

from heimdall_api import offer_catalog
from heimdall_api.connection_service import NO_SUITABLE_CONNECTION, ConnectionService
from heimdall_api.connections import ConnectionStore
from heimdall_api.errors import ApiError
from heimdall_api.formats.base import Media as RequestMedia
from heimdall_api.formats.chat import Chat
from heimdall_api.live import LiveRouter
from heimdall_api.offer_store import OfferStore
from heimdall_api.plan import PlanRules, make_plan, serving_fields
from heimdall_api.plan_usage import PlanUsageStore
from heimdall_api.pool import Choice
from heimdall_api.preferences import Preferences

from .test_connection_serving import (
    MODEL,
    MODEL_SPEC,
    SECRET_ONE,
    SECRET_TWO,
    FakeConnectionStore,
    FakeOfferStore,
    FakePlanStore,
    asking,
    cid,
    connection,
    make_service,
    offer,
)
from .test_offer_catalog import make_base_catalog, make_card


def _rules(serving: Any, *, today: date | None = None) -> PlanRules:
    fields = serving_fields(serving)
    if today is not None:
        fields["today"] = today
    return PlanRules(
        models={MODEL: MODEL_SPEC},
        no_training=False,
        record={"reason": "test"},
        session_key=None,
        before=None,
        task=None,
        quick_answers=False,
        media=RequestMedia(),
        input_tokens=10,
        work=None,
        **fields,
    )


async def test_injected_service_date_governs_resolve_catalog_view_decision_and_plan(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    early = datetime(2026, 12, 24, 12, 0, tzinfo=UTC)
    late = datetime(2026, 12, 26, 12, 0, tzinfo=UTC)
    card = {**make_card(MODEL, provider="maker"), "retires": "2026-12-25"}
    conn = connection("openai", id=cid(1))
    connections = FakeConnectionStore([conn], {cid(1): SECRET_ONE})
    offers = FakeOfferStore({"openai": [offer("openai")]})

    class LateClock:
        @staticmethod
        def now(tz: Any = None) -> datetime:
            return late if tz is None else late.astimezone(tz)

    monkeypatch.setattr(offer_catalog, "datetime", LateClock)

    base_card = {**card, "retires": None}

    def service_at(when: datetime) -> ConnectionService:
        return ConnectionService(
            cast(ConnectionStore, connections),
            cast(OfferStore, offers),
            cast(PlanUsageStore, None),
            cards=(card,),
            clock=lambda: when,
        )

    early_service = service_at(early)
    serving = await early_service.resolve("ws", model=MODEL, format_name="chat", ask=asking())
    assert serving is not None
    assert serving_fields(serving)["today"] == early.date()

    catalog, stored, plans, facts = await early_service.catalog_for(
        "ws", format_name="chat", ask=asking()
    )
    assert MODEL in catalog.models and not catalog.problems.get(MODEL)
    assert facts.now == early

    late_wall_router = LiveRouter(make_base_catalog(base_card), today=lambda: late.date())
    direct = late_wall_router.with_offers(catalog, request=facts, connections=stored, plans=plans)
    assert direct.decide(asking(), None, Preferences()).choice.model == MODEL

    view = await early_service.with_offers(late_wall_router, "ws", format_name="chat", ask=asking())
    assert view.decide(asking(), None, Preferences()).choice.model == MODEL

    body = {"model": MODEL, "messages": [{"role": "user", "content": "hi"}]}
    plan = make_plan(Chat(), body, Choice(MODEL, None), 10, _rules(serving))
    assert plan.model == MODEL

    late_service = service_at(late)
    with pytest.raises(ApiError) as retired:
        await late_service.resolve("ws", model=MODEL, format_name="chat", ask=asking())
    assert (retired.value.status, retired.value.code) == (503, NO_SUITABLE_CONNECTION)
    assert "retired" in retired.value.message
    catalog_late, stored_late, plans_late, facts_late = await late_service.catalog_for(
        "ws", format_name="chat", ask=asking()
    )
    assert MODEL not in catalog_late.models
    assert any("retired" in problem for problem in catalog_late.problems[MODEL])
    late_view = await late_service.with_offers(
        late_wall_router, "ws", format_name="chat", ask=asking()
    )
    with pytest.raises(ApiError) as late_decision:
        late_view.decide(asking(), None, Preferences())
    assert (late_decision.value.status, late_decision.value.code) == (
        503,
        NO_SUITABLE_CONNECTION,
    )
    assert "retired" in late_decision.value.message
    assert not catalog_late.models
    with pytest.raises(ApiError) as late_plan:
        make_plan(
            Chat(),
            body,
            Choice(MODEL, None),
            10,
            _rules(serving, today=late.date()),
        )
    assert (late_plan.value.status, late_plan.value.code) == (503, NO_SUITABLE_CONNECTION)
    assert "retired" in late_plan.value.message


async def test_no_best_reports_stored_unusable_offer_before_unoffered_scorecard_models() -> None:
    cards = tuple(make_card(f"maker/a{index}", provider="maker") for index in range(10)) + (
        make_card("maker/z", provider="maker"),
    )
    conn = connection("openai", id=cid(1))
    connections = FakeConnectionStore([conn], {cid(1): SECRET_ONE})
    offers = FakeOfferStore({"openai": [offer("openai", model="maker/z", prices=())]})
    service = make_service(connections, offers, FakePlanStore(), cards=cards)
    catalog, stored, plans, facts = await service.catalog_for(
        "ws", format_name="chat", ask=asking()
    )
    assert catalog.problems["maker/z"]
    live = LiveRouter(make_base_catalog(*cards))
    view = live.with_offers(catalog, request=facts, connections=stored, plans=plans)
    with pytest.raises(ApiError) as caught:
        view.decide(asking(), None, Preferences())
    assert (caught.value.status, caught.value.code) == (503, NO_SUITABLE_CONNECTION)
    message = caught.value.message
    assert "maker/z" in message
    assert "no_known_price" in message
    assert "Unusable offers" in message
    assert "maker/a0" not in message


async def test_no_best_returns_budget_exceeded_before_disabled_model_diagnostics() -> None:
    x, y = "maker/x", "maker/y"
    cards = (make_card(x, provider="maker"), make_card(y, provider="maker"))
    first = connection("openai", id=cid(1), enabled=False)
    second = connection("opencode-zen", id=cid(2), position=1)
    connections = FakeConnectionStore([first, second], {cid(1): SECRET_ONE, cid(2): SECRET_TWO})
    offers = FakeOfferStore(
        {
            "openai": [offer("openai", model=x)],
            "opencode-zen": [offer("opencode-zen", model=y)],
        }
    )
    service = make_service(connections, offers, FakePlanStore(), cards=cards)
    live = LiveRouter(make_base_catalog(*cards))
    view = await service.with_offers(live, "ws", format_name="chat", ask=asking())
    assert view.decide(asking(), None, Preferences(), left_nanos=10**12).choice.model == y
    with pytest.raises(ApiError) as caught:
        view.decide(asking(), None, Preferences(), left_nanos=1)
    assert (caught.value.status, caught.value.code) == (402, "BUDGET_EXCEEDED")
    assert "disabled" not in caught.value.message


def test_dead_no_offer_models_helper_is_removed() -> None:
    assert not hasattr(LiveRouter, "_no_offer_models")
