"""Plan usage, limits and renewal state for workspace provider connections.

Official provider sources used:

- OpenCode Go usage:
  https://opencode.ai/docs/go#usage
  ``GET https://opencode.ai/inference/go/v1/usage`` with ``Authorization: Bearer <token>``.
  The reply has ``usage.rolling`` (the 5-hour limit), ``usage.weekly`` and ``usage.monthly``.
  Each has ``status`` (``ok`` or ``rate-limited``), ``percent`` (0 to 100) and ``resetsAt``.
  Serving responses report ``usage.opencode.allowance``, ``usage.opencode.list_cost`` and
  ``usage.opencode.billing_source`` (see https://opencode.ai/docs/console/api/inference#cost).
- OpenRouter credits:
  https://openrouter.ai/docs/api-reference/get-credits
  ``GET https://openrouter.ai/api/v1/credits`` with ``Authorization: Bearer <key>``.
  The reply has ``data.total_credits`` and ``data.total_usage``; remaining is their difference.
  The current docs document no renewal time for credits.
- OpenAI/ChatGPT: limit errors only. The docs say to check the usage dashboard for reset times
  and to follow ``Retry-After``/``Retry-After-Ms`` when present. Retry-After is only a retry
  hint for ``next_check_at``; a renewal is recorded only from an explicit reset header, never
  inferred from the error or from Retry-After.
- Anthropic: https://platform.claude.com/docs/en/api/errors and
  https://platform.claude.com/docs/en/api/rate-limits
  ``429 rate_limit_error`` may carry ``retry-after``. A spend-cap 429
  (``details.error_code == "enforced_spend_limit_reached"``) never carries it.
- OpenRouter errors: https://openrouter.ai/docs/api-reference/errors
  ``429``/``503`` and in-flight-budget ``402`` may carry ``Retry-After``; ``403`` budget errors
  state ``metadata.resets_at``; ``402`` otherwise means insufficient credits.

Money is always ``Decimal`` and is stored as text in JSON so no value is rounded.
A missing renewal time is ``None`` ("unknown"), never a made-up date.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import re
import uuid
from collections.abc import AsyncIterator, Callable, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from email.utils import parsedate_to_datetime
from enum import StrEnum
from typing import Any, cast

import asyncpg
import httpx

from .access import missing
from .db import Database
from .errors import ApiError, invalid
from .refresh import TIMEOUT_S, download

OPENCODE_GO_USAGE_URL = "https://opencode.ai/inference/go/v1/usage"
OPENROUTER_CREDITS_URL = "https://openrouter.ai/api/v1/credits"
OPENCODE_USER_AGENT = "heimdall"

BACKOFF_START = timedelta(minutes=15)
BACKOFF_CAP = timedelta(hours=8)
BACKOFF_BASE = BACKOFF_START
BACKOFF_MAX = BACKOFF_CAP
BACKOFF_FACTOR = 2
_SAFE_STATUS = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")
_KINDS = frozenset(
    {"none", "rate_limit", "quota", "spend_limit", "credits", "entitlement", "unknown"}
)
_PLAN_COLUMNS = (
    "connection_id, provider, state, limit_reached, observed_at, renews_at, next_check_at,"
    " attempts, plan, source, windows, error, detail, code, kind, revision, ran_out,"
    " ran_out_at"
)
_PLAN_COLUMNS_P = ", ".join(f"p.{name.strip()}" for name in _PLAN_COLUMNS.split(","))
_RECORD_SQL = """
INSERT INTO core.plan_usage
 (connection_id, provider, state, limit_reached, observed_at, renews_at, next_check_at,
  attempts, plan, source, windows, error, detail, code, kind, ran_out,
  ran_out_at)
 VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11::jsonb, $12, $13, $14, $15, $16, $17)
 ON CONFLICT (connection_id) DO UPDATE SET
  provider = EXCLUDED.provider,
  state = EXCLUDED.state,
  limit_reached = EXCLUDED.limit_reached,
  observed_at = EXCLUDED.observed_at,
  renews_at = EXCLUDED.renews_at,
  next_check_at = EXCLUDED.next_check_at,
  attempts = EXCLUDED.attempts,
  plan = EXCLUDED.plan,
  source = EXCLUDED.source,
  windows = EXCLUDED.windows,
  error = EXCLUDED.error,
  detail = EXCLUDED.detail,
  code = EXCLUDED.code,
  kind = EXCLUDED.kind,
  ran_out = EXCLUDED.ran_out,
  -- The first sight of this used-up spell is kept until a reading shows it is over.
  ran_out_at = CASE
    WHEN EXCLUDED.ran_out_at IS NOT NULL
     AND core.plan_usage.limit_reached
     AND (core.plan_usage.renews_at IS NULL
          OR core.plan_usage.renews_at > EXCLUDED.ran_out_at)
    THEN COALESCE(core.plan_usage.ran_out_at, EXCLUDED.ran_out_at)
    ELSE EXCLUDED.ran_out_at
  END,
  revision = core.plan_usage.revision + 1,
  updated_at = now()
 WHERE EXCLUDED.observed_at IS NULL
  OR core.plan_usage.observed_at IS NULL
  OR EXCLUDED.observed_at >= core.plan_usage.observed_at
 RETURNING connection_id, provider, state, limit_reached, observed_at, renews_at,
  next_check_at, attempts, plan, source, windows, error, detail, code, kind, revision,
  ran_out, ran_out_at
"""
_REFRESH_NEW_SQL = """
INSERT INTO core.plan_usage
 (connection_id, provider, state, limit_reached, observed_at, renews_at, next_check_at,
  attempts, plan, source, windows, error, detail, code, kind, ran_out,
  ran_out_at)
 VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11::jsonb, $12, $13, $14, $15, $16, $17)
 ON CONFLICT (connection_id) DO UPDATE SET
  provider = EXCLUDED.provider,
  state = EXCLUDED.state,
  limit_reached = EXCLUDED.limit_reached,
  observed_at = EXCLUDED.observed_at,
  renews_at = EXCLUDED.renews_at,
  next_check_at = EXCLUDED.next_check_at,
  attempts = EXCLUDED.attempts,
  plan = EXCLUDED.plan,
  source = EXCLUDED.source,
  windows = EXCLUDED.windows,
  error = EXCLUDED.error,
  detail = EXCLUDED.detail,
  code = EXCLUDED.code,
  kind = EXCLUDED.kind,
  ran_out = EXCLUDED.ran_out,
  -- The first sight of this used-up spell is kept until a reading shows it is over.
  ran_out_at = CASE
    WHEN EXCLUDED.ran_out_at IS NOT NULL
     AND core.plan_usage.limit_reached
     AND (core.plan_usage.renews_at IS NULL
          OR core.plan_usage.renews_at > EXCLUDED.ran_out_at)
    THEN COALESCE(core.plan_usage.ran_out_at, EXCLUDED.ran_out_at)
    ELSE EXCLUDED.ran_out_at
  END,
  revision = core.plan_usage.revision + 1,
  updated_at = now()
 WHERE core.plan_usage.observed_at IS NULL
  OR (EXCLUDED.observed_at IS NOT NULL
      AND EXCLUDED.observed_at > core.plan_usage.observed_at)
 RETURNING connection_id, provider, state, limit_reached, observed_at, renews_at,
  next_check_at, attempts, plan, source, windows, error, detail, code, kind, revision,
  ran_out, ran_out_at
"""
_REFRESH_PREVIOUS_SQL = """
INSERT INTO core.plan_usage
 (connection_id, provider, state, limit_reached, observed_at, renews_at, next_check_at,
  attempts, plan, source, windows, error, detail, code, kind, ran_out,
  ran_out_at)
 VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11::jsonb, $12, $13, $14, $15, $16, $17)
 ON CONFLICT (connection_id) DO UPDATE SET
  provider = EXCLUDED.provider,
  state = EXCLUDED.state,
  limit_reached = EXCLUDED.limit_reached,
  observed_at = EXCLUDED.observed_at,
  renews_at = EXCLUDED.renews_at,
  next_check_at = EXCLUDED.next_check_at,
  attempts = EXCLUDED.attempts,
  plan = EXCLUDED.plan,
  source = EXCLUDED.source,
  windows = EXCLUDED.windows,
  error = EXCLUDED.error,
  detail = EXCLUDED.detail,
  code = EXCLUDED.code,
  kind = EXCLUDED.kind,
  ran_out = EXCLUDED.ran_out,
  -- The first sight of this used-up spell is kept until a reading shows it is over.
  ran_out_at = CASE
    WHEN EXCLUDED.ran_out_at IS NOT NULL
     AND core.plan_usage.limit_reached
     AND (core.plan_usage.renews_at IS NULL
          OR core.plan_usage.renews_at > EXCLUDED.ran_out_at)
    THEN COALESCE(core.plan_usage.ran_out_at, EXCLUDED.ran_out_at)
    ELSE EXCLUDED.ran_out_at
  END,
  revision = core.plan_usage.revision + 1,
  updated_at = now()
 WHERE core.plan_usage.revision = $18
  AND (EXCLUDED.observed_at IS NULL
       OR core.plan_usage.observed_at IS NULL
       OR EXCLUDED.observed_at >= core.plan_usage.observed_at)
 RETURNING connection_id, provider, state, limit_reached, observed_at, renews_at,
  next_check_at, attempts, plan, source, windows, error, detail, code, kind, revision,
  ran_out, ran_out_at
