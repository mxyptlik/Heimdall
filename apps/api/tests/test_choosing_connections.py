"""Choosing a connection for one model: ordering, eligibility, price and failover rules."""

import uuid
from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import pytest

from heimdall_api.choosing import (
    ORDERING,
    ConnectionChoice,
    ExcludedConnection,
    PlanState,
    RequestFacts,
    TokenPrice,
    as_new_conversation,
    choose_connection,
    diagnose_connections,
    excluded_connections,
    failover_blocked_reason,
    failover_connection,
    failover_decision,
    price_for_request,
)
from heimdall_api.connections import BY_ID, Connection, FormatName
from heimdall_api.offer import (
    Abilities,
    Door,
    Hours,
    Limits,
    Media,
    Offer,
    Price,
    Privacy,
    When,
)

NOW = datetime(2026, 12, 25, 12, 0, tzinfo=UTC)
READ_AT = datetime(2026, 12, 24, 12, 0, tzinfo=UTC)
MODEL = "maker/model"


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


def offer(
    provider: str,
    *,
    model: str = MODEL,
    prices: tuple[Price, ...] | None = None,
    limits: Limits | None = None,
    can: Abilities | None = None,
    reads: frozenset[Media] | None = frozenset({"text"}),
    writes: frozenset[Media] | None = frozenset({"text"}),
    privacy: Privacy | None = None,
    doors: tuple[Door, ...] | None = None,
) -> Offer:
    known = BY_ID[provider]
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
        connection=provider,
        id=model,
        name="Model",
        kind="chat",
        read_at=READ_AT,
        reads=reads,
        writes=writes,
        limits=limits,
        can=can,
        doors=doors,
        privacy=privacy,
        prices=prices,
    )


def price_lines(input_price: str, output_price: str) -> tuple[Price, Price]:
    return (
        Price(what="input", usd=Decimal(input_price)),
        Price(what="output", usd=Decimal(output_price)),
    )


