"""Connection policy targets, prefer tiers, only allowlists and failover filtering."""

import uuid
from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, cast

import pytest

from heimdall_api.access import Key
from heimdall_api.choosing import (
    PlanState,
    RequestFacts,
    choose_connection,
    diagnose_connections,
    failover_connection,
)
from heimdall_api.connection_policy import (
    PROVIDER_GROUPS,
    ConnectionPolicy,
    ConnectionTarget,
    ConnectionTargetError,
    expand_targets,
    parse_targets,
    public_provider_groups,
    read_targets,
    validate_workspace_policy,
)
from heimdall_api.connection_service import CONNECTION_NOT_ALLOWED
from heimdall_api.errors import ApiError
from heimdall_api.preferences import Preferences, connection_policy_for

from .test_choosing_connections import cid, connection, offer, price_lines, request
from .test_connection_serving import (
    SECRET_ONE,
    SECRET_TWO,
    FakeConnectionStore,
    FakeOfferStore,
    asking,
    make_service,
)


def policy(
    mode: str = "any",
    targets: tuple[dict[str, str], ...] = (),
    key_targets: tuple[dict[str, str], ...] = (),
) -> ConnectionPolicy:
    return ConnectionPolicy(
        mode=mode,  # type: ignore[arg-type]
        targets=parse_targets(list(targets)) if targets else (),
        key_targets=parse_targets(list(key_targets)) if key_targets else (),
    )


def with_policy(facts: RequestFacts, found: ConnectionPolicy) -> RequestFacts:
    return replace(facts, connection_policy=found)


def test_opencode_group_is_static_and_exposed() -> None:
    group = PROVIDER_GROUPS["opencode"]
    assert group.providers == ("opencode-go", "opencode-zen")
    shown = public_provider_groups()
    assert shown == [
        {
            "id": "opencode",
            "name": "OpenCode",
            "description": "OpenCode Go and OpenCode Zen",
            "providers": ["opencode-go", "opencode-zen"],
        }
    ]


def test_targets_validate_known_providers_and_groups_and_dedupe_in_order() -> None:
    parsed = parse_targets(
        [
            {"kind": "provider_group", "id": "opencode"},
            {"kind": "provider", "id": "openai"},
            {"kind": "provider", "id": "openai"},
        ]
    )
    assert parsed == (
        ConnectionTarget("provider_group", "opencode"),
        ConnectionTarget("provider", "openai"),
    )
    assert expand_targets(parsed) == ("opencode-go", "opencode-zen", "openai")
    for bad in (
        [{"kind": "provider", "id": "no-such"}],
        [{"kind": "provider_group", "id": "no-such"}],
        [{"kind": "provider", "id": "opencode"}],
        [{"kind": "maker", "id": "anthropic"}],
        [{"kind": "provider", "id": str(uuid.uuid4())}],
        [{"kind": "provider", "id": "openai", "extra": 1}],
        "openai",
    ):
        with pytest.raises(ConnectionTargetError):
            parse_targets(bad)


def test_workspace_policy_modes_validate_targets() -> None:
    assert validate_workspace_policy("any", []) == ("any", ())
    assert (
        validate_workspace_policy("prefer", [{"kind": "provider", "id": "openai"}])[0] == "prefer"
    )
    assert (
        validate_workspace_policy("only", [{"kind": "provider_group", "id": "opencode"}])[0]
        == "only"
    )
    for mode, targets in (
        ("any", [{"kind": "provider", "id": "openai"}]),
        ("prefer", []),
        ("only", []),
        ("other", []),
    ):
        with pytest.raises(ConnectionTargetError):
            validate_workspace_policy(mode, targets)


