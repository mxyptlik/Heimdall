"""Regression tests for Task 3 routing verification fixes."""

import asyncio
import uuid
from collections.abc import AsyncIterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any, cast

import httpx
import pytest

from heimdall_api import db
from heimdall_api.calls import Call, Calls, Plan
from heimdall_api.catalog import Catalog, make_model
from heimdall_api.choosing import RequestFacts
from heimdall_api.connection_policy import ConnectionPolicy, ConnectionTarget
from heimdall_api.connection_service import NO_SUITABLE_CONNECTION, ConnectionService
from heimdall_api.connections import ConnectionStore
from heimdall_api.errors import ApiError
from heimdall_api.formats import Outcome
from heimdall_api.formats.chat import Chat
from heimdall_api.ledger import Hold, Ledger
from heimdall_api.live import MOST_EXPLANATION, LiveRouter
from heimdall_api.offer import Limits as OfferLimits
from heimdall_api.offer_catalog import build_offer_catalog
from heimdall_api.offer_store import OfferStore
from heimdall_api.plan_usage import PlanState as UsagePlanState
from heimdall_api.plan_usage import PlanUsageStore
from heimdall_api.preferences import Preferences
from heimdall_api.provider import OpenRouter, ProviderRefused, Upstream
from heimdall_api.ranking import Ranker
from heimdall_api.routing import AUTO

from .conftest import new_database
from .test_connection_serving import (
    MODEL,
    NOW,
    SECRET_ONE,
    SECRET_TWO,
    FakeConnectionStore,
    FakeOfferStore,
    FakePlanStore,
    NoRest,
    asking,
    cid,
    connection,
    make_service,
    offer,
    plan_for,
    price_lines,
    snapshot,
    spawn,
)
from .test_integration_e2e import (
    KEYS,
    chat_body,
    custom_catalog,
    reply_for,
    running_app,
)
from .test_integration_e2e import offer as e2e_offer
from .test_offer_catalog import make_base_catalog, make_card, make_offer
from .test_policy_serving import narrow_key, save_prefs


@pytest.fixture
async def database_url() -> AsyncIterator[str]:
    async with new_database() as database:
        pool = await db.connect(database.url)
        try:
            await db.migrate(pool)
        finally:
            await pool.close()
        yield database.url


async def _never() -> None:
    await asyncio.Event().wait()


class NullLedger:
    async def release(self, *args: Any, **kwargs: Any) -> None:
        return None

    async def settle_unknown(self, *args: Any, **kwargs: Any) -> None:
        return None

    async def accepted(self, *args: Any, **kwargs: Any) -> None:
        return None

    async def replace(self, *args: Any, **kwargs: Any) -> None:
        return None

    async def undo(self, *args: Any, **kwargs: Any) -> None:
        return None


# --- In-flight failover and backup recheck fresh state ---------------------------------------


@pytest.mark.parametrize("change", ["disabled", "auto_switch", "policy", "offer"])
async def test_service_failover_reloads_connections_offers_and_policy(change: str) -> None:
    first = connection("openai", id=cid(1), position=0)
    second = connection("opencode-zen", id=cid(2), position=1)
    connections = FakeConnectionStore([first, second], {cid(1): SECRET_ONE, cid(2): SECRET_TWO})
    offers = FakeOfferStore(
        {
            "openai": [offer("openai", prices=price_lines("1", "2"))],
            "opencode-zen": [offer("opencode-zen", prices=price_lines("5", "6"))],
        }
    )
    service = make_service(connections, offers, FakePlanStore())
    serving = await service.resolve("ws", model=MODEL, format_name="chat", ask=asking())
    assert serving is not None and serving.choice.connection_id == cid(1)
    if change == "disabled":
        connections.rows[:] = [first, replace(second, enabled=False)]
        assert await service.failover(serving) is None
    elif change == "auto_switch":
        connections.rows[:] = [first, replace(second, auto_switch=False)]
        assert await service.failover(serving) is None
    elif change == "policy":
        policy = ConnectionPolicy("only", (ConnectionTarget("provider", "openai"),))
        assert await service.failover(serving, connection_policy=policy) is None
    else:
        offers.offers["opencode-zen"] = []
        assert await service.failover(serving) is None