def request(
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


def only_exclusion(
    facts: RequestFacts,
    conn: Connection,
    off: Offer,
    plans: dict[uuid.UUID, PlanState] | None = None,
) -> ExcludedConnection:
    diagnosis = diagnose_connections(facts, [conn], [off], plans)
    assert diagnosis.choice is None
    assert len(diagnosis.excluded) == 1
    return diagnosis.excluded[0]


def test_ordering_is_named_then_sticky_then_plan_then_cheapest_paid() -> None:
    named = connection("vercel", id=cid(1), position=3, label="Named")
    sticky = connection("openai", id=cid(2), position=2, label="Sticky")
    plan = connection("opencode-go", id=cid(3), position=1, label="Plan")
    cheap = connection("openrouter", id=cid(4), position=0, label="Cheap")
    connections = [named, sticky, plan, cheap]
    offers = [
        offer("vercel", prices=price_lines("5", "6")),
        offer("openai", prices=price_lines("4", "5")),
        offer("opencode-go"),
        offer("openrouter", prices=price_lines("1", "2")),
    ]
    plans = {
        plan.id: PlanState(
            remaining=Decimal("10"),
            renews_at=datetime(2026, 12, 26, 0, 0, tzinfo=UTC),
        )
    }
    both = request(named_connection=named.id, conversation_connection=sticky.id)
    chosen = choose_connection(both, connections, offers, plans)
    assert chosen is not None
    assert chosen.connection_id == named.id
    assert chosen.provider_id == "vercel"
    assert chosen.paid_by == "use"
    assert chosen.reason == "named_connection"
    assert chosen.base_url == BY_ID["vercel"].base_url
    assert chosen.why == "Named was named for this request."

    sticky_only = request(conversation_connection=sticky.id)
    chosen = choose_connection(sticky_only, connections, offers, plans)
    assert chosen is not None
    assert chosen.connection_id == sticky.id
    assert chosen.reason == "same_conversation"
    assert "keeping its cache" in chosen.why

    fresh = request()
    chosen = choose_connection(fresh, connections, offers, plans)
    assert chosen is not None
    assert chosen.connection_id == plan.id
    assert chosen.reason == "plan_renews_soonest"
    assert chosen.paid_by == "plan"
    assert "renews soonest" in chosen.why

    no_plan = {plan.id: PlanState(used_up=True)}
    chosen = choose_connection(fresh, connections, offers, no_plan)
    assert chosen is not None
    assert chosen.connection_id == cheap.id
    assert chosen.reason == "cheapest_paid_by_use"
    assert "cheapest paid-by-use" in chosen.why
    assert ORDERING == (
        "named_connection",
        "same_conversation",
        "back_to_plan",
        "plan_renews_soonest",
        "cheapest_paid_by_use",
    )


def test_plan_prefers_earliest_renewal_then_unknown_last_and_position_then_id() -> None:
    first = connection("opencode-go", id=cid(2), position=0)
    second = connection("opencode-go", id=cid(1), position=1)
    third = connection("opencode-go", id=cid(3), position=2)
    connections = [first, second, third]
    offers = [offer("opencode-go")]
    facts = request()

    soonest = datetime(2026, 12, 26, 0, 0, tzinfo=UTC)
    later = datetime(2026, 12, 27, 0, 0, tzinfo=UTC)
    plans = {
        first.id: PlanState(remaining=Decimal("1"), renews_at=later),
        second.id: PlanState(remaining=Decimal("1"), renews_at=soonest),
        third.id: PlanState(remaining=Decimal("1"), renews_at=None),
    }
    chosen = choose_connection(facts, connections, offers, plans)
    assert chosen is not None
    assert chosen.connection_id == second.id
    assert chosen.reason == "plan_renews_soonest"

    tied = {
        first.id: PlanState(remaining=Decimal("1"), renews_at=soonest),
        second.id: PlanState(remaining=Decimal("1"), renews_at=soonest),
        third.id: PlanState(remaining=Decimal("1"), renews_at=None),
    }
    chosen = choose_connection(facts, connections, offers, tied)
    assert chosen is not None
    assert chosen.connection_id == first.id

    same_position = {
        first.id: PlanState(remaining=Decimal("1"), renews_at=soonest),
        second.id: PlanState(remaining=Decimal("1"), renews_at=soonest),
        third.id: PlanState(remaining=Decimal("1"), renews_at=None),
    }
    first_positioned = connection("opencode-go", id=first.id, position=0)
    second_positioned = connection("opencode-go", id=second.id, position=0)
    chosen = choose_connection(facts, [first_positioned, second_positioned], offers, same_position)
    assert chosen is not None
    assert chosen.connection_id == second.id  # cid(1) sorts before cid(2)


def test_plan_used_up_or_zero_remaining_is_excluded_and_paid_used() -> None:
    plan = connection("opencode-go", id=cid(1), position=0, label="Plan")
    paid = connection("openrouter", id=cid(2), position=1, label="Paid")
    connections = [plan, paid]
    offers = [offer("opencode-go"), offer("openrouter", prices=price_lines("1", "2"))]
    facts = request()
    renews = datetime(2026, 12, 26, 0, 0, tzinfo=UTC)

    for state in (
        PlanState(used_up=True, renews_at=renews),
        PlanState(remaining=Decimal("0"), renews_at=renews),
        PlanState(remaining=Decimal("-1"), renews_at=renews),
    ):
        diagnosis = diagnose_connections(facts, connections, offers, {plan.id: state})
        assert diagnosis.choice is not None
        assert diagnosis.choice.connection_id == paid.id
        assert diagnosis.choice.reason == "cheapest_paid_by_use"
        assert [(e.connection_id, e.reason) for e in diagnosis.excluded] == [
            (plan.id, "plan_used_up")
        ]
        assert "has no plan allowance left" in diagnosis.excluded[0].why

    available = PlanState(remaining=Decimal("0.000001"), renews_at=renews)
    chosen = choose_connection(facts, connections, offers, {plan.id: available})
    assert chosen is not None
    assert chosen.connection_id == plan.id
    assert chosen.reason == "plan_renews_soonest"

    # No PlanState at all means a plan with allowance left and unknown renewal time.
    chosen = choose_connection(facts, connections, offers)
    assert chosen is not None
    assert chosen.connection_id == plan.id
    assert "renewal time is unknown" in chosen.why


def test_auto_switch_off_excludes_paid_connection_unless_named() -> None:
    paid = connection("openrouter", id=cid(1), position=0, label="Paid", auto_switch=False)
    plan = connection("opencode-go", id=cid(2), position=1, label="Plan")
    offers = [offer("openrouter"), offer("opencode-go")]
    facts = request()

    diagnosis = diagnose_connections(facts, [paid], offers)
    assert diagnosis.choice is None
    assert [(e.connection_id, e.reason) for e in diagnosis.excluded] == [
        (paid.id, "auto_switch_off")
    ]
    assert "auto-switch is off" in diagnosis.explain()

    # Named always overrides auto_switch off.
    chosen = choose_connection(request(named_connection=paid.id), [paid, plan], offers)
    assert chosen is not None
    assert chosen.connection_id == paid.id
    assert chosen.reason == "named_connection"

    # A sticky conversation on the switched-off paid connection does not keep it.
    chosen = choose_connection(
        request(conversation_connection=paid.id),
        [paid, plan],
        offers,
        {plan.id: PlanState(used_up=True)},
    )
    assert chosen is None

    # auto_switch True (the schema default for a paid connection) makes it automatic.
    switched_on = connection("openrouter", id=cid(3), position=0, label="Paid", auto_switch=True)
    chosen = choose_connection(facts, [switched_on], offers)
    assert chosen is not None
    assert chosen.connection_id == switched_on.id
    assert chosen.reason == "cheapest_paid_by_use"


def test_disabled_refused_and_resting_connections_are_excluded_even_when_named() -> None:
    off = connection("openrouter", id=cid(1), enabled=False, label="Off")
    diagnosis = diagnose_connections(request(named_connection=off.id), [off], [offer("openrouter")])
    assert diagnosis.choice is None
    assert diagnosis.excluded[0].reason == "disabled"
    assert "turned off" in diagnosis.excluded[0].why

    refused = connection("openrouter", id=cid(2), label="Refused")
    diagnosis = diagnose_connections(
        request(named_connection=refused.id, refused=frozenset({refused.id})),
        [refused],
        [offer("openrouter")],
    )
    assert diagnosis.choice is None
    assert diagnosis.excluded[0].reason == "refused"

    resting = connection("openrouter", id=cid(3), label="Resting")
    diagnosis = diagnose_connections(
        request(named_connection=resting.id, resting=frozenset({resting.id})),
        [resting],
        [offer("openrouter")],
    )
    assert diagnosis.choice is None
    assert diagnosis.excluded[0].reason == "resting"


def test_format_provider_format_and_door_rules() -> None:
    openai = connection("openai", id=cid(1))
    wrong_format = only_exclusion(
        request(format="messages"),
        openai,
        offer("openai", doors=(Door(format="messages", base_url=BY_ID["openai"].base_url),)),
    )
    assert wrong_format.reason == "format_not_supported"

    openrouter = connection("openrouter", id=cid(2))
    no_door = only_exclusion(
        request(format="messages"),
        openrouter,
        offer(
            "openrouter",
            doors=(Door(format="chat_completions", base_url=BY_ID["openrouter"].base_url),),
        ),
    )
    assert no_door.reason == "no_door_for_format"

    wrong_url = only_exclusion(
        request(format="chat_completions"),
        openrouter,
        offer(
            "openrouter",
            doors=(Door(format="chat_completions", base_url="https://elsewhere.example/v1"),),
        ),
    )
    assert wrong_url.reason == "door_base_url_mismatch"

    # Anthropic's reader gives the API root while the connection base includes /v1.
    anthropic = connection("anthropic", id=cid(3))
    chosen = choose_connection(
        request(format="messages"),
        [anthropic],
        [
            offer(
                "anthropic",
                doors=(Door(format="messages", base_url="https://api.anthropic.com"),),
            )
        ],
    )
    assert chosen is not None
    assert chosen.provider_id == "anthropic"
    assert chosen.base_url == "https://api.anthropic.com"


def test_media_reads_and_writes_are_checked() -> None:
    conn = connection("openrouter", id=cid(1))
    off = offer("openrouter", reads=frozenset({"text"}), writes=frozenset({"text"}))

    cannot_read = only_exclusion(request(reads=frozenset({"image"})), conn, off)
    assert cannot_read.reason == "cannot_read_image"

    unknown_reads = only_exclusion(
        request(reads=frozenset({"image"})),
        conn,
        offer("openrouter", reads=None),
    )
    assert unknown_reads.reason == "cannot_read_image"

    cannot_write = only_exclusion(request(writes=frozenset({"image"})), conn, off)
    assert cannot_write.reason == "cannot_write_image"

    capable = offer(
        "openrouter",
        reads=frozenset({"text", "image"}),
        writes=frozenset({"text", "image"}),
    )
    chosen = choose_connection(
        request(reads=frozenset({"image"}), writes=frozenset({"image"})),
        [conn],
        [capable],
    )
    assert chosen is not None


def test_context_input_and_output_windows_are_checked() -> None:
    conn = connection("openrouter", id=cid(1))

    unknown_context = only_exclusion(
        request(input_tokens=10, output_tokens=10),
        conn,
        offer("openrouter", limits=Limits(context=None, output=100)),
    )
    assert unknown_context.reason == "context_window_unknown"

    too_long = only_exclusion(
        request(input_tokens=600, output_tokens=500),
        conn,
        offer("openrouter", limits=Limits(context=1_000, output=1_000)),
    )
    assert too_long.reason == "too_long_for_context"

    input_too_long = only_exclusion(
        request(input_tokens=101, output_tokens=10),
        conn,
        offer(
            "openrouter",
            limits=Limits(context=1_000, input=100, output=1_000),
        ),
    )
    assert input_too_long.reason == "input_too_long"

    unknown_output = only_exclusion(
        request(input_tokens=10, output_tokens=10),
        conn,
        offer("openrouter", limits=Limits(context=1_000, output=None)),
    )
    assert unknown_output.reason == "output_limit_unknown"

    output_too_long = only_exclusion(
        request(input_tokens=10, output_tokens=101),
        conn,
        offer("openrouter", limits=Limits(context=1_000, output=100)),
    )
    assert output_too_long.reason == "output_too_long"

    fits = choose_connection(
        request(input_tokens=600, output_tokens=400),
        [conn],
        [offer("openrouter", limits=Limits(context=1_000, output=1_000))],
    )
    assert fits is not None


def test_tools_and_structured_output_must_be_supported_and_known() -> None:
    conn = connection("openrouter", id=cid(1))

    assert (
        only_exclusion(
            request(tools=True),
            conn,
            offer("openrouter", can=Abilities(tools=False, structured_output=True)),
        ).reason
        == "no_tools"
    )
    assert (
        only_exclusion(
            request(tools=True),
            conn,
            offer("openrouter", can=Abilities(tools=None, structured_output=True)),
        ).reason
        == "tools_unknown"
    )
    assert (
        only_exclusion(
            request(structured_output=True),
            conn,
            offer("openrouter", can=Abilities(tools=True, structured_output=False)),
        ).reason
        == "no_structured_output"
    )
    assert (
        only_exclusion(
            request(structured_output=True),
            conn,
            offer("openrouter", can=Abilities(tools=True, structured_output=None)),
        ).reason
        == "structured_output_unknown"
    )
    chosen = choose_connection(
        request(tools=True, structured_output=True),
        [conn],
        [offer("openrouter", can=Abilities(tools=True, structured_output=True))],
    )
    assert chosen is not None


def test_privacy_rule_is_conservative_about_unknown_or_partial_answers() -> None:
    conn = connection("openrouter", id=cid(1))
    for privacy in (
        Privacy(trains_on_data="some", keeps_data="none"),
        Privacy(trains_on_data="all", keeps_data="none"),
        Privacy(trains_on_data="none", keeps_data="some"),
        Privacy(trains_on_data=None, keeps_data="none"),
        Privacy(trains_on_data="none", keeps_data=None),
        Privacy(trains_on_data=None, keeps_data=None),
    ):
        excluded = only_exclusion(
            request(no_training=True),
            conn,
            offer("openrouter", privacy=privacy),
        )
        assert excluded.reason == "privacy_rule"

    clean = offer(
        "openrouter",
        privacy=Privacy(trains_on_data="none", keeps_data="none"),
    )
    assert choose_connection(request(no_training=True), [conn], [clean]) is not None

    # Without the privacy rule, the same offer is allowed.
    stores = offer(
        "openrouter",
        privacy=Privacy(trains_on_data="all", keeps_data="all"),
    )
    assert choose_connection(request(no_training=False), [conn], [stores]) is not None


def test_cheapest_paid_by_use_uses_exact_decimal_long_prompt_and_ignores_conditions() -> None:
    first = connection("openrouter", id=cid(1), position=0, label="First")
    second = connection("opencode-zen", id=cid(2), position=1, label="Second")
    connections = [first, second]

    first_prices = (
        *price_lines("0.1", "0.2"),
        Price(
            what="input",
            usd=Decimal("0.5"),
            when=When(above_tokens=100_000),
        ),
        Price(
            what="output",
            usd=Decimal("1"),
            when=When(above_tokens=100_000),
        ),
        # These conditional lines are deliberately absurdly cheap and must be ignored.
        Price(what="input", usd=Decimal("0.000001"), when=When(batch=True)),
        Price(what="input", usd=Decimal("0.000001"), when=When(tier="fast")),
        Price(what="input", usd=Decimal("0.000001"), when=When(region="us")),
        Price(what="input", usd=Decimal("0.000001"), when=When(detail="hd")),
    )
    second_prices = (
        *price_lines("0.15", "0.25"),
        Price(what="input", usd=Decimal("0.4"), when=When(above_tokens=100_000)),
        Price(what="output", usd=Decimal("0.8"), when=When(above_tokens=100_000)),
    )
    big = Limits(context=2_000_000, input=2_000_000, output=16_000)
    offers = [
        offer("openrouter", prices=first_prices, limits=big),
        offer("opencode-zen", prices=second_prices, limits=big),
    ]

    short = request(input_tokens=10_000, output_tokens=1_000)
    short_price = price_for_request(offers[0], 10_000, 1_000, NOW)
    assert short_price == TokenPrice(Decimal("0.1"), Decimal("0.2"), Decimal("0.0012"))
    chosen = choose_connection(short, connections, offers)
    assert chosen is not None
    assert chosen.connection_id == first.id
    assert chosen.reason == "cheapest_paid_by_use"

    # Strictly above the threshold the long-prompt lines apply and reverse the order.
    long = request(input_tokens=200_000, output_tokens=1_000)
    long_first = price_for_request(offers[0], 200_000, 1_000, NOW)
    long_second = price_for_request(offers[1], 200_000, 1_000, NOW)
    assert long_first is not None and long_first.cost_usd == Decimal("0.101")
    assert long_second is not None and long_second.cost_usd == Decimal("0.0808")
    chosen = choose_connection(long, connections, offers)
    assert chosen is not None
    assert chosen.connection_id == second.id

    # OpenRouter's number is itself long enough; OpenCode Zen's means strictly longer.
    for offered, usd in ((offers[0], "0.5"), (offers[1], "0.15")):
        at_threshold = price_for_request(offered, 100_000, 0, NOW)
        assert at_threshold is not None
        assert at_threshold.input_usd_per_million == Decimal(usd)


def test_cheapest_paid_by_use_compares_tiny_decimal_differences_exactly() -> None:
    first = connection("openrouter", id=cid(1), position=0)
    second = connection("opencode-zen", id=cid(2), position=1)
    connections = [first, second]
    big = Limits(context=2_000_000, input=2_000_000, output=16_000)
    offers = [
        offer("openrouter", prices=price_lines("0.10000000000000001", "0.2"), limits=big),
        offer("opencode-zen", prices=price_lines("0.10000000000000002", "0.2"), limits=big),
    ]
    facts = request(input_tokens=1_000_000, output_tokens=0)
    exact = price_for_request(offers[0], 1_000_000, 0, NOW)
    assert exact is not None
    assert exact.cost_usd == Decimal("0.10000000000000001")
    chosen = choose_connection(facts, connections, offers)
    assert chosen is not None
    assert chosen.connection_id == first.id


def test_unknown_price_is_ranked_after_known_price_and_usable_only_as_fallback_or_named() -> None:
    unknown = connection("openrouter", id=cid(1), position=0, label="Unknown")
    known = connection("opencode-zen", id=cid(2), position=1, label="Known")
    connections = [unknown, known]
    offers = [
        offer("openrouter", prices=()),
        offer("opencode-zen", prices=price_lines("10", "20")),
    ]
    facts = request()

    chosen = choose_connection(facts, connections, offers)
    assert chosen is not None
    assert chosen.connection_id == known.id
    assert chosen.reason == "cheapest_paid_by_use"

    # Named with an unknown price still works.
    chosen = choose_connection(request(named_connection=unknown.id), connections, offers)
    assert chosen is not None
    assert chosen.connection_id == unknown.id
    assert chosen.reason == "named_connection"

    # With no known-price alternative, the unknown-price connection is the last resort.
    chosen = choose_connection(facts, [unknown], offers)
    assert chosen is not None
    assert chosen.connection_id == unknown.id
    assert chosen.reason == "cheapest_paid_by_use"
    assert "price that is unknown" in chosen.why

    # A price list with only a conditional line is unknown too.
    conditional_only = offer(
        "openrouter",
        prices=(
            Price(what="input", usd=Decimal("1"), when=When(batch=True)),
            Price(what="output", usd=Decimal("2"), when=When(batch=True)),
        ),
    )
    assert price_for_request(conditional_only, 1_000, 500, NOW) is None


def test_hourly_price_line_is_used_only_inside_its_utc_window() -> None:
    conn = connection("openrouter", id=cid(1))
    off = offer(
        "openrouter",
        prices=(
            *price_lines("1", "2"),
            Price(
                what="input",
                usd=Decimal("0.5"),
                when=When(hours=(Hours(start=9 * 60, end=17 * 60),)),
            ),
            Price(
                what="output",
                usd=Decimal("1"),
                when=When(hours=(Hours(start=9 * 60, end=17 * 60),)),
            ),
        ),
    )
    inside = price_for_request(off, 1_000, 500, datetime(2026, 12, 25, 12, 0, tzinfo=UTC))
    assert inside == TokenPrice(Decimal("0.5"), Decimal("1"), Decimal("0.001"))
    outside = price_for_request(off, 1_000, 500, datetime(2026, 12, 25, 20, 0, tzinfo=UTC))
    assert outside == TokenPrice(Decimal("1"), Decimal("2"), Decimal("0.002"))
    chosen = choose_connection(
        request(
            input_tokens=1_000,
            output_tokens=500,
            now=datetime(2026, 12, 25, 20, 0, tzinfo=UTC),
        ),
        [conn],
        [off],
    )
    assert chosen is not None


def test_ties_are_broken_by_connection_position_then_id() -> None:
    later_position = connection("openrouter", id=cid(1), position=1)
    first_position = connection("opencode-zen", id=cid(9), position=0)
    same_position_higher_id = connection("openai", id=cid(2), position=0)
    connections = [later_position, first_position, same_position_higher_id]
    offers = [
        offer("openrouter", prices=price_lines("1", "2")),
        offer("opencode-zen", prices=price_lines("1", "2")),
        offer("openai", prices=price_lines("1", "2")),
    ]
    chosen = choose_connection(request(), connections, offers)
    assert chosen is not None
    assert chosen.connection_id == same_position_higher_id.id  # position 0, cid(2) < cid(9)

    plans = {
        later_position.id: PlanState(remaining=Decimal("1"), renews_at=NOW),
        first_position.id: PlanState(remaining=Decimal("1"), renews_at=NOW),
        same_position_higher_id.id: PlanState(remaining=Decimal("1"), renews_at=NOW),
    }
    plan_connections = [
        connection("opencode-go", id=cid(1), position=1),
        connection("opencode-go", id=cid(9), position=0),
        connection("opencode-go", id=cid(2), position=0),
    ]
    chosen = choose_connection(request(), plan_connections, [offer("opencode-go")], plans)
    assert chosen is not None
    assert chosen.connection_id == plan_connections[2].id


def test_failover_is_only_same_model_before_bytes_and_when_certainly_unbilled() -> None:
    first = connection("openrouter", id=cid(1), position=0, label="First")
    second = connection("opencode-zen", id=cid(2), position=1, label="Second")
    connections = [first, second]
    offers = [
        offer("openrouter", prices=price_lines("1", "2")),
        offer("opencode-zen", prices=price_lines("3", "4")),
    ]
    facts = request()
    first_choice = choose_connection(facts, connections, offers)
    assert first_choice is not None
    assert first_choice.connection_id == first.id

    decision = failover_decision(
        facts,
        connections,
        offers,
        failed_connection=first.id,
        answer_bytes_arrived=False,
        certainly_unbilled=True,
    )
    assert decision.allowed is True
    assert decision.reason == "cheapest_paid_by_use"
    assert decision.choice is not None
    assert decision.choice.connection_id == second.id
    assert decision.choice.offer.id == MODEL

    blocked = failover_decision(
        facts,
        connections,
        offers,
        failed_connection=first.id,
        answer_bytes_arrived=True,
        certainly_unbilled=True,
    )
    assert blocked.allowed is False
    assert blocked.choice is None
    assert blocked.reason == "answer_bytes_arrived"

    blocked = failover_decision(
        facts,
        connections,
        offers,
        failed_connection=first.id,
        answer_bytes_arrived=False,
        certainly_unbilled=False,
    )
    assert blocked.allowed is False
    assert blocked.choice is None
    assert blocked.reason == "billing_uncertain"

    assert (
        failover_blocked_reason(answer_bytes_arrived=True, certainly_unbilled=False)
        == "answer_bytes_arrived"
    )
    assert (
        failover_blocked_reason(answer_bytes_arrived=False, certainly_unbilled=False)
        == "billing_uncertain"
    )
    assert failover_blocked_reason(answer_bytes_arrived=False, certainly_unbilled=True) is None

    assert (
        failover_connection(
            facts,
            connections,
            offers,
            failed_connection=first.id,
            answer_bytes_arrived=True,
            certainly_unbilled=True,
        )
        is None
    )

    no_other = failover_decision(
        facts,
        [first],
        offers,
        failed_connection=first.id,
        answer_bytes_arrived=False,
        certainly_unbilled=True,
    )
    assert no_other.allowed is False
    assert no_other.choice is None
    assert no_other.reason == "no_other_connection"


def test_failover_never_switches_model_and_works_from_a_used_up_plan() -> None:
    plan = connection("opencode-go", id=cid(1), position=0)
    paid = connection("openrouter", id=cid(2), position=1)
    connections = [plan, paid]
    same_model = [offer("opencode-go"), offer("openrouter")]
    mixed = [
        offer("opencode-go", model="maker/a"),
        offer("openrouter", model="maker/b"),
    ]
    facts = request()
    with pytest.raises(ValueError, match="one model"):
        choose_connection(facts, connections, mixed)
    with pytest.raises(ValueError, match="one model"):
        failover_connection(
            facts,
            connections,
            mixed,
            failed_connection=plan.id,
            answer_bytes_arrived=False,
            certainly_unbilled=True,
        )

    chosen = failover_connection(
        facts,
        connections,
        same_model,
        failed_connection=plan.id,
        answer_bytes_arrived=False,
        certainly_unbilled=True,
        plans={plan.id: PlanState(used_up=True)},
    )
    assert chosen is not None
    assert chosen.connection_id == paid.id
    assert chosen.offer.id == MODEL


def test_ongoing_conversation_stays_sticky_but_new_one_uses_renewed_plan() -> None:
    plan = connection("opencode-go", id=cid(1), position=0, label="Plan")
    paid = connection("openrouter", id=cid(2), position=1, label="Paid")
    connections = [plan, paid]
    offers = [offer("opencode-go"), offer("openrouter", prices=price_lines("1", "2"))]
    plans = {
        plan.id: PlanState(
            remaining=Decimal("5"),
            renews_at=datetime(2026, 12, 26, 0, 0, tzinfo=UTC),
        )
    }
    ongoing = request(conversation_connection=paid.id)
    chosen = choose_connection(ongoing, connections, offers, plans)
    assert chosen is not None
    assert chosen.connection_id == paid.id
    assert chosen.reason == "same_conversation"

    fresh = as_new_conversation(ongoing)
    assert fresh.conversation_connection is None
    chosen = choose_connection(fresh, connections, offers, plans)
    assert chosen is not None
    assert chosen.connection_id == plan.id
    assert chosen.reason == "plan_renews_soonest"


def test_no_selection_returns_none_with_a_clear_reason() -> None:
    empty = diagnose_connections(request(), [], [])
    assert empty.choice is None
    assert empty.excluded == ()
    assert empty.explain() == "No connection was given for this model."

    off = connection("openrouter", id=cid(1), enabled=False, label="Off")
    diagnosis = diagnose_connections(request(), [off], [offer("openrouter")])
    assert diagnosis.choice is None
    assert [(e.connection_id, e.reason) for e in diagnosis.excluded] == [(off.id, "disabled")]
    assert excluded_connections(request(), [off], [offer("openrouter")]) == diagnosis.excluded
    assert "disabled" in diagnosis.explain()
    assert "Off is turned off." in diagnosis.explain()

    missing = diagnose_connections(request(named_connection=cid(42)), [], [])
    assert missing.choice is None
    assert missing.excluded[0].reason == "named_connection_not_found"
    assert "named_connection_not_found" in missing.explain()

    no_offer = diagnose_connections(
        request(),
        [connection("openrouter", id=cid(3))],
        [offer("openai")],
    )
    assert no_offer.choice is None
    assert no_offer.excluded[0].reason == "no_offer"

    chosen: ConnectionChoice | None = choose_connection(request(), [], [])
    assert chosen is None


def test_input_facts_reject_impossible_values() -> None:
    with pytest.raises(ValueError, match="unknown request format"):
        RequestFacts(format="generate_content", now=NOW)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="not be negative"):
        request(input_tokens=-1)
    with pytest.raises(ValueError, match="not be negative"):
        price_for_request(offer("openrouter"), -1, 0, NOW)


