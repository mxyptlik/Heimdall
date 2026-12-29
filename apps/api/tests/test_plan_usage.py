"""Plan usage, limit classification, renewal availability and storage."""

import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import httpx
import pytest

from heimdall_api import db
from heimdall_api.errors import ApiError
from heimdall_api.plan_routes import record_call_refusal, show_plan_snapshot
from heimdall_api.plan_usage import (
    BACKOFF_CAP,
    BACKOFF_START,
    OPENCODE_GO_USAGE_URL,
    OPENROUTER_CREDITS_URL,
    BackoffSchedule,
    PlanSnapshot,
    PlanState,
    PlanUsageStore,
    PlanWindow,
    ServingUsage,
    availability_at,
    backoff_at,
    backoff_delay,
    classify_anthropic,
    classify_error,
    classify_openai,
    classify_opencode,
    classify_openrouter,
    effective_at,
    fetch_opencode_go_usage,
    fetch_openrouter_credits,
    is_available_at,
    next_check_at,
    parse_opencode_go_usage,
    parse_opencode_serving_usage,
    parse_openrouter_credits,
    proves_used_up,
    refusal_proves_used_up,
    unknown_snapshot,
)
from heimdall_api.refresh import FetchError

from .conftest import new_database

NOW = datetime(2026, 12, 25, 12, 0, tzinfo=UTC)
CONNECTION = uuid.UUID("11111111-1111-1111-1111-111111111111")

OPENCODE_USAGE = {
    "usage": {
        "rolling": {"status": "ok", "percent": 30, "resetsAt": "2026-11-21T15:00:00.000Z"},
        "weekly": {
            "status": "rate-limited",
            "percent": 100,
            "resetsAt": "2026-11-23T00:00:00.000Z",
        },
        "monthly": {"status": "ok", "percent": 50, "resetsAt": "2026-12-01T00:00:00.000Z"},
    }
}


def test_opencode_go_usage_matches_the_documented_reply() -> None:
    snapshot = parse_opencode_go_usage(OPENCODE_USAGE, connection_id=CONNECTION, observed_at=NOW)
    assert snapshot.connection_id == CONNECTION
    assert snapshot.provider == "opencode-go"
    assert snapshot.source == "opencode-go-usage"
    assert snapshot.limit_reached is True
    assert snapshot.state is PlanState.EXHAUSTED
    assert snapshot.renews_at == datetime(2026, 11, 23, 0, 0, tzinfo=UTC)
    assert snapshot.next_check_at == snapshot.renews_at
    assert [w.name for w in snapshot.windows] == ["5_hours", "weekly", "monthly"]
    assert [w.key for w in snapshot.windows] == ["rolling", "weekly", "monthly"]
    rolling, weekly, monthly = snapshot.windows
    assert (rolling.used, rolling.remaining, rolling.limit, rolling.unit) == (
        Decimal(30),
        Decimal(70),
        Decimal(100),
        "percent",
    )
    assert rolling.status == "ok"
    assert rolling.renews_at == datetime(2026, 11, 21, 15, 0, tzinfo=UTC)
    assert (weekly.used, weekly.remaining) == (Decimal(100), Decimal(0))
    assert weekly.status == "rate-limited"
    assert (monthly.used, monthly.remaining) == (Decimal(50), Decimal(50))
    assert monthly.renews_at == datetime(2026, 12, 1, 0, 0, tzinfo=UTC)


def test_opencode_go_without_reset_time_is_unknown_not_invented() -> None:
    payload = {
        "usage": {
            "rolling": {"status": "rate-limited", "percent": 100},
            "weekly": {"status": "ok", "percent": 0, "resetsAt": "not-a-time"},
        }
    }
    snapshot = parse_opencode_go_usage(payload, connection_id=CONNECTION, observed_at=NOW)
    assert snapshot.limit_reached is True
    assert snapshot.state is PlanState.UNKNOWN
    assert snapshot.renews_at is None
    assert snapshot.next_check_at == NOW + BACKOFF_START
    assert snapshot.windows[0].renews_at is None
    assert snapshot.windows[1].renews_at is None


def test_opencode_go_bad_percent_is_not_turned_into_usage() -> None:
    payload = {"usage": {"rolling": {"status": "ok", "percent": "lots"}}}
    snapshot = parse_opencode_go_usage(payload)
    [window] = snapshot.windows
    assert (window.used, window.remaining, window.limit) == (None, None, Decimal(100))
    assert snapshot.limit_reached is False
    assert snapshot.state is PlanState.OK


def test_opencode_serving_usage_reads_allowance_list_cost_and_billing_source() -> None:
    payload = {
        "usage": {
            "prompt_tokens": 1200,
            "completion_tokens": 300,
            "cost": 0,
            "opencode": {
                "billing_source": "go",
                "list_cost": 0.00412,
                "allowance": 0.00123,
                "tokens": {"input": 1200, "output": 300},
            },
        }
    }
    found = parse_opencode_serving_usage(payload)
    assert found == ServingUsage(
        allowance=Decimal("0.00123"),
        list_cost=Decimal("0.00412"),
        billing_source="go",
        cost=Decimal("0"),
    )
    assert parse_opencode_serving_usage({}) == ServingUsage()


def test_openrouter_credits_are_exact_decimal_money() -> None:
    raw = b'{"data":{"total_credits":100.50,"total_usage":25.75}}'
    snapshot = parse_openrouter_credits(raw, connection_id=CONNECTION, observed_at=NOW)
    assert snapshot.provider == "openrouter"
    assert snapshot.source == "openrouter-credits"
    assert snapshot.renews_at is None
    assert snapshot.limit_reached is False
    assert snapshot.state is PlanState.OK
    [window] = snapshot.windows
    assert window.name == "credits"
    assert window.unit == "usd"
    assert window.limit == Decimal("100.50")
    assert window.used == Decimal("25.75")
    assert window.remaining == Decimal("74.75")
    assert window.renews_at is None
    assert snapshot.remaining == Decimal("74.75")
    assert snapshot.renews_at is None