def test_policy_allows_and_ranks_groups_and_key_intersection() -> None:
    any_policy = policy()
    assert any_policy.allowed_providers is None
    assert any_policy.preferred == {}

    only = policy("only", ({"kind": "provider_group", "id": "opencode"},))
    assert only.allowed_providers == frozenset({"opencode-go", "opencode-zen"})

    prefer = policy(
        "prefer",
        (
            {"kind": "provider", "id": "openai"},
            {"kind": "provider_group", "id": "opencode"},
        ),
    )
    assert prefer.allowed_providers is None
    assert prefer.preferred["openai"][0] == 1
    assert prefer.preferred["opencode-go"][0] == 2
    assert prefer.match("openai").effect == "preferred"
    assert prefer.match("opencode-zen").rank == 2
    assert prefer.match("anthropic").effect == "fallback"

    narrowed = ConnectionPolicy(
        "any",
        (),
        (ConnectionTarget("provider", "opencode-zen"),),
    )
    assert narrowed.allowed_providers == frozenset({"opencode-zen"})
    assert narrowed.match("opencode-zen").effect == "only"

    assert policy(
        "only",
        ({"kind": "provider", "id": "openai"},),
        ({"kind": "provider", "id": "openai"},),
    ).allowed_providers == frozenset({"openai"})


def test_prefer_ranks_choose_best_eligible_tier_then_sticky_plan_cheapest() -> None:
    openai = connection("openai", id=cid(1), position=0)
    go = connection("opencode-go", id=cid(2), position=1)
    zen = connection("opencode-zen", id=cid(3), position=2)
    connections = [openai, go, zen]
    offers = [
        offer("openai", prices=price_lines("1", "2")),
        offer("opencode-go"),
        offer("opencode-zen", prices=price_lines("5", "6")),
    ]
    prefer = policy(
        "prefer",
        (
            {"kind": "provider_group", "id": "opencode"},
            {"kind": "provider", "id": "openai"},
        ),
    )
    facts = with_policy(request(), prefer)
    plans = {
        go.id: PlanState(remaining=Decimal("10"), renews_at=datetime(2026, 12, 30, tzinfo=UTC))
    }
    chosen = choose_connection(facts, connections, offers, plans)
    assert chosen is not None
    assert (chosen.connection_id, chosen.reason) == (go.id, "plan_renews_soonest")
    assert (chosen.policy_effect, chosen.policy_rank) == ("preferred", 1)
    assert chosen.policy_target == {"kind": "provider_group", "id": "opencode"}

    # Sticky stays inside the winning preferred tier.
    sticky_in_tier = with_policy(
        request(conversation_connection=zen.id),
        prefer,
    )
    chosen = choose_connection(
        sticky_in_tier, connections, offers, {go.id: PlanState(used_up=True)}
    )
    assert chosen is not None and chosen.connection_id == zen.id
    assert chosen.reason == "same_conversation"
    assert chosen.policy_effect == "preferred"

    # A sticky connection outside the preferred tier does not beat the preferred tier.
    sticky_out = with_policy(request(conversation_connection=openai.id), prefer)
    chosen = choose_connection(sticky_out, connections, offers, plans)
    assert chosen is not None and chosen.connection_id == go.id

    # If the first rank is ineligible, the next preferred rank wins.
    go_off = connection("opencode-go", id=cid(2), enabled=False)
    zen_off = replace(zen, enabled=False)
    chosen = choose_connection(facts, [go_off, zen_off, openai], offers, plans)
    assert chosen is not None and chosen.connection_id == openai.id
    assert (chosen.policy_effect, chosen.policy_rank) == ("preferred", 2)

    # If no preferred connection is eligible, the unpreferred fallback tier is used.
    prefer_only_group = policy("prefer", ({"kind": "provider_group", "id": "opencode"},))
    fallback_facts = with_policy(request(), prefer_only_group)
    chosen = choose_connection(fallback_facts, [go_off, zen_off, openai], offers, plans)
    assert chosen is not None and chosen.connection_id == openai.id
    assert (chosen.policy_effect, chosen.policy_rank) == ("fallback", None)

    openai_off = replace(openai, enabled=False)
    chosen = choose_connection(facts, [go_off, zen_off, openai_off], offers, plans)
    assert chosen is None