def test_door_base_url_must_be_a_plain_https_url_on_the_providers_host_and_path() -> None:
    openrouter = connection("openrouter", id=cid(1))
    exact = BY_ID["openrouter"].base_url

    for bad in (
        "https://",
        "https:///",
        "https://user:secret@openrouter.ai/api/v1",
        f"{exact}?region=us",
        f"{exact}#fragment",
        "https://openrouter.ai/api",
        "https://openrouter.ai/api/v1/chat",
        "https://elsewhere.example/api/v1",
    ):
        excluded = only_exclusion(
            request(),
            openrouter,
            offer("openrouter", doors=(Door(format="chat_completions", base_url=bad),)),
        )
        assert excluded.reason == "door_base_url_mismatch"
        assert "does not point at" in excluded.why

    # A bare host matches only when that host belongs to a single provider.
    chosen = choose_connection(
        request(),
        [openrouter],
        [
            offer(
                "openrouter",
                doors=(Door(format="chat_completions", base_url="https://openrouter.ai"),),
            )
        ],
    )
    assert chosen is not None
    assert chosen.provider_id == "openrouter"

    go = connection("opencode-go", id=cid(2))
    shared_host = only_exclusion(
        request(),
        go,
        offer(
            "opencode-go",
            doors=(Door(format="chat_completions", base_url="https://opencode.ai"),),
        ),
    )
    assert shared_host.reason == "door_base_url_mismatch"