def test_openrouter_credits_exhausted_keeps_renewal_unknown() -> None:
    snapshot = parse_openrouter_credits(
        {
            "data": {
                "total_credits": Decimal("10.00"),
                "total_usage": Decimal("11.25"),
                "grant_credits": Decimal("250"),
                "grant_usage": Decimal("102.43"),
            }
        }
    )
    assert snapshot.limit_reached is True
    assert snapshot.state is PlanState.EXHAUSTED
    assert snapshot.remaining == Decimal("-1.25")
    assert snapshot.renews_at is None
    assert snapshot.windows[0].renews_at is None


def test_openrouter_credits_grant_fields_do_not_replace_the_documented_remaining() -> None:
    snapshot = parse_openrouter_credits(
        {
            "data": {
                "total_credits": Decimal("100"),
                "total_usage": Decimal("10"),
                "grant_credits": Decimal("250"),
                "grant_usage": Decimal("102.43"),
            }
        }
    )
    assert snapshot.remaining == Decimal("90")


def test_openrouter_credits_reject_a_missing_data_object() -> None:
    with pytest.raises(ValueError, match="data"):
        parse_openrouter_credits({"error": {"code": 401}})
    with pytest.raises(ValueError, match="total_credits"):
        parse_openrouter_credits({"data": {"total_credits": 1}})


