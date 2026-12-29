"""Serving requests through workspace connections: wiring, dispatch, failover and stickiness."""

import asyncio
import json
import uuid
from collections.abc import AsyncIterator, Coroutine, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any, cast

import httpx
import pytest
from starlette.requests import Request
from starlette.responses import Response
from starlette.types import Message

from heimdall_api import db
from heimdall_api.access import Access, Limits
from heimdall_api.adapters import Route
from heimdall_api.calls import Call, Calls, Plan
from heimdall_api.catalog import Catalog
from heimdall_api.choosing import choose_connection, diagnose_connections
from heimdall_api.connection_service import (
    CONNECTION_NOT_ALLOWED,
    NO_SUITABLE_CONNECTION,
    ConnectionService,
    Serving,
    facts_for_request,
    format_name,
    named_connection,
    offers_for_model,
    plan_states,
)
from heimdall_api.connections import BY_ID, Connection, ConnectionStore
from heimdall_api.errors import ApiError
from heimdall_api.formats.base import Media as RequestMedia
from heimdall_api.formats.base import Turns
from heimdall_api.formats.chat import Chat
from heimdall_api.gates import Rules
from heimdall_api.generate import Answers
from heimdall_api.ledger import Attribution, Ending, Hold, Ledger, Session, Usage
from heimdall_api.live import LiveRouter
from heimdall_api.offer import Abilities, Door, Offer, Price, Privacy
from heimdall_api.offer import Limits as OfferLimits
from heimdall_api.offer import Media as OfferMedia
from heimdall_api.offer_store import OfferStore
from heimdall_api.plan import PlanRules, make_plan
from heimdall_api.plan_usage import (
    PlanSnapshot,
    PlanUsageStore,
    PlanWindow,
)
from heimdall_api.plan_usage import (
    PlanState as UsagePlanState,
)
from heimdall_api.pool import Choice, Model, Prices, load_pool
from heimdall_api.preferences import Preferences, PreferenceStore
from heimdall_api.provider import OpenRouter, ProviderRefused
from heimdall_api.ranking import Ranker, load_tasks
from heimdall_api.routing import Ask, Router

from .conftest import POOL as TEST_POOL
from .conftest import new_database

NOW = datetime(2026, 12, 25, 12, 0, tzinfo=UTC)
READ_AT = datetime(2026, 12, 24, 12, 0, tzinfo=UTC)
MODEL = "maker/model"
SECRET_ONE = "sk-connection-secret-one-0001"
SECRET_TWO = "sk-connection-secret-two-0002"
MODEL_SPEC = Model(
    id=MODEL,
    prices=(Prices(above_tokens=0, input=1_000, output=2_000, cache_read=100, cache_write=1_000),),
    context_tokens=100_000,
    max_output_tokens=8_000,
    tools=True,
    json_schema=True,
    efforts=frozenset({"low", "medium", "high"}),
)
CARDS: tuple[Mapping[str, Any], ...] = ({"model_id": MODEL, "provider": "maker"},)
TEXT_ONLY: frozenset[OfferMedia] = frozenset({"text"})


def cid(number: int) -> uuid.UUID:
    return uuid.UUID(int=number)


def connection(
    provider: str,
    *,
    id: uuid.UUID,
    workspace: str = "ws",
    enabled: bool = True,
    auto_switch: bool = True,
    position: int = 0,
    label: str = "",
) -> Connection:
    return Connection(
        id=id,
        workspace=workspace,
        provider=provider,
        label=label,
        ending="0001",
        auto_switch=auto_switch,
        enabled=enabled,
        position=position,
        created_at=READ_AT,
    )


def price_lines(input_price: str, output_price: str) -> tuple[Price, Price]:
    return (
        Price(what="input", usd=Decimal(input_price)),
        Price(what="output", usd=Decimal(output_price)),
    )


def offer(
    provider: str,
    *,
    model: str = MODEL,
    prices: tuple[Price, ...] | None = None,
    reads: frozenset[OfferMedia] | None = TEXT_ONLY,
    writes: frozenset[OfferMedia] | None = TEXT_ONLY,
    can: Abilities | None = None,
    limits: OfferLimits | None = None,
    privacy: Privacy | None = None,
    doors: tuple[Door, ...] | None = None,
) -> Offer:
    known = BY_ID[provider]
    if doors is None:
        doors = tuple(Door(format=fmt, base_url=known.base_url) for fmt in known.formats)
    if prices is None:
        prices = price_lines("1", "2")
    if limits is None:
        limits = OfferLimits(context=200_000, input=100_000, output=16_000)
    if can is None:
        can = Abilities(tools=True, structured_output=True)
    if privacy is None:
        privacy = Privacy(trains_on_data="none", keeps_data="none")
    return Offer(
        connection=provider,
        id=model,
        name="Model",
        kind="chat",
        read_at=READ_AT,
        maker="maker",
        reads=reads,
        writes=writes,
        limits=limits,
        can=can,
        doors=doors,
        privacy=privacy,
        prices=prices,
    )


def asking(
    *,
    input_bytes: int = 400,
    output_limit: int | None = None,
    needs: frozenset[str] = frozenset(),
    tools: int = 0,
    json_schema: bool = False,
) -> Ask:
    turns = Turns(
        first_user_text="hi",
        assistant_turns=0,
        tool_results=0,
        tool_errors=0,
        tool_result_last=False,
        tools=tools,
        json_schema=json_schema,
        needs=needs,
    )
    return Ask(
        model="auto",
        task=None,
        high_risk=False,
        input_bytes=input_bytes,
        output_limit=output_limit,
        turns=turns,
    )


def snapshot(
    connection_id: uuid.UUID,
    *,
    provider: str = "opencode-go",
    state: UsagePlanState = UsagePlanState.OK,
    renews_at: datetime | None = None,
    remaining: Decimal | None = None,
    next_check_at: datetime | None = None,
) -> PlanSnapshot:
    windows: tuple[PlanWindow, ...] = ()
    if remaining is not None or renews_at is not None:
        windows = (
            PlanWindow(
                name="monthly",
                remaining=remaining,
                limit=Decimal(100) if remaining is not None else None,
                renews_at=renews_at,
                status="rate-limited" if state is not UsagePlanState.OK else "ok",
            ),
        )
    return PlanSnapshot(
        connection_id=connection_id,
        provider=provider,
        windows=windows,
        observed_at=NOW,
        state=state,
        limit_reached=state is not UsagePlanState.OK,
        renews_at=renews_at,
        next_check_at=next_check_at,
    )


@dataclass
class FakeConnectionStore:
    rows: list[Connection]
    keys: dict[uuid.UUID, str]
    decrypted: list[uuid.UUID] = field(default_factory=list)

    async def every(self, workspace: str) -> list[Connection]:
        return [row for row in self.rows if row.workspace == workspace]

    async def secret_for(self, workspace: str, connection_id: uuid.UUID) -> str:
        self.decrypted.append(connection_id)
        return self.keys[connection_id]


class FakeOfferStore:
    def __init__(self, offers: Mapping[str, Sequence[Offer]]) -> None:
        self.offers = {provider: list(found) for provider, found in offers.items()}
        self.asked: list[str] = []

    async def present(self, connection: str) -> list[Offer]:
        self.asked.append(connection)
        return list(self.offers.get(connection, ()))


class FakePlanStore:
    def __init__(self, snapshots: Sequence[PlanSnapshot] = ()) -> None:
        self.snapshots = list(snapshots)
        self.asked: list[tuple[str, datetime | None]] = []

    async def for_workspace(
        self, workspace: str, *, at: datetime | None = None
    ) -> list[PlanSnapshot]:
        self.asked.append((workspace, at))
        return list(self.snapshots)


def make_service(
    connections: FakeConnectionStore,
    offers: FakeOfferStore | None = None,
    plans: FakePlanStore | None = None,
    *,
    cards: Sequence[Mapping[str, Any]] = CARDS,
) -> ConnectionService:
    return ConnectionService(
        cast(ConnectionStore, connections),
        cast(OfferStore, offers),
        cast(PlanUsageStore, plans),
        cards=cards,
        clock=lambda: NOW,
    )


def plan_for(serving: Serving) -> Plan:
    choice = serving.choice
    rules = PlanRules(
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
        offer=choice.offer,
        route=serving.route,
        sent_model=choice.offer.id,
        connection_id=choice.connection_id,
        connection_provider=choice.provider_id,
        connection_reason=choice.reason,
        connection_paid_by=choice.paid_by,
        connection_fallback=serving.fallback,
        serving=serving,
    )
    return make_plan(
        Chat(),
        {"model": MODEL, "messages": [{"role": "user", "content": "hi"}]},
        Choice(MODEL, None),
        10,
        rules,
    )


class NoRest:
    def rest(self, model: str, *, not_private: bool = False, **_: Any) -> None:
        return None


def spawn[T](work: Coroutine[Any, Any, T]) -> asyncio.Task[T]:
    return asyncio.create_task(work)


async def make_workspace(pool: db.Database) -> str:
    workspace = f"ws-{uuid.uuid4().hex[:8]}"
    await pool.execute(
        "INSERT INTO core.workspaces (id, cap_nanos) VALUES ($1, $2)",
        workspace,
        1_000_000_000_000,
    )
    return workspace


# --- Request facts, header and plan state ---------------------------------------------------


def test_request_facts_map_format_media_tools_structured_and_named_connection() -> None:
    ask = asking(
        input_bytes=4000,
        output_limit=1234,
        needs=frozenset({"image", "document"}),
        tools=2,
        json_schema=True,
    )
    facts = facts_for_request(
        request_format="chat",
        now=NOW,
        ask=ask,
        no_training=True,
        named_connection=cid(1),
        conversation_connection=cid(2),
    )
    assert facts.format == "chat_completions"
    assert facts.input_tokens == ask.input_tokens
    assert facts.output_tokens == 1234
    assert facts.reads == frozenset({"image", "file"})
    assert facts.writes == frozenset()
    assert facts.tools is True
    assert facts.structured_output is True
    assert facts.no_training is True
    assert facts.named_connection == cid(1)
    assert facts.conversation_connection == cid(2)
    assert format_name("messages") == "messages"
    assert format_name("responses") == "responses"
    with pytest.raises(ValueError, match="unknown request format"):
        format_name("embeddings")