"""
_PROBE_SQL = """
UPDATE core.plan_usage
 SET next_check_at = $2, revision = revision + 1, updated_at = now()
 WHERE connection_id = $1
 RETURNING connection_id, provider, state, limit_reached, observed_at, renews_at,
  next_check_at, attempts, plan, source, windows, error, detail, code, kind, revision,
  ran_out, ran_out_at
"""
# Only a healthy row is marked: not limited, no failed check waiting and no time already set.
# That leaves routing as it was, and lets the refresher tell a marked row from the others.
# The revision stays, so a refresh already in flight still wins. ``updated_at`` holds the gap.
_MARK_DUE_SQL = """
UPDATE core.plan_usage p
 SET next_check_at = $3, updated_at = now()
 FROM core.connections c
 WHERE p.connection_id = $1 AND c.id = p.connection_id AND c.workspace_id = $2
  AND p.state = 'ok' AND NOT p.limit_reached AND p.attempts = 0
  AND p.next_check_at IS NULL
  AND p.updated_at <= now() - CASE p.detail
    WHEN 'early:1' THEN $4::interval * 2
    WHEN 'early:2' THEN $4::interval * 4
    WHEN 'early:3' THEN $4::interval * 8
    WHEN 'early:4' THEN $4::interval * 12
    ELSE $4::interval
  END
"""
MARK_DUE_GAP = timedelta(minutes=5)
# How many early checks in a row found the plan healthy, kept in ``detail`` of a healthy row.
# The wait before the next one grows with it: 5, 10, 20, 40, then 60 minutes. Any other write
# of the row, including one by an older server, clears it.
EARLY_MARKS = ("early:1", "early:2", "early:3", "early:4")
_DEFER_SQL = """
UPDATE core.plan_usage
 SET next_check_at = $2,
  attempts = $3,
  revision = revision + 1,
  updated_at = now()
 WHERE connection_id = $1 AND revision = $4
 RETURNING connection_id, provider, state, limit_reached, observed_at, renews_at,
  next_check_at, attempts, plan, source, windows, error, detail, code, kind, revision,
  ran_out, ran_out_at
"""

USED_UP_STATUSES = frozenset(
    {"rate-limited", "rate_limited", "limited", "exhausted", "blocked", "used_up", "used-up"}
)

OPENCODE_WINDOWS: tuple[tuple[str, str], ...] = (
    ("rolling", "5_hours"),
    ("weekly", "weekly"),
    ("monthly", "monthly"),
)

LIMIT_CODES = frozenset(
    {
        "api_key_spend_limit_exceeded",
        "billing_hard_limit_reached",
        "budget_exceeded",
        "credit_balance_exhausted",
        "credits_exhausted",
        "enforced_spend_limit_reached",
        "entitlementerror",
        "insufficient_balance",
        "insufficient_credits",
        "insufficient_funds",
        "insufficient_quota",
        "limit_exceeded",
        "organization_spend_limit_exceeded",
        "organization_usage_limit_exceeded",
        "over_quota",
        "payment_required",
        "project_spend_limit_exceeded",
        "quota_exceeded",
        "ramp_limit_exceeded",
        "rate_limit_error",
        "rate_limit_exceeded",
        "rate_limited",
        "requests",
        "slow_down",
        "subscription_required",
        "tokens",
        "usage_limit_exceeded",
        "usage_limit_reached",
    }
)

_BUDGET_SOURCES = frozenset(
    {
        "openrouter_guardrail_budget",
        "openrouter_workspace_budget",
        "openrouter_key_limit",
        "openrouter_in_flight_budget",
    }
)


class PlanState(StrEnum):
    OK = "ok"
    AVAILABLE = "ok"
    LIMITED = "limited"
    EXHAUSTED = "exhausted"
    UNKNOWN = "unknown"


def _aware_utc(at: datetime) -> datetime:
    if at.tzinfo is None:
        raise ValueError("a time must have a timezone")
    return at.astimezone(UTC)


@dataclass(frozen=True)
class BackoffSchedule:
    """Growing waits for a connection whose renewal time is unknown.

    The defaults are 15 minutes, doubling, capped at 8 hours:
    15m, 30m, 1h, 2h, 4h, 8h.
    """

    start: timedelta = BACKOFF_START
    factor: int = BACKOFF_FACTOR
    cap: timedelta = BACKOFF_CAP

    def __post_init__(self) -> None:
        if self.start <= timedelta(0) or self.cap <= timedelta(0):
            raise ValueError("the backoff start and cap must be positive")
        if isinstance(self.factor, bool) or not isinstance(self.factor, int) or self.factor < 1:
            raise ValueError("the backoff factor must be a whole number of at least 1")

    def delay(self, attempt: int) -> timedelta:
        delay = min(self.start, self.cap)
        for _ in range(max(0, attempt)):
            if delay >= self.cap:
                return self.cap
            delay *= self.factor
            if delay >= self.cap:
                return self.cap
        return min(delay, self.cap)

    def next_check_at(self, at: datetime, attempt: int = 0) -> datetime:
        return _aware_utc(at) + self.delay(attempt)


DEFAULT_BACKOFF = BackoffSchedule()


@dataclass(frozen=True)
class PlanWindow:
    """One limit window of a plan, such as 5-hour, weekly, monthly or credits."""

    name: str
    used: Decimal | None = None
    remaining: Decimal | None = None
    limit: Decimal | None = None
    unit: str = "usd"
    renews_at: datetime | None = None
    status: str = "ok"
    percent: Decimal | None = None
    key: str = ""

    @property
    def window(self) -> str:
        return self.name

    @property
    def resets_at(self) -> datetime | None:
        return self.renews_at

    @property
    def renewal(self) -> datetime | None:
        return self.renews_at

    @property
    def provider_key(self) -> str:
        return self.key


@dataclass(frozen=True)
class PlanSnapshot:
    """The latest known plan usage for one connection."""

    connection_id: uuid.UUID | str | None
    provider: str
    windows: tuple[PlanWindow, ...] = ()
    observed_at: datetime | None = None
    plan: str | None = None
    source: str = "unknown"
    state: PlanState = PlanState.OK
    limit_reached: bool = False
    renews_at: datetime | None = None
    next_check_at: datetime | None = None
    attempts: int = 0
    error: str | None = None
    detail: str | None = None
    code: str | None = None
    kind: str | None = None
    revision: int = 0
    ran_out: bool = False
    """Whether the refusal behind this reading proved that the plan ran out."""
    ran_out_at: datetime | None = None
    """When the plan was first seen used up. Set by the store, only on proof."""

    def __post_init__(self) -> None:
        object.__setattr__(self, "windows", tuple(self.windows))
        if not isinstance(self.state, PlanState):
            object.__setattr__(self, "state", PlanState(self.state))

    @property
    def resets_at(self) -> datetime | None:
        return self.renews_at

    @property
    def renewal(self) -> datetime | None:
        return self.renews_at

    @property
    def plan_windows(self) -> tuple[PlanWindow, ...]:
        return self.windows

    def _first_windows(self) -> tuple[PlanWindow, ...]:
        return self.windows

    @property
    def used(self) -> Decimal | None:
        return _one_number(self._first_windows(), "used")

    @property
    def remaining(self) -> Decimal | None:
        return _one_number(self._first_windows(), "remaining")

    @property
    def limit(self) -> Decimal | None:
        return _one_number(self._first_windows(), "limit")

    @property
    def unit(self) -> str | None:
        return self.windows[0].unit if len(self.windows) == 1 else None

    def effective_at(self, at: datetime) -> PlanSnapshot:
        return effective_at(self, at)

    def availability_at(self, at: datetime) -> Availability:
        return availability_at(self, at)

    def is_available_at(self, at: datetime) -> bool:
        return is_available_at(self, at)

    def available_at(self, at: datetime) -> bool:
        return is_available_at(self, at)


def _one_number(windows: tuple[PlanWindow, ...], field: str) -> Decimal | None:
    if len(windows) == 1:
        return cast(Decimal | None, getattr(windows[0], field))
    values = [cast(Decimal | None, getattr(w, field)) for w in windows]
    if values and all(value is not None for value in values):
        return min(value for value in values if value is not None)
    return None


@dataclass(frozen=True)
class Backoff:
    """When to check a connection whose renewal time is unknown."""

    state: PlanState
    attempt: int
    delay: timedelta
    next_check_at: datetime


@dataclass(frozen=True)
class Availability:
    """Whether a connection may be used at a given time."""

    state: PlanState
    available: bool
    next_check_at: datetime | None = None
    renews_at: datetime | None = None


@dataclass(frozen=True)
class LimitObservation:
    """What one provider error says about a connection's limit."""

    provider: str
    limit_reached: bool
    state: PlanState
    renews_at: datetime | None = None
    retry_after: timedelta | None = None
    next_check_at: datetime | None = None
    kind: str = "none"
    code: str | None = None
    detail: str | None = None
    used: Decimal | None = None
    limit: Decimal | None = None
    retryable: bool = True

    @property
    def resets_at(self) -> datetime | None:
        return self.renews_at


