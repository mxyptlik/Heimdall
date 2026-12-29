"""Offer-backed planning, hold and same-model failover facts."""

import asyncio
import inspect
import json
import uuid
from dataclasses import replace
from decimal import Decimal
from typing import Any, cast

import pytest
from starlette.requests import Request
from starlette.responses import Response

from heimdall_api import db
from heimdall_api.access import Access, Limits
from heimdall_api.calls import Call, Calls, Plan
from heimdall_api.choosing import (
    choose_connection,
    diagnose_connections,
    effective_output_tokens,
)
from heimdall_api.connection_service import (
    NO_SUITABLE_CONNECTION,
    Serving,
    facts_for_request,
)
from heimdall_api.errors import ApiError
from heimdall_api.formats.base import Media as RequestMedia
from heimdall_api.formats.chat import Chat
from heimdall_api.generate import Answers
from heimdall_api.ledger import Hold, Ledger, OverCap
from heimdall_api.live import DEFAULT_OUTPUT_TOKENS, LiveRouter
from heimdall_api.money import nanos_to_usd
from heimdall_api.offer import Limits as OfferLimits
from heimdall_api.offer import Price
from heimdall_api.offer_catalog import build_offer_catalog, model_for_offer
from heimdall_api.plan import PlanRules, make_plan
from heimdall_api.pool import Choice
from heimdall_api.preferences import Preferences, PreferenceStore
from heimdall_api.provider import OpenRouter
from heimdall_api.routing import Decision, Router

from .conftest import new_database
from .test_connection_serving import (
    CARDS,
    MODEL,
    MODEL_SPEC,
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
    price_lines,
    spawn,
)
from .test_offer_catalog import make_base_catalog, make_card

SECRET_THREE = "sk-connection-secret-three-0003"
BODY: dict[str, Any] = {
    "model": MODEL,
    "messages": [{"role": "user", "content": "hi"}],
}


def rules_for(
    serving: Serving | None = None,
    *,
    offer: Any = None,
    offer_card: Any = None,
    models: dict[str, Any] | None = None,
    input_tokens: int = 100,
) -> PlanRules:
    chosen_offer = offer
    chosen_card = offer_card
    route = None
    sent_model = None
    connection_id = None
    connection_provider = None
    connection_reason = None
    connection_paid_by = None
    connection_fallback = False
    if serving is not None:
        choice = serving.choice
        chosen_offer = choice.offer
        chosen_card = serving.card
        route = serving.route
        sent_model = choice.offer.id
        connection_id = choice.connection_id
        connection_provider = choice.provider_id
        connection_reason = choice.reason
        connection_paid_by = choice.paid_by
        connection_fallback = serving.fallback
    return PlanRules(
        models={MODEL: MODEL_SPEC} if models is None else models,
        no_training=False,
        record={"reason": "test"},
        session_key=None,
        before=None,
        task=None,
        quick_answers=False,
        media=RequestMedia(),
        input_tokens=input_tokens,
        work=None,
        offer=chosen_offer,
        offer_card=chosen_card,
        route=route,
        sent_model=sent_model,
        connection_id=connection_id,
        connection_provider=connection_provider,
        connection_reason=connection_reason,
        connection_paid_by=connection_paid_by,
        connection_fallback=connection_fallback,
        serving=serving,
    )


def plan_for_serving(serving: Serving, *, asked: int | None, input_tokens: int = 100) -> Plan:
    return make_plan(
        Chat(),
        BODY,
        Choice(MODEL, None),
        asked,
        rules_for(serving, input_tokens=input_tokens),
    )


def expected_hold(
    chosen: Any,
    payload: bytes,
    *,
    asked: int | None,
    input_tokens: int,
) -> int:
    built = model_for_offer(chosen, CARDS[0], model_id=MODEL)
    limit = min(asked or DEFAULT_OUTPUT_TOKENS, built.max_output_tokens)
    room = built.context_tokens - int(input_tokens * 1.1)
    limit = max(min(limit, room), min(limit, 1_000))
    most = built.most_tokens(len(payload) + 2048, 0, files=False)
    return built.worst_case(most, limit, hour_cache=False)