def test_heimdall_connection_header_parses_uuid_and_refuses_malformed() -> None:
    assert named_connection(None) is None
    assert named_connection("   ") is None
    assert named_connection(str(cid(5))) == cid(5)
    with pytest.raises(ApiError) as refused:
        named_connection("not-a-uuid")
    assert (refused.value.status, refused.value.code) == (400, "INVALID_REQUEST")
    assert "Heimdall-Connection" in refused.value.message


def test_plan_states_preserve_renewal_and_exclude_used_up_and_limited() -> None:
    renews = NOW + timedelta(hours=2)
    available = snapshot(cid(1), remaining=Decimal(50), renews_at=renews)
    exhausted = snapshot(
        cid(2),
        state=UsagePlanState.EXHAUSTED,
        remaining=Decimal(0),
        renews_at=NOW + timedelta(hours=1),
    )
    limited = snapshot(
        cid(3),
        provider="openai",
        state=UsagePlanState.LIMITED,
        renews_at=NOW + timedelta(minutes=5),
    )
    renewed = snapshot(
        cid(4),
        state=UsagePlanState.EXHAUSTED,
        renews_at=NOW - timedelta(minutes=1),
    )
    waiting = snapshot(
        cid(5),
        provider="openai",
        state=UsagePlanState.UNKNOWN,
        next_check_at=NOW + timedelta(seconds=30),
    )
    due = snapshot(
        cid(6),
        provider="openai",
        state=UsagePlanState.UNKNOWN,
        next_check_at=NOW,
    )
    found = plan_states([available, exhausted, limited, renewed, waiting, due], NOW)
    assert found[cid(1)].used_up is False
    assert found[cid(1)].remaining == Decimal(50)
    assert found[cid(1)].renews_at == renews
    assert found[cid(2)].used_up is True
    assert found[cid(2)].renews_at == NOW + timedelta(hours=1)
    assert found[cid(3)].used_up is True
    assert found[cid(3)].renews_at == NOW + timedelta(minutes=5)
    assert found[cid(4)].used_up is False
    assert found[cid(4)].renews_at is None
    assert found[cid(5)].used_up is True
    assert found[cid(5)].renews_at is None
    assert found[cid(6)].used_up is False
    assert found[cid(6)].renews_at is None
    waiting_connection = connection("opencode-go", id=cid(5))
    due_connection = connection("opencode-go", id=cid(6))
    facts = facts_for_request(request_format="chat", now=NOW, ask=asking())
    assert choose_connection(facts, [waiting_connection], [offer("opencode-go")], found) is None
    chosen = choose_connection(facts, [due_connection], [offer("opencode-go")], found)
    assert chosen is not None
    assert chosen.connection_id == cid(6)
    assert "renewal time is unknown" in chosen.why


def test_limited_and_exhausted_plans_without_renewal_time_are_excluded_until_due() -> None:
    limited = snapshot(
        cid(1),
        state=UsagePlanState.LIMITED,
        next_check_at=NOW + timedelta(seconds=30),
    )
    exhausted = snapshot(
        cid(2),
        state=UsagePlanState.EXHAUSTED,
        next_check_at=NOW + timedelta(seconds=30),
    )
    unknown = snapshot(
        cid(3),
        state=UsagePlanState.UNKNOWN,
        next_check_at=NOW + timedelta(seconds=30),
    )
    found = plan_states([limited, exhausted, unknown], NOW)
    assert found[cid(1)].used_up is True
    assert found[cid(2)].used_up is True
    assert found[cid(3)].used_up is True

    plan_connection = connection("opencode-go", id=cid(1))
    paid = connection("openai", id=cid(4), position=1)
    facts = facts_for_request(request_format="chat", now=NOW, ask=asking())
    chosen = choose_connection(
        facts,
        [plan_connection, paid],
        [offer("opencode-go"), offer("openai")],
        found,
    )
    assert chosen is not None
    assert chosen.connection_id == cid(4)

    due = plan_states([limited, exhausted, unknown], NOW + timedelta(seconds=30))
    assert due[cid(1)].used_up is False
    assert due[cid(2)].used_up is False
    assert due[cid(3)].used_up is False
    retried = choose_connection(
        facts,
        [plan_connection, paid],
        [offer("opencode-go"), offer("openai")],
        due,
    )
    assert retried is not None
    assert retried.connection_id == cid(1)


def test_unknown_limited_and_exhausted_paid_connections_are_excluded_until_due() -> None:
    limited = snapshot(
        cid(1),
        provider="openai",
        state=UsagePlanState.LIMITED,
        next_check_at=NOW + timedelta(seconds=30),
    )
    exhausted = snapshot(
        cid(2),
        provider="opencode-zen",
        state=UsagePlanState.EXHAUSTED,
        next_check_at=NOW + timedelta(seconds=30),
    )
    unknown = snapshot(
        cid(3),
        provider="google-ai-studio",
        state=UsagePlanState.UNKNOWN,
        next_check_at=NOW + timedelta(seconds=30),
    )
    paid_connections = [
        connection("openai", id=cid(1), position=0),
        connection("opencode-zen", id=cid(2), position=1),
        connection("google-ai-studio", id=cid(3), position=2),
    ]
    offers = [
        offer("openai"),
        offer("opencode-zen"),
        offer("google-ai-studio"),
    ]
    facts = facts_for_request(request_format="chat", now=NOW, ask=asking())
    states = plan_states([limited, exhausted, unknown], NOW)
    assert all(states[item.id].used_up for item in paid_connections)
    assert choose_connection(facts, paid_connections, offers, states) is None
    named_facts = facts_for_request(
        request_format="chat", now=NOW, ask=asking(), named_connection=cid(1)
    )
    named = diagnose_connections(named_facts, paid_connections[:1], offers[:1], states)
    assert named.choice is None
    assert named.excluded[0].reason == "connection_used_up"

    due = plan_states([limited, exhausted, unknown], NOW + timedelta(seconds=30))
    assert not any(state.used_up for state in due.values())
    retried = choose_connection(facts, paid_connections, offers, due)
    assert retried is not None
    assert retried.connection_id == cid(1)


async def test_failover_re_reads_fresh_plan_snapshots() -> None:
    first = connection("openai", id=cid(1), position=0)
    second = connection("opencode-zen", id=cid(2), position=1)
    connections = FakeConnectionStore([first, second], {cid(1): SECRET_ONE, cid(2): SECRET_TWO})
    offers = FakeOfferStore(
        {
            "openai": [offer("openai")],
            "opencode-zen": [offer("opencode-zen")],
        }
    )
    plans = FakePlanStore([])
    service = make_service(connections, offers, plans)
    serving = await service.resolve("ws", model=MODEL, format_name="chat", ask=asking())
    assert serving is not None and serving.choice.connection_id == cid(1)
    plans.snapshots.append(
        snapshot(
            cid(2),
            provider="opencode-zen",
            state=UsagePlanState.EXHAUSTED,
            next_check_at=NOW + timedelta(hours=1),
        )
    )
    assert await service.failover(serving) is None


# --- Offer matching ---------------------------------------------------------------------------


def test_offers_for_model_uses_proven_card_identity_only() -> None:
    matched = offer("openai")
    other_model = offer("openai", model="maker/other")
    assert offers_for_model([matched, other_model], MODEL, CARDS) == (matched,)
    wrong_card: tuple[Mapping[str, Any], ...] = ({"model_id": MODEL, "provider": "someone-else"},)
    assert offers_for_model([matched], MODEL, wrong_card) == ()
    alias = matched.model_copy(update={"alias_of": "maker/newer"})
    assert offers_for_model([alias], MODEL, CARDS) == ()
    # Without catalog cards, the offer's own provider-qualified identity is still checked.
    assert offers_for_model([matched], MODEL, ()) == (matched,)
    no_identity = matched.model_copy(update={"id": "model", "maker": None, "canonical_id": None})
    assert offers_for_model([no_identity], MODEL, ()) == ()


async def test_same_model_with_provider_specific_ids_resolves_across_providers() -> None:
    openrouter = connection("openrouter", id=cid(1), position=0, label="OpenRouter")
    openai = connection("openai", id=cid(2), position=1, label="OpenAI")
    connections = FakeConnectionStore(
        [openrouter, openai],
        {cid(1): SECRET_ONE, cid(2): SECRET_TWO},
    )
    openrouter_offer = offer("openrouter", model=MODEL, prices=price_lines("5", "6"))
    openai_offer = offer("openai", model="model", prices=price_lines("1", "2"))
    offers = FakeOfferStore({"openrouter": [openrouter_offer], "openai": [openai_offer]})
    facts = facts_for_request(request_format="chat", now=NOW, ask=asking())
    chosen = choose_connection(facts, [openrouter, openai], [openrouter_offer, openai_offer])
    assert chosen is not None
    assert (chosen.connection_id, chosen.offer.id) == (cid(2), "model")

    service = make_service(connections, offers, FakePlanStore())
    serving = await service.resolve("ws", model=MODEL, format_name="chat", ask=asking())
    assert serving is not None
    assert serving.choice.connection_id == cid(2)
    assert serving.choice.offer.id == "model"
    assert serving.route.provider == "openai"
    assert serving.route.api_key == SECRET_TWO
    assert connections.decrypted == [cid(2)]
    plan = plan_for(serving)
    assert json.loads(plan.payload)["model"] == "model"
    assert SECRET_TWO not in repr(plan)

    moved = await service.failover(serving)
    assert moved is not None
    assert moved.choice.connection_id == cid(1)
    assert moved.choice.offer.id == MODEL
    assert moved.route.base_url == BY_ID["openrouter"].base_url
    assert connections.decrypted == [cid(2), cid(1)]