class BlockingErrorBody(httpx.AsyncByteStream):
    def __init__(self, started: asyncio.Event, release: asyncio.Event) -> None:
        self.started = started
        self.release = release

    async def __aiter__(self) -> AsyncIterator[bytes]:
        self.started.set()
        await self.release.wait()
        yield b'{"error":{"message":"busy"}}'

    async def aclose(self) -> None:
        return None


async def blocked_first_call(
    world: Any, mutate: Any, *, model: str = "test/model"
) -> tuple[httpx.Response, list[str]]:
    started, release = asyncio.Event(), asyncio.Event()

    def respond(request: httpx.Request) -> httpx.Response:
        if request.url.path.startswith("/openai/"):
            return httpx.Response(429, stream=BlockingErrorBody(started, release))
        return httpx.Response(200, json=reply_for(request.url.path))

    world.upstream.respond = respond
    task = asyncio.create_task(world.client.post("/v1/chat/completions", json=chat_body(model)))
    witness = asyncio.create_task(started.wait())
    try:
        done, _ = await asyncio.wait(
            {task, witness}, timeout=5, return_when=asyncio.FIRST_COMPLETED
        )
        if task in done:
            response = task.result()
            pytest.fail(
                f"first call finished before blocking: {response.status_code} {response.text}"
            )
        assert witness in done, "first call never reached the provider"
        await mutate()
        release.set()
        response = await asyncio.wait_for(task, 20)
    finally:
        witness.cancel()
        release.set()
        if not task.done():
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
    paths = [request.url.path for request in world.upstream.requests]
    return response, paths


@pytest.mark.parametrize("mutation", ["workspace_policy", "key_policy", "disabled", "auto_switch"])
async def test_inflight_failover_rechecks_policy_and_connection_state(
    mutation: str, database_url: str, tmp_path: Any
) -> None:
    async with running_app(database_url, tmp_path) as world:
        await world.connect(
            "openai",
            KEYS["openai"],
            label="OpenAI",
            offers=[e2e_offer("openai", usd_in="1", usd_out="2")],
        )
        zen = await world.connect(
            "opencode-zen",
            "sk-opencode-zen-e2e-secret-0005",
            label="Zen",
            offers=[e2e_offer("opencode-zen", usd_in="5", usd_out="10")],
        )

        async def mutate() -> None:
            if mutation == "workspace_policy":
                await save_prefs(
                    world,
                    connection_mode="only",
                    connection_targets=(ConnectionTarget("provider", "openai"),),
                )
            elif mutation == "key_policy":
                await narrow_key(world, targets=[{"kind": "provider", "id": "openai"}])
            elif mutation == "disabled":
                await world.app.state.connections.update(world.workspace, zen.id, enabled=False)
            else:
                await world.app.state.connections.update(world.workspace, zen.id, auto_switch=False)

        response, paths = await blocked_first_call(world, mutate)
        assert response.status_code == 429, response.text
        assert response.json()["error"]["code"] == "PROVIDER_BUSY"
        assert paths and all(path.startswith("/openai/") for path in paths)


@pytest.mark.parametrize("mutation", ["workspace_policy", "key_policy", "disabled", "auto_switch"])
async def test_inflight_backup_rechecks_policy_and_connection_state(
    mutation: str, database_url: str, tmp_path: Any
) -> None:
    first, backup = "maker/first", "maker/backup"
    catalog = custom_catalog(
        make_card(first, provider="maker", input_price=1, output_price=2),
        make_card(backup, provider="maker", input_price=20, output_price=40),
    )
    async with running_app(database_url, tmp_path, pool_file=False, catalog=catalog) as world:
        await world.connect(
            "openai",
            KEYS["openai"],
            label="OpenAI",
            offers=[e2e_offer("openai", model=first, maker="maker", usd_in="1", usd_out="2")],
        )
        zen = await world.connect(
            "opencode-zen",
            "sk-opencode-zen-e2e-secret-0005",
            label="Zen",
            offers=[
                e2e_offer("opencode-zen", model=backup, maker="maker", usd_in="5", usd_out="10")
            ],
        )

        async def mutate() -> None:
            if mutation == "workspace_policy":
                await save_prefs(
                    world,
                    connection_mode="only",
                    connection_targets=(ConnectionTarget("provider", "openai"),),
                )
            elif mutation == "key_policy":
                await narrow_key(world, targets=[{"kind": "provider", "id": "openai"}])
            elif mutation == "disabled":
                await world.app.state.connections.update(world.workspace, zen.id, enabled=False)
            else:
                await world.app.state.connections.update(world.workspace, zen.id, auto_switch=False)

        response, paths = await blocked_first_call(world, mutate, model=AUTO)
        assert response.status_code == 429, response.text
        assert response.json()["error"]["code"] == "PROVIDER_BUSY"
        assert paths and all(path.startswith("/openai/") for path in paths)


