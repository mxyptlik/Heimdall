"""Background plan usage refresh, safe API shapes and limit-observation hooks.

Integration assumptions
------------------------
- The background refresher is started in ``app.create_app``'s lifespan alongside the offer
  refresher. It is enabled by ``HEIMDALL_OFFER_INTERVAL_S`` (0 turns both background jobs off),
  and uses the same interval as the refresh cadence.
- Provider keys are decrypted only with ``ConnectionStore.secret_for`` (or ``serving`` for the
  serving path). A key is never logged or returned by this module.
- OpenCode Go and OpenRouter have documented usage endpoints. Other providers stay unknown
  until a serving error is observed; no renewal time is guessed for them.
- Serving errors: ``calls.Calls`` accepts ``observe_refusal`` and calls it on every
  ``ProviderRefused`` before deciding whether to fall back. ``app.create_app`` wires it to
  ``record_call_refusal``. Callers that have the full provider headers/body should call
  ``record_limit_observation`` directly so the classifier can use them.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from collections.abc import Callable, Mapping
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import httpx

from .books import DB_ERRORS
from .connections import Connection, ConnectionStore, show_connection
from .plan_usage import (
    BACKOFF_CAP,
    BACKOFF_FACTOR,
    BACKOFF_START,
    DEFAULT_BACKOFF,
    EARLY_MARKS,
    BackoffSchedule,
    LimitObservation,
    PlanSnapshot,
    PlanState,
    PlanUsageStore,
    PlanWindow,
    classify_error,
    fetch_opencode_go_usage,
    fetch_openrouter_credits,
    parse_opencode_serving_usage,
    proves_used_up,
    refusal_proves_used_up,
    safe_code,
    safe_kind,
    safe_status,
)
from .provider import ProviderRefused
from .refresh import DEFAULT_INTERVAL

log = logging.getLogger("heimdall")

USAGE_PROVIDERS = frozenset({"opencode-go", "openrouter"})
"""Providers with a documented usage endpoint. Other providers are error-based only."""
PLAN_USAGE_CHECK_SECONDS = 60.0
"""How often the background loop looks for connections that are due."""
PLAN_USAGE_MAX_INTERVAL = timedelta(hours=24)


def supports_plan_usage(provider: str) -> bool:
    """Whether a provider has a documented usage source that can be fetched."""
    return provider in USAGE_PROVIDERS


def _aware(value: datetime) -> datetime:
    if value.tzinfo is None:
        raise ValueError("a time must have a timezone")
    return value.astimezone(UTC)


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC).isoformat()
    return value.astimezone(UTC).isoformat()


def _decimal(value: Decimal | None) -> str | None:
    return None if value is None else str(value)


def _marked_early(snapshot: PlanSnapshot) -> bool:
    """Only ``mark_due`` puts a time on a healthy row with no failed check."""
    return (
        snapshot.next_check_at is not None
        and snapshot.state is PlanState.OK
        and not snapshot.limit_reached
        and snapshot.attempts == 0
    )


def _renewed(previous: PlanSnapshot, snapshot: PlanSnapshot, moment: datetime) -> bool:
    """Whether a window passed its reset time and its usage went down.

    An idle window can report a new reset time again and again, so a passed time alone is
    not taken as a renewal.
    """
    percents = {window.name: window.percent for window in snapshot.windows}
    for window in previous.windows:
        if window.renews_at is None or window.renews_at > moment:
            continue
        old, new = window.percent, percents.get(window.name)
        if old is None or new is None or new < old:
            return True
    return False


def _early_mark(
    previous: PlanSnapshot | None, snapshot: PlanSnapshot, moment: datetime
) -> str | None:
    """The count of healthy early checks to store with this reading."""
    if (
        previous is None
        or previous.limit_reached
        or snapshot.limit_reached
        or previous.state is not snapshot.state
        or _renewed(previous, snapshot, moment)
    ):
        return None
    if not _marked_early(previous):
        return previous.detail
    count = EARLY_MARKS.index(previous.detail) + 1 if previous.detail in EARLY_MARKS else 0
    return EARLY_MARKS[min(count, len(EARLY_MARKS) - 1)]


def show_plan_window(window: PlanWindow) -> dict[str, Any]:
    """One plan window as safe JSON. Money and percentages stay exact decimal text."""
    return {
        "name": window.name,
        "key": window.key,
        "used": _decimal(window.used),
        "remaining": _decimal(window.remaining),
        "limit": _decimal(window.limit),
        "unit": window.unit,
        "renews_at": _iso(window.renews_at),
        "resets_at": _iso(window.renews_at),
        "status": safe_status(window.status),
        "percent": _decimal(window.percent),
    }


def show_plan_snapshot(
    snapshot: PlanSnapshot | None,
    *,
    provider: str,
    connection_id: uuid.UUID | str | None = None,
) -> dict[str, Any]:
    """The safe plan usage for one connection: no keys, no ciphertext, no guesses."""
    if snapshot is None:
        return {
            "connection_id": None if connection_id is None else str(connection_id),
            "provider": provider,
            "state": PlanState.UNKNOWN.value,
            "limit_reached": False,
            "observed_at": None,
            "renews_at": None,
            "resets_at": None,
            "next_check_at": None,
            "attempts": 0,
            "plan": None,
            "source": "unknown",
            "windows": [],
            "code": None,
            "kind": None,
            "used": None,
            "remaining": None,
            "limit": None,
            "ran_out_at": None,
        }
    return {
        "connection_id": None if snapshot.connection_id is None else str(snapshot.connection_id),
        "provider": snapshot.provider,
        "state": snapshot.state.value,
        "limit_reached": snapshot.limit_reached,
        "observed_at": _iso(snapshot.observed_at),
        "renews_at": _iso(snapshot.renews_at),
        "resets_at": _iso(snapshot.renews_at),
        "next_check_at": _iso(snapshot.next_check_at),
        "attempts": snapshot.attempts,
        "plan": snapshot.plan,
        "source": snapshot.source,
        "windows": [show_plan_window(window) for window in snapshot.windows],
        "code": safe_code(snapshot.code),
        "kind": safe_kind(snapshot.kind),
        "used": _decimal(snapshot.used),
        "remaining": _decimal(snapshot.remaining),
        "limit": _decimal(snapshot.limit),
        "ran_out_at": _iso(snapshot.ran_out_at) if proves_used_up(snapshot) else None,
    }


def show_connection_plan(connection: Connection, snapshot: PlanSnapshot | None) -> dict[str, Any]:
    """A connection's public metadata plus its safe plan usage.

    The snapshot fields are also placed at the top level (as well as under ``usage``) so a
    reader can use either shape without changing existing connection metadata.
    """
    shown = show_connection(connection)
    usage = show_plan_snapshot(snapshot, provider=connection.provider, connection_id=connection.id)
    return {
        **shown,
        "supported": supports_plan_usage(connection.provider),
        **{name: value for name, value in usage.items() if name != "provider"},
        "usage": usage,
    }


class PlanUsageRefresher:
    """Fetches plan usage for enabled connections whose provider documents it."""

    def __init__(
        self,
        connections: ConnectionStore,
        plans: PlanUsageStore,
        client: httpx.AsyncClient,
        *,
        interval: timedelta = DEFAULT_INTERVAL,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        urls: Mapping[str, str] | None = None,
        backoff: BackoffSchedule = DEFAULT_BACKOFF,
    ) -> None:
        if interval < timedelta(0):
            raise ValueError("the plan usage interval must not be negative")
        self._connections = connections
        self._plans = plans
        self._client = client
        self._interval = min(interval, PLAN_USAGE_MAX_INTERVAL)
        self._clock = clock
        self._urls = dict(urls or {})
        self._backoff = backoff
        self._no_snapshot_retries: dict[uuid.UUID, tuple[datetime, int]] = {}
        """Failed first refreshes, keyed by connection, for this refresher instance only.

        A connection with no plan_usage row yet would otherwise be retried on every loop tick.
        Entries follow the configured backoff and are cleared on success or removal. The map is
        per process and per instance: each worker process backs off its own first failure once
        before its entry exists, while persisted snapshots still use database CAS.
        """

    def _now(self) -> datetime:
        return _aware(self._clock())

    def _due(self, snapshot: PlanSnapshot, moment: datetime) -> bool:
        if snapshot.next_check_at is not None and snapshot.next_check_at > moment:
            return False
        if _marked_early(snapshot):
            return True
        if snapshot.renews_at is not None and snapshot.renews_at <= moment:
            return True
        if snapshot.limit_reached or snapshot.state in {
            PlanState.LIMITED,
            PlanState.EXHAUSTED,
            PlanState.UNKNOWN,
        }:
            return snapshot.renews_at is None or snapshot.renews_at <= moment
        if snapshot.observed_at is None:
            return True
        return moment - snapshot.observed_at >= self._interval

    async def _fetch(self, connection: Connection, key: str, moment: datetime) -> PlanSnapshot:
        url = self._urls.get(connection.provider)
        if connection.provider == "opencode-go":
            if url is not None:
                return await fetch_opencode_go_usage(
                    self._client,
                    key,
                    connection_id=connection.id,
                    at=moment,
                    url=url,
                    backoff=self._backoff,
                )
            return await fetch_opencode_go_usage(
                self._client,
                key,
                connection_id=connection.id,
                at=moment,
                backoff=self._backoff,
            )
        if connection.provider == "openrouter":
            if url is not None:
                return await fetch_openrouter_credits(
                    self._client,
                    key,
                    connection_id=connection.id,
                    at=moment,
                    url=url,
                )
            return await fetch_openrouter_credits(
                self._client,
                key,
                connection_id=connection.id,
                at=moment,
            )
        raise ValueError(f"no usage source for provider {connection.provider!r}")

    def _schedule_unknown(
        self,
        snapshot: PlanSnapshot,
        previous: PlanSnapshot | None,
        moment: datetime,
    ) -> PlanSnapshot:
        """Keep growing backoff for a used-up plan whose renewal time is unknown."""
        if not snapshot.limit_reached or snapshot.renews_at is not None:
            return snapshot
        attempt = 0
        if previous is not None and previous.limit_reached and previous.renews_at is None:
            attempt = previous.attempts + 1
        return replace(
            snapshot,
            attempts=attempt,
            next_check_at=self._backoff.next_check_at(moment, attempt),
        )

    def _retry_pending(self, connection_id: uuid.UUID, moment: datetime) -> bool:
        retry = self._no_snapshot_retries.get(connection_id)
        return retry is not None and retry[0] > moment

    def _delay_without_snapshot(self, connection_id: uuid.UUID, moment: datetime) -> None:
        """Remember a failed first refresh and schedule its next attempt with backoff."""
        retry = self._no_snapshot_retries.get(connection_id)
        attempts = 0 if retry is None else retry[1]
        next_at = self._backoff.next_check_at(moment, attempts)
        self._no_snapshot_retries[connection_id] = (next_at, attempts + 1)

    def _clear_no_snapshot_retry(self, connection_id: uuid.UUID) -> None:
        self._no_snapshot_retries.pop(connection_id, None)

    async def _delay_after_failure(
        self, connection: Connection, previous: PlanSnapshot, moment: datetime
    ) -> None:
        """Schedule the next check with backoff without overwriting newer provider data."""
        try:
            await self._plans.defer_refresh(
                connection.id,
                previous=previous,
                at=moment,
                backoff=self._backoff,
            )
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.warning(
                "plan usage retry scheduling failed for %s (%s): %s",
                connection.provider,
                connection.id,
                type(exc).__name__,
            )

    async def run_due(self, at: datetime | None = None) -> list[PlanSnapshot]:
        """Checks due connections and stores their latest snapshots.

        A failure for one connection is logged (without its key) and never stops the others.
        A failed refresh follows the configured backoff instead of retrying every loop tick,
        using the snapshot row's CAS when one exists and this refresher's own retry schedule
        when the first refresh for a connection fails with no row yet.
        """
        moment = self._now() if at is None else _aware(at)
        if not self._connections.available:
            return []
        stored: list[PlanSnapshot] = []
        enabled = await self._connections.enabled()
        enabled_ids = {connection.id for connection in enabled}
        for connection_id in list(self._no_snapshot_retries):
            if connection_id not in enabled_ids:
                self._clear_no_snapshot_retry(connection_id)
        for connection in enabled:
            if not supports_plan_usage(connection.provider):
                continue
            previous: PlanSnapshot | None = None
            try:
                async with self._plans.lease(connection.id) as leased:
                    if not leased:
                        continue
                    previous = await self._plans.get(
                        connection.id,
                        workspace=connection.workspace,
                        at=moment,
                        raw=True,
                    )
                    if previous is None:
                        if self._retry_pending(connection.id, moment):
                            continue
                    else:
                        self._clear_no_snapshot_retry(connection.id)
                        if not self._due(previous, moment):
                            continue
                    key = await self._connections.secret_for(connection.workspace, connection.id)
                    snapshot = await self._fetch(connection, key, moment)
                    snapshot = self._schedule_unknown(snapshot, previous, moment)
                    snapshot = replace(snapshot, detail=_early_mark(previous, snapshot, moment))
                    written = await self._plans.record_refresh(snapshot, previous=previous)
                    self._clear_no_snapshot_retry(connection.id)
                    if written is not None:
                        stored.append(written)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                log.warning(
                    "plan usage refresh failed for %s (%s): %s",
                    connection.provider,
                    connection.id,
                    type(exc).__name__,
                )
                if previous is not None:
                    await self._delay_after_failure(connection, previous, moment)
                else:
                    self._delay_without_snapshot(connection.id, moment)
                continue
        return stored


async def keep_plan_usage(
    refresher: PlanUsageRefresher,
    *,
    check_seconds: float = PLAN_USAGE_CHECK_SECONDS,
) -> None:
    """Refresh plan usage on a background loop; cancelled and awaited on app shutdown."""
    if check_seconds <= 0:
        raise ValueError("the plan usage check interval must be positive")
    while True:
        try:
            await refresher.run_due()
        except DB_ERRORS as exc:
            log.warning("plan usage refresh failed: %s", type(exc).__name__)
        except Exception:
            log.exception("plan usage refresh failed unexpectedly")
        await asyncio.sleep(check_seconds)


def snapshot_from_limit(
    observation: LimitObservation,
    *,
    connection_id: uuid.UUID | str | None,
    provider: str,
    at: datetime,
    previous: PlanSnapshot | None = None,
) -> PlanSnapshot | None:
    """Turns a classified limit observation into a storable snapshot, or None if not a limit."""
    if not observation.limit_reached:
        return None
    moment = _aware(at)
    if observation.renews_at is not None:
        attempts = 0
    else:
        attempts = (previous.attempts + 1) if previous is not None else 1
    return PlanSnapshot(
        connection_id=connection_id,
        provider=provider,
        windows=(),
        observed_at=moment,
        plan=previous.plan if previous is not None and previous.plan else provider,
        source="error",
        state=observation.state,
        limit_reached=True,
        renews_at=observation.renews_at,
        next_check_at=observation.next_check_at,
        attempts=attempts,
        error=None,
        detail=None,
        code=safe_code(observation.code),
        kind=safe_kind(observation.kind),
    )


async def record_limit_observation(
    store: PlanUsageStore,
    *,
    connection_id: uuid.UUID | str | None,
    provider: str,
    status: int | str | None,
    headers: Mapping[str, str] | None = None,
    body: object = None,
    at: datetime | None = None,
    backoff: BackoffSchedule | None = None,
    start: timedelta = BACKOFF_START,
    cap: timedelta = BACKOFF_CAP,
    factor: int = BACKOFF_FACTOR,
) -> PlanSnapshot | None:
    """Records a 402/403/429 limit response for a connection.

    Only an explicit provider reset becomes a renewal; Retry-After is a retry hint and
    everything else uses the growing ``next_check_at`` backoff. Returns None when the
    response is not a limit response (nothing is written then).
    """
    if connection_id is None:
        return None
    moment = datetime.now(UTC) if at is None else _aware(at)
    schedule = backoff or BackoffSchedule(start=start, factor=factor, cap=cap)
    previous = await store.get(connection_id, at=moment)
    attempt = previous.attempts if previous is not None else 0
    observation = classify_error(
        provider,
        status,
        headers,
        body,
        now=moment,
        attempt=attempt,
        start=schedule.start,
        cap=schedule.cap,
        factor=schedule.factor,
    )
    snapshot = snapshot_from_limit(
        observation,
        connection_id=connection_id,
        provider=provider,
        at=moment,
        previous=previous,
    )
    if snapshot is None:
        return None
    code = int(status) if isinstance(status, str) and status.isdigit() else status
    proven = isinstance(code, int) and refusal_proves_used_up(provider, code, body=body)
    return await store.record(replace(snapshot, ran_out=proven))


async def record_connection_limit(
    store: PlanUsageStore,
    connection: Connection,
    *,
    status: int | str | None,
    headers: Mapping[str, str] | None = None,
    body: object = None,
    at: datetime | None = None,
    backoff: BackoffSchedule | None = None,
) -> PlanSnapshot | None:
    """Records a limit response for a known connection."""
    return await record_limit_observation(
        store,
        connection_id=connection.id,
        provider=connection.provider,
        status=status,
        headers=headers,
        body=body,
        at=at,
        backoff=backoff,
    )


async def record_provider_refusal(
    store: PlanUsageStore,
    connection: Connection,
    refused: ProviderRefused,
    *,
    headers: Mapping[str, str] | None = None,
    body: object = None,
    at: datetime | None = None,
    backoff: BackoffSchedule | None = None,
) -> PlanSnapshot | None:
    """Records a ProviderRefused response for a known connection.

    Adapters preserve a short reason and may preserve the provider's response body on
    ``ProviderRefused``. The classifier reads explicit reset metadata from it; nothing raw is
    stored.
    """
    if body is None:
        if refused.body is not None:
            body = refused.body
        elif refused.reason:
            body = {"error": {"message": refused.reason}}
    return await record_connection_limit(
        store,
        connection,
        status=refused.status,
        headers=headers if headers is not None else refused.headers,
        body=body,
        at=at,
        backoff=backoff,
    )


async def record_call_refusal(
    store: PlanUsageStore,
    *,
    connection_id: uuid.UUID | str | None,
    provider: str | None,
    status: int | None,
    reason: str | None = None,
    headers: Mapping[str, str] | None = None,
    body: object = None,
    at: datetime | None = None,
    backoff: BackoffSchedule | None = None,
) -> PlanSnapshot | None:
    """Call-site adapter for ``Calls``, which knows a plan's connection id and provider."""
    if connection_id is None or not provider:
        return None
    if body is None:
        if reason:
            body = {"error": {"message": reason}}
    return await record_limit_observation(
        store,
        connection_id=connection_id,
        provider=provider,
        status=status,
        headers=headers,
        body=body,
        at=at,
        backoff=backoff,
    )