async def test_anthropic_route_uses_provider_base_url_with_v1() -> None:
    anthropic = connection("anthropic", id=cid(3))
    connections = FakeConnectionStore([anthropic], {cid(3): SECRET_ONE})
    bare_door = offer(
        "anthropic",
        doors=(Door(format="messages", base_url="https://api.anthropic.com"),),
    )
    offers = FakeOfferStore({"anthropic": [bare_door]})
    service = make_service(connections, offers, FakePlanStore())
    serving = await service.resolve("ws", model=MODEL, format_name="messages", ask=asking())
    assert serving is not None
    assert serving.choice.provider_id == "anthropic"
    assert serving.choice.base_url == "https://api.anthropic.com"
    assert BY_ID["anthropic"].base_url == "https://api.anthropic.com/v1"
    assert serving.route.base_url == "https://api.anthropic.com/v1"
    assert serving.route.api_key == SECRET_ONE


# --- Connection choice ------------------------------------------------------------------------


async def test_zero_stored_connections_keeps_the_legacy_path() -> None:
    connections = FakeConnectionStore([], {})
    offers = FakeOfferStore({"openai": [offer("openai")]})
    plans = FakePlanStore([snapshot(cid(1))])
    service = make_service(connections, offers, plans)
    assert await service.resolve("ws", model=MODEL, format_name="chat", ask=asking()) is None
    assert offers.asked == []
    assert plans.asked == []
    assert connections.decrypted == []


async def test_named_connection_with_zero_connections_is_refused_not_silently_legacy() -> None:
    connections = FakeConnectionStore([], {})
    service = make_service(connections)
    with pytest.raises(ApiError) as refused:
        await service.resolve(
            "ws",
            model=MODEL,
            format_name="chat",
            ask=asking(),
            named_connection=cid(9),
        )
    assert (refused.value.status, refused.value.code) == (403, CONNECTION_NOT_ALLOWED)
    assert "named_connection_not_found" not in refused.value.message
    assert connections.decrypted == []


async def test_resolve_reads_each_connected_provider_and_builds_the_plan_route() -> None:
    plan_connection = connection("opencode-go", id=cid(1), position=1, label="Plan")
    paid_connection = connection("openai", id=cid(2), position=0, label="Paid")
    connections = FakeConnectionStore(
        [plan_connection, paid_connection],
        {cid(1): SECRET_ONE, cid(2): SECRET_TWO},
    )
    offers = FakeOfferStore(
        {
            "opencode-go": [offer("opencode-go")],
            "openai": [offer("openai", prices=price_lines("0.01", "0.02"))],
            "anthropic": [offer("anthropic")],
        }
    )
    plans = FakePlanStore(
        [
            snapshot(
                cid(1),
                provider="opencode-go",
                remaining=Decimal(50),
                renews_at=NOW + timedelta(hours=2),
            )
        ]
    )
    service = make_service(connections, offers, plans)
    serving = await service.resolve(
        "ws",
        model=MODEL,
        format_name="chat",
        ask=asking(),
        no_training=True,
    )
    assert serving is not None
    assert serving.choice.connection_id == cid(1)
    assert serving.choice.provider_id == "opencode-go"
    assert serving.choice.reason == "plan_renews_soonest"
    assert serving.choice.paid_by == "plan"
    assert serving.choice.offer.id == MODEL
    assert serving.route.connection_id == cid(1)
    assert serving.route.provider == "opencode-go"
    assert serving.route.base_url == BY_ID["opencode-go"].base_url
    assert serving.route.api_key == SECRET_ONE
    assert serving.fallback is False
    assert connections.decrypted == [cid(1)]
    assert offers.asked == ["opencode-go", "openai"]
    assert {found.connection for found in serving.offers} == {"opencode-go", "openai"}
    assert plans.asked == [("ws", NOW)]


async def test_no_offer_or_no_eligible_connection_is_a_safe_api_error() -> None:
    open_connection = connection("openai", id=cid(1), label="OpenAI")
    connections = FakeConnectionStore([open_connection], {cid(1): SECRET_ONE})
    offers = FakeOfferStore({"openai": [offer("openai", model="maker/other")]})
    service = make_service(connections, offers)
    with pytest.raises(ApiError) as no_offer:
        await service.resolve("ws", model=MODEL, format_name="chat", ask=asking())
    assert (no_offer.value.status, no_offer.value.code) == (503, NO_SUITABLE_CONNECTION)
    assert "no_offer" in no_offer.value.message
    assert SECRET_ONE not in no_offer.value.message
    assert connections.decrypted == []

    paid = connection("openai", id=cid(2), auto_switch=False, label="Paid")
    off_connections = FakeConnectionStore([paid], {cid(2): SECRET_TWO})
    off_offers = FakeOfferStore({"openai": [offer("openai")]})
    off_service = make_service(off_connections, off_offers)
    with pytest.raises(ApiError) as switched_off:
        await off_service.resolve("ws", model=MODEL, format_name="chat", ask=asking())
    assert (switched_off.value.status, switched_off.value.code) == (
        503,
        NO_SUITABLE_CONNECTION,
    )
    assert "auto_switch_off" in switched_off.value.message
    assert SECRET_TWO not in switched_off.value.message
    assert off_connections.decrypted == []

    named = await off_service.resolve(
        "ws",
        model=MODEL,
        format_name="chat",
        ask=asking(),
        named_connection=cid(2),
    )
    assert named is not None
    assert named.choice.connection_id == cid(2)
    assert named.choice.reason == "named_connection"
    assert named.route.api_key == SECRET_TWO


async def test_disabled_connection_is_not_used_even_when_named() -> None:
    disabled = connection("openai", id=cid(1), enabled=False, label="Off")
    connections = FakeConnectionStore([disabled], {cid(1): SECRET_ONE})
    offers = FakeOfferStore({"openai": [offer("openai")]})
    service = make_service(connections, offers)
    with pytest.raises(ApiError) as refused:
        await service.resolve(
            "ws",
            model=MODEL,
            format_name="chat",
            ask=asking(),
            named_connection=cid(1),
        )
    assert (refused.value.status, refused.value.code) == (503, NO_SUITABLE_CONNECTION)
    assert "disabled" in refused.value.message
    assert connections.decrypted == []


async def test_used_up_plan_chooses_paid_and_marks_fallback() -> None:
    plan_connection = connection("opencode-go", id=cid(1), position=0, label="Plan")
    paid_connection = connection("openai", id=cid(2), position=1, label="Paid")
    connections = FakeConnectionStore(
        [plan_connection, paid_connection],
        {cid(1): SECRET_ONE, cid(2): SECRET_TWO},
    )
    offers = FakeOfferStore(
        {
            "opencode-go": [offer("opencode-go")],
            "openai": [offer("openai")],
        }
    )
    plans = FakePlanStore(
        [
            snapshot(
                cid(1),
                provider="opencode-go",
                state=UsagePlanState.EXHAUSTED,
                remaining=Decimal(0),
                renews_at=NOW + timedelta(hours=1),
            )
        ]
    )
    service = make_service(connections, offers, plans)
    serving = await service.resolve("ws", model=MODEL, format_name="chat", ask=asking())
    assert serving is not None
    assert serving.choice.connection_id == cid(2)
    assert serving.choice.paid_by == "use"
    assert serving.choice.reason == "cheapest_paid_by_use"
    assert serving.fallback is True


async def test_sticky_conversation_prefers_saved_connection_but_new_one_uses_plan() -> None:
    plan_connection = connection("opencode-go", id=cid(1), position=0, label="Plan")
    paid_connection = connection("openai", id=cid(2), position=1, label="Paid")
    connections = FakeConnectionStore(
        [plan_connection, paid_connection],
        {cid(1): SECRET_ONE, cid(2): SECRET_TWO},
    )
    offers = FakeOfferStore(
        {
            "opencode-go": [offer("opencode-go")],
            "openai": [offer("openai")],
        }
    )
    plans = FakePlanStore(
        [
            snapshot(
                cid(1),
                provider="opencode-go",
                remaining=Decimal(5),
                renews_at=NOW + timedelta(hours=1),
            )
        ]
    )
    service = make_service(connections, offers, plans)
    ongoing = await service.resolve(
        "ws",
        model=MODEL,
        format_name="chat",
        ask=replace(asking(), turns=replace(asking().turns, tool_result_last=True)),
        conversation_connection=cid(2),
    )
    assert ongoing is not None
    assert ongoing.choice.connection_id == cid(2)
    assert ongoing.choice.reason == "same_conversation"
    back = await service.resolve(
        "ws", model=MODEL, format_name="chat", ask=asking(), conversation_connection=cid(2)
    )
    assert back is not None
    assert (back.choice.connection_id, back.choice.reason) == (cid(1), "back_to_plan")
    # The view that picks the model never moves, so a plan cannot change the model.
    _, _, _, view = await service.catalog_for(
        "ws", format_name="chat", ask=asking(), conversation_connection=cid(2)
    )
    assert view.may_move_back is False
    fresh = await service.resolve("ws", model=MODEL, format_name="chat", ask=asking())
    assert fresh is not None
    assert fresh.choice.connection_id == cid(1)
    assert fresh.choice.reason == "plan_renews_soonest"


async def test_failover_chooses_next_connection_for_same_model_and_never_reuses_failed() -> None:
    first = connection("openai", id=cid(1), position=0)
    second = connection("opencode-zen", id=cid(2), position=1)
    third = connection("openrouter", id=cid(3), position=2)
    connections = FakeConnectionStore(
        [first, second, third],
        {cid(1): SECRET_ONE, cid(2): SECRET_TWO, cid(3): "sk-connection-secret-three"},
    )
    offers = FakeOfferStore(
        {
            "openai": [offer("openai", prices=price_lines("1", "2"))],
            "opencode-zen": [offer("opencode-zen", prices=price_lines("3", "4"))],
            "openrouter": [offer("openrouter", prices=price_lines("5", "6"))],
        }
    )
    service = make_service(connections, offers)
    serving = await service.resolve("ws", model=MODEL, format_name="chat", ask=asking())
    assert serving is not None and serving.choice.connection_id == cid(1)
    moved = await service.failover(serving)
    assert moved is not None
    assert moved.model == MODEL
    assert moved.choice.connection_id == cid(2)
    assert moved.route.api_key == SECRET_TWO
    assert moved.facts.refused == frozenset({cid(1)})
    assert connections.decrypted == [cid(1), cid(2)]
    again = await service.failover(moved)
    assert again is not None and again.choice.connection_id == cid(3)
    end = await service.failover(again)
    assert end is None