def test_offer_output_limit_smaller_than_scorecard_clamps_sent_max_tokens() -> None:
    small = offer(
        "openai",
        limits=OfferLimits(context=200_000, input=100_000, output=1_234),
    )
    assert MODEL_SPEC.max_output_tokens == 8_000
    plan = make_plan(
        Chat(),
        BODY,
        Choice(MODEL, None),
        None,
        rules_for(offer=small, offer_card=CARDS[0]),
    )
    assert json.loads(plan.payload)["max_tokens"] == 1_234
    assert plan.pricing is small
    assert plan.decision["offer_id"] == small.id
    assert plan.decision["offer"]["id"] == small.id
    assert plan.decision["offer"]["read_at"] == small.read_at.isoformat()
    assert plan.decision["offer_read_at"] == small.read_at.isoformat()

    asked_bigger = make_plan(
        Chat(),
        BODY,
        Choice(MODEL, None),
        5_000,
        rules_for(offer=small, offer_card=CARDS[0]),
    )
    assert json.loads(asked_bigger.payload)["max_tokens"] == 1_234


def test_omitted_max_tokens_uses_effective_default_and_offer_limits() -> None:
    facts = facts_for_request(
        request_format="chat",
        now=NOW,
        ask=asking(input_bytes=400, output_limit=None),
    )
    assert facts.output_tokens == DEFAULT_OUTPUT_TOKENS
    assert facts.output_default is True

    small = offer(
        "openai",
        prices=price_lines("1", "2"),
        limits=OfferLimits(context=200_000, input=100_000, output=4_096),
    )
    assert effective_output_tokens(facts, small) == 4_096
    conn = connection("openai", id=cid(1))
    chosen = choose_connection(facts, [conn], [small])
    assert chosen is not None
    assert chosen.offer is small

    too_small_context = offer(
        "openai",
        prices=price_lines("1", "2"),
        limits=OfferLimits(context=4_096, input=100_000, output=4_096),
    )
    diagnosis = diagnose_connections(facts, [conn], [too_small_context])
    assert diagnosis.choice is None
    assert diagnosis.excluded[0].reason == "too_long_for_context"

    explicit_small = replace(facts, output_tokens=1_000, output_default=False)
    assert choose_connection(explicit_small, [conn], [too_small_context]) is not None

    catalog = build_offer_catalog([small], [dict(CARDS[0])])
    selection = catalog.select(MODEL, facts, [conn])
    assert selection is not None
    assert selection.price is not None
    assert selection.price.output_usd_per_million == Decimal("2")
    assert selection.cost_usd == (Decimal(100) * 1 + Decimal(4_096) * 2) / 1_000_000


async def test_expensive_offer_hold_uses_offer_prices_and_cap_cannot_be_underheld() -> None:
    conn = connection("openai", id=cid(1))
    connections = FakeConnectionStore([conn], {cid(1): SECRET_ONE})
    expensive = offer(
        "openai",
        prices=price_lines("100", "200"),
        limits=OfferLimits(context=200_000, input=100_000, output=8_000),
    )
    offers = FakeOfferStore({"openai": [expensive]})
    service = make_service(connections, offers, FakePlanStore())
    serving = await service.resolve(
        "ws",
        model=MODEL,
        format_name="chat",
        ask=asking(input_bytes=400, output_limit=1_000),
    )
    assert serving is not None

    plan = plan_for_serving(serving, asked=1_000, input_tokens=100)
    legacy = make_plan(
        Chat(),
        BODY,
        Choice(MODEL, None),
        1_000,
        rules_for(input_tokens=100),
    )
    assert plan.held_nanos > legacy.held_nanos
    assert plan.held_nanos == expected_hold(expensive, plan.payload, asked=1_000, input_tokens=100)

    async with new_database() as database:
        pool = await db.connect(database.url)
        await db.migrate(pool)
        try:
            workspace = f"ws-{uuid.uuid4().hex[:8]}"
            cap = plan.held_nanos - 1
            assert cap >= legacy.held_nanos
            await pool.execute(
                "INSERT INTO core.workspaces (id, cap_nanos) VALUES ($1, $2)",
                workspace,
                cap,
            )
            ledger = Ledger(pool, 60)
            with pytest.raises(OverCap):
                await ledger.reserve(
                    workspace,
                    plan.model,
                    plan.held_nanos,
                    b"body",
                    None,
                    "chat",
                    MODEL,
                    plan.decision,
                    plan.session,
                    hold=Hold(uuid.uuid4(), uuid.uuid4()),
                    attribution=plan.attribution,
                )
        finally:
            await pool.close()