def test_overnight_hour_window_uses_the_day_it_started() -> None:
    conn = connection("openrouter", id=cid(1))
    off = offer(
        "openrouter",
        prices=(
            *price_lines("1", "2"),
            Price(
                what="input",
                usd=Decimal("0.5"),
                when=When(hours=(Hours(days=("mon",), start=22 * 60, end=2 * 60),)),
            ),
            Price(
                what="output",
                usd=Decimal("1"),
                when=When(hours=(Hours(days=("mon",), start=22 * 60, end=2 * 60),)),
            ),
        ),
    )
    # 2026-12-28 is a Monday; the window runs from Monday 22:00 to Tuesday 02:00.
    for at in (
        datetime(2026, 12, 28, 22, 0, tzinfo=UTC),
        datetime(2026, 12, 28, 23, 59, tzinfo=UTC),
        datetime(2026, 12, 29, 0, 0, tzinfo=UTC),
        datetime(2026, 12, 29, 1, 59, tzinfo=UTC),
    ):
        assert price_for_request(off, 1_000, 500, at) == TokenPrice(
            Decimal("0.5"), Decimal("1"), Decimal("0.001")
        )
    for at in (
        datetime(2026, 12, 28, 21, 59, tzinfo=UTC),
        datetime(2026, 12, 29, 2, 0, tzinfo=UTC),
        datetime(2026, 12, 29, 12, 0, tzinfo=UTC),
        datetime(2026, 12, 28, 1, 0, tzinfo=UTC),
    ):
        assert price_for_request(off, 1_000, 500, at) == TokenPrice(
            Decimal("1"), Decimal("2"), Decimal("0.002")
        )
    chosen = choose_connection(
        request(now=datetime(2026, 12, 29, 1, 0, tzinfo=UTC)),
        [conn],
        [off],
    )
    assert chosen is not None