async def test_named_connection_unknown_or_foreign_is_generic_403_with_another_eligible() -> None:
    openai = connection("openai", id=cid(1), position=0, label="OpenAI")
    openrouter = connection("openrouter", id=cid(2), position=1, label="OpenRouter")
    connections = FakeConnectionStore(
        [openai, openrouter], {cid(1): SECRET_ONE, cid(2): SECRET_TWO}
    )
    offers = FakeOfferStore({"openai": [offer("openai")], "openrouter": [offer("openrouter")]})
    service = make_service(connections, offers)
    for unknown in (cid(99), uuid.uuid4()):
        with pytest.raises(ApiError) as refused:
            await service.resolve(
                "ws",
                model=MODEL,
                format_name="chat",
                ask=asking(),
                named_connection=unknown,
            )
        assert (refused.value.status, refused.value.code) == (403, CONNECTION_NOT_ALLOWED)
        message = refused.value.message
        assert str(unknown) not in message
        assert "openai" not in message.lower()
        assert "openrouter" not in message.lower()
    assert connections.decrypted == []


async def test_named_disabled_or_exhausted_connection_is_503_without_fallback() -> None:
    disabled = connection("openai", id=cid(1), position=0, enabled=False, label="Off")
    plan = connection("opencode-go", id=cid(2), position=1, label="Plan")
    other = connection("openrouter", id=cid(3), position=2, label="Other")
    connections = FakeConnectionStore(
        [disabled, plan, other],
        {cid(1): SECRET_ONE, cid(2): SECRET_TWO, cid(3): "sk-connection-secret-three"},
    )
    offers = FakeOfferStore(
        {
            "openai": [offer("openai")],
            "opencode-go": [offer("opencode-go")],
            "openrouter": [offer("openrouter")],
        }
    )
    plans = FakePlanStore(
        [
            snapshot(
                cid(2),
                provider="opencode-go",
                state=UsagePlanState.EXHAUSTED,
                remaining=Decimal(0),
                renews_at=NOW + timedelta(hours=1),
            )
        ]
    )
    service = make_service(connections, offers, plans)
    with pytest.raises(ApiError) as off:
        await service.resolve(
            "ws", model=MODEL, format_name="chat", ask=asking(), named_connection=cid(1)
        )
    assert (off.value.status, off.value.code) == (503, NO_SUITABLE_CONNECTION)
    assert "disabled" in off.value.message
    with pytest.raises(ApiError) as used:
        await service.resolve(
            "ws", model=MODEL, format_name="chat", ask=asking(), named_connection=cid(2)
        )
    assert (used.value.status, used.value.code) == (503, NO_SUITABLE_CONNECTION)
    assert "plan_used_up" in used.value.message
    assert connections.decrypted == []


async def test_auto_switch_off_is_skipped_automatically_but_named_allowed_overrides() -> None:
    paid = connection("openai", id=cid(1), position=0, auto_switch=False, label="Paid")
    other = connection("openrouter", id=cid(2), position=1, label="Other")
    connections = FakeConnectionStore([paid, other], {cid(1): SECRET_ONE, cid(2): SECRET_TWO})
    offers = FakeOfferStore(
        {
            "openai": [offer("openai", prices=price_lines("0.1", "0.2"))],
            "openrouter": [offer("openrouter", prices=price_lines("5", "6"))],
        }
    )
    service = make_service(connections, offers)
    automatic = await service.resolve("ws", model=MODEL, format_name="chat", ask=asking())
    assert automatic is not None
    assert automatic.choice.connection_id == cid(2)
    assert automatic.choice.reason == "cheapest_paid_by_use"
    named = await service.resolve(
        "ws", model=MODEL, format_name="chat", ask=asking(), named_connection=cid(1)
    )
    assert named is not None
    assert named.choice.connection_id == cid(1)
    assert named.choice.reason == "named_connection"


async def test_named_connection_failover_tries_next_eligible_connection_for_same_model() -> None:
    first = connection("openai", id=cid(1), position=0)
    second = connection("openrouter", id=cid(2), position=1)
    connections = FakeConnectionStore([first, second], {cid(1): SECRET_ONE, cid(2): SECRET_TWO})
    offers = FakeOfferStore(
        {
            "openai": [offer("openai", prices=price_lines("1", "2"))],
            "openrouter": [offer("openrouter", prices=price_lines("5", "6"))],
        }
    )
    service = make_service(connections, offers)
    serving = await service.resolve(
        "ws", model=MODEL, format_name="chat", ask=asking(), named_connection=cid(1)
    )
    assert serving is not None
    assert serving.choice.connection_id == cid(1)
    assert serving.facts.named_connection == cid(1)
    moved = await service.failover(serving)
    assert moved is not None
    assert moved.model == MODEL
    assert moved.choice.connection_id == cid(2)
    assert moved.facts.named_connection is None


async def test_catalog_for_and_with_offers_skip_unusable_offers_per_model() -> None:
    from .test_offer_catalog import make_base_catalog, make_card

    openrouter = connection("openrouter", id=cid(1), position=0)
    openai = connection("openai", id=cid(2), position=1)
    connections = FakeConnectionStore(
        [openrouter, openai], {cid(1): SECRET_ONE, cid(2): SECRET_TWO}
    )
    bad_cheap = offer(
        "openrouter",
        prices=(
            *price_lines("0.1", "0.2"),
            Price(what="custom_fee", usd=Decimal("0.01")),
        ),
    )
    good = offer("openai", prices=price_lines("1", "2"))
    offers = FakeOfferStore({"openrouter": [bad_cheap], "openai": [good]})
    service = make_service(connections, offers)

    catalog, stored, plans, facts = await service.catalog_for(
        "ws", format_name="chat", ask=asking()
    )
    assert [item.connection for item in catalog.offers_for(MODEL)] == ["openai"]
    assert stored == (openrouter, openai)
    assert plans == {}
    assert facts.resting == frozenset()

    serving = await service.resolve(
        "ws", model=MODEL, format_name="chat", ask=asking(), named_connection=cid(2)
    )
    assert serving is not None
    assert serving.choice.connection_id == cid(2)
    assert serving.choice.offer == good
    with pytest.raises(ApiError) as bad_named:
        await service.resolve(
            "ws", model=MODEL, format_name="chat", ask=asking(), named_connection=cid(1)
        )
    assert (bad_named.value.status, bad_named.value.code) == (503, NO_SUITABLE_CONNECTION)

    card = make_card(MODEL, provider="maker")
    base = make_base_catalog(card)
    live = LiveRouter(base)
    view = await service.with_offers(live, "ws", format_name="chat", ask=asking())
    assert view is not live
    assert view.allowed(Rules()) == [MODEL]


async def test_catalog_for_skips_unknown_price_plan_offer_and_keeps_paid_offer() -> None:
    plan = connection("opencode-go", id=cid(1), position=0)
    paid = connection("openai", id=cid(2), position=1)
    connections = FakeConnectionStore([plan, paid], {cid(1): SECRET_ONE, cid(2): SECRET_TWO})
    plan_bad = offer("opencode-go", prices=())
    paid_good = offer("openai", prices=price_lines("1", "2"))
    offers = FakeOfferStore({"opencode-go": [plan_bad], "openai": [paid_good]})
    service = make_service(connections, offers)

    catalog, _, _, _ = await service.catalog_for("ws", format_name="chat", ask=asking())
    assert catalog.offers_for(MODEL) == (paid_good,)
    serving = await service.resolve("ws", model=MODEL, format_name="chat", ask=asking())
    assert serving is not None
    assert serving.choice.connection_id == cid(2)
    assert serving.choice.offer == paid_good
    named = await service.resolve(
        "ws", model=MODEL, format_name="chat", ask=asking(), named_connection=cid(2)
    )
    assert named is not None
    assert named.choice.connection_id == cid(2)
    assert named.choice.offer == paid_good
    with pytest.raises(ApiError) as bad_named:
        await service.resolve(
            "ws", model=MODEL, format_name="chat", ask=asking(), named_connection=cid(1)
        )
    assert (bad_named.value.status, bad_named.value.code) == (503, NO_SUITABLE_CONNECTION)


async def test_resting_connections_are_exposed_in_request_facts_and_expire() -> None:
    now = [NOW]
    first = connection("openai", id=cid(1), position=0)
    second = connection("openrouter", id=cid(2), position=1)
    connections = FakeConnectionStore([first, second], {cid(1): SECRET_ONE, cid(2): SECRET_TWO})
    offers = FakeOfferStore(
        {
            "openai": [offer("openai", prices=price_lines("1", "2"))],
            "openrouter": [offer("openrouter", prices=price_lines("5", "6"))],
        }
    )
    service = ConnectionService(
        cast(ConnectionStore, connections),
        cast(OfferStore, offers),
        cast(PlanUsageStore, FakePlanStore()),
        cards=CARDS,
        clock=lambda: now[0],
        cooldown_s=30,
    )
    initial = await service.resolve("ws", model=MODEL, format_name="chat", ask=asking())
    assert initial is not None
    assert initial.choice.connection_id == cid(1)
    service.rest_connection(cid(1))
    assert service.resting_connections() == frozenset({cid(1)})
    avoided = await service.resolve("ws", model=MODEL, format_name="chat", ask=asking())
    assert avoided is not None
    assert avoided.facts.resting == frozenset({cid(1)})
    assert avoided.choice.connection_id == cid(2)
    now[0] = NOW + timedelta(seconds=31)
    assert service.resting_connections() == frozenset()
    recovered = await service.resolve("ws", model=MODEL, format_name="chat", ask=asking())
    assert recovered is not None
    assert recovered.choice.connection_id == cid(1)