async def record_serving_usage(
    store: PlanUsageStore,
    *,
    connection_id: uuid.UUID | str | None,
    provider: str | None,
    workspace: str | None,
    usage: Mapping[str, object],
    at: datetime | None = None,
) -> bool:
    """Check an OpenCode Go plan's usage soon when a reply was billed to the paid balance."""
    if connection_id is None or provider != "opencode-go" or workspace is None:
        return False
    if parse_opencode_serving_usage(usage).billing_source != "balance":
        return False
    return await store.mark_due(connection_id, workspace=workspace, at=at)


async def record_call_success(
    store: PlanUsageStore,
    *,
    connection_id: uuid.UUID | str | None,
    provider: str | None,
    at: datetime | None = None,
) -> PlanSnapshot | None:
    """Clear an error-based UNKNOWN or LIMITED limit after a successful serving call.

    Explicit known renewals and usage-endpoint snapshots are left for their own renewal or
    refresh. Attempts and safe error fields are cleared on the newer success snapshot.
    """
    if connection_id is None or not provider:
        return None
    moment = datetime.now(UTC) if at is None else _aware(at)
    previous = await store.get(connection_id, at=moment)
    if previous is None:
        return None
    if not previous.limit_reached or previous.source not in {"error", "unknown"}:
        return None
    if previous.windows:
        return None
    if previous.state not in {PlanState.UNKNOWN, PlanState.LIMITED}:
        return None
    if previous.renews_at is not None:
        return None
    return await store.record(
        PlanSnapshot(
            connection_id=connection_id,
            provider=provider,
            windows=(),
            observed_at=moment,
            plan=previous.plan or provider,
            source="serving",
            state=PlanState.OK,
            limit_reached=False,
            renews_at=None,
            next_check_at=None,
            attempts=0,
            error=None,
            detail=None,
            code=None,
            kind=None,
        )
    )