# --- Offer/connection diagnostics and bounded messages ---------------------------------------


@pytest.mark.parametrize(
    "offer_kwargs, reason",
    [
        ({"prices": ()}, "no_known_price"),
        (
            {"limits": OfferLimits(context=None, input=100_000, output=16_000)},
            "context_window_unknown",
        ),
    ],
)
async def test_catalog_for_all_unusable_offer_builds_fail_closed_view(
    offer_kwargs: dict[str, Any], reason: str
) -> None:
    conn = connection("openai", id=cid(1))
    connections = FakeConnectionStore([conn], {cid(1): SECRET_ONE})
    offers = FakeOfferStore({"openai": [offer("openai", **offer_kwargs)]})
    service = make_service(connections, offers)
    catalog, stored, plans, facts = await service.catalog_for(
        "ws", format_name="chat", ask=asking()
    )
    assert catalog.has_offers and not catalog.is_empty
    assert catalog.models == {}
    assert MODEL in catalog.matched
    assert any(reason in problem for problem in catalog.problems[MODEL])
    card = make_card(MODEL, provider="maker")
    live = LiveRouter(make_base_catalog(card))
    view = live.with_offers(catalog, request=facts, connections=stored, plans=plans)
    assert view is not live
    with pytest.raises(ApiError) as caught:
        view.decide(asking(), None, Preferences())
    assert (caught.value.status, caught.value.code) == (503, NO_SUITABLE_CONNECTION)
    assert reason in caught.value.message


async def test_catalog_for_keeps_unusable_model_problem_beside_a_good_model() -> None:
    good, bad = "maker/good", "maker/bad"
    cards = (
        make_card(good, provider="maker"),
        make_card(bad, provider="maker"),
    )
    conn = connection("openai", id=cid(1))
    connections = FakeConnectionStore([conn], {cid(1): SECRET_ONE})
    offers = FakeOfferStore(
        {
            "openai": [
                offer("openai", model=good),
                offer("openai", model=bad, prices=()),
            ]
        }
    )
    service = make_service(connections, offers, cards=cards)
    catalog, stored, plans, facts = await service.catalog_for(
        "ws", format_name="chat", ask=asking()
    )
    assert set(catalog.models) == {good}
    assert set(catalog.matched) == {good, bad}
    assert any("no_known_price" in problem for problem in catalog.problems[bad])
    live = LiveRouter(make_base_catalog(*cards))
    view = live.with_offers(catalog, request=facts, connections=stored, plans=plans)
    for ask in (
        replace(asking(), model=bad),
        asking(),
    ):
        prefs = Preferences(pinned_model=bad) if ask.model == AUTO else Preferences()
        with pytest.raises(ApiError) as caught:
            view.decide(ask, None, prefs)
        assert (caught.value.status, caught.value.code) == (503, NO_SUITABLE_CONNECTION)
        assert "no_known_price" in caught.value.message
        assert "Unusable offers" in caught.value.message
        assert "(no_offer)" not in caught.value.message
    decision = view.decide(asking(), None, Preferences())
    assert decision.choice.model == good


