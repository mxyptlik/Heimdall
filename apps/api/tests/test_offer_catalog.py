"""Offer-backed model catalog: strict matching, per-offer facts, pricing and router hook."""

import uuid
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, Literal

import pytest

from heimdall_api.catalog import SCORECARD, Catalog, Unusable, make_model, read_cards
from heimdall_api.choosing import PlanState, RequestFacts, TokenPrice
from heimdall_api.connections import BY_ID, Connection, FormatName
from heimdall_api.costs import TokenPrice as NanosTokenPrice
from heimdall_api.errors import ApiError
from heimdall_api.formats import Turns
from heimdall_api.gates import Rules
from heimdall_api.live import LiveRouter
from heimdall_api.offer import (
    Abilities,
    Allowance,
    Door,
    Hours,
    Limits,
    Media,
    Offer,
    Price,
    Privacy,
    When,
)
from heimdall_api.offer_catalog import (
    OfferCatalog,
    best_cost,
    best_price,
    build_offer_catalog,
    cost_for_offer,
    cost_nanos_for_offer,
    diagnose_offer,
    model_for_offer,
    nanos_for_offer,
    offer_backed_catalog,
    offer_problem,
    price_for_model_offer,
    price_for_offer,
    select_offer,
)
from heimdall_api.pool import Choice
from heimdall_api.preferences import Preferences
from heimdall_api.ranking import Ranker
from heimdall_api.routing import AUTO, Ask
from heimdall_api.sources import openrouter
from tests.test_sources import (
    OPENROUTER,
    by_id,
)
from tests.test_sources import (
    READ_AT as SOURCE_READ_AT,
)

READ_AT = datetime(2026, 12, 24, 12, 0, tzinfo=UTC)
NOW = datetime(2026, 12, 25, 12, 0, tzinfo=UTC)
TODAY = NOW.date()
MODEL = "anthropic/claude-haiku-5.5"
OTHER = "openai/gpt-test"


def cid(number: int) -> uuid.UUID:
    return uuid.UUID(int=number)