@pytest.mark.parametrize(
    "status, rests",
    [
        (None, True),
        (401, True),
        (403, False),
        (404, False),
        (408, True),
        (425, True),
        (429, True),
        (500, True),
        (502, True),
        (503, True),
        (504, True),
        (529, True),
        (400, False),
        (413, False),
        (422, False),
    ],
)
async def test_calls_classify_refusal_statuses_for_connection_cooldown(
    status: int | None, rests: bool
) -> None:
    conn = connection("openai", id=cid(1), workspace="ws")
    connections = FakeConnectionStore([conn], {cid(1): SECRET_ONE})
    offers = FakeOfferStore({"openai": [offer("openai")]})
    service = make_service(connections, offers, FakePlanStore())
    plan = Plan(
        model=MODEL,
        effort=None,
        payload=b"{}",
        held_nanos=1,
        decision={"data_collection": "allow"},
        session=None,
        connection_id=cid(1),
        connection_provider="openai",
        connection_reason="cheapest_paid_by_use",
        connection_paid_by="use",
    )

    class RecordingRouter:
        def __init__(self) -> None:
            self.rested: list[tuple[str, bool]] = []

        def rest(self, model: str, *, not_private: bool = False, **_: Any) -> None:
            self.rested.append((model, not_private))

    router = RecordingRouter()
    calls = Calls(
        cast(Ledger, None),
        cast(OpenRouter, None),
        router,
        5.0,
        spawn,
        connections=service,
    )
    call = Call(
        fmt=Chat(),
        hold=Hold(uuid.uuid4(), uuid.uuid4()),
        plan=plan,
        backups=(),
        keep_reply=True,
    )
    await calls._fall_back(call, ProviderRefused(status))
    assert (cid(1) in service.resting_connections()) is rests
    assert bool(router.rested) is rests


@pytest.mark.parametrize(
    "status, metadata, whole",
    [
        (429, {"provider_name": "Decart", "limit_source": "upstream_provider_shared_pool"}, False),
        (502, {"provider_name": "ScaleDown"}, False),
        (429, {"limit_source": "openrouter_free_models_per_day"}, True),
        (429, {"provider_name": "Decart"}, True),  # Whose limit it is was not said.
        (429, {}, True),
        (502, {}, True),
    ],
)
async def test_one_hosts_refusal_on_openrouter_rests_that_model_alone(
    status: int, metadata: dict[str, str], whole: bool
) -> None:
    service = make_service(FakeConnectionStore([], {}), FakeOfferStore({}), FakePlanStore())
    seen: list[object] = []

    async def observe(plan: Plan, exc: ProviderRefused) -> bool:
        seen.append(exc)
        return False

    calls = Calls(
        cast(Ledger, None),
        cast(OpenRouter, None),
        NoRest(),
        5.0,
        spawn,
        observe,
        connections=service,
    )
    plan = Plan(
        MODEL, None, b"{}", 1, {}, None, connection_id=cid(1), connection_provider="openrouter"
    )
    body = {"error": {"code": status, "message": "Provider returned error", "metadata": metadata}}
    refused = ProviderRefused(status, body=json.dumps(body).encode())
    call = Call(Chat(), Hold(uuid.uuid4(), uuid.uuid4()), plan, (), True)
    await calls._observe(call, refused)
    calls._rest_connection(plan, refused)
    assert (cid(1) in service.resting_connections()) is whole
    assert ((cid(1), MODEL) in service._model_resting) is not whole
    assert bool(seen) is whole  # One host's limit is not recorded as the account's.


# --- Plan safety ------------------------------------------------------------------------------


def test_route_key_is_never_in_repr_decision_or_plan() -> None:
    route = Route(
        connection_id=cid(1),
        provider="openai",
        base_url=BY_ID["openai"].base_url,
        api_key=SECRET_ONE,
    )
    assert SECRET_ONE not in repr(route)
    rules = PlanRules(
        models={MODEL: MODEL_SPEC},
        no_training=False,
        record={"reason": "named_connection"},
        session_key=None,
        before=None,
        task=None,
        quick_answers=False,
        media=RequestMedia(),
        input_tokens=10,
        work=None,
        route=route,
        sent_model="provider-model",
        connection_id=cid(1),
        connection_provider="openai",
        connection_reason="named_connection",
        connection_paid_by="use",
        connection_fallback=False,
    )
    plan = make_plan(
        Chat(),
        {"model": MODEL, "messages": [{"role": "user", "content": "hi"}]},
        Choice(MODEL, None),
        10,
        rules,
    )
    assert plan.route is route
    assert plan.connection_id == cid(1)
    assert plan.connection_provider == "openai"
    assert plan.connection_reason == "named_connection"
    assert plan.connection_paid_by == "use"
    assert plan.connection_fallback is False
    assert SECRET_ONE not in repr(plan)
    assert SECRET_ONE not in json.dumps(plan.decision)
    assert json.loads(plan.payload)["model"] == "provider-model"


# --- Calls dispatch and failover --------------------------------------------------------------


async def test_calls_dispatch_through_route_and_fail_over_to_next_connection() -> None:
    async with new_database() as database:
        pool = await db.connect(database.url)
        await db.migrate(pool)
        try:
            workspace = await make_workspace(pool)
            first = connection("openai", id=cid(1), workspace=workspace, position=0, label="First")
            second = connection(
                "opencode-zen", id=cid(2), workspace=workspace, position=1, label="Second"
            )
            connections = FakeConnectionStore(
                [first, second], {cid(1): SECRET_ONE, cid(2): SECRET_TWO}
            )
            offers = FakeOfferStore(
                {
                    "openai": [offer("openai", prices=price_lines("1", "2"))],
                    "opencode-zen": [offer("opencode-zen", prices=price_lines("3", "4"))],
                }
            )
            service = make_service(connections, offers, FakePlanStore())
            serving = await service.resolve(
                workspace, model=MODEL, format_name="chat", ask=asking()
            )
            assert serving is not None and serving.choice.connection_id == cid(1)
            plan = plan_for(serving)
            ledger = Ledger(pool, 60)
            hold = Hold(uuid.uuid4(), uuid.uuid4())
            await ledger.reserve(
                workspace,
                plan.model,
                plan.held_nanos,
                b"body",
                None,
                "chat",
                "auto",
                plan.decision,
                plan.session,
                hold=hold,
                attribution=plan.attribution,
            )
            seen: list[httpx.Request] = []

            def handler(request: httpx.Request) -> httpx.Response:
                seen.append(request)
                if request.url.host == "api.openai.com":
                    return httpx.Response(429, json={"error": {"code": 429, "message": "busy"}})
                return httpx.Response(
                    200,
                    json={
                        "id": "gen-1",
                        "model": MODEL,
                        "object": "chat.completion",
                        "choices": [
                            {
                                "index": 0,
                                "message": {"role": "assistant", "content": "hi"},
                                "finish_reason": "stop",
                            }
                        ],
                        "usage": {
                            "prompt_tokens": 9,
                            "completion_tokens": 3,
                            "total_tokens": 12,
                            "cost": 0.0001,
                        },
                    },
                )

            client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
            try:
                calls = Calls(
                    ledger,
                    cast(OpenRouter, None),
                    NoRest(),
                    5.0,
                    spawn,
                    client=client,
                    idle_timeout_s=5.0,
                    connections=service,
                )
                response = await calls.whole(
                    Call(fmt=Chat(), hold=hold, plan=plan, backups=(), keep_reply=True)
                )
            finally:
                await client.aclose()
            assert response.status_code == 200
            assert [request.url.host for request in seen] == ["api.openai.com", "opencode.ai"]
            assert seen[0].headers["authorization"] == f"Bearer {SECRET_ONE}"
            assert seen[1].headers["authorization"] == f"Bearer {SECRET_TWO}"
            assert SECRET_ONE not in repr(plan) and SECRET_TWO not in repr(plan)
            found = await ledger.receipt(workspace, hold.request_id)
            assert found is not None
            attempts = {
                attempt["connection_id"]: (attempt["state"], attempt["connection_provider"])
                for attempt in found["attempts"]
            }
            assert attempts == {
                cid(1): ("released", "openai"),
                cid(2): ("settled", "opencode-zen"),
            }
            text = str(found)
            assert SECRET_ONE not in text and SECRET_TWO not in text
        finally:
            await pool.close()


async def test_uncertain_billing_does_not_fail_over_connections() -> None:
    async with new_database() as database:
        pool = await db.connect(database.url)
        await db.migrate(pool)
        try:
            workspace = await make_workspace(pool)
            first = connection("openai", id=cid(1), workspace=workspace, position=0)
            second = connection("opencode-zen", id=cid(2), workspace=workspace, position=1)
            connections = FakeConnectionStore(
                [first, second], {cid(1): SECRET_ONE, cid(2): SECRET_TWO}
            )
            offers = FakeOfferStore(
                {
                    "openai": [offer("openai", prices=price_lines("1", "2"))],
                    "opencode-zen": [offer("opencode-zen", prices=price_lines("3", "4"))],
                }
            )
            service = make_service(connections, offers, FakePlanStore())
            serving = await service.resolve(
                workspace, model=MODEL, format_name="chat", ask=asking()
            )
            assert serving is not None
            plan = plan_for(serving)
            ledger = Ledger(pool, 60)
            hold = Hold(uuid.uuid4(), uuid.uuid4())
            await ledger.reserve(
                workspace,
                plan.model,
                plan.held_nanos,
                b"body",
                None,
                "chat",
                "auto",
                plan.decision,
                plan.session,
                hold=hold,
                attribution=plan.attribution,
            )
            seen: list[httpx.Request] = []

            def handler(request: httpx.Request) -> httpx.Response:
                seen.append(request)
                return httpx.Response(500, json={"error": {"message": "broken"}})

            client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
            try:
                calls = Calls(
                    ledger,
                    cast(OpenRouter, None),
                    NoRest(),
                    5.0,
                    spawn,
                    client=client,
                    idle_timeout_s=5.0,
                    connections=service,
                )
                with pytest.raises(ApiError) as failed:
                    await calls.whole(
                        Call(fmt=Chat(), hold=hold, plan=plan, backups=(), keep_reply=True)
                    )
            finally:
                await client.aclose()
            assert failed.value.code == "PROVIDER_FAILED"
            assert [request.url.host for request in seen] == ["api.openai.com"]
            found = await ledger.receipt(workspace, hold.request_id)
            assert found is not None
            assert [(a["state"], a["connection_id"]) for a in found["attempts"]] == [
                ("unknown", cid(1))
            ]
        finally:
            await pool.close()