def test_explicit_header_outside_prefer_tier_wins_and_records_effect() -> None:
    openai = connection("openai", id=cid(1), position=0)
    go = connection("opencode-go", id=cid(2), position=1)
    offers = [offer("openai"), offer("opencode-go")]
    prefer = policy("prefer", ({"kind": "provider", "id": "opencode-go"},))
    facts = with_policy(request(named_connection=openai.id), prefer)
    chosen = choose_connection(facts, [openai, go], offers)
    assert chosen is not None
    assert (chosen.connection_id, chosen.reason) == (openai.id, "named_connection")
    assert chosen.policy_effect == "named"
    assert chosen.policy_rank is None and chosen.policy_target is None


def test_only_policy_is_a_hard_allowlist_and_never_falls_back_from_named_policy_refusal() -> None:
    openai = connection("openai", id=cid(1), position=0)
    zen = connection("opencode-zen", id=cid(2), position=1)
    offers = [offer("openai"), offer("opencode-zen")]
    only = policy("only", ({"kind": "provider", "id": "opencode-zen"},))
    diagnosis = diagnose_connections(with_policy(request(), only), [openai, zen], offers)
    assert diagnosis.choice is not None and diagnosis.choice.connection_id == zen.id
    assert diagnosis.choice.policy_effect == "only"
    assert diagnosis.choice.policy_target == {"kind": "provider", "id": "opencode-zen"}
    assert [(item.connection_id, item.reason) for item in diagnosis.excluded] == [
        (openai.id, "connection_policy")
    ]

    blocked_named = diagnose_connections(
        with_policy(request(named_connection=openai.id), only), [openai, zen], offers
    )
    assert blocked_named.choice is None
    assert any(item.reason == "connection_policy" for item in blocked_named.excluded)


def test_key_targets_narrow_at_runtime_and_never_widen() -> None:
    chosen = Preferences(
        connection_mode="only",
        connection_targets=(ConnectionTarget("provider_group", "opencode"),),
    )
    key = Key(
        uuid.uuid4(),
        "w",
        connection_targets=(ConnectionTarget("provider", "opencode-zen"),),
    )
    effective = connection_policy_for(chosen, key)
    assert effective.allowed_providers == frozenset({"opencode-zen"})
    disjoint = Key(
        uuid.uuid4(),
        "w",
        connection_targets=(ConnectionTarget("provider", "openai"),),
    )
    with pytest.raises(ApiError) as refused:
        connection_policy_for(chosen, disjoint)
    assert (refused.value.status, refused.value.code) == (403, "KEY_HAS_NO_CONNECTION")


def test_malformed_stored_targets_fail_closed_instead_of_widening() -> None:
    assert read_targets(None) == ()
    assert read_targets("") == ()
    assert read_targets([]) == ()
    assert read_targets("[]") == ()
    for bad in (
        "{not valid",
        '{"kind": "provider"}',
        '[{"kind": "maker", "id": "anthropic"}]',
        '"openai"',
        "null",
    ):
        with pytest.raises(ConnectionTargetError):
            read_targets(bad)

    chosen = Preferences(
        connection_mode="only",
        connection_targets=(ConnectionTarget("provider", "opencode-zen"),),
    )
    malformed_key = Key(
        uuid.uuid4(),
        "w",
        connection_targets=cast(Any, ("{not valid",)),
    )
    with pytest.raises(ApiError) as refused:
        connection_policy_for(chosen, malformed_key)
    assert (refused.value.status, refused.value.code) == (403, "KEY_HAS_NO_CONNECTION")


def test_auto_switch_off_stays_hard_under_policy_and_named_allowed_overrides() -> None:
    paid = connection("openai", id=cid(1), auto_switch=False, workspace="ws")
    offers = [offer("openai")]
    only = policy("only", ({"kind": "provider", "id": "openai"},))
    automatic = diagnose_connections(with_policy(request(), only), [paid], offers)
    assert automatic.choice is None
    assert automatic.excluded[0].reason == "auto_switch_off"
    named = choose_connection(with_policy(request(named_connection=paid.id), only), [paid], offers)
    assert named is not None
    assert (named.connection_id, named.reason) == (paid.id, "named_connection")