def connection(
    provider: str,
    *,
    id: uuid.UUID,
    enabled: bool = True,
    auto_switch: bool = True,
    position: int = 0,
    label: str = "",
    workspace: str = "workspace",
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


def make_card(
    model_id: str = MODEL,
    *,
    provider: str = "anthropic",
    input_price: int = 9,
    output_price: int = 9,
) -> dict[str, Any]:
    return {
        "model_id": model_id,
        "version": None,
        "name": "Test Model",
        "provider": provider,
        "family": "test",
        "variant": None,
        "is_router": False,
        "released": "2026-01-01",
        "listed": "2026-01-01",
        "retires": None,
        "knowledge_cutoff": None,
        "open_weight": False,
        "limits": {"context_window": 1_000_000, "max_output": 32_000},
        "modality": {"input": ["text"], "output": ["text"]},
        "supports": {
            "tools": True,
            "structured_output": True,
            "reasoning": False,
            "effort_levels": [],
        },
        "price_usd_per_million": {
            "input": input_price,
            "output": output_price,
            "cache_read": None,
            "cache_write": None,
            "long_prompt": [],
            "by_time": [],
            "other_usd_per_unit": {},
        },
        "hosts": None,
        "scores": [],
        "read_on": "2026-12-22",
    }


def price_lines(input_price: str, output_price: str) -> tuple[Price, Price]:
    return (
        Price(what="input", usd=Decimal(input_price)),
        Price(what="output", usd=Decimal(output_price)),
    )


def make_offer(
    connection_name: str = "openrouter",
    *,
    model_id: str = MODEL,
    maker: str | None = "anthropic",
    canonical_id: str | None = None,
    alias_of: str | None = None,
    limits: Limits | None = None,
    prices: tuple[Price, ...] | None = None,
    doors: tuple[Door, ...] | None = None,
    privacy: Privacy | None = None,
    paid_by: Literal["use", "plan"] | None = "use",
    allowances: tuple[Allowance, ...] = (),
    reads: frozenset[Media] | None = frozenset({"text"}),
    writes: frozenset[Media] | None = frozenset({"text"}),
    can: Abilities | None = None,
    read_at: datetime = READ_AT,
) -> Offer:
    known = BY_ID[connection_name]
    if doors is None:
        doors = tuple(Door(format=fmt, base_url=known.base_url) for fmt in known.formats)
    if prices is None:
        prices = price_lines("1", "2")
    if limits is None:
        limits = Limits(context=200_000, input=100_000, output=16_000)
    if can is None:
        can = Abilities(tools=True, structured_output=True)
    if privacy is None:
        privacy = Privacy(trains_on_data="none", keeps_data="none")
    return Offer(
        connection=connection_name,
        id=model_id,
        name="Test Model",
        kind="chat",
        read_at=read_at,
        maker=maker,
        canonical_id=canonical_id,
        alias_of=alias_of,
        reads=reads,
        writes=writes,
        limits=limits,
        can=can,
        doors=doors,
        privacy=privacy,
        paid_by=paid_by,
        prices=prices,
        allowances=allowances,
    )


def make_request(
    *,
    format: FormatName = "chat_completions",
    input_tokens: int = 1_000,
    output_tokens: int = 500,
    reads: frozenset[Media] = frozenset(),
    writes: frozenset[Media] = frozenset(),
    tools: bool = False,
    structured_output: bool = False,
    no_training: bool = False,
    named_connection: uuid.UUID | None = None,
    conversation_connection: uuid.UUID | None = None,
    resting: frozenset[uuid.UUID] = frozenset(),
    refused: frozenset[uuid.UUID] = frozenset(),
    now: datetime = NOW,
) -> RequestFacts:
    return RequestFacts(
        format=format,
        now=now,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        reads=reads,
        writes=writes,
        tools=tools,
        structured_output=structured_output,
        no_training=no_training,
        named_connection=named_connection,
        conversation_connection=conversation_connection,
        resting=resting,
        refused=refused,
    )


def make_ask(
    model: str = AUTO,
    *,
    input_bytes: int = 400,
    task: str | None = None,
) -> Ask:
    turns = Turns(
        first_user_text="hi",
        assistant_turns=0,
        tool_results=0,
        tool_errors=0,
        tool_result_last=False,
        tools=0,
        json_schema=False,
    )
    return Ask(
        model=model,
        task=task,
        high_risk=False,
        input_bytes=input_bytes,
        output_limit=None,
        turns=turns,
    )


def make_base_catalog(*cards: dict[str, Any]) -> Catalog:
    return Catalog(
        version="test-scorecard",
        cards=tuple(cards),
        models={card["model_id"]: make_model(card, TODAY) for card in cards},
        ranker=Ranker([], {}),
        tasks={},
        replaced={},
        known=frozenset(card["model_id"] for card in cards),
    )


def test_exact_card_matches_group_multiple_offers_and_preserve_each_offers_facts() -> None:
    card = make_card()
    openrouter_offer = make_offer(
        "openrouter",
        limits=Limits(context=1_000_000, input=900_000, output=64_000),
        prices=price_lines("1", "5"),
        doors=(
            Door(format="chat_completions", base_url=BY_ID["openrouter"].base_url),
            Door(format="responses", base_url=BY_ID["openrouter"].base_url),
        ),
        privacy=Privacy(trains_on_data="none", keeps_data="some", kept_days=30, regions=("us",)),
        paid_by="use",
    )
    go_offer = make_offer(
        "opencode-go",
        model_id="claude-haiku-5.5",
        canonical_id=MODEL,
        limits=Limits(context=200_000, input=100_000, output=32_000),
        prices=price_lines("0.1", "0.5"),
        doors=(
            Door(format="chat_completions", base_url="https://opencode.ai/inference/go/openai/v1"),
        ),
        privacy=Privacy(trains_on_data="none", keeps_data="none"),
        paid_by="plan",
        allowances=(Allowance(plan="go", amount=Decimal("15"), unit="usd", every="month"),),
    )

    catalog = build_offer_catalog([openrouter_offer, go_offer], [card])

    assert catalog.model_ids == (MODEL,)
    assert catalog.unmatched == ()
    group = catalog.models[MODEL]
    assert group.card is card
    assert group.connections == ("opencode-go", "openrouter")
    assert group.offers == (go_offer, openrouter_offer)
    assert [f.connection for f in group.facts] == ["opencode-go", "openrouter"]

    go, openrouter_facts = group.facts
    assert go.provider == "opencode-go"
    assert go.offer_id == "claude-haiku-5.5"
    assert go.limits == Limits(context=200_000, input=100_000, output=32_000)
    assert go.formats == ("chat_completions",)
    assert go.base_urls == ("https://opencode.ai/inference/go/openai/v1",)
    assert go.prices == go_offer.prices
    assert go.privacy == Privacy(trains_on_data="none", keeps_data="none")
    assert go.paid_by == "plan"
    assert go.allowances == go_offer.allowances

    assert openrouter_facts.limits == Limits(context=1_000_000, input=900_000, output=64_000)
    assert openrouter_facts.formats == ("chat_completions", "responses")
    assert openrouter_facts.privacy == Privacy(
        trains_on_data="none", keeps_data="some", kept_days=30, regions=("us",)
    )
    assert openrouter_facts.paid_by == "use"
    assert openrouter_facts.allowances == ()

    assert catalog.facts_for(MODEL, "opencode-go") == (go,)
    assert catalog.offers_for(MODEL, "opencode-go") == (go_offer,)
    assert catalog.facts_for(MODEL, "openai") == ()
    assert catalog.facts_for(OTHER) == ()


def test_unmatched_lookalikes_and_variants_never_attach_to_a_card() -> None:
    card = make_card()
    matched = make_offer("openrouter")
    lookalikes = (
        make_offer("openrouter", model_id="anthropic/claude-haiku-5.6", maker="anthropic"),
        make_offer(
            "openrouter",
            model_id=f"{MODEL}:free",
            maker="anthropic",
            canonical_id=MODEL,
        ),
        make_offer("openai", model_id="claude-haiku-5.5", maker="openai"),
        make_offer("openrouter", model_id=MODEL, maker="anthropic", alias_of=MODEL),
    )

    catalog = build_offer_catalog([*lookalikes, matched], [card])

    assert catalog.model_ids == (MODEL,)
    assert catalog.offers_for(MODEL) == (matched,)
    assert catalog.facts_for(MODEL)[0].limits.context == 200_000
    assert len(catalog.unmatched) == len(lookalikes)
    assert all(group.card is None for group in catalog.unmatched)
    assert {(o.connection, o.id) for o in catalog.unmatched_offers} == {
        (o.connection, o.id) for o in lookalikes
    }
    assert all(o != matched for o in catalog.unmatched_offers)


def test_price_and_cost_for_a_specific_offer_are_exact_and_never_guessed() -> None:
    offer = make_offer(
        "openrouter",
        prices=(
            Price(what="input", usd=Decimal("0.1")),
            Price(what="output", usd=Decimal("0.5")),
            Price(what="input", usd=Decimal("0.5"), when=When(above_tokens=100_000)),
            Price(what="output", usd=Decimal("2.5"), when=When(above_tokens=100_000)),
            Price(
                what="input",
                usd=Decimal("0.2"),
                when=When(hours=(Hours(start=0, end=60),)),
            ),
        ),
    )

    short = price_for_offer(offer, 10_000, 1_000, NOW)
    assert short == TokenPrice(Decimal("0.1"), Decimal("0.5"), Decimal("0.0015"))
    assert cost_for_offer(offer, 10_000, 1_000, NOW) == Decimal("0.0015")

    long = price_for_offer(offer, 200_000, 1_000, NOW)
    assert long == TokenPrice(Decimal("0.5"), Decimal("2.5"), Decimal("0.1025"))

    night = price_for_offer(offer, 10_000, 1_000, datetime(2026, 12, 25, 0, 30, tzinfo=UTC))
    assert night == TokenPrice(Decimal("0.2"), Decimal("0.5"), Decimal("0.0025"))

    unknown = make_offer("openrouter", prices=())
    assert price_for_offer(unknown, 10_000, 1_000, NOW) is None
    assert cost_for_offer(unknown, 10_000, 1_000, NOW) is None
    assert nanos_for_offer(unknown, 10_000) is None
    assert cost_nanos_for_offer(unknown, 10_000, 1_000) is None

    partial = make_offer("openrouter", prices=(Price(what="input", usd=Decimal("1")),))
    assert price_for_offer(partial, 10_000, 1_000, NOW) is None

    tiny = make_offer(
        "openrouter",
        prices=(
            Price(what="input", usd=Decimal("0.1")),
            Price(what="output", usd=Decimal("0.2")),
            Price(what="cache_read", usd=Decimal("0.000000001")),
            Price(what="cache_write", usd=Decimal("0.0000000001")),
        ),
    )
    assert nanos_for_offer(tiny, 1) == NanosTokenPrice(
        input=100_000_000,
        output=200_000_000,
        cache_read=1,
        cache_write=1,
        cache_write_1h=200_000_000,
    )
    assert cost_nanos_for_offer(tiny, 1_000_000, 1_000_000) == 300_000_000


def test_price_for_model_offer_refuses_unmatched_and_wrong_card_offers() -> None:
    card = make_card()
    other_card = make_card(OTHER, provider="openai")
    matched = make_offer("openrouter")
    other_offer = make_offer("openrouter", model_id="gpt-test", maker="openai", canonical_id=OTHER)
    unmatched = make_offer("openrouter", model_id="anthropic/claude-haiku-5.6", maker="anthropic")
    catalog = build_offer_catalog([matched, other_offer, unmatched], [card, other_card])

    assert catalog.model_ids == (MODEL, OTHER)
    assert price_for_model_offer(catalog, MODEL, matched, 1_000, 500, NOW) == TokenPrice(
        Decimal("1"), Decimal("2"), Decimal("0.002")
    )
    for bad_model, bad_offer in (
        (MODEL, other_offer),
        (MODEL, unmatched),
        ("unknown/model", matched),
    ):
        with pytest.raises(ValueError):
            price_for_model_offer(catalog, bad_model, bad_offer, 1_000, 500, NOW)


def test_best_eligible_offer_uses_choosing_price_and_plan_precedence() -> None:
    card = make_card()
    paid_a = connection("openrouter", id=cid(1), position=0, label="A")
    paid_b = connection("opencode-zen", id=cid(2), position=1, label="B")
    plan = connection("opencode-go", id=cid(3), position=2, label="Plan")
    big = Limits(context=1_000_000, input=1_000_000, output=100_000)
    offer_a = make_offer("openrouter", prices=price_lines("1", "2"), limits=big)
    offer_b = make_offer("opencode-zen", prices=price_lines("0.5", "1"), limits=big)
    offer_plan = make_offer("opencode-go", prices=price_lines("5", "5"), limits=big, paid_by="plan")
    catalog = build_offer_catalog([offer_plan, offer_b, offer_a], [card])
    facts = make_request()

    chosen = select_offer(catalog, MODEL, facts, [paid_a, paid_b])
    assert chosen is not None
    assert chosen.connection == "opencode-zen"
    assert chosen.reason == "cheapest_paid_by_use"
    assert chosen.offer == offer_b
    assert chosen.facts.connection == "opencode-zen"
    assert chosen.price == TokenPrice(Decimal("0.5"), Decimal("1"), Decimal("0.001"))
    assert chosen.cost_usd == Decimal("0.001")
    assert best_price(catalog, MODEL, facts, [paid_a, paid_b]) == chosen.price
    assert best_cost(catalog, MODEL, facts, [paid_a, paid_b]) == Decimal("0.001")

    named = select_offer(catalog, MODEL, make_request(named_connection=paid_a.id), [paid_a, paid_b])
    assert named is not None
    assert named.connection == "openrouter"
    assert named.reason == "named_connection"
    assert named.cost_usd == Decimal("0.002")

    with_plan = select_offer(catalog, MODEL, facts, [paid_a, paid_b, plan])
    assert with_plan is not None
    assert with_plan.connection == "opencode-go"
    assert with_plan.reason == "plan_renews_soonest"
    assert with_plan.cost_usd == Decimal("0.0075")

    used_up = select_offer(
        catalog,
        MODEL,
        facts,
        [paid_a, paid_b, plan],
        {plan.id: PlanState(used_up=True)},
    )
    assert used_up is not None
    assert used_up.connection == "opencode-zen"
    diagnosis = diagnose_offer(
        catalog,
        MODEL,
        facts,
        [paid_a, paid_b, plan],
        {plan.id: PlanState(used_up=True)},
    )
    assert diagnosis.choice is not None
    assert diagnosis.choice.connection_id == paid_b.id
    assert select_offer(catalog, OTHER, facts, [paid_a, paid_b]) is None
    assert best_price(catalog, OTHER, facts, [paid_a, paid_b]) is None
    assert best_cost(catalog, OTHER, facts, [paid_a, paid_b]) is None


def test_select_offer_bridges_provider_specific_offer_ids_to_matched_card() -> None:
    card = make_card()
    router_conn = connection("openrouter", id=cid(1), position=0, label="Router")
    plan_conn = connection("opencode-go", id=cid(2), position=1, label="Plan")
    big = Limits(context=1_000_000, input=1_000_000, output=100_000)
    openrouter_offer = make_offer(
        "openrouter",
        model_id=MODEL,
        limits=big,
        prices=price_lines("1", "2"),
    )
    plan_offer = make_offer(
        "opencode-go",
        model_id="claude-haiku-5.5",
        canonical_id=MODEL,
        limits=big,
        prices=price_lines("5", "5"),
        paid_by="plan",
    )
    catalog = build_offer_catalog([openrouter_offer, plan_offer], [card])
    assert [o.id for o in catalog.offers_for(MODEL)] == [
        "claude-haiku-5.5",
        "anthropic/claude-haiku-5.5",
    ]
    facts = make_request()

    diagnosis = diagnose_offer(catalog, MODEL, facts, [router_conn, plan_conn])
    assert diagnosis.choice is not None
    assert diagnosis.choice.offer is plan_offer
    assert diagnosis.choice.connection_id == plan_conn.id

    chosen = select_offer(catalog, MODEL, facts, [router_conn, plan_conn])
    assert chosen is not None
    assert chosen.offer is plan_offer
    assert chosen.facts.limits == big
    assert chosen.connection == "opencode-go"
    assert chosen.cost_usd == Decimal("0.0075")

    paid = select_offer(catalog, MODEL, facts, [router_conn])
    assert paid is not None
    assert paid.offer is openrouter_offer
    assert paid.cost_usd == Decimal("0.002")

    view = offer_backed_catalog(
        make_base_catalog(card),
        catalog,
        request=facts,
        connections=[router_conn, plan_conn],
    )
    assert set(view.models) == {MODEL}
    assert view.cards[0]["limits"] == {
        "context_window": 1_000_000,
        "max_output": 100_000,
    }


def test_offer_view_with_only_unmatched_or_unusable_offers_has_no_models() -> None:
    card = make_card()
    router = LiveRouter(make_base_catalog(card))
    conn = connection("openrouter", id=cid(1))
    lookalike = make_offer("openrouter", model_id="anthropic/claude-haiku-5.6", maker="anthropic")
    offers = build_offer_catalog([lookalike], [card])
    assert offers.models == {}
    assert len(offers.unmatched) == 1

    facts = make_request()
    view = router.with_offers(offers, request=facts, connections=[conn])
    assert view is not router
    assert view.allowed(Rules()) == []
    with pytest.raises(ApiError) as caught:
        view.decide(make_ask(), None, Preferences())
    assert caught.value.code == "NO_SUITABLE_CONNECTION"
    with pytest.raises(ApiError) as missing:
        view.decide(make_ask(model=MODEL), None, Preferences())
    assert missing.value.code == "NO_SUITABLE_CONNECTION"

    unknown_price = build_offer_catalog([make_offer("openrouter", prices=())], [card])
    view_from_unknown = router.with_offers(unknown_price, request=facts, connections=[conn])
    with pytest.raises(ApiError) as no_model:
        view_from_unknown.decide(make_ask(), None, Preferences())
    assert no_model.value.code == "NO_SUITABLE_CONNECTION"


def test_unknown_price_stays_unknown_and_is_not_guessed_from_the_card() -> None:
    card = make_card()
    conn = connection("openrouter", id=cid(1))
    unknown_offer = make_offer("openrouter", prices=())
    catalog = build_offer_catalog([unknown_offer], [card])

    assert price_for_offer(unknown_offer, 1_000, 500, NOW) is None
    assert cost_for_offer(unknown_offer, 1_000, 500, NOW) is None
    assert nanos_for_offer(unknown_offer, 1_000) is None

    selected = select_offer(catalog, MODEL, make_request(), [conn])
    assert selected is None

    base = make_base_catalog(card)
    view = offer_backed_catalog(base, catalog, request=make_request(), connections=[conn])
    assert view.models == {}
    assert view.cards == ()
    assert OfferCatalog(models={}, unmatched=()).is_empty


def test_unknown_facts_remain_none_and_model_building_refuses_guesses() -> None:
    card = make_card()
    bare = make_offer(
        "openrouter",
        prices=price_lines("1", "2"),
        limits=Limits(),
        privacy=Privacy(),
        doors=(),
        paid_by=None,
        allowances=(),
    )
    facts = build_offer_catalog([bare], [card]).facts_for(MODEL)[0]

    assert facts.limits.context is None
    assert facts.limits.input is None
    assert facts.limits.output is None
    assert facts.doors == ()
    assert facts.formats == ()
    assert facts.base_urls == ()
    assert facts.privacy.trains_on_data is None
    assert facts.privacy.keeps_data is None
    assert facts.privacy.kept_days is None
    assert facts.paid_by is None
    assert facts.allowances == ()

    built = facts.as_card()
    assert built["limits"] == {"context_window": None, "max_output": None}
    assert built["modality"] == {"input": ["text"], "output": ["text"]}
    with pytest.raises(Unusable, match="^context_window_unknown$"):
        facts.as_model(today=TODAY)

    no_price = make_offer("openrouter", prices=())
    no_price_facts = build_offer_catalog([no_price], [card]).facts_for(MODEL)[0]
    with pytest.raises(Unusable, match="^no_known_price$"):
        no_price_facts.as_model(today=TODAY)


def test_ordering_is_deterministic_for_any_input_order() -> None:
    card_a = make_card()
    card_b = make_card(OTHER, provider="openai")
    older = datetime(2026, 12, 22, 12, 0, tzinfo=UTC)
    newer = datetime(2026, 12, 23, 12, 0, tzinfo=UTC)
    offers = [
        make_offer("openrouter", model_id=MODEL, read_at=newer),
        make_offer("openrouter", model_id=MODEL, read_at=older),
        make_offer("opencode-go", model_id="claude-haiku-5.5", canonical_id=MODEL),
        make_offer("openrouter", model_id="gpt-test", maker="openai", canonical_id=OTHER),
        make_offer("openai", model_id="gpt-test", maker="openai", canonical_id=OTHER),
        make_offer("openrouter", model_id="anthropic/unmatched", maker="anthropic"),
    ]

    def shape(catalog: OfferCatalog) -> Any:
        return (
            [
                (
                    model_id,
                    [(o.connection, o.id, o.read_at.isoformat()) for o in group.offers],
                )
                for model_id, group in catalog.models.items()
            ],
            [
                [(o.connection, o.id, o.read_at.isoformat()) for o in group.offers]
                for group in catalog.unmatched
            ],
        )

    first = build_offer_catalog(offers, [card_b, card_a])
    second = build_offer_catalog(list(reversed(offers)), [card_a, card_b])

    assert first.model_ids == (MODEL, OTHER)
    assert shape(first) == shape(second)
    assert [(o.connection, o.read_at.isoformat()) for o in first.offers_for(MODEL)] == [
        ("opencode-go", READ_AT.isoformat()),
        ("openrouter", older.isoformat()),
        ("openrouter", newer.isoformat()),
    ]


def test_no_offers_or_no_connections_keep_scorecard_only_behavior() -> None:
    card = make_card()
    other_card = make_card(OTHER, provider="openai")
    base = make_base_catalog(card, other_card)
    router = LiveRouter(base)
    facts = make_request()
    conn = connection("openrouter", id=cid(1))
    empty = build_offer_catalog([], [card, other_card])

    assert empty.is_empty
    assert not empty.has_offers
    assert empty.model_ids == ()
    assert empty.unmatched == ()
    assert select_offer(empty, MODEL, facts, [conn]) is None
    assert diagnose_offer(empty, MODEL, facts, [conn]).choice is None

    matched = build_offer_catalog([make_offer("openrouter")], [card, other_card])
    assert router.with_offers(None, request=facts, connections=[conn]) is router
    assert router.with_offers(empty, request=facts, connections=[conn]) is router
    assert router.with_offers(matched, request=facts, connections=[]) is router
    assert select_offer(matched, MODEL, facts, []) is None

    ask = make_ask()
    decision = router.decide(ask, None, Preferences())
    assert decision.choice.model in {MODEL, OTHER}
    assert router.allowed(Rules()) == [MODEL, OTHER]


def test_live_router_offer_view_uses_only_matched_eligible_offers() -> None:
    card = make_card()
    other_card = make_card(OTHER, provider="openai")
    base = make_base_catalog(card, other_card)
    router = LiveRouter(base)
    conn = connection("openrouter", id=cid(1), position=0)
    matched = make_offer(
        "openrouter",
        limits=Limits(context=1_000_000, input=1_000_000, output=32_000),
        prices=price_lines("0.1", "0.2"),
        can=Abilities(tools=True, structured_output=True),
    )
    lookalike = make_offer(
        "openrouter",
        model_id="gpt-test:free",
        maker="openai",
        canonical_id=OTHER,
        limits=Limits(context=1_000_000, input=1_000_000, output=32_000),
        prices=price_lines("0.01", "0.02"),
    )
    offers = build_offer_catalog([matched, lookalike], [card, other_card])
    assert offers.model_ids == (MODEL,)

    facts = make_request(input_tokens=100, output_tokens=100)
    view = router.with_offers(offers, request=facts, connections=[conn])

    assert view is not router
    assert view.allowed(Rules()) == [MODEL]
    ask = make_ask()
    base_cost = Decimal(router.expected_cost(Choice(MODEL, None), ask))
    view_cost = Decimal(view.expected_cost(Choice(MODEL, None), ask))
    assert view_cost < base_cost

    decision = view.decide(ask, None, Preferences())
    assert decision.choice.model == MODEL
    assert decision.record["pool"] == base.version

    with pytest.raises(ApiError) as caught:
        view.decide(make_ask(model=OTHER), None, Preferences())
    assert caught.value.code == "NO_SUITABLE_CONNECTION"


def test_select_offer_skips_an_unusable_offer_and_keeps_the_serviceable_model() -> None:
    card = make_card()
    big = Limits(context=1_000_000, input=1_000_000, output=100_000)
    openrouter = connection("openrouter", id=cid(1), position=0)
    openai = connection("openai", id=cid(2), position=1)
    bad_cheap = make_offer(
        "openrouter",
        limits=big,
        prices=(
            *price_lines("0.1", "0.2"),
            Price(what="custom_fee", usd=Decimal("1")),
        ),
    )
    good = make_offer("openai", limits=big, prices=price_lines("1", "2"))
    catalog = build_offer_catalog([bad_cheap, good], [card])
    facts = make_request()

    selected = select_offer(catalog, MODEL, facts, [openrouter, openai])
    assert selected is not None
    assert selected.offer is good
    assert selected.connection == "openai"
    assert selected.reason == "cheapest_paid_by_use"

    view = offer_backed_catalog(
        make_base_catalog(card),
        catalog,
        request=facts,
        connections=[openrouter, openai],
    )
    assert set(view.models) == {MODEL}
    assert view.cards and view.cards[0]["price_usd_per_million"]["input"] == 1.0


def test_select_offer_skips_unknown_price_plan_offer_and_uses_paid_offer() -> None:
    card = make_card()
    big = Limits(context=1_000_000, input=1_000_000, output=100_000)
    plan = connection("opencode-go", id=cid(1), position=0)
    paid = connection("openai", id=cid(2), position=1)
    plan_bad = make_offer("opencode-go", paid_by="plan", limits=big, prices=())
    paid_good = make_offer("openai", paid_by="use", limits=big, prices=price_lines("1", "2"))
    catalog = build_offer_catalog([plan_bad, paid_good], [card])
    facts = make_request()

    selected = select_offer(catalog, MODEL, facts, [plan, paid])
    assert selected is not None
    assert selected.offer is paid_good
    assert selected.connection == "openai"
    assert best_cost(catalog, MODEL, facts, [plan, paid]) == selected.cost_usd

    view = offer_backed_catalog(
        make_base_catalog(card),
        catalog,
        request=facts,
        connections=[plan, paid],
    )
    assert set(view.models) == {MODEL}


def test_shipped_scorecard_and_openrouter_fixture_match_and_price() -> None:
    cards = read_cards(SCORECARD)
    offer = by_id(openrouter.read_models(OPENROUTER, SOURCE_READ_AT), MODEL)
    catalog = build_offer_catalog([offer], cards)

    group = catalog.get(MODEL)
    assert group is not None
    assert group.card["provider"] == "anthropic"
    assert group.offers == (offer,)
    assert catalog.unmatched == ()

    facts = group.facts_for(offer)
    assert facts.connection == "openrouter"
    assert facts.limits.context == 1_000_000
    assert facts.limits.output == 128_000
    assert "chat_completions" in facts.formats
    assert "messages" in facts.formats
    assert facts.privacy == offer.privacy
    assert price_for_offer(offer, 1_000, 1_000, SOURCE_READ_AT) == TokenPrice(
        Decimal("0.1"), Decimal("0.5"), Decimal("0.0006")
    )


@pytest.mark.parametrize(
    "kind", ["decision", "image", "video", "speech", "transcription", "realtime"]
)
def test_a_non_chat_offer_is_never_chosen_and_says_why(kind: str) -> None:
    card = make_card()
    big = Limits(context=1_000_000, input=1_000_000, output=100_000)
    cheap_provider = connection("openrouter", id=cid(1), position=0)
    dear_provider = connection("openai", id=cid(2), position=1)
    both = [cheap_provider, dear_provider]
    # Text in and out, cheaper than the chat offer: only the kind rules it out.
    other_kind = make_offer("openrouter", limits=big, prices=price_lines("0.1", "0.2")).model_copy(
        update={"kind": kind}
    )
    chat = make_offer("openai", limits=big, prices=price_lines("1", "2"))
    facts = make_request()

    selected = select_offer(build_offer_catalog([other_kind, chat], [card]), MODEL, facts, both)
    assert selected is not None
    assert selected.offer is chat

    alone = build_offer_catalog([other_kind], [card])
    assert select_offer(alone, MODEL, facts, both) is None
    view = offer_backed_catalog(make_base_catalog(card), alone, request=facts, connections=both)
    assert not view.models
    assert offer_problem(other_kind, card) == (f"openrouter/{MODEL}: {kind}_is_not_a_chat_model")
    with pytest.raises(Unusable, match=f"{kind}_is_not_a_chat_model"):
        model_for_offer(other_kind, card)


@pytest.mark.parametrize("kind", ["chat", "other"])
def test_chat_and_unknown_kinds_stay_usable(kind: str) -> None:
    offer = make_offer().model_copy(update={"kind": kind})
    assert offer_problem(offer, make_card()) is None