@dataclass(frozen=True)
class ServingUsage:
    """One OpenCode serving response's billing fields."""

    allowance: Decimal | None = None
    list_cost: Decimal | None = None
    billing_source: str | None = None
    cost: Decimal | None = None


def backoff_delay(
    attempt: int,
    *,
    start: timedelta = BACKOFF_START,
    cap: timedelta = BACKOFF_CAP,
    factor: int = BACKOFF_FACTOR,
) -> timedelta:
    """Short first wait, growing by the factor each attempt up to the cap."""
    return BackoffSchedule(start=start, factor=factor, cap=cap).delay(attempt)


def next_check_at(
    at: datetime,
    attempt: int = 0,
    *,
    start: timedelta = BACKOFF_START,
    cap: timedelta = BACKOFF_CAP,
    factor: int = BACKOFF_FACTOR,
) -> datetime:
    return BackoffSchedule(start=start, factor=factor, cap=cap).next_check_at(at, attempt)


def backoff_at(
    at: datetime,
    attempt: int = 0,
    *,
    start: timedelta = BACKOFF_START,
    cap: timedelta = BACKOFF_CAP,
    factor: int = BACKOFF_FACTOR,
) -> Backoff:
    moment = _aware_utc(at)
    delay = backoff_delay(attempt, start=start, cap=cap, factor=factor)
    return Backoff(
        state=PlanState.UNKNOWN,
        attempt=max(0, attempt),
        delay=delay,
        next_check_at=moment + delay,
    )


schedule_unknown = backoff_at


def unknown_snapshot(
    at: datetime,
    attempt: int = 0,
    *,
    connection_id: uuid.UUID | str | None = None,
    provider: str = "unknown",
    start: timedelta = BACKOFF_START,
    cap: timedelta = BACKOFF_CAP,
    factor: int = BACKOFF_FACTOR,
) -> PlanSnapshot:
    schedule = backoff_at(at, attempt, start=start, cap=cap, factor=factor)
    return PlanSnapshot(
        connection_id=connection_id,
        provider=provider,
        observed_at=_aware_utc(at),
        source="unknown",
        state=PlanState.UNKNOWN,
        limit_reached=True,
        renews_at=None,
        next_check_at=schedule.next_check_at,
        attempts=schedule.attempt,
    )


def _window_used_up(window: PlanWindow) -> bool:
    if window.status.strip().lower() in USED_UP_STATUSES:
        return True
    return window.remaining is not None and window.remaining <= 0


def _effective_window(window: PlanWindow, at: datetime) -> PlanWindow:
    if window.renews_at is None or window.renews_at > at:
        return window
    if _window_used_up(window):
        return replace(
            window,
            used=Decimal(0) if window.used is not None else None,
            remaining=window.limit,
            status="ok",
            percent=Decimal(0) if window.percent is not None else None,
            renews_at=None,
        )
    return replace(window, renews_at=None)


def effective_at(
    snapshot: PlanSnapshot,
    at: datetime,
    *,
    backoff: BackoffSchedule | None = None,
) -> PlanSnapshot:
    """The snapshot at time ``at``: a passed renewal clears the used-up status."""
    moment = _aware_utc(at)
    schedule = DEFAULT_BACKOFF if backoff is None else backoff
    windows = tuple(_effective_window(window, moment) for window in snapshot.windows)
    exhausted = [window for window in windows if _window_used_up(window)]
    if windows:
        if exhausted:
            known = sorted(
                window.renews_at
                for window in exhausted
                if window.renews_at is not None and window.renews_at > moment
            )
            unknown = any(window.renews_at is None for window in exhausted)
            if unknown:
                check = snapshot.next_check_at
                if check is None:
                    base = snapshot.observed_at or moment
                    check = schedule.next_check_at(base, snapshot.attempts)
                return replace(
                    snapshot,
                    windows=windows,
                    state=PlanState.UNKNOWN,
                    limit_reached=True,
                    renews_at=known[0] if known else None,
                    next_check_at=check,
                )
            return replace(
                snapshot,
                windows=windows,
                state=PlanState.EXHAUSTED,
                limit_reached=True,
                renews_at=known[0],
                next_check_at=known[0],
            )
        future = sorted(
            window.renews_at
            for window in windows
            if window.renews_at is not None and window.renews_at > moment
        )
        return replace(
            snapshot,
            windows=windows,
            state=PlanState.OK,
            limit_reached=False,
            renews_at=future[0] if future else None,
            next_check_at=None,
        )
    if snapshot.limit_reached or snapshot.state in {
        PlanState.LIMITED,
        PlanState.EXHAUSTED,
        PlanState.UNKNOWN,
    }:
        if snapshot.renews_at is not None and snapshot.renews_at <= moment:
            return replace(
                snapshot,
                windows=windows,
                state=PlanState.OK,
                limit_reached=False,
                renews_at=None,
                next_check_at=None,
            )
        if snapshot.renews_at is not None:
            kept = (
                snapshot.state
                if snapshot.state in {PlanState.LIMITED, PlanState.EXHAUSTED}
                else PlanState.EXHAUSTED
            )
            return replace(
                snapshot,
                windows=windows,
                state=kept,
                limit_reached=True,
                next_check_at=snapshot.renews_at,
            )
        check = snapshot.next_check_at
        if check is None:
            base = snapshot.observed_at or moment
            check = schedule.next_check_at(base, snapshot.attempts)
        active_state = (
            PlanState.LIMITED if snapshot.state is PlanState.LIMITED else PlanState.UNKNOWN
        )
        return replace(
            snapshot,
            windows=windows,
            state=active_state,
            limit_reached=True,
            renews_at=None,
            next_check_at=check,
        )
    future_renews = (
        snapshot.renews_at
        if snapshot.renews_at is not None and snapshot.renews_at > moment
        else None
    )
    return replace(
        snapshot,
        windows=windows,
        state=PlanState.OK,
        limit_reached=False,
        renews_at=future_renews,
        next_check_at=None,
    )


def availability_at(
    snapshot: PlanSnapshot,
    at: datetime,
    *,
    backoff: BackoffSchedule | None = None,
) -> Availability:
    moment = _aware_utc(at)
    schedule = DEFAULT_BACKOFF if backoff is None else backoff
    effective = effective_at(snapshot, moment, backoff=backoff)
    if effective.state is PlanState.OK:
        return Availability(
            state=PlanState.OK,
            available=True,
            next_check_at=None,
            renews_at=effective.renews_at,
        )
    due = effective.renews_at if effective.renews_at is not None else effective.next_check_at
    if due is None:
        base = effective.observed_at or moment
        due = schedule.next_check_at(base, effective.attempts)
    return Availability(
        state=effective.state,
        available=due <= moment,
        next_check_at=due,
        renews_at=effective.renews_at,
    )


def is_available_at(
    snapshot: PlanSnapshot, at: datetime, *, backoff: BackoffSchedule | None = None
) -> bool:
    return availability_at(snapshot, at, backoff=backoff).available


available_at = is_available_at
effective_availability = availability_at


# What counts as proof, for what a receipt says, that a plan ran out. It is stricter than the
# classification above, which routing uses and which matches parts of words. A refusal must say
# that money or a spending limit is gone; a status, or a limit of unstated sort, is not enough.
# When in doubt the answer is no, and the neutral sentence is shown.
_RAN_OUT_CODES = frozenset(
    {
        "api_key_spend_limit_exceeded",
        "billing_hard_limit_reached",
        "budget_exceeded",
        "credit_balance_exhausted",
        "credits_exhausted",
        "enforced_spend_limit_reached",
        "insufficient_balance",
        "insufficient_credits",
        "insufficient_funds",
        "insufficient_quota",
        "organization_spend_limit_exceeded",
    }
)
_RAN_OUT_WORDS = re.compile(
    r"\b(insufficient (account )?(quota|balance|credits?|funds)|exceeded your current quota"
    r"|out of credits|no (balance|credits|funds)|credit balance is too low|billing hard limit"
    r"|(spend|usage) limit (has been )?(reached|exceeded))\b"
)
# A limit that passes by itself. Any of these outweighs the wording above.
_PASSING_WORDS = re.compile(
    r"rate[ _-]?limit|too[ _-]many[ _-]requests|per[ _-]?(second|minute|hour)"
    r"|per[ _-](s|sec|min|hr)(?![a-z])|/ ?(s|sec|second|min|minute|hr|hour)s?(?![a-z])"
    r"|requests?[ _-]per|this[ _-](second|minute|hour)"
    r"|(a|an|each|every)[ _-](second|minute|hour)(?![a-z])"
    # "retry in 5m", "try again in 1h2m3s", and a bare number of seconds; not days or dates.
    r"|(retry|try again)[ _-](in|after)[ _-]?"
    r"((\d+(\.\d+)? ?(milliseconds?|ms|seconds?|secs?|s|minutes?|mins?|m|hours?|hrs?|h))+(?![a-z])"
    r"|\d+(?!\d|[.:/-]\d| ?[a-z]))"
    r"|\b(tpm|rpm|tph|rph|tps|rps)\b|concurren|in[ _-]flight|throughput"
)
# Window statuses that say the allowance is spent; "rate-limited" and "blocked" do not.
_SPENT_STATUSES = frozenset({"exhausted", "used_up", "used-up"})