def test_failover_stays_within_the_connection_policy() -> None:
    openai = connection("openai", id=cid(1), position=0)
    go = connection("opencode-go", id=cid(2), position=1)
    zen = connection("opencode-zen", id=cid(3), position=2)
    connections = [openai, go, zen]
    offers = [offer("openai"), offer("opencode-go"), offer("opencode-zen")]
    only = policy(
        "only",
        (
            {"kind": "provider", "id": "openai"},
            {"kind": "provider_group", "id": "opencode"},
        ),
    )
    # An allowlist that removes opencode-go, leaving openai and opencode-zen.
    only = ConnectionPolicy(
        "only",
        (
            ConnectionTarget("provider", "openai"),
            ConnectionTarget("provider", "opencode-zen"),
        ),
    )
    facts = with_policy(request(), only)
    chosen = choose_connection(facts, connections, offers)
    assert chosen is not None and chosen.connection_id == openai.id
    next_choice = failover_connection(
        facts,
        connections,
        offers,
        failed_connection=openai.id,
        answer_bytes_arrived=False,
        certainly_unbilled=True,
    )
    assert next_choice is not None and next_choice.connection_id == zen.id
    assert next_choice.provider_id == "opencode-zen"

    # Key connection targets also filter same-model failover.
    key_policy = policy(
        "any",
        (),
        (
            {"kind": "provider", "id": "openai"},
            {"kind": "provider", "id": "opencode-zen"},
        ),
    )
    key_facts = with_policy(request(), key_policy)
    key_next = failover_connection(
        key_facts,
        connections,
        offers,
        failed_connection=openai.id,
        answer_bytes_arrived=False,
        certainly_unbilled=True,
    )
    assert key_next is not None and key_next.connection_id == zen.id


async def test_named_connection_outside_policy_is_403_not_silent_fallback() -> None:
    openai = connection("openai", id=cid(1), position=0, workspace="ws")
    zen = connection("opencode-zen", id=cid(2), position=1, workspace="ws")
    connections = FakeConnectionStore([openai, zen], {cid(1): SECRET_ONE, cid(2): SECRET_TWO})
    offers = FakeOfferStore({"openai": [offer("openai")], "opencode-zen": [offer("opencode-zen")]})
    service = make_service(connections, offers)
    only_zen = policy("only", ({"kind": "provider", "id": "opencode-zen"},))
    with pytest.raises(ApiError) as refused:
        await service.resolve(
            "ws",
            model="maker/model",
            format_name="chat",
            ask=asking(),
            named_connection=openai.id,
            connection_policy=only_zen,
        )
    assert (refused.value.status, refused.value.code) == (403, CONNECTION_NOT_ALLOWED)
    assert "openai" not in refused.value.message.lower()
    assert str(openai.id) not in refused.value.message
    assert connections.decrypted == []

    # A key narrowing has the same no-fallback rule.
    with pytest.raises(ApiError) as key_refused:
        await service.resolve(
            "ws",
            model="maker/model",
            format_name="chat",
            ask=asking(),
            named_connection=openai.id,
            connection_policy=policy("any", (), ({"kind": "provider", "id": "opencode-zen"},)),
        )
    assert (key_refused.value.status, key_refused.value.code) == (403, CONNECTION_NOT_ALLOWED)
    assert key_refused.value.message == refused.value.message
    assert connections.decrypted == []

    # An unknown or foreign id gets the very same generic refusal, leaking nothing.
    with pytest.raises(ApiError) as unknown:
        await service.resolve(
            "ws",
            model="maker/model",
            format_name="chat",
            ask=asking(),
            named_connection=cid(999),
        )
    assert (unknown.value.status, unknown.value.code) == (403, CONNECTION_NOT_ALLOWED)
    assert unknown.value.message == refused.value.message