@pytest.mark.parametrize("restriction", ["workspace", "key"])
async def test_restricted_auto_reports_disabled_model_as_connection_503(
    restriction: str, database_url: str, tmp_path: Any
) -> None:
    x, y = "maker/x", "maker/y"
    catalog = custom_catalog(
        make_card(x, provider="maker", input_price=1, output_price=2),
        make_card(y, provider="maker", input_price=1, output_price=2),
    )
    async with running_app(database_url, tmp_path, pool_file=False, catalog=catalog) as world:
        await world.connect(
            "openai",
            KEYS["openai"],
            label="X",
            offers=[e2e_offer("openai", model=x, maker="maker")],
        )
        await world.connect(
            "opencode-zen",
            "sk-opencode-zen-e2e-secret-0005",
            label="Y",
            offers=[e2e_offer("opencode-zen", model=y, maker="maker")],
        )
        # Disable X after connecting it.
        row = await world.pool.fetchrow(
            "SELECT id FROM core.connections WHERE workspace_id = $1 AND provider = 'openai'",
            world.workspace,
        )
        assert row is not None
        await world.app.state.connections.update(world.workspace, row["id"], enabled=False)
        if restriction == "workspace":
            await save_prefs(world, models=frozenset({x}))
        else:
            await narrow_key(world, models=[x])
        reply = await world.client.post("/v1/chat/completions", json=chat_body(AUTO))
        assert (reply.status_code, reply.json()["error"]["code"]) == (
            503,
            NO_SUITABLE_CONNECTION,
        )
        message = reply.json()["error"]["message"]
        assert "disabled" in message
        assert "NO_SUITABLE_MODEL" not in message
        assert world.upstream.requests == []


@pytest.mark.parametrize(
    "cause, expected",
    [
        ("auto_switch", "auto_switch_off"),
        ("exhausted", "no allowance left"),
        ("unusable", "no_known_price"),
    ],
)
async def test_restricted_auto_reports_other_ineligibility_causes(
    cause: str, expected: str
) -> None:
    x, y = "maker/x", "maker/y"
    cards = (
        make_card(x, provider="maker"),
        make_card(y, provider="maker"),
    )
    conn_x = connection("openai", id=cid(1), auto_switch=cause != "auto_switch")
    conn_y = connection("opencode-zen", id=cid(2), position=1)
    connections = FakeConnectionStore([conn_x, conn_y], {cid(1): SECRET_ONE, cid(2): SECRET_TWO})
    offers = FakeOfferStore(
        {
            "openai": [offer("openai", model=x, prices=() if cause == "unusable" else None)],
            "opencode-zen": [offer("opencode-zen", model=y)],
        }
    )
    plans = FakePlanStore()
    if cause == "exhausted":
        plans.snapshots.append(
            snapshot(
                cid(1),
                provider="openai",
                state=UsagePlanState.EXHAUSTED,
                next_check_at=NOW + timedelta(hours=1),
            )
        )
    service = make_service(connections, offers, plans, cards=cards)
    live = LiveRouter(make_base_catalog(*cards))
    view = await service.with_offers(live, "ws", format_name="chat", ask=asking())
    with pytest.raises(ApiError) as caught:
        view.decide(asking(), None, Preferences(models=frozenset({x})))
    assert (caught.value.status, caught.value.code) == (503, NO_SUITABLE_CONNECTION)
    assert expected in caught.value.message
    assert "not_on_the_customers_list" not in caught.value.message


async def test_no_best_explanation_is_bounded_for_many_models() -> None:
    cards = tuple(make_card(f"maker/m{index:03d}", provider="maker") for index in range(100))
    offers = [
        make_offer("openai", model_id=card["model_id"], maker="maker", prices=()) for card in cards
    ]
    base = Catalog(
        version="many",
        cards=cards,
        models={card["model_id"]: make_model(card, NOW.date()) for card in cards},
        ranker=Ranker([], {}),
        tasks={},
        replaced={},
        known=frozenset(card["model_id"] for card in cards),
    )
    conn = connection("openai", id=cid(1))
    facts = RequestFacts(format="chat_completions", now=NOW)
    view = LiveRouter(base).with_offers(
        build_offer_catalog(offers, cards),
        request=facts,
        connections=[conn],
    )
    with pytest.raises(ApiError) as caught:
        view.decide(asking(), None, Preferences())
    assert (caught.value.status, caught.value.code) == (503, NO_SUITABLE_CONNECTION)
    assert len(caught.value.message) <= MOST_EXPLANATION
    assert "and 97 more" in caught.value.message


async def test_single_model_problem_explanation_is_bounded() -> None:
    card = make_card(MODEL, provider="maker")
    offers = [
        make_offer("openai", model_id=MODEL, maker="maker", prices=(), read_at=NOW)
        for _ in range(100)
    ]
    base = make_base_catalog(card)
    conn = connection("openai", id=cid(1))
    facts = RequestFacts(format="chat_completions", now=NOW)
    view = LiveRouter(base).with_offers(
        build_offer_catalog(offers, [card]),
        request=facts,
        connections=[conn],
    )
    with pytest.raises(ApiError) as caught:
        view.decide(asking(), None, Preferences())
    assert (caught.value.status, caught.value.code) == (503, NO_SUITABLE_CONNECTION)
    assert len(caught.value.message) <= MOST_EXPLANATION