class PartialStream(httpx.AsyncByteStream):
    def __aiter__(self) -> AsyncIterator[bytes]:
        async def chunks() -> AsyncIterator[bytes]:
            yield (
                b'data: {"object":"chat.completion.chunk","choices":[{"index":0,'
                b'"delta":{"content":"hi"},"finish_reason":null}]}\n\n'
            )
            raise httpx.ReadError("cut")

        return chunks()

    async def aclose(self) -> None:
        return None


async def test_answer_bytes_arrived_does_not_fail_over_connections() -> None:
    async with new_database() as database:
        pool = await db.connect(database.url)
        await db.migrate(pool)
        try:
            workspace = await make_workspace(pool)
            first = connection("openai", id=cid(1), workspace=workspace, position=0)
            second = connection("opencode-zen", id=cid(2), workspace=workspace, position=1)
            connections = FakeConnectionStore(
                [first, second], {cid(1): SECRET_ONE, cid(2): SECRET_TWO}
            )
            offers = FakeOfferStore(
                {
                    "openai": [offer("openai", prices=price_lines("1", "2"))],
                    "opencode-zen": [offer("opencode-zen", prices=price_lines("3", "4"))],
                }
            )
            service = make_service(connections, offers, FakePlanStore())
            serving = await service.resolve(
                workspace, model=MODEL, format_name="chat", ask=asking()
            )
            assert serving is not None
            plan = plan_for(serving)
            ledger = Ledger(pool, 60)
            hold = Hold(uuid.uuid4(), uuid.uuid4())
            await ledger.reserve(
                workspace,
                plan.model,
                plan.held_nanos,
                b"body",
                None,
                "chat",
                "auto",
                plan.decision,
                plan.session,
                hold=hold,
                attribution=plan.attribution,
            )
            seen: list[httpx.Request] = []

            def handler(request: httpx.Request) -> httpx.Response:
                seen.append(request)
                return httpx.Response(200, stream=PartialStream())

            client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
            try:
                calls = Calls(
                    ledger,
                    cast(OpenRouter, None),
                    NoRest(),
                    5.0,
                    spawn,
                    client=client,
                    idle_timeout_s=5.0,
                    connections=service,
                )
                never = asyncio.Event()

                async def receive() -> Message:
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
                relay = await calls.stream(
                    Call(fmt=Chat(), hold=hold, plan=plan, backups=(), keep_reply=True),
                    request,
                )
                sent: list[Message] = []

                async def send(message: Message) -> None:
                    sent.append(message)

                await relay(
                    {
                        "type": "http",
                        "method": "POST",
                        "path": "/v1/chat/completions",
                        "headers": [],
                    },
                    receive,
                    send,
                )
            finally:
                await client.aclose()
            assert [request.url.host for request in seen] == ["api.openai.com"]
            found = await ledger.receipt(workspace, hold.request_id)
            assert found is not None
            assert [(a["state"], a["connection_id"]) for a in found["attempts"]] == [
                ("unknown", cid(1))
            ]
        finally:
            await pool.close()


async def test_same_model_failover_uses_the_new_offers_pricing() -> None:
    first = connection("openai", id=cid(1), position=0)
    second = connection("opencode-zen", id=cid(2), position=1)
    connections = FakeConnectionStore([first, second], {cid(1): SECRET_ONE, cid(2): SECRET_TWO})
    first_offer = offer("openai", prices=price_lines("1", "2"))
    second_offer = offer("opencode-zen", prices=price_lines("5", "6"))
    offers = FakeOfferStore({"openai": [first_offer], "opencode-zen": [second_offer]})
    service = make_service(connections, offers)
    serving = await service.resolve("ws", model=MODEL, format_name="chat", ask=asking())
    assert serving is not None and serving.choice.connection_id == cid(1)
    initial = plan_for(serving)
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
    assert moved.plan.pricing is not first_offer
    assert len(replaced) == 1


async def test_plan_to_paid_same_model_failover_is_marked_as_fallback() -> None:
    async with new_database() as database:
        pool = await db.connect(database.url)
        await db.migrate(pool)
        try:
            workspace = await make_workspace(pool)
            plan_connection = connection(
                "opencode-go", id=cid(1), workspace=workspace, position=0, label="Plan"
            )
            paid_connection = connection(
                "openai", id=cid(2), workspace=workspace, position=1, label="Paid"
            )
            connections = FakeConnectionStore(
                [plan_connection, paid_connection],
                {cid(1): SECRET_ONE, cid(2): SECRET_TWO},
            )
            offers = FakeOfferStore(
                {
                    "opencode-go": [offer("opencode-go")],
                    "openai": [offer("openai")],
                }
            )
            plans = FakePlanStore(
                [
                    snapshot(
                        cid(1),
                        provider="opencode-go",
                        remaining=Decimal(5),
                        renews_at=NOW + timedelta(hours=1),
                    )
                ]
            )
            service = make_service(connections, offers, plans)
            serving = await service.resolve(
                workspace, model=MODEL, format_name="chat", ask=asking()
            )
            assert serving is not None and serving.choice.connection_id == cid(1)
            plan = plan_for(serving)
            ledger = Ledger(pool, 60)
            hold = Hold(uuid.uuid4(), uuid.uuid4())
            await ledger.reserve(
                workspace,
                plan.model,
                plan.held_nanos,
                b"body",
                None,
                "chat",
                "auto",
                plan.decision,
                plan.session,
                hold=hold,
                attribution=plan.attribution,
            )
            seen: list[httpx.Request] = []

            def handler(request: httpx.Request) -> httpx.Response:
                seen.append(request)
                if request.url.host == "opencode.ai":
                    return httpx.Response(402, json={"error": {"message": "plan limit"}})
                return httpx.Response(
                    200,
                    json={
                        "id": "gen-1",
                        "model": MODEL,
                        "object": "chat.completion",
                        "choices": [
                            {
                                "index": 0,
                                "message": {"role": "assistant", "content": "hi"},
                                "finish_reason": "stop",
                            }
                        ],
                        "usage": {
                            "prompt_tokens": 9,
                            "completion_tokens": 3,
                            "total_tokens": 12,
                            "cost": 0.0001,
                        },
                    },
                )

            client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
            try:
                calls = Calls(
                    ledger,
                    cast(OpenRouter, None),
                    NoRest(),
                    5.0,
                    spawn,
                    client=client,
                    idle_timeout_s=5.0,
                    connections=service,
                )
                response = await calls.whole(
                    Call(fmt=Chat(), hold=hold, plan=plan, backups=(), keep_reply=True)
                )
            finally:
                await client.aclose()
            assert response.status_code == 200
            assert [request.url.host for request in seen] == ["opencode.ai", "api.openai.com"]
            found = await ledger.receipt(workspace, hold.request_id)
            assert found is not None
            attempts = {
                attempt["connection_id"]: (
                    attempt["state"],
                    attempt["connection_provider"],
                    attempt["connection_paid_by"],
                    attempt["connection_fallback"],
                )
                for attempt in found["attempts"]
            }
            assert attempts == {
                cid(1): ("released", "opencode-go", "plan", False),
                cid(2): ("settled", "openai", "use", True),
            }
        finally:
            await pool.close()


async def test_answers_routes_through_connection_and_records_attribution(tmp_path: Path) -> None:
    pool_file = tmp_path / "pool.json"
    pool_file.write_text(json.dumps(TEST_POOL))
    pool_table = load_pool(pool_file)
    async with new_database() as database:
        pool = await db.connect(database.url)
        await db.migrate(pool)
        try:
            access = Access(pool)
            api_key = "answers-connection-key-000000000001"
            workspace = f"ws-{uuid.uuid4().hex[:8]}"
            await access.set_environment(workspace, Limits(1_000_000_000, 1000, 1000), api_key)
            chosen = connection("openai", id=cid(1), workspace=workspace, label="OpenAI")
            connections = FakeConnectionStore([chosen], {cid(1): SECRET_ONE})
            pool_offer = offer("openai", model="test/model").model_copy(update={"maker": "test"})
            offers = FakeOfferStore({"openai": [pool_offer]})
            service = make_service(connections, offers, FakePlanStore(), cards=())
            seen: list[httpx.Request] = []

            def handler(request: httpx.Request) -> httpx.Response:
                seen.append(request)
                return httpx.Response(
                    200,
                    json={
                        "id": "gen-1",
                        "model": "test/model",
                        "object": "chat.completion",
                        "choices": [
                            {
                                "index": 0,
                                "message": {"role": "assistant", "content": "hi"},
                                "finish_reason": "stop",
                            }
                        ],
                        "usage": {
                            "prompt_tokens": 9,
                            "completion_tokens": 3,
                            "total_tokens": 12,
                            "cost": 0.0001,
                        },
                    },
                )

            client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
            try:
                ledger = Ledger(pool, 60)
                calls = Calls(
                    ledger,
                    cast(OpenRouter, None),
                    NoRest(),
                    5.0,
                    spawn,
                    client=client,
                    idle_timeout_s=5.0,
                    connections=service,
                )
                answers = Answers(
                    ledger,
                    access,
                    PreferenceStore(pool),
                    calls,
                    None,
                    None,
                    Router(pool_table),
                    pool_table.models,
                    spawn,
                    connections=service,
                )
                body = json.dumps(
                    {
                        "model": "test/model",
                        "messages": [{"role": "user", "content": "hi"}],
                        "max_tokens": 10,
                    }
                ).encode()
                sent = False
                never = asyncio.Event()

                async def receive() -> Message:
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
                assert len(seen) == 1
                assert seen[0].url.host == "api.openai.com"
                assert seen[0].headers["authorization"] == f"Bearer {SECRET_ONE}"
                request_id = uuid.UUID(response.headers["heimdall-request-id"])
                found = await ledger.receipt(workspace, request_id)
                assert found is not None
                attempt = found["attempts"][0]
                assert (attempt["connection_id"], attempt["connection_provider"]) == (
                    cid(1),
                    "openai",
                )
                assert attempt["connection_reason"] == "cheapest_paid_by_use"
                assert attempt["connection_paid_by"] == "use"
            finally:
                await client.aclose()
        finally:
            await pool.close()