def refusal_proves_used_up(
    provider: str | None, status: int | None, reason: str | None = None, body: object = None
) -> bool:
    """Whether this refusal of a call shows that the plan behind it ran out."""
    if body is None and reason:
        body = {"error": {"message": reason}}
    source = _limit_source(body)
    if status == 403:
        return (
            provider == "openrouter"
            and source in _BUDGET_SOURCES
            and source != "openrouter_in_flight_budget"
        )
    if status not in {402, 429} or source == "openrouter_in_flight_budget":
        return False
    tokens = _error_tokens(body)
    message = _message(body)
    if _PASSING_WORDS.search(" ".join([message, *sorted(tokens)])):
        return False
    return bool(tokens & _RAN_OUT_CODES) or _RAN_OUT_WORDS.search(message) is not None


def proves_used_up(snapshot: PlanSnapshot | None) -> bool:
    """Whether a stored snapshot shows that a plan ran out."""
    if snapshot is None or not snapshot.limit_reached:
        return False
    if snapshot.source == "error":
        # Judged when the refusal arrived: its wording is not kept.
        return snapshot.ran_out
    # Otherwise the provider's own usage figures.
    return any(
        window.status.strip().lower() in _SPENT_STATUSES
        or (window.remaining is not None and window.remaining <= 0)
        for window in snapshot.windows
    )


def owes_money(snapshot: PlanSnapshot) -> bool:
    """Whether OpenRouter's credit balance is below zero: it then refuses free models too."""
    return snapshot.source == "openrouter-credits" and any(
        window.remaining is not None and window.remaining < 0 for window in snapshot.windows
    )


def effective_state(snapshot: PlanSnapshot, at: datetime) -> PlanState:
    return effective_at(snapshot, at).state


def _as_mapping(value: object) -> Mapping[str, Any]:
    if isinstance(value, Mapping):
        return cast(Mapping[str, Any], value)
    return {}


def _as_json(value: object) -> Mapping[str, Any]:
    if isinstance(value, Mapping):
        return cast(Mapping[str, Any], value)
    if isinstance(value, bytes):
        try:
            text = value.decode("utf-8")
        except UnicodeDecodeError:
            return {}
    elif isinstance(value, str):
        text = value
    else:
        return {}
    try:
        parsed = json.loads(text, parse_float=Decimal)
    except (ValueError, RecursionError):
        return {}
    return _as_mapping(parsed)


def _decimal(value: object) -> Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        if isinstance(value, Decimal):
            found = value
        elif isinstance(value, int):
            found = Decimal(value)
        elif isinstance(value, float):
            if value != value or value in (float("inf"), float("-inf")):
                return None
            found = Decimal(str(value))
        elif isinstance(value, str):
            raw = value.strip()
            if not raw:
                return None
            found = Decimal(raw)
        else:
            return None
    except (InvalidOperation, ValueError):
        return None
    return found if found.is_finite() else None


def _money(value: object) -> Decimal | None:
    found = _decimal(value)
    return None if found is None or found < 0 else found


def _instant(value: object) -> datetime | None:
    if isinstance(value, datetime):
        found = value
    elif isinstance(value, (int, Decimal)) and not isinstance(value, bool):
        try:
            found = datetime.fromtimestamp(float(value) / 1000, UTC)
        except (OverflowError, OSError, ValueError):
            return None
    elif isinstance(value, str):
        raw = value.strip()
        if not raw:
            return None
        if raw.endswith(("Z", "z")):
            raw = raw[:-1] + "+00:00"
        try:
            found = datetime.fromisoformat(raw)
        except ValueError:
            return None
    else:
        return None
    if found.tzinfo is None:
        return None
    return found.astimezone(UTC)


def parse_opencode_go_usage(
    data: object,
    *,
    connection_id: uuid.UUID | str | None = None,
    observed_at: datetime | None = None,
    start: timedelta = BACKOFF_START,
    cap: timedelta = BACKOFF_CAP,
    factor: int = BACKOFF_FACTOR,
) -> PlanSnapshot:
    """Reads the documented OpenCode Go usage reply.

    Each window reports ``percent`` used, so ``limit`` is 100, ``used`` is the percent and
    ``remaining`` is ``100 - percent``, in ``percent`` units. A missing or invalid ``resetsAt``
    stays ``None``: a renewal time is never invented.
    """
    payload = _as_json(data)
    usage_value = payload.get("usage")
    usage = _as_mapping(usage_value) if isinstance(usage_value, Mapping) else payload
    windows: list[PlanWindow] = []
    for provider_name, name in OPENCODE_WINDOWS:
        node = usage.get(provider_name)
        if not isinstance(node, Mapping):
            continue
        node_map = _as_mapping(node)
        percent = _decimal(node_map.get("percent"))
        if percent is None or percent < 0 or percent > 100:
            percent = None
        status = safe_status(node_map.get("status"))
        windows.append(
            PlanWindow(
                name=name,
                used=percent,
                remaining=None if percent is None else Decimal(100) - percent,
                limit=Decimal(100),
                unit="percent",
                renews_at=_instant(node_map.get("resetsAt", node_map.get("resets_at"))),
                status=status,
                percent=percent,
                key=provider_name,
            )
        )
    return _snapshot_from_windows(
        connection_id=connection_id,
        provider="opencode-go",
        windows=tuple(windows),
        observed_at=observed_at,
        plan="opencode-go",
        source="opencode-go-usage",
        start=start,
        cap=cap,
        factor=factor,
    )


parse_opencode_usage = parse_opencode_go_usage


def _snapshot_from_windows(
    *,
    connection_id: uuid.UUID | str | None,
    provider: str,
    windows: tuple[PlanWindow, ...],
    observed_at: datetime | None,
    plan: str | None,
    source: str,
    start: timedelta = BACKOFF_START,
    cap: timedelta = BACKOFF_CAP,
    factor: int = BACKOFF_FACTOR,
) -> PlanSnapshot:
    exhausted = [window for window in windows if _window_used_up(window)]
    moment = observed_at if observed_at is not None else datetime.now(UTC)
    if observed_at is not None:
        moment = _aware_utc(moment)
    if exhausted:
        known = sorted(window.renews_at for window in exhausted if window.renews_at is not None)
        unknown = any(window.renews_at is None for window in exhausted)
        if unknown:
            state = PlanState.UNKNOWN
            check = next_check_at(moment, 0, start=start, cap=cap, factor=factor)
            renews = known[0] if known else None
        else:
            state = PlanState.EXHAUSTED
            renews = known[0]
            check = renews
        return PlanSnapshot(
            connection_id=connection_id,
            provider=provider,
            windows=windows,
            observed_at=observed_at,
            plan=plan,
            source=source,
            state=state,
            limit_reached=True,
            renews_at=renews,
            next_check_at=check,
        )
    future = sorted(window.renews_at for window in windows if window.renews_at is not None)
    return PlanSnapshot(
        connection_id=connection_id,
        provider=provider,
        windows=windows,
        observed_at=observed_at,
        plan=plan,
        source=source,
        state=PlanState.OK,
        limit_reached=False,
        renews_at=future[0] if future else None,
        next_check_at=None,
    )