# --- Streaming timeout and refusal cooldowns -------------------------------------------------


class HangingProvider:
    async def open(
        self, fmt: Any, body: bytes, *, stream: bool, sent: asyncio.Event | None = None
    ) -> Upstream:
        await asyncio.Event().wait()
        raise AssertionError("unreachable")


class HealthyProvider:
    async def open(
        self, fmt: Any, body: bytes, *, stream: bool, sent: asyncio.Event | None = None
    ) -> Upstream:
        if sent is not None:
            sent.set()
        return Upstream(httpx.Response(200), None)


class RefusingProvider:
    def __init__(self, status: int) -> None:
        self.status = status

    async def open(
        self, fmt: Any, body: bytes, *, stream: bool, sent: asyncio.Event | None = None
    ) -> Upstream:
        raise ProviderRefused(self.status)


async def test_stream_open_timeout_rests_connection_before_release() -> None:
    conn = connection("openai", id=cid(1))
    service = make_service(
        FakeConnectionStore([conn], {cid(1): SECRET_ONE}),
        FakeOfferStore({"openai": [offer("openai")]}),
    )
    calls = Calls(
        cast(Ledger, NullLedger()),
        cast(OpenRouter, HangingProvider()),
        NoRest(),
        0.05,
        spawn,
        connections=service,
    )
    plan = Plan(
        model=MODEL,
        effort=None,
        payload=b"{}",
        held_nanos=1,
        decision={"data_collection": "allow"},
        session=None,
        connection_id=cid(1),
        connection_provider="openai",
        connection_reason="test",
        connection_paid_by="use",
    )
    gone = asyncio.create_task(_never())
    try:
        with pytest.raises(ApiError) as caught:
            await calls._open_stream(
                Call(
                    fmt=Chat(),
                    hold=Hold(uuid.uuid4(), uuid.uuid4()),
                    plan=plan,
                    backups=(),
                    keep_reply=True,
                ),
                gone,
            )
    finally:
        gone.cancel()
    assert (caught.value.status, caught.value.code) == (502, "PROVIDER_FAILED")
    assert cid(1) in service.resting_connections()


class RoutedTimeoutCalls(Calls):
    def _sender(self, plan: Any) -> Any:
        return HangingProvider() if plan.connection_id == cid(1) else HealthyProvider()


async def test_stream_open_timeout_attempts_same_model_failover_when_unsent() -> None:
    first = connection("openai", id=cid(1), position=0)
    second = connection("opencode-zen", id=cid(2), position=1)
    service = make_service(
        FakeConnectionStore([first, second], {cid(1): SECRET_ONE, cid(2): SECRET_TWO}),
        FakeOfferStore(
            {
                "openai": [offer("openai", prices=price_lines("1", "2"))],
                "opencode-zen": [offer("opencode-zen", prices=price_lines("5", "6"))],
            }
        ),
    )
    serving = await service.resolve("ws", model=MODEL, format_name="chat", ask=asking())
    assert serving is not None and serving.choice.connection_id == cid(1)
    plan = plan_for(serving)
    calls = RoutedTimeoutCalls(
        cast(Ledger, NullLedger()),
        cast(OpenRouter, HangingProvider()),
        NoRest(),
        0.05,
        spawn,
        connections=service,
    )
    gone = asyncio.create_task(_never())
    try:
        moved, _upstream = await calls._open_stream(
            Call(
                fmt=Chat(),
                hold=Hold(uuid.uuid4(), uuid.uuid4()),
                plan=plan,
                backups=(),
                keep_reply=True,
            ),
            gone,
        )
    finally:
        gone.cancel()
    assert moved.plan.connection_id == cid(2)
    assert cid(1) in service.resting_connections()