async def test_same_model_failover_replans_prices_limits_and_held_nanos() -> None:
    first_offer = offer(
        "openai",
        prices=price_lines("1", "2"),
        limits=OfferLimits(context=200_000, input=100_000, output=4_000),
    )
    second_offer = offer(
        "opencode-zen",
        model="model",
        prices=price_lines("50", "80"),
        limits=OfferLimits(context=150_000, input=100_000, output=500),
    )
    first = connection("openai", id=cid(1), position=0)
    second = connection("opencode-zen", id=cid(2), position=1)
    connections = FakeConnectionStore([first, second], {cid(1): SECRET_ONE, cid(2): SECRET_TWO})
    offers = FakeOfferStore({"openai": [first_offer], "opencode-zen": [second_offer]})
    service = make_service(connections, offers, FakePlanStore())
    serving = await service.resolve(
        "ws",
        model=MODEL,
        format_name="chat",
        ask=asking(input_bytes=400, output_limit=None),
    )
    assert serving is not None and serving.choice.connection_id == cid(1)
    initial = plan_for_serving(serving, asked=None, input_tokens=100)
    assert json.loads(initial.payload)["max_completion_tokens"] == 4_000
    assert "max_tokens" not in json.loads(initial.payload)
    assert initial.pricing is first_offer

    replaced: list[tuple[tuple[Any, ...], dict[str, Any]]] = []

    class RecordingLedger:
        async def replace(self, *args: Any, **kwargs: Any) -> None:
            replaced.append((args, kwargs))

    calls = Calls(
        cast(Ledger, RecordingLedger()),
        cast(OpenRouter, None),
        NoRest(),
        5.0,
        spawn,
        connections=service,
    )
    moved = await calls._fail_over_connection(
        Call(
            fmt=Chat(),
            hold=Hold(uuid.uuid4(), uuid.uuid4()),
            plan=initial,
            backups=(),
            keep_reply=True,
        )
    )
    assert moved is not None
    assert moved.plan.connection_id == cid(2)
    assert moved.plan.pricing is second_offer
    assert moved.plan.held_nanos != initial.held_nanos
    assert moved.plan.held_nanos == expected_hold(
        second_offer, moved.plan.payload, asked=None, input_tokens=100
    )
    payload = json.loads(moved.plan.payload)
    assert payload["model"] == "model"
    assert payload["max_tokens"] == 500
    assert moved.plan.decision["offer_id"] == "model"
    assert moved.plan.decision["offer"]["read_at"] == second_offer.read_at.isoformat()
    assert moved.plan.decision["held"] == nanos_to_usd(moved.plan.held_nanos)
    assert len(replaced) == 1
    args, kwargs = replaced[0]
    assert args[2] == moved.plan.held_nanos
    assert kwargs["fresh"].attempt_id == moved.hold.attempt_id