def parse_openrouter_credits(
    data: object,
    *,
    connection_id: uuid.UUID | str | None = None,
    observed_at: datetime | None = None,
) -> PlanSnapshot:
    """Reads ``GET /api/v1/credits``: remaining is ``total_credits - total_usage`` in USD."""
    payload = _as_json(data)
    node = payload.get("data")
    if not isinstance(node, Mapping):
        raise ValueError("the OpenRouter credits reply has no data object")
    node_map = _as_mapping(node)
    total = _money(node_map.get("total_credits"))
    used = _money(node_map.get("total_usage"))
    if total is None or used is None:
        raise ValueError("the OpenRouter credits reply lacks total_credits or total_usage")
    remaining = total - used
    exhausted = remaining <= 0
    grant_credits = _money(node_map.get("grant_credits"))
    grant_usage = _money(node_map.get("grant_usage"))
    window = PlanWindow(
        name="credits",
        used=used,
        remaining=remaining,
        limit=total,
        unit="usd",
        renews_at=None,
        status="exhausted" if exhausted else "ok",
        key="credits",
    )
    detail = None
    if grant_credits is not None or grant_usage is not None:
        detail = (
            f"grant_credits={grant_credits if grant_credits is not None else 'none'}"
            f" grant_usage={grant_usage if grant_usage is not None else 'none'}"
        )
    return PlanSnapshot(
        connection_id=connection_id,
        provider="openrouter",
        windows=(window,),
        observed_at=observed_at,
        plan="credits",
        source="openrouter-credits",
        state=PlanState.EXHAUSTED if exhausted else PlanState.OK,
        limit_reached=exhausted,
        renews_at=None,
        next_check_at=None,
        detail=detail,
    )


parse_openrouter_usage = parse_openrouter_credits


def parse_opencode_serving_usage(data: object) -> ServingUsage:
    """Reads the billing fields on an OpenCode serving reply.

    ``usage.opencode.allowance`` is what the request counted against a Go plan's monthly limit,
    ``list_cost`` is the list-price cost and ``billing_source`` is
    ``free``/``balance``/``go``/``go-plus``/``byok``.
    """
    payload = _as_json(data)
    usage_value = payload.get("usage")
    usage = _as_mapping(usage_value) if isinstance(usage_value, Mapping) else payload
    opencode_value = usage.get("opencode")
    opencode = _as_mapping(opencode_value) if isinstance(opencode_value, Mapping) else usage
    raw_source = opencode.get("billing_source")
    billing_source = (
        raw_source.strip() if isinstance(raw_source, str) and raw_source.strip() else None
    )
    return ServingUsage(
        allowance=_money(opencode.get("allowance")),
        list_cost=_money(opencode.get("list_cost")),
        billing_source=billing_source,
        cost=_money(usage.get("cost")),
    )


async def _get_json(
    client: httpx.AsyncClient,
    url: str,
    api_key: str,
    *,
    timeout_s: float = TIMEOUT_S,
) -> object:
    key = api_key.strip()
    if not key:
        raise ValueError("an API key is required")
    headers = {
        "Authorization": f"Bearer {key}",
        "Accept": "application/json",
        "User-Agent": OPENCODE_USER_AGENT,
    }
    return await download(client, url, timeout_s=timeout_s, headers=headers)


async def fetch_opencode_go_usage(
    client: httpx.AsyncClient,
    api_key: str,
    *,
    connection_id: uuid.UUID | str | None = None,
    url: str = OPENCODE_GO_USAGE_URL,
    at: datetime | None = None,
    timeout_s: float = TIMEOUT_S,
    backoff: BackoffSchedule | None = None,
) -> PlanSnapshot:
    """Fetches and parses OpenCode Go usage with a Bearer key."""
    moment = _aware_utc(at) if at is not None else datetime.now(UTC)
    reply = await _get_json(client, url, api_key, timeout_s=timeout_s)
    schedule = DEFAULT_BACKOFF if backoff is None else backoff
    return parse_opencode_go_usage(
        reply,
        connection_id=connection_id,
        observed_at=moment,
        start=schedule.start,
        cap=schedule.cap,
        factor=schedule.factor,
    )


fetch_opencode_usage = fetch_opencode_go_usage
read_opencode_go_usage = fetch_opencode_go_usage


async def fetch_openrouter_credits(
    client: httpx.AsyncClient,
    api_key: str,
    *,
    connection_id: uuid.UUID | str | None = None,
    url: str = OPENROUTER_CREDITS_URL,
    at: datetime | None = None,
    timeout_s: float = TIMEOUT_S,
) -> PlanSnapshot:
    """Fetches and parses OpenRouter account credits with a Bearer key."""
    moment = _aware_utc(at) if at is not None else datetime.now(UTC)
    reply = await _get_json(client, url, api_key, timeout_s=timeout_s)
    return parse_openrouter_credits(reply, connection_id=connection_id, observed_at=moment)


fetch_openrouter_usage = fetch_openrouter_credits
read_openrouter_credits = fetch_openrouter_credits


def _headers(headers: Mapping[str, str] | None) -> dict[str, str]:
    if headers is None:
        return {}
    return {str(key).lower(): str(value) for key, value in headers.items()}


def _retry_after(headers: Mapping[str, str], now: datetime | None = None) -> timedelta | None:
    raw_ms = headers.get("retry-after-ms")
    if raw_ms is not None:
        millis = _decimal(raw_ms)
        if millis is not None and millis >= 0:
            return timedelta(milliseconds=float(millis))
    raw = headers.get("retry-after")
    if raw is None:
        return None
    seconds = _decimal(raw)
    if seconds is not None:
        return timedelta(seconds=float(seconds)) if seconds >= 0 else None
    try:
        when = parsedate_to_datetime(raw.strip())
    except (TypeError, ValueError, IndexError):
        return None
    if when.tzinfo is None:
        return None
    moment = _aware_utc(now) if now is not None else datetime.now(UTC)
    delay = when.astimezone(UTC) - moment
    return delay if delay >= timedelta(0) else timedelta(0)


def _reset_from_header(headers: Mapping[str, str]) -> datetime | None:
    raw = headers.get("x-ratelimit-reset")
    if raw is None:
        return None
    found = _instant(raw)
    if found is not None:
        return found
    millis = _decimal(raw)
    if millis is None:
        return None
    try:
        return datetime.fromtimestamp(float(millis) / 1000, UTC)
    except (OverflowError, OSError, ValueError):
        return None


def _body_nodes(body: object) -> list[Mapping[str, Any]]:
    root = _as_json(body)
    if not root:
        return []
    nodes: list[Mapping[str, Any]] = [root]
    for key in ("error", "data", "metadata"):
        value = root.get(key)
        if isinstance(value, Mapping):
            node = _as_mapping(value)
            nodes.append(node)
            for inner in ("error", "metadata", "details"):
                nested = node.get(inner)
                if isinstance(nested, Mapping):
                    nodes.append(_as_mapping(nested))
    choices = root.get("choices")
    if isinstance(choices, list) and choices:
        first = choices[0]
        if isinstance(first, Mapping) and isinstance(first.get("error"), Mapping):
            nodes.append(_as_mapping(first["error"]))
    return nodes


def _error_tokens(body: object) -> set[str]:
    tokens: set[str] = set()
    for node in _body_nodes(body):
        for key in ("type", "code", "error_type", "status", "limit_source", "reason", "error_code"):
            value = node.get(key)
            if isinstance(value, str) and value.strip():
                tokens.add(_token(value))
            elif isinstance(value, int) and not isinstance(value, bool):
                tokens.add(str(value))
    # Some providers put the code inside a details object.
    for node in _body_nodes(body):
        details = node.get("details")
        if isinstance(details, Mapping):
            value = _as_mapping(details).get("error_code")
            if isinstance(value, str) and value.strip():
                tokens.add(_token(value))
    return tokens


def _token(value: str) -> str:
    cleaned = value.strip().lower().replace("-", "_").replace(" ", "_")
    return cleaned


def _body_status(body: object) -> int | None:
    for node in _body_nodes(body):
        value = node.get("code")
        if isinstance(value, int) and not isinstance(value, bool):
            return value
        if isinstance(value, str) and value.strip().isdigit():
            return int(value.strip())
    return None


def _message(body: object) -> str:
    for node in _body_nodes(body):
        value = node.get("message")
        if isinstance(value, str) and value.strip():
            return value.strip().lower()
    return ""


def _metadata(body: object) -> Mapping[str, Any]:
    for node in _body_nodes(body):
        value = node.get("metadata")
        if isinstance(value, Mapping):
            return _as_mapping(value)
    return {}


def _limit_source(body: object) -> str | None:
    for node in _body_nodes(body):
        value = node.get("limit_source")
        if isinstance(value, str) and value.strip():
            return value.strip()
    metadata = _metadata(body)
    value = metadata.get("limit_source")
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def _limit_kind(tokens: set[str], message: str) -> str:
    joined = " ".join(sorted(tokens))
    if any(word in joined for word in ("credit", "balance", "payment", "billing", "funds")):
        return "credits"
    if "spend_limit" in joined or "usage_limit" in joined or "budget" in joined:
        return "spend_limit"
    if "quota" in joined:
        return "quota"
    if "rate" in joined or "slow_down" in joined or "requests" in tokens or "tokens" in tokens:
        return "rate_limit"
    if "entitlement" in joined or "subscription" in joined:
        return "entitlement"
    if "credit" in message or "balance" in message:
        return "credits"
    if "spend" in message or "usage limit" in message:
        return "spend_limit"
    if "rate limit" in message or "too many requests" in message or "slow down" in message:
        return "rate_limit"
    if "quota" in message:
        return "quota"
    return "unknown"