async def test_answers_models_auto_choice_through_eligible_connection_offers() -> None:
    cheap, dear = "maker/cheap", "maker/dear"

    def card(name: str) -> dict[str, Any]:
        return {
            "model_id": name,
            "version": None,
            "name": name,
            "provider": "maker",
            "family": "test",
            "variant": None,
            "is_router": False,
            "released": "2026-01-01",
            "listed": "2026-01-01",
            "retires": None,
            "knowledge_cutoff": None,
            "open_weight": False,
            "limits": {"context_window": 100_000, "max_output": 8_000},
            "modality": {"input": ["text"], "output": ["text"]},
            "supports": {
                "tools": True,
                "structured_output": True,
                "reasoning": False,
                "effort_levels": [],
            },
            "price_usd_per_million": {
                "input": 1,
                "output": 2,
                "cache_read": 1,
                "cache_write": 1,
                "long_prompt": [],
                "by_time": [],
                "other_usd_per_unit": {},
            },
            "hosts": None,
            "scores": [],
            "read_on": "2026-12-22",
        }

    def priced(name: str, rate: int) -> Model:
        return Model(
            id=name,
            prices=(
                Prices(
                    above_tokens=0,
                    input=rate,
                    output=rate * 2,
                    cache_read=rate,
                    cache_write=rate,
                ),
            ),
            context_tokens=100_000,
            max_output_tokens=8_000,
            tools=True,
            json_schema=True,
            efforts=frozenset(),
        )

    catalog = Catalog(
        version="test",
        cards=(card(cheap), card(dear)),
        models={cheap: priced(cheap, 1_000), dear: priced(dear, 10_000)},
        ranker=Ranker([], {}),
        tasks=load_tasks(),
        replaced={},
        known=frozenset({cheap, dear}),
    )
    live = LiveRouter(catalog)
    assert live.decide(asking(), None, Preferences()).choice.model == cheap

    dear_offer = offer("openai", model=dear, prices=price_lines("10", "20"))
    async with new_database() as database:
        pool = await db.connect(database.url)
        await db.migrate(pool)
        try:
            access = Access(pool)
            api_key = "answers-offer-key-00000000000001"
            workspace = f"ws-{uuid.uuid4().hex[:8]}"
            await access.set_environment(workspace, Limits(1_000_000_000, 1000, 1000), api_key)
            await pool.execute(
                "INSERT INTO core.connections"
                " (id, workspace_id, provider, label, credential, ending)"
                " VALUES ($1, $2, 'openai', 'OpenAI', 'ciphertext', '0001')",
                cid(1),
                workspace,
            )
            chosen = connection("openai", id=cid(1), workspace=workspace, label="OpenAI")
            connections = FakeConnectionStore([chosen], {cid(1): SECRET_ONE})
            offers = FakeOfferStore({"openai": [dear_offer]})
            service = make_service(
                connections,
                offers,
                FakePlanStore(),
                cards=(card(dear),),
            )
            ledger = Ledger(pool, 60)

            class RecordingCalls:
                def __init__(self) -> None:
                    self.plans: list[Plan] = []

                async def whole(self, call: Call, request: Any = None) -> Response:
                    self.plans.append(call.plan)
                    return Response(b"{}", media_type="application/json")

            calls = RecordingCalls()
            answers = Answers(
                ledger,
                access,
                PreferenceStore(pool),
                cast(Calls, calls),
                None,
                live,
                None,
                catalog.models,
                spawn,
                connections=service,
            )
            body = json.dumps(
                {
                    "model": "auto",
                    "messages": [{"role": "user", "content": "hi"}],
                    "max_tokens": 10,
                }
            ).encode()
            sent = False
            never = asyncio.Event()

            async def receive() -> Message:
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
            assert [plan.model for plan in calls.plans] == [dear]
            assert calls.plans[0].connection_id == cid(1)
            assert calls.plans[0].route is not None
            assert calls.plans[0].route.provider == "openai"
        finally:
            await pool.close()


# --- Session persistence ----------------------------------------------------------------------


async def test_session_persists_connection_and_rolls_back_with_preferences() -> None:
    async with new_database() as database:
        pool = await db.connect(database.url)
        await db.migrate(pool)
        try:
            access = Access(pool)
            api_key = "session-test-key-0000000000000001"
            workspace = f"ws-{uuid.uuid4().hex[:8]}"
            await access.set_environment(workspace, Limits(1_000_000_000, 1000, 1000), api_key)
            first_id, second_id = uuid.uuid4(), uuid.uuid4()
            for connection_id, provider in (
                (first_id, "openai"),
                (second_id, "opencode-zen"),
            ):
                await pool.execute(
                    "INSERT INTO core.connections"
                    " (id, workspace_id, provider, label, credential, ending)"
                    " VALUES ($1, $2, $3, $4, 'ciphertext', '0001')",
                    connection_id,
                    workspace,
                    provider,
                    provider,
                )
            ledger = Ledger(pool, 60)
            session_key = b"s" * 32
            first = Session(session_key, MODEL, "high", "write", connection_id=first_id)
            hold = Hold(uuid.uuid4(), uuid.uuid4())
            await ledger.reserve(
                workspace, MODEL, 1000, b"first", None, "chat", "auto", {}, first, hold=hold
            )
            row = await pool.fetchrow(
                "SELECT model, connection_id FROM core.sessions"
                " WHERE workspace_id = $1 AND key = $2",
                workspace,
                session_key,
            )
            assert row is not None
            assert (row["model"], row["connection_id"]) == (MODEL, first_id)
            key = await access.key_for(api_key)
            _, _, saved = await PreferenceStore(pool).with_balance(key, [session_key])
            assert saved is None

            second = Session(
                session_key,
                MODEL,
                "high",
                "write",
                (MODEL, "high", "write", first_id),
                connection_id=second_id,
            )
            hold_two = Hold(uuid.uuid4(), uuid.uuid4())
            await ledger.reserve(
                workspace, MODEL, 1000, b"second", None, "chat", "auto", {}, second, hold=hold_two
            )
            stored = await pool.fetchval(
                "SELECT connection_id FROM core.sessions WHERE workspace_id = $1 AND key = $2",
                workspace,
                session_key,
            )
            assert stored == second_id
            await ledger.undo(hold_two, second)
            restored = await pool.fetchval(
                "SELECT connection_id FROM core.sessions WHERE workspace_id = $1 AND key = $2",
                workspace,
                session_key,
            )
            assert restored is None

            fresh = Hold(hold.request_id, uuid.uuid4())
            moved = Session(
                session_key,
                MODEL,
                "high",
                "write",
                (MODEL, "high", "write", first_id),
                connection_id=second_id,
            )
            await ledger.replace(hold, MODEL, 1000, {}, moved, fresh=fresh)
            stayed = await pool.fetchval(
                "SELECT connection_id FROM core.sessions WHERE workspace_id = $1 AND key = $2",
                workspace,
                session_key,
            )
            assert stayed == second_id
            await ledger.release(fresh, "CANCELLED")

            await pool.execute("DELETE FROM core.connections WHERE id = $1", second_id)
            cleared = await pool.fetchval(
                "SELECT connection_id FROM core.sessions WHERE workspace_id = $1 AND key = $2",
                workspace,
                session_key,
            )
            assert cleared is None
        finally:
            await pool.close()


# --- Session connection memory and CAS -------------------------------------------------------


async def insert_connection(
    pool: db.Database, workspace: str, connection_id: uuid.UUID, provider: str
) -> None:
    await pool.execute(
        "INSERT INTO core.connections"
        " (id, workspace_id, provider, label, credential, ending)"
        " VALUES ($1, $2, $3, $3, 'ciphertext', '0001')",
        connection_id,
        workspace,
        provider,
    )


async def memory_row(
    pool: db.Database, workspace: str, key: bytes
) -> tuple[uuid.UUID | None, uuid.UUID | None, int] | None:
    row = await pool.fetchrow(
        "SELECT connection_id, written_by_request, revision"
        " FROM core.session_connections WHERE workspace_id = $1 AND key = $2",
        workspace,
        key,
    )
    if row is None:
        return None
    return row["connection_id"], row["written_by_request"], row["revision"]


async def start_marked_request(
    ledger: Ledger,
    store: PreferenceStore,
    workspace: str,
    key: bytes,
    connection_id: uuid.UUID,
    provider: str,
) -> tuple[Hold, Any]:
    memory = await store.connection_for(workspace, [key])
    assert memory is not None
    hold = Hold(uuid.uuid4(), uuid.uuid4())
    await ledger.reserve(
        workspace,
        MODEL,
        1_000,
        uuid.uuid4().bytes,
        None,
        "chat",
        "auto",
        {},
        None,
        hold=hold,
        attribution=Attribution(connection_id, provider, "test", "use"),
        memory=memory,
    )
    return hold, memory


async def test_cas_older_failure_after_newer_success_is_a_noop() -> None:
    async with new_database() as database:
        pool = await db.connect(database.url)
        await db.migrate(pool)
        try:
            workspace = await make_workspace(pool)
            first, second = cid(1), cid(2)
            await insert_connection(pool, workspace, first, "openai")
            await insert_connection(pool, workspace, second, "openrouter")
            ledger = Ledger(pool, 60)
            store = PreferenceStore(pool)
            key = b"c" * 32

            old_hold, old_memory = await start_marked_request(
                ledger, store, workspace, key, first, "openai"
            )
            new_hold, new_memory = await start_marked_request(
                ledger, store, workspace, key, second, "openrouter"
            )
            assert new_memory.before is None  # the earlier request's pending value is ignored
            await ledger.settle(new_hold, Usage(1), Ending("succeeded"), memory=new_memory)
            assert await memory_row(pool, workspace, key) == (second, None, 3)

            await ledger.release(old_hold, "PROVIDER_REFUSED", memory=old_memory)
            assert await memory_row(pool, workspace, key) == (second, None, 3)
        finally:
            await pool.close()