async def test_failover_skips_over_cap_offer_and_unknown_offer() -> None:
    first_offer = offer(
        "openai",
        prices=price_lines("0.001", "0.002"),
        limits=OfferLimits(context=200_000, input=100_000, output=4_000),
    )
    over_cap_offer = offer(
        "opencode-zen",
        prices=price_lines("0.01", "0.02"),
        limits=OfferLimits(context=200_000, input=100_000, output=1_000),
    )
    unknown_offer = offer("openrouter", prices=())
    last_offer = offer(
        "vercel",
        prices=price_lines("3", "4"),
        limits=OfferLimits(context=200_000, input=100_000, output=2_000),
    )
    first = connection("openai", id=cid(1), position=0)
    second = connection("opencode-zen", id=cid(2), position=1)
    third = connection("openrouter", id=cid(3), position=2)
    fourth = connection("vercel", id=cid(4), position=3)
    connections = FakeConnectionStore(
        [first, second, third, fourth],
        {
            cid(1): SECRET_ONE,
            cid(2): SECRET_TWO,
            cid(3): SECRET_THREE,
            cid(4): "sk-connection-secret-four-0004",
        },
    )
    offers = FakeOfferStore(
        {
            "openai": [first_offer],
            "opencode-zen": [over_cap_offer],
            "openrouter": [unknown_offer],
            "vercel": [last_offer],
        }
    )
    service = make_service(connections, offers, FakePlanStore())
    serving = await service.resolve(
        "ws",
        model=MODEL,
        format_name="chat",
        ask=asking(input_bytes=400, output_limit=None),
    )
    assert serving is not None
    assert serving.choice.connection_id == cid(1)
    assert {found.id for found in serving.offers} == {
        first_offer.id,
        over_cap_offer.id,
        last_offer.id,
    }
    initial = plan_for_serving(serving, asked=None, input_tokens=100)

    replaced: list[int] = []

    class OverCapLedger:
        async def replace(self, *args: Any, **kwargs: Any) -> None:
            replaced.append(args[2])
            if len(replaced) == 1:
                raise OverCap

    calls = Calls(
        cast(Ledger, OverCapLedger()),
        cast(OpenRouter, None),
        NoRest(),
        5.0,
        spawn,
        connections=service,
    )
    moved = await calls._fail_over_connection(
        Call(
            fmt=Chat(),
            hold=Hold(uuid.uuid4(), uuid.uuid4()),
            plan=initial,
            backups=(),
            keep_reply=True,
        )
    )
    assert moved is not None
    assert moved.plan.connection_id == cid(4)
    assert moved.plan.pricing is last_offer
    assert moved.plan.held_nanos == expected_hold(
        last_offer, moved.plan.payload, asked=None, input_tokens=100
    )
    assert json.loads(moved.plan.payload)["max_tokens"] == 2_000
    assert len(replaced) == 2
    assert replaced[1] == moved.plan.held_nanos
    assert replaced[0] != moved.plan.held_nanos
    assert cid(3) not in connections.decrypted


@pytest.mark.parametrize(
    "bad",
    [
        offer("openai", prices=()),
        offer(
            "openai",
            prices=(Price(what="input", usd=Decimal("1")),),
        ),
        offer(
            "openai",
            prices=(
                *price_lines("1", "2"),
                Price(what="custom_fee", usd=Decimal("1")),
            ),
        ),
        offer("openai", limits=OfferLimits(context=None, output=1_000)),
        offer("openai", limits=OfferLimits(context=100_000, output=None)),
        offer("openai", limits=OfferLimits(context=100_000, input=None, output=None)),
    ],
)
async def test_unknown_or_missing_offer_facts_fail_closed_for_hold_and_choice(
    bad: Any,
) -> None:
    with pytest.raises(ApiError) as hold_error:
        make_plan(
            Chat(),
            BODY,
            Choice(MODEL, None),
            None,
            rules_for(offer=bad, offer_card=CARDS[0]),
        )
    assert hold_error.value.status == 503
    assert hold_error.value.code == NO_SUITABLE_CONNECTION

    conn = connection("openai", id=cid(1))
    connections = FakeConnectionStore([conn], {cid(1): SECRET_ONE})
    offers = FakeOfferStore({"openai": [bad]})
    service = make_service(connections, offers, FakePlanStore())
    with pytest.raises(ApiError) as choice_error:
        await service.resolve(
            "ws",
            model=MODEL,
            format_name="chat",
            ask=asking(input_bytes=400, output_limit=None),
        )
    assert choice_error.value.status == 503
    assert choice_error.value.code == NO_SUITABLE_CONNECTION
    assert connections.decrypted == []

    card = make_card(MODEL, provider="maker")
    base = make_base_catalog(card)
    facts = facts_for_request(
        request_format="chat",
        now=NOW,
        ask=asking(input_bytes=400, output_limit=None),
    )
    view = LiveRouter(base).with_offers(
        build_offer_catalog([bad], [card]),
        request=facts,
        connections=[conn],
    )
    with pytest.raises(ApiError) as no_model:
        view.decide(asking(), None, Preferences())
    assert no_model.value.code == "NO_SUITABLE_CONNECTION"