def _message_limit(message: str) -> bool:
    return any(
        phrase in message
        for phrase in (
            "exceeded your current quota",
            "insufficient quota",
            "insufficient credit",
            "credit balance",
            "credits",
            "spend limit",
            "usage limit",
            "rate limit",
            "too many requests",
            "billing hard limit",
            "reached your specified api usage limits",
            "subscription required",
            "quota",
            "slow down",
        )
    )


def _code(tokens: set[str]) -> str | None:
    named = sorted(tokens & LIMIT_CODES)
    return named[0] if named else None


def _finish(
    *,
    provider: str,
    limit_reached: bool,
    tokens: set[str],
    status: int | None,
    retry: timedelta | None,
    now: datetime,
    attempt: int,
    start: timedelta,
    cap: timedelta,
    factor: int = BACKOFF_FACTOR,
    explicit_reset: datetime | None = None,
    kind: str | None = None,
    used: Decimal | None = None,
    limit: Decimal | None = None,
    retryable: bool = True,
    allow_retry: bool = True,
) -> LimitObservation:
    safe_code = _code(tokens) or (str(status) if status is not None else None)
    if not limit_reached:
        return LimitObservation(
            provider=provider,
            limit_reached=False,
            state=PlanState.OK,
            kind="none",
            code=safe_code,
            retryable=True,
        )
    found_kind = kind or _limit_kind(tokens, "")
    if explicit_reset is not None:
        return LimitObservation(
            provider=provider,
            limit_reached=True,
            state=PlanState.LIMITED if found_kind == "rate_limit" else PlanState.EXHAUSTED,
            renews_at=explicit_reset,
            retry_after=retry if allow_retry else None,
            next_check_at=explicit_reset,
            kind=found_kind,
            code=safe_code,
            used=used,
            limit=limit,
            retryable=retryable,
        )
    check = now + backoff_delay(attempt, start=start, cap=cap, factor=factor)
    if allow_retry and retry is not None:
        try:
            check = now + retry
        except OverflowError:
            pass
    return LimitObservation(
        provider=provider,
        limit_reached=True,
        state=PlanState.LIMITED if found_kind == "rate_limit" else PlanState.UNKNOWN,
        renews_at=None,
        retry_after=retry if allow_retry else None,
        next_check_at=check,
        kind=found_kind,
        code=safe_code,
        used=used,
        limit=limit,
        retryable=retryable,
    )


def _status(value: int | str | None) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    return None


def classify_openai(
    status: int | str | None,
    headers: Mapping[str, str] | None = None,
    body: object = None,
    *,
    now: datetime | None = None,
    attempt: int = 0,
    start: timedelta = BACKOFF_START,
    cap: timedelta = BACKOFF_CAP,
    factor: int = BACKOFF_FACTOR,
) -> LimitObservation:
    """OpenAI/ChatGPT-style errors: 429, quota/spend codes, and Retry-After if stated."""
    moment = _aware_utc(now) if now is not None else datetime.now(UTC)
    found_headers = _headers(headers)
    tokens = _error_tokens(body)
    message = _message(body)
    code = _status(status)
    if code is None:
        code = _body_status(body)
    non_rate = any(
        marker in token
        for token in tokens
        for marker in ("quota", "spend_limit", "usage_limit", "credits", "billing", "balance")
    )
    limit_reached = (
        code in {402, 429} or bool(tokens & LIMIT_CODES) or non_rate or _message_limit(message)
    )
    retry = _retry_after(found_headers, moment)
    kind = _limit_kind(tokens, message)
    if code == 429 and kind == "unknown" and not non_rate:
        kind = "rate_limit"
    # Only a rate limit uses Retry-After as a retry hint. Billing, spend and quota errors do not
    # restore access and never become renewals.
    allow_retry = kind == "rate_limit"
    explicit = _reset_from_header(found_headers)
    return _finish(
        provider="openai",
        limit_reached=limit_reached,
        tokens=tokens,
        status=code,
        retry=retry,
        now=moment,
        attempt=attempt,
        start=start,
        cap=cap,
        factor=factor,
        explicit_reset=explicit,
        kind=kind if limit_reached else None,
        allow_retry=allow_retry,
    )


classify_chatgpt = classify_openai


def _anthropic_reset(headers: Mapping[str, str]) -> datetime | None:
    for name in (
        "anthropic-ratelimit-tokens-reset",
        "anthropic-ratelimit-input-tokens-reset",
        "anthropic-ratelimit-output-tokens-reset",
        "anthropic-ratelimit-requests-reset",
    ):
        found = _instant(headers.get(name))
        if found is not None:
            return found
    return None


def classify_anthropic(
    status: int | str | None,
    headers: Mapping[str, str] | None = None,
    body: object = None,
    *,
    now: datetime | None = None,
    attempt: int = 0,
    start: timedelta = BACKOFF_START,
    cap: timedelta = BACKOFF_CAP,
    factor: int = BACKOFF_FACTOR,
) -> LimitObservation:
    """Anthropic errors: 429 rate limits (Retry-After when sent), spend caps without one."""
    moment = _aware_utc(now) if now is not None else datetime.now(UTC)
    found_headers = _headers(headers)
    tokens = _error_tokens(body)
    message = _message(body)
    code = _status(status)
    if code is None:
        code = _body_status(body)
    spend_cap = "enforced_spend_limit_reached" in tokens
    if not spend_cap and code == 400:
        spend_cap = message.startswith(
            "you have reached your specified api usage limits"
        ) or message.startswith("you have reached your specified workspace api usage limits")
    limit_reached = (
        code in {402, 429} or bool(tokens & LIMIT_CODES) or spend_cap or _message_limit(message)
    )
    retry = _retry_after(found_headers, moment)
    kind = _limit_kind(tokens, message)
    if spend_cap:
        kind = "spend_limit"
    elif code == 429 and kind == "unknown":
        kind = "rate_limit"
    allow_retry = kind == "rate_limit"
    explicit = _anthropic_reset(found_headers) or _reset_from_header(found_headers)
    return _finish(
        provider="anthropic",
        limit_reached=limit_reached,
        tokens=tokens,
        status=code,
        retry=retry,
        now=moment,
        attempt=attempt,
        start=start,
        cap=cap,
        factor=factor,
        explicit_reset=explicit,
        kind=kind if limit_reached else None,
        allow_retry=allow_retry,
    )


classify_claude = classify_anthropic


def classify_opencode(
    status: int | str | None,
    headers: Mapping[str, str] | None = None,
    body: object = None,
    *,
    now: datetime | None = None,
    attempt: int = 0,
    start: timedelta = BACKOFF_START,
    cap: timedelta = BACKOFF_CAP,
    factor: int = BACKOFF_FACTOR,
) -> LimitObservation:
    """OpenCode errors: 429 passes Retry-After, 402 means no balance, 403 entitlement."""
    moment = _aware_utc(now) if now is not None else datetime.now(UTC)
    found_headers = _headers(headers)
    tokens = _error_tokens(body)
    message = _message(body)
    code = _status(status)
    if code is None:
        code = _body_status(body)
    entitlement = "entitlementerror" in tokens or "subscription_required" in tokens
    limit_reached = (
        code in {402, 429} or entitlement or bool(tokens & LIMIT_CODES) or _message_limit(message)
    )
    if code == 403 and not entitlement:
        limit_reached = False
    retry = _retry_after(found_headers, moment)
    kind = _limit_kind(tokens, message)
    if entitlement:
        kind = "entitlement"
    elif code == 402:
        kind = "credits"
    elif code == 429 and kind == "unknown":
        kind = "rate_limit"
    allow_retry = kind == "rate_limit"
    explicit = _reset_from_header(found_headers)
    return _finish(
        provider="opencode",
        limit_reached=limit_reached,
        tokens=tokens,
        status=code,
        retry=retry,
        now=moment,
        attempt=attempt,
        start=start,
        cap=cap,
        factor=factor,
        explicit_reset=explicit,
        kind=kind if limit_reached else None,
        allow_retry=allow_retry,
    )


classify_opencode_go = classify_opencode
classify_opencode_zen = classify_opencode