def test_non_finite_plan_allowance_is_rejected() -> None:
    for value in (Decimal("NaN"), Decimal("Infinity"), Decimal("-Infinity")):
        with pytest.raises(ValueError, match="finite"):
            PlanState(remaining=value)


def test_connections_from_different_workspaces_are_rejected() -> None:
    one = connection("openrouter", id=cid(1), workspace="one")
    two = connection("opencode-zen", id=cid(2), workspace="two")
    offers = [offer("openrouter"), offer("opencode-zen")]
    with pytest.raises(ValueError, match="one workspace"):
        choose_connection(request(), [one, two], offers)


def test_named_ineligible_connection_never_falls_back_and_unknown_provider_is_excluded() -> None:
    named_off = connection("openrouter", id=cid(1), enabled=False, label="Named")
    plan = connection("opencode-go", id=cid(2), position=1, label="Plan")
    diagnosis = diagnose_connections(
        request(named_connection=named_off.id),
        [named_off, plan],
        [offer("openrouter"), offer("opencode-go")],
    )
    assert diagnosis.choice is None
    assert [(entry.connection_id, entry.reason) for entry in diagnosis.excluded] == [
        (named_off.id, "disabled")
    ]

    used_up_plan = connection("opencode-go", id=cid(4), label="Plan")
    paid = connection("openrouter", id=cid(5), position=1, label="Paid")
    diagnosis = diagnose_connections(
        request(named_connection=used_up_plan.id),
        [used_up_plan, paid],
        [offer("opencode-go"), offer("openrouter")],
        {used_up_plan.id: PlanState(used_up=True)},
    )
    assert diagnosis.choice is None
    assert [(entry.connection_id, entry.reason) for entry in diagnosis.excluded] == [
        (used_up_plan.id, "plan_used_up")
    ]

    diagnosis = diagnose_connections(
        request(named_connection=cid(99)),
        [plan],
        [offer("opencode-go")],
    )
    assert diagnosis.choice is None
    assert [(entry.connection_id, entry.reason) for entry in diagnosis.excluded] == [
        (cid(99), "named_connection_not_found")
    ]

    unknown = connection("mystery-provider", id=cid(3), label="Unknown")
    diagnosis = diagnose_connections(
        request(named_connection=unknown.id),
        [unknown],
        [offer("opencode-go")],
    )
    assert diagnosis.choice is None
    assert [(entry.connection_id, entry.reason) for entry in diagnosis.excluded] == [
        (unknown.id, "unknown_provider")
    ]