async def test_backup_model_plan_uses_backup_offers_facts() -> None:
    backup_model = "maker/backup"
    model_offer = offer(
        "openai",
        prices=price_lines("1", "2"),
        limits=OfferLimits(context=200_000, input=100_000, output=4_000),
    )
    backup_offer = offer(
        "openai",
        model=backup_model,
        prices=price_lines("7", "11"),
        limits=OfferLimits(context=100_000, input=80_000, output=500),
    )
    cards = (
        {"model_id": MODEL, "provider": "maker"},
        {"model_id": backup_model, "provider": "maker"},
    )

    class OneBackupTable:
        def for_workspace(self, workspace: str) -> "OneBackupTable":
            return self

        def decide(self, ask: Any, pin: Any) -> Decision:
            return Decision(
                Choice(MODEL, None),
                "test",
                "new",
                (Choice(backup_model, None),),
                {"reason": "test"},
            )

    class RecordingCalls:
        def __init__(self) -> None:
            self.calls: list[Call] = []

        async def whole(self, call: Call, request: Any = None) -> Response:
            self.calls.append(call)
            return Response(b"{}", media_type="application/json")

    async with new_database() as database:
        pool = await db.connect(database.url)
        await db.migrate(pool)
        try:
            access = Access(pool)
            api_key = "backup-offer-key-000000000000001"
            workspace = f"ws-{uuid.uuid4().hex[:8]}"
            await access.set_environment(workspace, Limits(1_000_000_000, 1000, 1000), api_key)
            conn = connection("openai", id=cid(1), workspace=workspace)
            connections = FakeConnectionStore([conn], {cid(1): SECRET_ONE})
            offers = FakeOfferStore({"openai": [model_offer, backup_offer]})
            service = make_service(connections, offers, FakePlanStore(), cards=cards)
            calls = RecordingCalls()
            answers = Answers(
                Ledger(pool, 60),
                access,
                PreferenceStore(pool),
                cast(Calls, calls),
                None,
                None,
                cast(Router, OneBackupTable()),
                {MODEL: MODEL_SPEC, backup_model: MODEL_SPEC},
                spawn,
                connections=service,
            )
            body = json.dumps(
                {
                    "model": MODEL,
                    "messages": [{"role": "user", "content": "hi"}],
                }
            ).encode()
            sent = False
            never = asyncio.Event()

            async def receive() -> dict[str, Any]:
                nonlocal sent
                if not sent:
                    sent = True
                    return {"type": "http.request", "body": body, "more_body": False}
                await never.wait()
                return {"type": "http.disconnect"}

            request = Request(
                {
                    "type": "http",
                    "method": "POST",
                    "path": "/v1/chat/completions",
                    "headers": [],
                    "query_string": b"",
                    "http_version": "1.1",
                    "scheme": "http",
                    "server": ("test", 80),
                    "client": ("127.0.0.1", 1234),
                },
                receive,
            )
            response = await answers.answer(Chat(), request, api_key, None)
            assert response.status_code == 200
            assert len(calls.calls) == 1
            assert len(calls.calls[0].backups) == 1
            made = calls.calls[0].backups[0]()
            backup_plan = await made if inspect.isawaitable(made) else made
            assert backup_plan is not None
            assert backup_plan.pricing is backup_offer
            assert backup_plan.held_nanos == expected_hold(
                backup_offer, backup_plan.payload, asked=None, input_tokens=100
            )
            payload = json.loads(backup_plan.payload)
            assert payload["model"] == backup_model
            assert payload["max_completion_tokens"] == 500
            assert "max_tokens" not in payload
            assert backup_plan.decision["offer_id"] == backup_model
            assert backup_plan.decision["offer"]["read_at"] == backup_offer.read_at.isoformat()
        finally:
            await pool.close()


async def test_zero_stored_connections_keeps_legacy_plan_unchanged() -> None:
    connections = FakeConnectionStore([], {})
    offers = FakeOfferStore({"openai": [offer("openai")]})
    service = make_service(connections, offers, FakePlanStore())
    assert await service.resolve("ws", model=MODEL, format_name="chat", ask=asking()) is None
    plan = make_plan(
        Chat(),
        BODY,
        Choice(MODEL, None),
        12,
        rules_for(input_tokens=100),
    )
    assert plan.pricing is MODEL_SPEC
    assert plan.model == MODEL
    assert json.loads(plan.payload)["max_tokens"] == 12
    assert "offer" not in plan.decision
    assert "offer_id" not in plan.decision
    assert "offer_read_at" not in plan.decision