async def test_fetch_helpers_use_documented_urls_and_bearer_keys() -> None:
    seen: list[tuple[str, str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(
            (
                str(request.url),
                request.headers.get("authorization", ""),
                request.headers.get("user-agent", ""),
            )
        )
        if str(request.url) == OPENCODE_GO_USAGE_URL:
            return httpx.Response(200, json=OPENCODE_USAGE)
        if str(request.url) == OPENROUTER_CREDITS_URL:
            return httpx.Response(
                200,
                content=b'{"data":{"total_credits":100.50,"total_usage":25.75}}',
                headers={"content-type": "application/json"},
            )
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as client:
        go = await fetch_opencode_go_usage(client, "sk-go-secret", connection_id=CONNECTION, at=NOW)
        credits = await fetch_openrouter_credits(
            client, "sk-router-secret", connection_id=CONNECTION, at=NOW
        )
    assert seen == [
        (OPENCODE_GO_USAGE_URL, "Bearer sk-go-secret", "heimdall"),
        (OPENROUTER_CREDITS_URL, "Bearer sk-router-secret", "heimdall"),
    ]
    assert go.windows[1].status == "rate-limited"
    assert credits.remaining == Decimal("74.75")
    assert go.observed_at == NOW


async def test_fetch_helper_refuses_http_non_200_and_cross_host_redirect() -> None:
    secret = "sk-never-print-this-key"

    def unauthorized(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": {"message": "bad key"}})

    def redirect(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"location": "https://elsewhere.test/usage"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(unauthorized)) as client:
        with pytest.raises(FetchError) as bad_key:
            await fetch_opencode_go_usage(client, secret)
        assert secret not in str(bad_key.value)
        with pytest.raises(FetchError, match="https"):
            await fetch_opencode_go_usage(client, secret, url="http://opencode.ai/usage")

    async with httpx.AsyncClient(transport=httpx.MockTransport(redirect)) as client:
        with pytest.raises(FetchError, match="another host"):
            await fetch_opencode_go_usage(client, secret)
    with pytest.raises(ValueError, match="API key"):
        async with httpx.AsyncClient(transport=httpx.MockTransport(unauthorized)) as client:
            await fetch_openrouter_credits(client, "   ")


def test_backoff_doubles_from_15m_and_caps_at_8h() -> None:
    assert BACKOFF_START == timedelta(minutes=15)
    assert BACKOFF_CAP == timedelta(hours=8)
    expected = [
        timedelta(minutes=15),
        timedelta(minutes=30),
        timedelta(hours=1),
        timedelta(hours=2),
        timedelta(hours=4),
        timedelta(hours=8),
    ]
    assert [backoff_delay(step) for step in range(6)] == expected
    assert backoff_delay(6) == BACKOFF_CAP
    assert backoff_delay(20) == BACKOFF_CAP
    assert backoff_delay(-5) == BACKOFF_START
    schedule = backoff_at(NOW, 4)
    assert schedule.state is PlanState.UNKNOWN
    assert schedule.state.value == "unknown"
    assert schedule.attempt == 4
    assert schedule.delay == timedelta(hours=4)
    assert schedule.next_check_at == NOW + timedelta(hours=4)
    assert next_check_at(NOW, 4) == schedule.next_check_at
    assert next_check_at(NOW, 100) == NOW + BACKOFF_CAP
    with pytest.raises(ValueError):
        backoff_delay(0, start=timedelta(0))
    with pytest.raises(ValueError):
        backoff_delay(0, cap=timedelta(seconds=-1))
    with pytest.raises(ValueError):
        backoff_delay(0, factor=0)


def test_backoff_schedule_is_configurable() -> None:
    custom = BackoffSchedule(
        start=timedelta(seconds=1),
        factor=3,
        cap=timedelta(seconds=10),
    )
    assert [custom.delay(step) for step in range(5)] == [
        timedelta(seconds=1),
        timedelta(seconds=3),
        timedelta(seconds=9),
        timedelta(seconds=10),
        timedelta(seconds=10),
    ]
    assert custom.next_check_at(NOW, 2) == NOW + timedelta(seconds=9)
    assert backoff_delay(
        2, start=timedelta(seconds=2), factor=4, cap=timedelta(seconds=20)
    ) == timedelta(seconds=20)
    observation = classify_openai(
        429,
        {},
        {"error": {"type": "rate_limit_error"}},
        now=NOW,
        attempt=2,
        start=timedelta(seconds=2),
        factor=3,
        cap=timedelta(seconds=10),
    )
    assert observation.next_check_at == NOW + timedelta(seconds=10)
    assert observation.renews_at is None
    parsed = parse_opencode_go_usage(
        {"usage": {"rolling": {"status": "rate-limited", "percent": 100}}},
        connection_id=CONNECTION,
        observed_at=NOW,
        start=timedelta(seconds=2),
        factor=3,
        cap=timedelta(seconds=10),
    )
    assert parsed.next_check_at == NOW + timedelta(seconds=2)


def test_unknown_snapshot_returns_next_check_and_unknown_state() -> None:
    snapshot = unknown_snapshot(NOW, 2, connection_id=CONNECTION, provider="openai")
    assert snapshot.state is PlanState.UNKNOWN
    assert snapshot.limit_reached is True
    assert snapshot.renews_at is None
    assert snapshot.next_check_at == NOW + timedelta(hours=1)
    before = availability_at(snapshot, NOW + timedelta(hours=1) - timedelta(seconds=1))
    assert (before.state, before.available) == (PlanState.UNKNOWN, False)
    due = availability_at(snapshot, NOW + timedelta(hours=1))
    assert (due.state, due.available) == (PlanState.UNKNOWN, True)


def test_classify_openai_extracts_retry_after_and_never_guesses_quota_reset() -> None:
    rate_limited = classify_openai(
        429,
        {"retry-after": "7"},
        {
            "error": {
                "message": "Rate limit reached for requests",
                "type": "rate_limit_error",
                "code": "rate_limit_exceeded",
            }
        },
        now=NOW,
    )
    assert rate_limited is not None
    assert rate_limited.limit_reached is True
    assert rate_limited.retry_after == timedelta(seconds=7)
    assert rate_limited.renews_at is None
    assert rate_limited.next_check_at == NOW + timedelta(seconds=7)
    assert rate_limited.state is PlanState.LIMITED
    assert rate_limited.kind == "rate_limit"

    millis = classify_openai(
        429, {"Retry-After-Ms": "1500"}, {"error": {"type": "rate_limit_error"}}, now=NOW
    )
    assert millis.renews_at is None
    assert millis.next_check_at == NOW + timedelta(milliseconds=1500)

    explicit = classify_openai(
        429,
        {"Retry-After": "7", "x-ratelimit-reset": "2026-12-25T12:10:00Z"},
        {"error": {"type": "rate_limit_error"}},
        now=NOW,
    )
    assert explicit.renews_at == datetime(2026, 12, 25, 12, 10, tzinfo=UTC)
    assert explicit.next_check_at == explicit.renews_at

    quota = classify_openai(
        429,
        {"Retry-After": "60"},
        {
            "error": {
                "message": "You exceeded your current quota",
                "type": "insufficient_quota",
                "code": "insufficient_quota",
            }
        },
        now=NOW,
    )
    assert quota.limit_reached is True
    assert quota.kind == "quota"
    assert quota.renews_at is None
    assert quota.state is PlanState.UNKNOWN
    assert quota.next_check_at == NOW + BACKOFF_START

    chatgpt = classify_error(
        "chatgpt",
        429,
        None,
        {"error": {"type": "usage_limit_reached", "message": "Usage limit reached"}},
        now=NOW,
        attempt=1,
    )
    assert chatgpt.limit_reached is True
    assert chatgpt.renews_at is None
    assert chatgpt.state is PlanState.UNKNOWN
    assert chatgpt.next_check_at == NOW + timedelta(minutes=30)

    no_header = classify_openai(429, {}, {"error": {"type": "rate_limit_error"}}, now=NOW)
    assert no_header.limit_reached is True
    assert no_header.renews_at is None
    assert no_header.state is PlanState.LIMITED
    assert no_header.next_check_at == NOW + BACKOFF_START

    invalid = classify_openai(
        400,
        {},
        {"error": {"type": "invalid_request_error", "message": "Invalid parameter"}},
        now=NOW,
    )
    assert invalid.limit_reached is False
    assert invalid.state is PlanState.OK
    assert invalid.renews_at is None


def test_classify_anthropic_extracts_retry_after_and_keeps_spend_cap_unknown() -> None:
    rate_limited = classify_anthropic(
        429,
        {"Retry-After": "30"},
        {
            "type": "error",
            "error": {"type": "rate_limit_error", "message": "Rate limit exceeded"},
            "request_id": "req_1",
        },
        now=NOW,
    )
    assert rate_limited.limit_reached is True
    assert rate_limited.retry_after == timedelta(seconds=30)
    assert rate_limited.renews_at is None
    assert rate_limited.next_check_at == NOW + timedelta(seconds=30)
    assert rate_limited.state is PlanState.LIMITED
    assert rate_limited.kind == "rate_limit"

    spend_cap = classify_anthropic(
        429,
        {},
        {
            "type": "error",
            "error": {
                "type": "rate_limit_error",
                "message": "You have reached your API usage limits",
                "details": {"error_code": "enforced_spend_limit_reached"},
            },
        },
        now=NOW,
    )
    assert spend_cap.limit_reached is True
    assert spend_cap.kind == "spend_limit"
    assert spend_cap.renews_at is None
    assert spend_cap.state is PlanState.UNKNOWN
    assert spend_cap.next_check_at == NOW + BACKOFF_START

    spend_cap_400 = classify_anthropic(
        400,
        {},
        {
            "type": "error",
            "error": {
                "type": "invalid_request_error",
                "message": (
                    "You have reached your specified API usage limits. "
                    "You will regain access on 2026-09-01 at 00:00 UTC."
                ),
            },
        },
        now=NOW,
    )
    assert spend_cap_400.limit_reached is True
    assert spend_cap_400.renews_at is None
    assert spend_cap_400.state is PlanState.UNKNOWN

    reset_header = classify_anthropic(
        429,
        {"anthropic-ratelimit-tokens-reset": "2026-12-25T12:05:00Z"},
        {"type": "error", "error": {"type": "rate_limit_error"}},
        now=NOW,
    )
    assert reset_header.renews_at == datetime(2026, 12, 25, 12, 5, tzinfo=UTC)

    billing = classify_anthropic(
        402, {}, {"type": "error", "error": {"type": "billing_error"}}, now=NOW
    )
    assert billing.limit_reached is True
    assert billing.kind == "credits"
    assert billing.renews_at is None


def test_classify_opencode_limit_errors() -> None:
    rate_limited = classify_opencode(
        429,
        {"retry-after": "12"},
        {"type": "error", "error": {"type": "rate_limit_error"}},
        now=NOW,
    )
    assert rate_limited.limit_reached is True
    assert rate_limited.renews_at is None
    assert rate_limited.next_check_at == NOW + timedelta(seconds=12)
    assert rate_limited.state is PlanState.LIMITED

    no_header = classify_error(
        "opencode-go", 429, {}, {"error": {"type": "rate_limit_error"}}, now=NOW
    )
    assert no_header.limit_reached is True
    assert no_header.renews_at is None
    assert no_header.state is PlanState.LIMITED
    assert no_header.next_check_at == NOW + BACKOFF_START

    balance = classify_opencode(402, {}, {"error": {"type": "insufficient_balance"}}, now=NOW)
    assert balance.limit_reached is True
    assert balance.kind == "credits"
    assert balance.renews_at is None

    entitlement = classify_opencode(
        403,
        {},
        {
            "type": "error",
            "error": {
                "type": "EntitlementError",
                "message": "OpenCode Go subscription required.",
            },
        },
        now=NOW,
    )
    assert entitlement.limit_reached is True
    assert entitlement.kind == "entitlement"
    assert entitlement.renews_at is None

    forbidden = classify_opencode(
        403, {}, {"error": {"type": "permission_error", "message": "Model not allowed"}}, now=NOW
    )
    assert forbidden.limit_reached is False


def test_classify_openrouter_errors() -> None:
    credits = classify_openrouter(
        402,
        {},
        {"error": {"code": 402, "message": "Insufficient credits"}},
        now=NOW,
    )
    assert credits.limit_reached is True
    assert credits.kind == "credits"
    assert credits.renews_at is None
    assert credits.state is PlanState.UNKNOWN

    rate_limited = classify_openrouter(
        429,
        {"Retry-After": "5"},
        {"error": {"code": 429, "message": "Rate limit exceeded"}},
        now=NOW,
    )
    assert rate_limited.limit_reached is True
    assert rate_limited.kind == "rate_limit"
    assert rate_limited.renews_at is None
    assert rate_limited.next_check_at == NOW + timedelta(seconds=5)
    assert rate_limited.state is PlanState.LIMITED

    reset_at = NOW + timedelta(minutes=2)
    reset_ms = str(int(reset_at.timestamp() * 1000))
    from_reset_header = classify_openrouter(
        429,
        {"x-ratelimit-reset": reset_ms},
        {"error": {"code": 429}},
        now=NOW,
    )
    assert from_reset_header.limit_reached is True
    assert from_reset_header.renews_at == reset_at

    budget = classify_openrouter(
        403,
        {},
        {
            "error": {
                "code": 403,
                "message": "Budget limit exceeded (weekly limit). $52.00 of $50.00 used.",
                "metadata": {
                    "limit_source": "openrouter_guardrail_budget",
                    "limit_usd": 50,
                    "spend_usd": 52,
                    "resets_at": "2026-10-12T00:00:00.000Z",
                },
            }
        },
        now=NOW,
    )
    assert budget.limit_reached is True
    assert budget.kind == "spend_limit"
    assert budget.renews_at == datetime(2026, 10, 12, tzinfo=UTC)
    assert budget.used == Decimal("52")
    assert budget.limit == Decimal("50")

    in_flight = classify_openrouter(
        402,
        {"Retry-After": "3"},
        {
            "error": {
                "code": 402,
                "message": "In-flight budget reached",
                "metadata": {"limit_source": "openrouter_in_flight_budget"},
            }
        },
        now=NOW,
    )
    assert in_flight.limit_reached is True
    assert in_flight.kind == "spend_limit"
    assert in_flight.renews_at is None
    assert in_flight.next_check_at == NOW + BACKOFF_START
    assert in_flight.state is PlanState.UNKNOWN

    guardrail = classify_openrouter(
        403, {}, {"error": {"code": 403, "message": "Request blocked"}}, now=NOW
    )
    assert guardrail.limit_reached is False


def test_effective_availability_clears_a_used_up_limit_after_renewal() -> None:
    renews = NOW + timedelta(hours=1)
    snapshot = PlanSnapshot(
        connection_id=CONNECTION,
        provider="opencode-go",
        observed_at=NOW,
        state=PlanState.EXHAUSTED,
        limit_reached=True,
        renews_at=renews,
        windows=(
            PlanWindow(
                name="weekly",
                used=Decimal(100),
                remaining=Decimal(0),
                limit=Decimal(100),
                unit="percent",
                renews_at=renews,
                status="rate-limited",
                percent=Decimal(100),
            ),
        ),
    )
    before = effective_at(snapshot, renews - timedelta(seconds=1))
    assert before.state is PlanState.EXHAUSTED
    assert before.limit_reached is True
    assert is_available_at(before, renews - timedelta(seconds=1)) is False
    assert availability_at(before, NOW).next_check_at == renews

    at_renewal = effective_at(snapshot, renews)
    assert at_renewal.state is PlanState.OK
    assert at_renewal.limit_reached is False
    assert at_renewal.renews_at is None
    [window] = at_renewal.windows
    assert (window.status, window.used, window.remaining, window.renews_at) == (
        "ok",
        Decimal(0),
        Decimal(100),
        None,
    )
    assert is_available_at(snapshot, renews) is True
    assert snapshot.is_available_at(renews) is True
    assert snapshot.availability_at(renews).state is PlanState.OK

    observation_snapshot = PlanSnapshot(
        connection_id=CONNECTION,
        provider="openai",
        observed_at=NOW,
        state=PlanState.LIMITED,
        limit_reached=True,
        renews_at=renews,
    )
    assert effective_at(observation_snapshot, renews).state is PlanState.OK
    assert effective_at(observation_snapshot, renews).limit_reached is False
    assert is_available_at(observation_snapshot, renews - timedelta(seconds=1)) is False
    assert is_available_at(observation_snapshot, renews) is True

    unknown = PlanSnapshot(
        connection_id=CONNECTION,
        provider="openai",
        observed_at=NOW,
        state=PlanState.UNKNOWN,
        limit_reached=True,
        renews_at=None,
        next_check_at=NOW + timedelta(seconds=30),
    )
    assert effective_at(unknown, NOW).state is PlanState.UNKNOWN
    assert is_available_at(unknown, NOW) is False
    assert is_available_at(unknown, NOW + timedelta(seconds=30)) is True

    # Without a stored next_check_at, the unknown check is based on observed_at, not on
    # the time of each read, so it does not keep moving into the future.
    unscheduled = PlanSnapshot(
        connection_id=CONNECTION,
        provider="opencode-go",
        observed_at=NOW,
        state=PlanState.UNKNOWN,
        limit_reached=True,
        renews_at=None,
        windows=(
            PlanWindow(
                name="5_hours",
                used=Decimal(100),
                remaining=Decimal(0),
                limit=Decimal(100),
                unit="percent",
                status="rate-limited",
                renews_at=None,
            ),
            PlanWindow(
                name="weekly",
                used=Decimal(100),
                remaining=Decimal(0),
                limit=Decimal(100),
                unit="percent",
                status="rate-limited",
                renews_at=NOW,
            ),
        ),
    )
    due = effective_at(unscheduled, NOW + BACKOFF_CAP)
    assert due.next_check_at == NOW + BACKOFF_START
    assert is_available_at(unscheduled, NOW + BACKOFF_START) is True
    assert is_available_at(unscheduled, NOW + BACKOFF_START - timedelta(seconds=1)) is False


def test_limited_backoff_excludes_until_next_check_and_stays_limited() -> None:
    next_time = NOW + BACKOFF_START
    limited = PlanSnapshot(
        connection_id=CONNECTION,
        provider="openai",
        observed_at=NOW,
        state=PlanState.LIMITED,
        limit_reached=True,
        renews_at=None,
        next_check_at=next_time,
    )
    assert effective_at(limited, NOW).state is PlanState.LIMITED
    assert effective_at(limited, NOW).limit_reached is True
    assert is_available_at(limited, NOW) is False
    assert is_available_at(limited, next_time - timedelta(seconds=1)) is False
    assert is_available_at(limited, next_time) is True


def test_classifier_keeps_only_a_sanitized_code_and_never_the_raw_message() -> None:
    secret = "sk-raw-provider-message-never-store"
    observation = classify_openai(
        429,
        {},
        {
            "error": {
                "type": "rate_limit_error",
                "message": f"rate limit reached for {secret}; retry at 2030-01-01T00:00:00Z",
            }
        },
        now=NOW,
    )
    assert observation.limit_reached is True
    assert observation.state is PlanState.LIMITED
    assert observation.renews_at is None
    assert observation.code == "rate_limit_error"
    assert observation.detail is None
    assert secret not in repr(observation)
    assert secret not in str(observation)


def test_prose_reset_guess_is_ignored_without_an_explicit_reset_field() -> None:
    observation = classify_openai(
        429,
        {"Retry-After": "30"},
        {
            "error": {
                "type": "rate_limit_error",
                "message": "Limit reached. Access returns on 2030-01-01 at 00:00 UTC.",
            }
        },
        now=NOW,
    )
    assert observation.renews_at is None
    assert observation.next_check_at == NOW + timedelta(seconds=30)
    assert observation.state is PlanState.LIMITED


@pytest.fixture(scope="module")
async def pool() -> AsyncIterator[db.Database]:
    async with new_database() as found:
        database = await db.connect(found.url)
        await db.migrate(database)
        yield database
        await database.close()


async def make_connection(
    database: db.Database, workspace: str, provider: str = "opencode-go", position: int = 0
) -> uuid.UUID:
    await database.execute(
        "INSERT INTO core.workspaces (id, name, cap_nanos) VALUES ($1, $2, 1000)"
        " ON CONFLICT (id) DO NOTHING",
        workspace,
        workspace,
    )
    made = await database.fetchval(
        "INSERT INTO core.connections"
        " (workspace_id, provider, label, credential, ending, position)"
        " VALUES ($1, $2, $3, 'ciphertext', '1234', $4) RETURNING id",
        workspace,
        provider,
        provider,
        position,
    )
    assert isinstance(made, uuid.UUID)
    return made


async def test_store_records_gets_and_lists_by_workspace(pool: db.Database) -> None:
    workspace = f"ws_{uuid.uuid4().hex[:8]}"
    other = f"ws_{uuid.uuid4().hex[:8]}"
    first = await make_connection(pool, workspace, "opencode-go", 0)
    second = await make_connection(pool, workspace, "openrouter", 1)
    stranger = await make_connection(pool, other, "anthropic", 0)
    store_now = datetime(2026, 11, 21, 12, 0, tzinfo=UTC)
    store = PlanUsageStore(pool, clock=lambda: store_now)

    go = parse_opencode_go_usage(OPENCODE_USAGE, connection_id=first, observed_at=store_now)
    credits = parse_openrouter_credits(
        {"data": {"total_credits": "100.50", "total_usage": "25.75"}},
        connection_id=second,
        observed_at=store_now,
    )
    error = classify_anthropic(
        429,
        {"retry-after": "20"},
        {"type": "error", "error": {"type": "rate_limit_error"}},
        now=store_now,
    )
    anthropic_snapshot = PlanSnapshot(
        connection_id=stranger,
        provider="anthropic",
        observed_at=store_now,
        plan="anthropic",
        source="error",
        state=error.state,
        limit_reached=error.limit_reached,
        renews_at=error.renews_at,
        next_check_at=error.next_check_at,
        kind=error.kind,
        code=error.code,
    )

    for snapshot in (go, credits, anthropic_snapshot):
        await store.record(snapshot)

    got = await store.get(first)
    assert got is not None
    assert got.connection_id == first
    assert got.provider == "opencode-go"
    assert [w.name for w in got.windows] == ["5_hours", "weekly", "monthly"]
    assert got.windows[0].remaining == Decimal(70)
    assert got.renews_at == datetime(2026, 11, 23, tzinfo=UTC)
    assert await store.get(first, workspace=other) is None
    assert await store.get(first, workspace=workspace) is not None
    assert await store.get(uuid.uuid4()) is None

    got_credits = await store.get(second)
    assert got_credits is not None
    assert got_credits.remaining == Decimal("74.75")
    assert got_credits.renews_at is None

    mine = await store.for_workspace(workspace)
    assert [s.connection_id for s in mine] == [first, second]
    theirs = await store.for_workspace(other)
    assert [s.connection_id for s in theirs] == [stranger]
    assert theirs[0].renews_at is None
    assert theirs[0].next_check_at == store_now + timedelta(seconds=20)

    updated = replace_snapshot(credits, remaining=Decimal("50"))
    await store.record(updated)
    count = await pool.fetchval(
        "SELECT count(*) FROM core.plan_usage WHERE connection_id = $1", second
    )
    assert count == 1
    again = await store.get(second)
    assert again is not None and again.remaining == Decimal("50")


def replace_snapshot(snapshot: PlanSnapshot, *, remaining: Decimal) -> PlanSnapshot:
    [window] = snapshot.windows
    changed = PlanWindow(
        name=window.name,
        used=window.used,
        remaining=remaining,
        limit=window.limit,
        unit=window.unit,
        renews_at=window.renews_at,
        status=window.status,
        percent=window.percent,
        key=window.key,
    )
    return PlanSnapshot(
        connection_id=snapshot.connection_id,
        provider=snapshot.provider,
        windows=(changed,),
        observed_at=snapshot.observed_at,
        plan=snapshot.plan,
        source=snapshot.source,
        state=snapshot.state,
        limit_reached=snapshot.limit_reached,
        renews_at=snapshot.renews_at,
        next_check_at=snapshot.next_check_at,
    )


async def test_store_refuses_unknown_connection_and_cascades_on_delete(
    pool: db.Database,
) -> None:
    store = PlanUsageStore(pool, clock=lambda: NOW)
    missing = PlanSnapshot(
        connection_id=uuid.uuid4(),
        provider="openrouter",
        windows=(),
    )
    with pytest.raises(ApiError) as caught:
        await store.record(missing)
    assert caught.value.status == 404

    with pytest.raises(ApiError) as caught:
        await store.record(PlanSnapshot(connection_id=None, provider="openrouter", windows=()))
    assert caught.value.status == 400

    workspace = f"ws_{uuid.uuid4().hex[:8]}"
    connection_id = await make_connection(pool, workspace, "openrouter")
    await store.record(PlanSnapshot(connection_id=connection_id, provider="openrouter", windows=()))
    assert (
        await pool.fetchval(
            "SELECT count(*) FROM core.plan_usage WHERE connection_id = $1", connection_id
        )
        == 1
    )
    await pool.execute("DELETE FROM core.connections WHERE id = $1", connection_id)
    assert (
        await pool.fetchval(
            "SELECT count(*) FROM core.plan_usage WHERE connection_id = $1", connection_id
        )
        == 0
    )


async def test_store_get_clears_status_once_renews_at_has_passed(pool: db.Database) -> None:
    workspace = f"ws_{uuid.uuid4().hex[:8]}"
    connection_id = await make_connection(pool, workspace, "opencode-go")
    current = [NOW]

    def clock() -> datetime:
        return current[0]

    store = PlanUsageStore(pool, clock=clock)
    renews = NOW + timedelta(hours=2)
    await store.record(
        PlanSnapshot(
            connection_id=connection_id,
            provider="opencode-go",
            observed_at=NOW,
            plan="opencode-go",
            source="opencode-go-usage",
            state=PlanState.EXHAUSTED,
            limit_reached=True,
            renews_at=renews,
            windows=(
                PlanWindow(
                    name="5_hours",
                    used=Decimal(100),
                    remaining=Decimal(0),
                    limit=Decimal(100),
                    unit="percent",
                    renews_at=renews,
                    status="rate-limited",
                    percent=Decimal(100),
                    key="rolling",
                ),
            ),
        )
    )
    used_up = await store.get(connection_id)
    assert used_up is not None
    assert used_up.state is PlanState.EXHAUSTED
    assert used_up.limit_reached is True
    assert used_up.is_available_at(NOW) is False
    assert (await store.for_workspace(workspace))[0].state is PlanState.EXHAUSTED

    current[0] = renews
    renewed = await store.get(connection_id)
    assert renewed is not None
    assert renewed.state is PlanState.OK
    assert renewed.limit_reached is False
    assert renewed.renews_at is None
    assert renewed.is_available_at(renews) is True
    listed = await store.for_workspace(workspace)
    assert [s.state for s in listed] == [PlanState.OK]


@pytest.mark.parametrize(
    ("provider", "status", "message", "proven"),
    [
        ("opencode-go", 402, "no balance", True),
        ("openai", 429, "You exceeded your current quota", True),
        ("opencode-go", 429, "usage limit reached", True),
        ("opencode-go", 429, "upstream load balancer is busy", False),
        ("opencode-go", 429, "Request suspended, rate limit", False),
        ("opencode-go", 429, "request suspended", False),
        ("opencode-go", 429, "an unbalanced queue; misspend limit reachedness", False),
        ("opencode-go", 429, "see your accredits", False),
        ("opencode-go", 401, "Invalid API key. Check your credits dashboard", False),
        ("opencode-go", 401, "insufficient balance", False),
        ("opencode-go", 402, "subscription required", False),
        ("openrouter", 403, "forbidden", False),
        ("openai", 402, "Subscription required", False),
        ("openai", 402, "You have no entitlement for this model", False),
        ("openai", 402, "payment required", False),
        ("openai", 402, "rate limit exceeded", False),
        ("openai", 402, "Insufficient balance", True),
        ("openai", 429, "tokens-per-minute quota exceeded", False),
        ("openai", 429, "quota exceeded", False),
        ("openai", 429, "TPM usage limit reached", False),
        ("openai", 429, "RPM usage limit reached", False),
        ("openai", 429, "per-minute usage limit reached", False),
        ("openai", 429, "per hour usage limit reached", False),
        ("openai", 429, "concurrency usage limit reached", False),
        ("openai", 429, "You exceeded your current quota: RequestsPerMinute", False),
    ],
)
def test_only_a_strict_refusal_proves_a_plan_ran_out(
    provider: str, status: int, message: str, proven: bool
) -> None:
    assert refusal_proves_used_up(provider, status, message) is proven


def test_an_openrouter_budget_403_proves_it() -> None:
    body = {"error": {"metadata": {"limit_source": "openrouter_key_limit"}}}
    assert refusal_proves_used_up("openrouter", 403, None, body)


@pytest.mark.parametrize(
    ("status", "body", "proven"),
    [
        (402, {"error": {"message": "no balance"}}, True),
        (402, {"error": {"type": "insufficient_balance"}}, True),
        (429, {"error": {"code": "insufficient_quota"}}, True),
        (402, {"error": {"message": "Subscription required"}}, False),
        (402, {"error": {"type": "subscription_required"}}, False),
        (402, {"error": {"message": "You have no entitlement for this model"}}, False),
        (429, {"error": {"message": "tokens-per-minute quota exceeded"}}, False),
    ],
)
async def test_a_stored_refusal_proves_what_the_live_one_did(
    pool: db.Database, status: int, body: dict[str, object], proven: bool
) -> None:
    connection_id = await make_connection(pool, f"ws_{uuid.uuid4().hex[:8]}")
    store = PlanUsageStore(pool)
    await record_call_refusal(
        store, connection_id=connection_id, provider="opencode-go", status=status, body=body
    )
    stored = await store.get(connection_id)
    assert refusal_proves_used_up("opencode-go", status, body=body) is proven
    assert proves_used_up(stored) is proven


@pytest.mark.parametrize(
    ("status", "remaining", "proven"),
    [
        ("rate-limited", None, False),
        ("blocked", None, False),
        ("rate-limited", Decimal(20), False),
        ("rate-limited", Decimal(0), True),
        ("exhausted", None, True),
    ],
)
def test_a_usage_window_proves_it_only_when_it_is_spent(
    status: str, remaining: Decimal | None, proven: bool
) -> None:
    snapshot = PlanSnapshot(
        connection_id=uuid.uuid4(),
        provider="opencode-go",
        source="opencode-go-usage",
        windows=(PlanWindow(name="weekly", status=status, remaining=remaining),),
        state=PlanState.UNKNOWN,
        limit_reached=True,
    )
    assert proves_used_up(snapshot) is proven


@pytest.mark.parametrize(
    "wording",
    [
        "Usage limit reached: 10 per min",
        "usage limit exceeded, 5 per sec",
        "spend limit reached (100/min)",
        "usage limit reached: 3 requests per day",
        "usage limit reached for this minute",
        "usage limit reached, retry in 20s",
        "usage limit reached. Please try again in 6m0s",
        "usage limit reached, try again in 2 minutes",
        "usage limit reached, retry in 5m",
        "usage limit reached, try again in 1h2m3s",
        "usage limit reached, retry after 30",
        "usage limit reached, retry after 30.",
        "usage limit reached, retry in 30 milliseconds",
        "usage limit reached: limit 5 a minute",
    ],
)
def test_short_limit_wording_is_not_a_used_up_plan(wording: str) -> None:
    assert not refusal_proves_used_up("openai", 429, wording)


async def test_store_keeps_the_first_time_a_plan_was_seen_used_up(pool: db.Database) -> None:
    workspace = f"ws_{uuid.uuid4().hex[:8]}"
    connection_id = await make_connection(pool, workspace, "opencode-go")
    clock = [NOW]
    store = PlanUsageStore(pool, clock=lambda: clock[0])

    def reading(percent: int, minutes: int, resets: timedelta) -> PlanSnapshot:
        return parse_opencode_go_usage(
            {
                "usage": {
                    "rolling": {
                        "status": "rate-limited" if percent == 100 else "ok",
                        "percent": percent,
                        "resetsAt": (NOW + resets).isoformat(),
                    }
                }
            },
            connection_id=connection_id,
            observed_at=NOW + timedelta(minutes=minutes),
        )

    async def stored(snapshot: PlanSnapshot) -> object:
        assert snapshot.observed_at is not None
        clock[0] = snapshot.observed_at
        returned = await store.record(snapshot)
        got = await store.get(connection_id)
        assert got is not None and got.ran_out_at == returned.ran_out_at
        shown = show_plan_snapshot(got, provider="opencode-go")
        return shown["ran_out_at"]

    hour = timedelta(hours=1)
    assert await stored(reading(40, 0, hour)) is None
    first = await stored(reading(100, 1, hour))
    assert first is not None
    assert await stored(reading(100, 2, hour)) == first
    assert await stored(reading(10, 3, hour)) is None
    again = await stored(reading(100, 4, hour))
    assert again is not None and again != first
    # The window renewed between two readings, so this is a new spell.
    later = await stored(reading(100, 90, 3 * hour))
    assert later is not None and later != again
    clock[0] = NOW + 4 * hour
    renewed = await store.get(connection_id)
    assert show_plan_snapshot(renewed, provider="opencode-go")["ran_out_at"] is None


@pytest.mark.parametrize(
    "wording",
    [
        "monthly usage limit reached",
        "monthly usage limit reached, try again in 12 days",
        "spend limit reached, retry after 2027-01-01",
        "You are out of credits. Add a payment method and try again.",
        "usage limit reached, retry after 30 days",
    ],
)
def test_long_limit_wording_is_still_a_used_up_plan(wording: str) -> None:
    assert refusal_proves_used_up("openai", 429, wording)


# The upsert of the previous server version, which does not know ran_out_at.
_OLD_RECORD_SQL = """
INSERT INTO core.plan_usage
 (connection_id, provider, state, limit_reached, observed_at, renews_at, next_check_at,
  attempts, plan, source, windows, error, detail, code, kind, ran_out)
 VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11::jsonb, $12, $13, $14, $15, $16)
 ON CONFLICT (connection_id) DO UPDATE SET
  provider = EXCLUDED.provider, state = EXCLUDED.state,
  limit_reached = EXCLUDED.limit_reached, observed_at = EXCLUDED.observed_at,
  renews_at = EXCLUDED.renews_at, next_check_at = EXCLUDED.next_check_at,
  attempts = EXCLUDED.attempts, plan = EXCLUDED.plan, source = EXCLUDED.source,
  windows = EXCLUDED.windows, error = EXCLUDED.error, detail = EXCLUDED.detail,
  code = EXCLUDED.code, kind = EXCLUDED.kind, ran_out = EXCLUDED.ran_out,
  revision = core.plan_usage.revision + 1, updated_at = now()
"""


@pytest.mark.parametrize("old_writes", [(10,), (10, 100)])
async def test_a_previous_version_writing_available_ends_the_spell(
    pool: db.Database, old_writes: tuple[int, ...]
) -> None:
    workspace = f"ws_{uuid.uuid4().hex[:8]}"
    connection_id = await make_connection(pool, workspace, "opencode-go")
    store = PlanUsageStore(pool, clock=lambda: NOW + timedelta(minutes=10))

    def reading(percent: int, minutes: int) -> PlanSnapshot:
        status = "rate-limited" if percent == 100 else "ok"
        window = {"status": status, "percent": percent}
        window["resetsAt"] = (NOW + timedelta(days=1)).isoformat()
        return parse_opencode_go_usage(
            {"usage": {"monthly": window}},
            connection_id=connection_id,
            observed_at=NOW + timedelta(minutes=minutes),
        )

    await store.record(reading(100, 1))
    for minute, percent in enumerate(old_writes, start=2):
        old = reading(percent, minute)
        args = store._arguments(old, connection_id, 0)[:16]
        await pool.execute(_OLD_RECORD_SQL, *args)
        got = await store.get(connection_id)
        assert show_plan_snapshot(got, provider="opencode-go")["ran_out_at"] is None
    latest = await store.record(reading(100, 5))
    assert latest.ran_out_at == NOW + timedelta(minutes=5)


async def test_a_previous_version_running_out_after_a_renewal_drops_the_old_time(
    pool: db.Database,
) -> None:
    workspace = f"ws_{uuid.uuid4().hex[:8]}"
    connection_id = await make_connection(pool, workspace, "opencode-go")
    clock = [NOW]
    store = PlanUsageStore(pool, clock=lambda: clock[0])

    def reading(minutes: int, resets: int) -> PlanSnapshot:
        window = {"status": "rate-limited", "percent": 100}
        window["resetsAt"] = (NOW + timedelta(minutes=resets)).isoformat()
        return parse_opencode_go_usage(
            {"usage": {"rolling": window}},
            connection_id=connection_id,
            observed_at=NOW + timedelta(minutes=minutes),
        )

    async def old_write(snapshot: PlanSnapshot) -> object:
        args = store._arguments(snapshot, connection_id, 0)[:16]
        await pool.execute(_OLD_RECORD_SQL, *args)
        got = await store.get(connection_id, raw=True)
        assert got is not None
        return got.ran_out_at

    first = NOW + timedelta(minutes=1)
    await store.record(reading(1, 60))
    # Still inside the same window, so the time stays.
    assert await old_write(reading(2, 60)) == first
    # The window renewed with no "available" reading in between, and it ran out again.
    assert await old_write(reading(90, 180)) is None
    assert await old_write(reading(91, 180)) is None
    latest = await store.record(reading(92, 180))
    assert latest.ran_out_at == NOW + timedelta(minutes=92)


async def test_a_retry_schedule_change_keeps_the_time(pool: db.Database) -> None:
    workspace = f"ws_{uuid.uuid4().hex[:8]}"
    connection_id = await make_connection(pool, workspace, "opencode-go")
    store = PlanUsageStore(pool, clock=lambda: NOW)
    window = {"status": "rate-limited", "percent": 100}
    # A renewal already passed when it was read must not make a deferral look like a new spell.
    window["resetsAt"] = (NOW - timedelta(minutes=1)).isoformat()
    stored = await store.record(
        parse_opencode_go_usage(
            {"usage": {"rolling": window}}, connection_id=connection_id, observed_at=NOW
        )
    )
    assert stored.ran_out_at == NOW
    deferred = await store.defer_refresh(connection_id, previous=stored, at=NOW)
    assert deferred is not None and deferred.ran_out_at == NOW