def _paid_and_plan() -> tuple[list[Connection], list[Offer], RequestFacts]:
    plan = connection("opencode-go", id=cid(1), position=0, label="Plan")
    paid = connection("openrouter", id=cid(2), position=1, label="Paid")
    offers = [offer("opencode-go"), offer("openrouter")]
    facts = replace(request(conversation_connection=paid.id), may_move_back=True)
    return [plan, paid], offers, facts


def test_a_paid_conversation_moves_back_to_a_plan_at_a_safe_point() -> None:
    connections, offers, facts = _paid_and_plan()
    chosen = choose_connection(facts, connections, offers)
    assert chosen is not None
    assert (chosen.connection_id, chosen.reason) == (cid(1), "back_to_plan")
    held = choose_connection(replace(facts, may_move_back=False), connections, offers)
    assert held is not None
    assert (held.connection_id, held.reason) == (cid(2), "same_conversation")


@pytest.mark.parametrize(
    "change",
    [
        {"plans": {cid(1): PlanState(used_up=True)}},
        {"facts": {"resting": frozenset({cid(1)})}},
        {"facts": {"input_tokens": 150_000}},
        {"facts": {"named_connection": cid(2)}},
    ],
)
def test_no_move_back_to_a_plan_that_cannot_serve_or_past_a_named_one(
    change: dict[str, Any],
) -> None:
    connections, offers, facts = _paid_and_plan()
    offers[1] = offer("openrouter", limits=Limits(context=900_000, input=800_000, output=16_000))
    facts = replace(facts, **change.get("facts", {}))
    chosen = choose_connection(facts, connections, offers, change.get("plans"))
    assert chosen is not None
    assert chosen.connection_id == cid(2)


def test_a_conversation_on_a_plan_stays_even_if_another_renews_sooner() -> None:
    first = connection("opencode-go", id=cid(1), position=0)
    other = connection("opencode-go", id=cid(3), position=1)
    facts = replace(request(conversation_connection=other.id), may_move_back=True)
    plans = {first.id: PlanState(renews_at=datetime(2026, 12, 26, tzinfo=UTC))}
    chosen = choose_connection(facts, [first, other], [offer("opencode-go")], plans)
    assert chosen is not None
    assert (chosen.connection_id, chosen.reason) == (other.id, "same_conversation")