def classify_openrouter(
    status: int | str | None,
    headers: Mapping[str, str] | None = None,
    body: object = None,
    *,
    now: datetime | None = None,
    attempt: int = 0,
    start: timedelta = BACKOFF_START,
    cap: timedelta = BACKOFF_CAP,
    factor: int = BACKOFF_FACTOR,
) -> LimitObservation:
    """OpenRouter errors: 402 credits, 429 rate limits, 403 budgets with resets_at."""
    moment = _aware_utc(now) if now is not None else datetime.now(UTC)
    found_headers = _headers(headers)
    tokens = _error_tokens(body)
    message = _message(body)
    code = _status(status)
    if code is None:
        code = _body_status(body)
    metadata = _metadata(body)
    source = _limit_source(body)
    budget = source in _BUDGET_SOURCES
    if source == "openrouter_in_flight_budget" and code in {402, 429}:
        budget = True
    explicit = _instant(metadata.get("resets_at"))
    limit_reached = (
        code in {402, 429}
        or budget
        or "payment_required" in tokens
        or bool(tokens & LIMIT_CODES)
        or _message_limit(message)
    )
    if code == 403 and not budget:
        limit_reached = False
    retry = _retry_after(found_headers, moment)
    if explicit is None:
        reset = _reset_from_header(found_headers)
        if reset is not None and reset > moment:
            explicit = reset
    kind = _limit_kind(tokens, message)
    if code == 402 and not budget:
        kind = "credits"
    elif budget:
        kind = "spend_limit"
    elif code == 429 and kind == "unknown":
        kind = "rate_limit"
    allow_retry = kind == "rate_limit"
    used = _money(metadata.get("spend_usd"))
    limit = _money(metadata.get("limit_usd"))
    retryable = found_headers.get("x-should-retry", "").strip().lower() != "false"
    return _finish(
        provider="openrouter",
        limit_reached=limit_reached,
        tokens=tokens,
        status=code,
        retry=retry,
        now=moment,
        attempt=attempt,
        start=start,
        cap=cap,
        factor=factor,
        explicit_reset=explicit,
        kind=kind if limit_reached else None,
        used=used,
        limit=limit,
        retryable=retryable,
        allow_retry=allow_retry,
    )


def classify_error(
    provider: str,
    status: int | str | None,
    headers: Mapping[str, str] | None = None,
    body: object = None,
    *,
    now: datetime | None = None,
    attempt: int = 0,
    start: timedelta = BACKOFF_START,
    cap: timedelta = BACKOFF_CAP,
    factor: int = BACKOFF_FACTOR,
) -> LimitObservation:
    """Classifies a provider's limit error payload and headers.

    Only an explicit provider reset field or header becomes a renewal time. Retry-After is
    kept as a retry hint for a rate limit, never as a renewal. Otherwise the observation is
    ``unknown`` (or ``limited`` for a rate limit) with a growing ``next_check_at``.
    """
    name = provider.strip().lower()
    if name == "chatgpt" or name.startswith("openai") or name.startswith("codex"):
        return classify_openai(
            status, headers, body, now=now, attempt=attempt, start=start, cap=cap, factor=factor
        )
    if name == "claude" or name.startswith("anthropic"):
        return classify_anthropic(
            status, headers, body, now=now, attempt=attempt, start=start, cap=cap, factor=factor
        )
    if name.startswith("opencode"):
        return classify_opencode(
            status, headers, body, now=now, attempt=attempt, start=start, cap=cap, factor=factor
        )
    if name.startswith("openrouter"):
        return classify_openrouter(
            status, headers, body, now=now, attempt=attempt, start=start, cap=cap, factor=factor
        )
    moment = _aware_utc(now) if now is not None else datetime.now(UTC)
    found_headers = _headers(headers)
    tokens = _error_tokens(body)
    message = _message(body)
    code = _status(status)
    if code is None:
        code = _body_status(body)
    limit_reached = code in {402, 429} or bool(tokens & LIMIT_CODES) or _message_limit(message)
    kind = _limit_kind(tokens, message)
    if code == 429 and kind == "unknown":
        kind = "rate_limit"
    allow_retry = kind == "rate_limit"
    explicit = _reset_from_header(found_headers)
    return _finish(
        provider=provider,
        limit_reached=limit_reached,
        tokens=tokens,
        status=code,
        retry=_retry_after(found_headers, moment),
        now=moment,
        attempt=attempt,
        start=start,
        cap=cap,
        factor=factor,
        explicit_reset=explicit,
        kind=kind if limit_reached else None,
        allow_retry=allow_retry,
    )


classify_limit_error = classify_error


def _windows_json(windows: tuple[PlanWindow, ...]) -> str:
    def num(value: Decimal | None) -> str | None:
        return None if value is None else str(value)

    items = [
        {
            "name": window.name,
            "used": num(window.used),
            "remaining": num(window.remaining),
            "limit": num(window.limit),
            "unit": window.unit,
            "renews_at": None if window.renews_at is None else window.renews_at.isoformat(),
            "status": safe_status(window.status),
            "percent": num(window.percent),
            "key": window.key,
        }
        for window in windows
    ]
    return json.dumps(items, separators=(",", ":"), sort_keys=True)


def _windows_from_json(value: object) -> tuple[PlanWindow, ...]:
    raw = value
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError as exc:
            raise ValueError("the stored plan windows are not valid JSON") from exc
    if not isinstance(raw, list):
        raise ValueError("the stored plan windows must be a list")
    windows: list[PlanWindow] = []
    for item in raw:
        if not isinstance(item, Mapping):
            raise ValueError("a stored plan window must be an object")
        node = _as_mapping(item)
        name = node.get("name")
        unit = node.get("unit")
        status = node.get("status")
        key = node.get("key")
        if not isinstance(name, str) or not name:
            raise ValueError("a stored plan window needs a name")
        windows.append(
            PlanWindow(
                name=name,
                used=_decimal(node.get("used")),
                remaining=_decimal(node.get("remaining")),
                limit=_decimal(node.get("limit")),
                unit=unit if isinstance(unit, str) and unit else "usd",
                renews_at=_instant(node.get("renews_at")),
                status=status if isinstance(status, str) and status else "ok",
                percent=_decimal(node.get("percent")),
                key=key if isinstance(key, str) else "",
            )
        )
    return tuple(windows)


def safe_status(value: object) -> str:
    """A short lowercase status token, never arbitrary provider text."""
    if isinstance(value, str):
        cleaned = value.strip().lower().replace("_", "-")
        if _SAFE_STATUS.fullmatch(cleaned):
            return cleaned
    return "unknown"


def safe_code(value: object) -> str | None:
    """A known limit code or an HTTP status, never arbitrary provider text."""
    if not isinstance(value, str):
        return None
    cleaned = value.strip().lower()
    if cleaned in LIMIT_CODES:
        return cleaned
    if cleaned.isdigit() and 100 <= int(cleaned) <= 599:
        return cleaned
    return None


def safe_kind(value: object) -> str | None:
    """A typed limit kind, never arbitrary provider text."""
    if not isinstance(value, str):
        return None
    cleaned = value.strip().lower()
    return cleaned if cleaned in _KINDS else None


def _snapshot_of_row(row: asyncpg.Record) -> PlanSnapshot:
    state_raw = row["state"]
    try:
        state = PlanState(str(state_raw))
    except ValueError as exc:
        raise ValueError(f"unknown stored plan state {state_raw!r}") from exc
    revision = row["revision"]
    return PlanSnapshot(
        connection_id=row["connection_id"],
        provider=row["provider"],
        windows=_windows_from_json(row["windows"]),
        observed_at=row["observed_at"],
        plan=row["plan"],
        source=row["source"],
        state=state,
        limit_reached=bool(row["limit_reached"]),
        renews_at=row["renews_at"],
        next_check_at=row["next_check_at"],
        attempts=int(row["attempts"]),
        error=row["error"],
        detail=row["detail"],
        ran_out=bool(row["ran_out"]),
        ran_out_at=row["ran_out_at"],
        code=row["code"],
        kind=row["kind"],
        revision=int(revision) if revision is not None else 0,
    )


def _lease_key(connection_id: uuid.UUID) -> int:
    digest = hashlib.sha256(b"heimdall:plan_usage:" + connection_id.bytes).digest()
    return int.from_bytes(digest[:8], "big", signed=True)