async def test_cas_older_success_after_newer_success_leaves_the_newer_connection() -> None:
    async with new_database() as database:
        pool = await db.connect(database.url)
        await db.migrate(pool)
        try:
            workspace = await make_workspace(pool)
            first, second = cid(1), cid(2)
            await insert_connection(pool, workspace, first, "openai")
            await insert_connection(pool, workspace, second, "openrouter")
            ledger = Ledger(pool, 60)
            store = PreferenceStore(pool)
            key = b"d" * 32

            old_hold, old_memory = await start_marked_request(
                ledger, store, workspace, key, first, "openai"
            )
            new_hold, new_memory = await start_marked_request(
                ledger, store, workspace, key, second, "openrouter"
            )
            await ledger.settle(new_hold, Usage(1), Ending("succeeded"), memory=new_memory)
            await ledger.settle(old_hold, Usage(1), Ending("succeeded"), memory=old_memory)
            assert await memory_row(pool, workspace, key) == (second, None, 3)
        finally:
            await pool.close()


async def test_cas_sibling_pending_connection_is_never_an_s0_restore_target() -> None:
    async with new_database() as database:
        pool = await db.connect(database.url)
        await db.migrate(pool)
        try:
            workspace = await make_workspace(pool)
            first, second = cid(1), cid(2)
            await insert_connection(pool, workspace, first, "openai")
            await insert_connection(pool, workspace, second, "openrouter")
            ledger = Ledger(pool, 60)
            store = PreferenceStore(pool)
            key = b"e" * 32

            first_hold, first_memory = await start_marked_request(
                ledger, store, workspace, key, first, "openai"
            )
            sibling_hold, sibling_memory = await start_marked_request(
                ledger, store, workspace, key, second, "openrouter"
            )
            assert sibling_memory.before is None
            await ledger.release(sibling_hold, "PROVIDER_REFUSED", memory=sibling_memory)
            assert await memory_row(pool, workspace, key) is None
            await ledger.release(first_hold, "PROVIDER_REFUSED", memory=first_memory)
            assert await memory_row(pool, workspace, key) is None
        finally:
            await pool.close()


async def test_rollback_does_not_recreate_a_connection_deleted_after_the_snapshot() -> None:
    async with new_database() as database:
        pool = await db.connect(database.url)
        await db.migrate(pool)
        try:
            workspace = await make_workspace(pool)
            prior, chosen = cid(1), cid(2)
            await insert_connection(pool, workspace, prior, "openai")
            await insert_connection(pool, workspace, chosen, "openrouter")
            ledger = Ledger(pool, 60)
            store = PreferenceStore(pool)
            key = b"f" * 32

            committed_hold, committed_memory = await start_marked_request(
                ledger, store, workspace, key, prior, "openai"
            )
            await ledger.settle(
                committed_hold, Usage(1), Ending("succeeded"), memory=committed_memory
            )
            assert await memory_row(pool, workspace, key) == (prior, None, 2)

            hold, memory = await start_marked_request(
                ledger, store, workspace, key, chosen, "openrouter"
            )
            assert memory.before == prior
            await pool.execute("DELETE FROM core.connections WHERE id = $1", prior)
            await ledger.release(hold, "PROVIDER_REFUSED", memory=memory)
            assert await memory_row(pool, workspace, key) is None
            assert not await pool.fetch(
                "SELECT 1 FROM core.session_connections WHERE connection_id = $1", prior
            )
        finally:
            await pool.close()


async def test_cancel_before_send_restores_the_prior_connection() -> None:
    async with new_database() as database:
        pool = await db.connect(database.url)
        await db.migrate(pool)
        try:
            workspace = await make_workspace(pool)
            prior, next_connection = cid(1), cid(2)
            await insert_connection(pool, workspace, prior, "openai")
            await insert_connection(pool, workspace, next_connection, "openrouter")
            ledger = Ledger(pool, 60)
            store = PreferenceStore(pool)
            key = b"g" * 32

            committed_hold, committed_memory = await start_marked_request(
                ledger, store, workspace, key, prior, "openai"
            )
            await ledger.settle(
                committed_hold, Usage(1), Ending("succeeded"), memory=committed_memory
            )

            hold, memory = await start_marked_request(
                ledger, store, workspace, key, next_connection, "openrouter"
            )
            plan = Plan(
                model=MODEL,
                effort=None,
                payload=b"{}",
                held_nanos=1_000,
                decision={"data_collection": "allow", "reason": "test"},
                session=None,
                connection_id=next_connection,
                connection_provider="openrouter",
                connection_reason="test",
                connection_paid_by="use",
                connection_memory=memory,
            )

            class StalledProvider:
                async def open(
                    self,
                    fmt: Any,
                    body: bytes,
                    *,
                    stream: bool,
                    sent: asyncio.Event | None = None,
                ) -> Any:
                    await asyncio.Event().wait()

            async def receive() -> Message:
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
            calls = Calls(
                ledger,
                cast(OpenRouter, StalledProvider()),
                NoRest(),
                5.0,
                spawn,
            )
            with pytest.raises(ApiError) as stopped:
                await calls.stream(
                    Call(fmt=Chat(), hold=hold, plan=plan, backups=(), keep_reply=True),
                    request,
                )
            assert stopped.value.status == 499
            assert await memory_row(pool, workspace, key) == (prior, None, 4)
        finally:
            await pool.close()


@pytest.mark.parametrize(
    "status, said, wait",
    [(429, "120", 120), (503, "5", 5), (429, "86400", 600), (429, None, 30), (500, "120", 30)],
)
async def test_a_refused_connection_rests_as_long_as_its_retry_after(
    status: int, said: str | None, wait: int
) -> None:
    now = [NOW]
    service = ConnectionService(
        cast(ConnectionStore, FakeConnectionStore([], {})),
        clock=lambda: now[0],
        cooldown_s=30,
    )
    calls = Calls(
        cast(Ledger, None), cast(OpenRouter, None), NoRest(), 5.0, spawn, connections=service
    )
    plan = Plan(MODEL, None, b"{}", 1, {}, None, connection_id=cid(1))
    headers = {} if said is None else {"retry-after": said}
    calls._rest_connection(plan, ProviderRefused(status, headers=headers))
    service.rest_connection(cid(1), for_s=1)  # A shorter rest does not cut it short.
    now[0] = NOW + timedelta(seconds=wait - 1)
    assert service.resting_connections() == frozenset({cid(1)})
    now[0] = NOW + timedelta(seconds=wait + 1)
    assert service.resting_connections() == frozenset()


@pytest.mark.parametrize(
    "second, wait",
    [("rate_limited", 100), ("failing", None), ("used_up", None), ("absent", 600)],
)
async def test_busy_only_when_every_candidate_waits_out_a_rate_limit(
    second: str, wait: int | None
) -> None:
    rows = [connection("openai", id=cid(1))]
    if second != "absent":
        rows.append(connection("openrouter", id=cid(2), position=1))
    plans = FakePlanStore()
    if second == "used_up":
        plans = FakePlanStore(
            [
                snapshot(
                    cid(2),
                    provider="openrouter",
                    state=UsagePlanState.EXHAUSTED,
                    next_check_at=NOW + timedelta(hours=1),
                )
            ]
        )
    service = make_service(
        FakeConnectionStore(rows, {}),
        FakeOfferStore({"openai": [offer("openai")], "openrouter": [offer("openrouter")]}),
        plans,
    )
    service.rest_connection(cid(1), for_s=600, rate_limited=True)
    if second == "rate_limited":
        service.rest_connection(cid(2), for_s=100, rate_limited=True)
    if second == "failing":
        service.rest_connection(cid(2))
    with pytest.raises(ApiError) as refused:
        await service.resolve("ws", model=MODEL, format_name="chat", ask=asking())
    found = refused.value
    expected = (503, NO_SUITABLE_CONNECTION) if wait is None else (429, "PROVIDER_BUSY")
    assert (found.status, found.code, found.retry_after) == (*expected, wait)


async def test_another_workspaces_rate_limit_never_sets_this_ones_wait() -> None:
    service = make_service(
        FakeConnectionStore([connection("openai", id=cid(1))], {}),
        FakeOfferStore({"openai": [offer("openai")]}),
        FakePlanStore(),
    )
    service.rest_connection(cid(1), for_s=600, rate_limited=True)
    service.rest_connection(cid(9), for_s=7, rate_limited=True)  # Someone else's.
    with pytest.raises(ApiError) as refused:
        await service.resolve("ws", model=MODEL, format_name="chat", ask=asking())
    assert (refused.value.code, refused.value.retry_after) == ("PROVIDER_BUSY", 600)


async def test_a_rate_limited_backup_is_skipped_and_the_first_refusal_stands() -> None:
    def busy() -> Plan:
        raise ApiError(429, "PROVIDER_BUSY", "busy", retry_after=9)

    calls = Calls(cast(Ledger, None), cast(OpenRouter, None), NoRest(), 5.0, spawn)
    call = Call(
        fmt=Chat(),
        hold=Hold(uuid.uuid4(), uuid.uuid4()),
        plan=Plan(MODEL, None, b"{}", 1, {"data_collection": "allow"}, None),
        backups=(busy,),
        keep_reply=False,
    )
    assert await calls._fall_back(call, ProviderRefused(503)) is None


async def test_a_google_connection_is_never_sent_openrouters_reasoning_object() -> None:
    connections = FakeConnectionStore([connection("google-ai-studio", id=cid(1))], {cid(1): "k"})
    service = make_service(
        connections, FakeOfferStore({"google-ai-studio": [offer("google-ai-studio")]})
    )
    serving = await service.resolve("ws", model=MODEL, format_name="chat", ask=asking())
    assert serving is not None
    plan = plan_for(serving)
    rules = plan.replan  # The same after a failover.
    assert rules is not None
    made = make_plan(
        Chat(),
        {"model": MODEL, "messages": [{"role": "user", "content": "hi"}]},
        Choice(MODEL, "low"),
        10,
        PlanRules(
            {MODEL: MODEL_SPEC},
            False,
            {"ignored_fields": ["x"]},
            None,
            None,
            None,
            False,
            RequestMedia(),
            10,
            None,
            offer=serving.choice.offer,
            route=serving.route,
            connection_id=cid(1),
            connection_provider="google-ai-studio",
            serving=serving,
        ),
    )
    sent = json.loads(made.payload)
    assert "reasoning" not in sent and sent["reasoning_effort"] == "low"
    assert made.decision["ignored_fields"] == ["x"]