async def test_caller_gone_with_provider_refusal_still_rests_connection() -> None:
    conn = connection("openai", id=cid(1))
    service = make_service(
        FakeConnectionStore([conn], {cid(1): SECRET_ONE}),
        FakeOfferStore({"openai": [offer("openai")]}),
    )
    calls = Calls(
        cast(Ledger, NullLedger()),
        cast(OpenRouter, RefusingProvider(429)),
        NoRest(),
        5.0,
        spawn,
        connections=service,
    )
    plan = Plan(
        model=MODEL,
        effort=None,
        payload=b"{}",
        held_nanos=1,
        decision={"data_collection": "allow"},
        session=None,
        connection_id=cid(1),
        connection_provider="openai",
        connection_reason="test",
        connection_paid_by="use",
    )
    gone = asyncio.create_task(asyncio.sleep(0))
    await gone
    with pytest.raises(ApiError) as caught:
        await calls._open_stream(
            Call(
                fmt=Chat(),
                hold=Hold(uuid.uuid4(), uuid.uuid4()),
                plan=plan,
                backups=(),
                keep_reply=True,
            ),
            gone,
        )
    assert (caught.value.status, caught.value.code) == (429, "PROVIDER_BUSY")
    assert cid(1) in service.resting_connections()


async def test_midstream_pump_failure_rests_connection() -> None:
    conn = connection("openai", id=cid(1))
    service = make_service(
        FakeConnectionStore([conn], {cid(1): SECRET_ONE}),
        FakeOfferStore({"openai": [offer("openai")]}),
    )
    calls = Calls(
        cast(Ledger, NullLedger()),
        cast(OpenRouter, HangingProvider()),
        NoRest(),
        5.0,
        spawn,
        connections=service,
    )
    plan = Plan(
        model=MODEL,
        effort=None,
        payload=b"{}",
        held_nanos=1,
        decision={"data_collection": "allow"},
        session=None,
        connection_id=cid(1),
        connection_provider="openai",
        connection_reason="test",
        connection_paid_by="use",
    )

    class CutReply:
        headers = httpx.Headers()
        is_stream_consumed = False

        def aiter_raw(self) -> AsyncIterator[bytes]:
            return self.aiter_bytes()

        async def aiter_bytes(self) -> AsyncIterator[bytes]:
            raise httpx.ReadError("cut")
            yield b""

    sent: list[dict[str, Any]] = []

    async def send(message: dict[str, Any]) -> None:
        sent.append(message)

    upstream = Upstream(cast(httpx.Response, CutReply()), None)
    await calls._pump(
        Call(
            fmt=Chat(),
            hold=Hold(uuid.uuid4(), uuid.uuid4()),
            plan=plan,
            backups=(),
            keep_reply=True,
        ),
        upstream,
        Outcome(),
        bytearray(),
        cast(Any, send),
    )
    assert cid(1) in service.resting_connections()
    assert sent


# --- Service clock date for offer usability ---------------------------------------------------


async def test_offer_usability_uses_injected_service_date() -> None:
    card = {**make_card(MODEL, provider="maker"), "retires": "2026-12-25"}
    conn = connection("openai", id=cid(1))
    connections = FakeConnectionStore([conn], {cid(1): SECRET_ONE})
    offers = FakeOfferStore({"openai": [offer("openai")]})
    past = datetime(2026, 12, 24, 12, 0, tzinfo=UTC)
    future = datetime(2026, 12, 26, 12, 0, tzinfo=UTC)

    def service_at(when: datetime) -> ConnectionService:
        return ConnectionService(
            cast(ConnectionStore, connections),
            cast(OfferStore, offers),
            cast(PlanUsageStore, None),
            cards=(card,),
            clock=lambda: when,
        )

    early = service_at(past)
    serving = await early.resolve("ws", model=MODEL, format_name="chat", ask=asking())
    assert serving is not None
    catalog, _, _, _ = await early.catalog_for("ws", format_name="chat", ask=asking())
    assert MODEL in catalog.models and not catalog.problems.get(MODEL)

    late = service_at(future)
    with pytest.raises(ApiError) as unavailable:
        await late.resolve("ws", model=MODEL, format_name="chat", ask=asking())
    assert (unavailable.value.status, unavailable.value.code) == (503, NO_SUITABLE_CONNECTION)
    assert "retired" in unavailable.value.message
    catalog_late, _, _, _ = await late.catalog_for("ws", format_name="chat", ask=asking())
    assert MODEL not in catalog_late.models
    assert any("retired" in problem for problem in catalog_late.problems[MODEL])