class PlanUsageStore:
    """Latest plan usage snapshot per connection, in PostgreSQL."""

    def __init__(
        self,
        pool: Database,
        *,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        backoff: BackoffSchedule = DEFAULT_BACKOFF,
    ) -> None:
        self._pool = pool
        self._clock = clock
        self._backoff = backoff

    @property
    def backoff(self) -> BackoffSchedule:
        return self._backoff

    def _now(self) -> datetime:
        return _aware_utc(self._clock())

    @staticmethod
    def _uuid(connection_id: uuid.UUID | str | None) -> uuid.UUID:
        if connection_id is None:
            raise invalid("A plan snapshot needs a connection.")
        if isinstance(connection_id, uuid.UUID):
            return connection_id
        try:
            return uuid.UUID(str(connection_id))
        except (ValueError, AttributeError) as exc:
            raise invalid("That connection id is not valid.") from exc

    @staticmethod
    def _arguments(
        snapshot: PlanSnapshot, connection_id: uuid.UUID, attempts: int
    ) -> tuple[Any, ...]:
        return (
            connection_id,
            snapshot.provider,
            snapshot.state.value,
            snapshot.limit_reached,
            snapshot.observed_at,
            snapshot.renews_at,
            snapshot.next_check_at,
            attempts,
            snapshot.plan,
            snapshot.source,
            _windows_json(snapshot.windows),
            None,
            snapshot.detail if snapshot.detail in EARLY_MARKS else None,
            safe_code(snapshot.code),
            safe_kind(snapshot.kind),
            snapshot.ran_out,
            snapshot.observed_at if proves_used_up(snapshot) else None,
        )

    @staticmethod
    def _returned(
        snapshot: PlanSnapshot, row: asyncpg.Record, connection_id: uuid.UUID, attempts: int
    ) -> PlanSnapshot:
        revision = row["revision"]
        return replace(
            snapshot,
            connection_id=connection_id,
            attempts=attempts,
            error=None,
            detail=None,
            code=safe_code(snapshot.code),
            kind=safe_kind(snapshot.kind),
            revision=int(revision) if revision is not None else 0,
            ran_out_at=row["ran_out_at"],
        )

    async def record(self, snapshot: PlanSnapshot) -> PlanSnapshot:
        """Writes the latest snapshot for its connection, in one transaction.

        An older observation never replaces a newer one.
        """
        connection_id = self._uuid(snapshot.connection_id)
        if not snapshot.provider.strip():
            raise invalid("A plan snapshot needs a provider.")
        attempts = max(0, snapshot.attempts)
        try:
            async with self._pool.acquire() as conn, conn.transaction():
                row = await conn.fetchrow(
                    _RECORD_SQL, *self._arguments(snapshot, connection_id, attempts)
                )
                if row is None:
                    existing = await conn.fetchrow(
                        f"SELECT {_PLAN_COLUMNS} FROM core.plan_usage"  # noqa: S608
                        " WHERE connection_id = $1",
                        connection_id,
                    )
                    if existing is None:
                        raise missing("connection")
                    return _snapshot_of_row(existing)
        except asyncpg.ForeignKeyViolationError as exc:
            raise missing("connection") from exc
        return self._returned(snapshot, row, connection_id, attempts)

    async def record_refresh(
        self, snapshot: PlanSnapshot, *, previous: PlanSnapshot | None = None
    ) -> PlanSnapshot | None:
        """Write a background refresh only when nothing newer changed the row first.

        Returns the stored snapshot, or None when a newer observation won.
        """
        connection_id = self._uuid(snapshot.connection_id)
        if not snapshot.provider.strip():
            raise invalid("A plan snapshot needs a provider.")
        attempts = max(0, snapshot.attempts)
        args = self._arguments(snapshot, connection_id, attempts)
        if previous is None:
            sql = _REFRESH_NEW_SQL
            values = args
        else:
            sql = _REFRESH_PREVIOUS_SQL
            values = (*args, previous.revision)
        try:
            async with self._pool.acquire() as conn, conn.transaction():
                row = await conn.fetchrow(sql, *values)
        except asyncpg.ForeignKeyViolationError as exc:
            raise missing("connection") from exc
        if row is None:
            return None
        return self._returned(snapshot, row, connection_id, attempts)

    async def defer_refresh(
        self,
        connection_id: uuid.UUID | str,
        *,
        previous: PlanSnapshot,
        at: datetime,
        backoff: BackoffSchedule | None = None,
    ) -> PlanSnapshot | None:
        """Push a due snapshot's next check back with backoff after a failed refresh.

        Only the retry schedule and attempts change, and only while the row still has the
        revision that was read, so newer provider data is never overwritten.
        """
        wanted = self._uuid(connection_id)
        moment = _aware_utc(at)
        schedule = self._backoff if backoff is None else backoff
        attempt = max(0, previous.attempts)
        next_at = schedule.next_check_at(moment, attempt)
        async with self._pool.acquire() as conn, conn.transaction():
            row = await conn.fetchrow(_DEFER_SQL, wanted, next_at, attempt + 1, previous.revision)
        if row is None:
            return None
        return _snapshot_of_row(row)

    async def mark_due(
        self,
        connection_id: uuid.UUID | str,
        *,
        workspace: str,
        at: datetime | None = None,
    ) -> bool:
        """Ask for one early usage check of this workspace's connection.

        Only the next check time moves, at most once per ``MARK_DUE_GAP``, and less often
        while earlier such checks found the plan healthy (see ``EARLY_MARKS``). Nothing is
        written for a connection with no snapshot yet, as it is checked anyway.
        """
        wanted = self._uuid(connection_id)
        moment = self._now() if at is None else _aware_utc(at)
        done = await self._pool.execute(_MARK_DUE_SQL, wanted, workspace, moment, MARK_DUE_GAP)
        return str(done) == "UPDATE 1"

    @asynccontextmanager
    async def lease(self, connection_id: uuid.UUID | str) -> AsyncIterator[bool]:
        """A database advisory lock so two workers do not refresh one connection twice."""
        wanted = self._uuid(connection_id)
        key = _lease_key(wanted)
        async with self._pool.acquire() as conn:
            got = bool(await conn.fetchval("SELECT pg_try_advisory_lock($1)", key))
            try:
                yield got
            finally:
                if got:
                    await conn.fetchval("SELECT pg_advisory_unlock($1)", key)

    async def request_probe(
        self,
        connection_id: uuid.UUID | str,
        *,
        workspace: str | None = None,
        at: datetime | None = None,
        conn: asyncpg.pool.PoolConnectionProxy | None = None,
    ) -> PlanSnapshot:
        """Make a still-active unknown-renewal limit due now without clearing it or its attempts.

        An expired stored renewal is evaluated at ``at``: the connection no longer counts as
        limited, so the probe is refused as NOT_LIMITED instead of KNOWN_RESET_TIME.
        """
        wanted = self._uuid(connection_id)
        moment = self._now() if at is None else _aware_utc(at)
        held = contextlib.nullcontext(conn) if conn else self._pool.acquire()
        async with held as conn, conn.transaction():
            known = await conn.fetchval(
                "SELECT 1 FROM core.connections"
                " WHERE id = $1 AND ($2::text IS NULL OR workspace_id = $2)",
                wanted,
                workspace,
            )
            if known is None:
                raise missing("connection")
            row = await conn.fetchrow(
                f"SELECT {_PLAN_COLUMNS} FROM core.plan_usage"  # noqa: S608
                " WHERE connection_id = $1 FOR UPDATE",
                wanted,
            )
            if row is None:
                raise ApiError(
                    409,
                    "NOT_LIMITED",
                    "This connection is not limited, so there is nothing to try now.",
                )
            snapshot = _snapshot_of_row(row)
            if not snapshot.limit_reached:
                raise ApiError(
                    409,
                    "NOT_LIMITED",
                    "This connection is not limited, so there is nothing to try now.",
                )
            effective = effective_at(snapshot, moment, backoff=self._backoff)
            if not effective.limit_reached or effective.state is PlanState.OK:
                raise ApiError(
                    409,
                    "NOT_LIMITED",
                    "This connection is not limited, so there is nothing to try now.",
                )
            if effective.renews_at is not None:
                raise ApiError(
                    409,
                    "KNOWN_RESET_TIME",
                    "This connection has a known reset time, so it is tried automatically then.",
                )
            updated = await conn.fetchrow(_PROBE_SQL, wanted, moment)
            if updated is None:
                raise missing("connection")
            return _snapshot_of_row(updated)

    async def get(
        self,
        connection_id: uuid.UUID | str,
        *,
        workspace: str | None = None,
        at: datetime | None = None,
        raw: bool = False,
    ) -> PlanSnapshot | None:
        """One connection's snapshot, with expired limits cleared at ``at`` or now."""
        wanted = self._uuid(connection_id)
        row = await self._pool.fetchrow(
            f"SELECT {_PLAN_COLUMNS_P} FROM core.plan_usage p"  # noqa: S608
            " JOIN core.connections c ON c.id = p.connection_id"
            " WHERE p.connection_id = $1 AND ($2::text IS NULL OR c.workspace_id = $2)",
            wanted,
            workspace,
        )
        if row is None:
            return None
        snapshot = _snapshot_of_row(row)
        if raw:
            return snapshot
        return effective_at(snapshot, at if at is not None else self._now(), backoff=self._backoff)

    async def for_workspace(
        self, workspace: str, *, at: datetime | None = None, raw: bool = False
    ) -> list[PlanSnapshot]:
        """Every connection's snapshot in one workspace, in connection order."""
        moment = at if at is not None else self._now()
        rows = await self._pool.fetch(
            f"SELECT {_PLAN_COLUMNS_P} FROM core.plan_usage p"  # noqa: S608
            " JOIN core.connections c ON c.id = p.connection_id"
            " WHERE c.workspace_id = $1"
            " ORDER BY c.position, c.created_at, p.connection_id",
            workspace,
        )
        snapshots = [_snapshot_of_row(row) for row in rows]
        if raw:
            return snapshots
        return [effective_at(snapshot, moment, backoff=self._backoff) for snapshot in snapshots]


PlanStore = PlanUsageStore
