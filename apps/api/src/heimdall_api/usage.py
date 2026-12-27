"""What was spent over time, and by which model, key, person, kind of work or connection.

The amounts add up to what counts against the workspace's cap: a call whose real cost is not known
counts in full, and the calls Heimdall makes to see what kind of work a request is are included.
"""

import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends

from .access import Access, Key, Person
from .books import ledger_errors
from .db import Database
from .ledger import Ledger
from .money import nanos_to_usd
from .reader import API as READER
from .receipts import explain_connection

type Period = Literal["day", "week", "month", "year"]
type Group = Literal["model", "key", "person", "task", "connection"]
MOST_GROUPS = 100
# Split by connection, a request that no connection served stands under the last one tried, as
# its receipt does. It adds no cost, tokens or fallback.
_LAST_TRIED = """NOT EXISTS (SELECT 1 FROM core.attempts b WHERE b.request_id = r.id
    AND (b.state <> 'released' OR (b.created_at, b.id) > (a.created_at, a.id)))"""

_STEPS: dict[str, tuple[str, int]] = {
    "day": ("hour", 24),
    "week": ("day", 7),
    "month": ("day", 30),
    "year": ("month", 12),
}
"""The size of one bar, and how many there are. The last one is the hour, day or month now."""

_GROUPS: dict[str, str] = {
    "model": f"CASE WHEN r.api = '{READER}' THEN '{READER}' ELSE a.model END",
    "task": f"CASE WHEN r.api = '{READER}' THEN '{READER}' ELSE r.decision->>'task' END",
    "key": "r.api_key_id::text",
    "person": "k.created_by::text",
    "connection": "a.connection_id::text",
}

_USAGE = """
SELECT bucket, part, grouping(bucket) = 0 AS is_step, grouping(part) = 0 AS is_part,
  count(DISTINCT id) FILTER (WHERE api <> $2) AS requests,
  count(DISTINCT id) FILTER (WHERE api <> $2 AND state = 'failed') AS failed,
  count(DISTINCT id) FILTER (WHERE api <> $2 AND fallback) AS fallback_requests,
  coalesce(sum(cost), 0)::bigint AS cost,
  coalesce(sum(cost) FILTER (WHERE fallback), 0)::bigint AS fallback_cost,
  coalesce(sum(input_tokens), 0)::bigint AS input_tokens,
  coalesce(sum(output_tokens), 0)::bigint AS output_tokens,
  max(connection_id::text) AS connection_id,
  max(connection_provider) AS connection_provider,
  max(connection_reason) AS connection_reason,
  max(connection_paid_by) AS connection_paid_by,
  count(DISTINCT coalesce(connection_reason, '')) AS reasons,
  array_agg(DISTINCT concat(connection_reason, '|', connection_paid_by, '|', ran_out))
    FILTER (WHERE fallback) AS fallbacks
FROM (
  SELECT r.id, r.api, r.state, a.input_tokens, a.output_tokens, {part} AS part,
    date_trunc('{step}', r.created_at, 'UTC') AS bucket,
    coalesce(a.cost_nanos, CASE WHEN a.state = 'unknown' THEN a.held_nanos END) AS cost,
    coalesce(a.connection_fallback AND a.state <> 'released', false) AS fallback,
    a.connection_id, a.connection_provider, a.connection_reason, a.connection_paid_by,
    -- A move from one paid connection to another is not the plan running out.
    CASE WHEN r.decision->>'plan_ran_out' = 'true' AND 'use' IS DISTINCT FROM (
      SELECT b.connection_paid_by FROM core.attempts b
      WHERE b.request_id = r.id AND (b.created_at, b.id) < (a.created_at, a.id)
      ORDER BY b.created_at DESC, b.id DESC LIMIT 1
    ) THEN 'ran_out' END AS ran_out
  FROM core.requests r
  -- A released call was never billed, so that model did not do the work.
  LEFT JOIN core.attempts a ON a.request_id = r.id AND (a.state <> 'released' OR {refused})
  LEFT JOIN core.api_keys k ON k.id = r.api_key_id
  WHERE r.workspace_id = $1 AND r.created_at >= $3
    AND ($4::uuid IS NULL OR r.api_key_id = $4)
    AND ($5::uuid IS NULL OR k.created_by = $5)
) calls
GROUP BY GROUPING SETS ((bucket), (part), ())
"""

_NAMES = {
    "key": "SELECT id::text, name FROM core.api_keys WHERE id::text = ANY($1)",
    "person": "SELECT id::text, email AS name FROM core.accounts WHERE id::text = ANY($1)",
    "connection": "SELECT id::text, label AS name FROM core.connections WHERE id::text = ANY($1)",
}


def _starts(period: str, now: datetime) -> list[datetime]:
    """When each bar begins, oldest first."""
    step, count = _STEPS[period]
    if step == "month":
        months = [now.year * 12 + now.month - 1 - back for back in range(count)]
        return [datetime(m // 12, m % 12 + 1, 1, tzinfo=UTC) for m in reversed(months)]
    last = now.replace(minute=0, second=0, microsecond=0)
    size = timedelta(hours=1)
    if step == "day":
        last, size = last.replace(hour=0), timedelta(days=1)
    return [last - size * back for back in reversed(range(count))]


def _show(row: Any) -> dict[str, Any]:
    if row is None:
        return {
            "requests": 0,
            "failed": 0,
            "fallback_requests": 0,
            "cost": nanos_to_usd(0),
            "fallback_cost": nanos_to_usd(0),
            "input_tokens": 0,
            "output_tokens": 0,
        }
    counts = {
        name: row[name]
        for name in (
            "requests",
            "failed",
            "fallback_requests",
            "input_tokens",
            "output_tokens",
        )
    }
    return {
        **counts,
        "cost": nanos_to_usd(row["cost"]),
        "fallback_cost": nanos_to_usd(row["fallback_cost"]),
    }


async def read_usage(
    pool: Database,
    workspace: str,
    period: Period,
    by: Group,
    key: uuid.UUID | None = None,
    person: uuid.UUID | None = None,
) -> dict[str, Any]:
    starts = _starts(period, datetime.now(UTC))
    step = _STEPS[period][0]
    refused = _LAST_TRIED if by == "connection" else "false"
    query = _USAGE.format(part=_GROUPS[by], step=step, refused=refused)  # all fixed text
    async with pool.heavy(workspace):
        rows = await pool.fetch(query, workspace, READER, starts[0], key, person)
    parts = sorted(
        (r for r in rows if r["is_part"]),
        key=lambda r: (-r["cost"], -r["requests"], r["part"] is None, r["part"] or ""),
    )
    names: dict[str, str] = {}
    if by in _NAMES:
        ids = [r["part"] for r in parts if r["part"] is not None]
        names = {r["id"]: r["name"] for r in await pool.fetch(_NAMES[by], ids)}
    steps = {r["bucket"]: r for r in rows if r["is_step"]}
    total = next(r for r in rows if not r["is_step"] and not r["is_part"])

    def group(r: Any) -> dict[str, Any]:
        name = names.get(r["part"], r["part"])
        if by == "connection":
            provider = r["connection_provider"]
            # A group's reason is given only when every call in it has the same one.
            reason = r["connection_reason"] if r["reasons"] == 1 else None
            paid_by = r["connection_paid_by"]
            fallback = bool(r["fallback_requests"])
            present = (
                any(value is not None for value in (r["part"], provider, reason, paid_by))
                or fallback
            )
            if names.get(r["part"]) or provider is None:
                shown_name = name
            else:
                shown_name = provider
            why, _ = explain_connection(reason, paid_by, False, present=present)
            said = set()
            for pair in r["fallbacks"] or ():
                stored, paid, ran_out = pair.split("|")
                said.add(
                    explain_connection(stored or None, paid or None, True, ran_out=bool(ran_out))[1]
                )
            # Where they differ, say only what is true of all of them.
            fallback_why = None
            if said:
                fallback_why = (
                    said.pop() if len(said) == 1 else explain_connection(None, None, True)[1]
                )
            connection = {
                "id": r["part"],
                "provider": provider,
                "reason": reason,
                "paid_by": paid_by,
                "fallback": fallback,
                "why": why,
                "explanation": why,
                "fallback_why": fallback_why,
                "fallback_explanation": fallback_why,
            }
            return {
                "id": r["part"],
                "name": shown_name,
                "provider": provider,
                "reason": reason,
                "paid_by": paid_by,
                "fallback": fallback,
                "why": why,
                "explanation": why,
                "connection_explanation": why,
                "fallback_why": fallback_why,
                "fallback_explanation": fallback_why,
                "connection_fallback_explanation": fallback_why,
                "connection": connection,
                **_show(r),
            }
        return {"id": r["part"], "name": name, **_show(r)}

    return {
        "currency": "USD",
        "period": period,
        "step": step,
        "by": by,
        "total": _show(total),
        "steps": [{"at": at.isoformat(), **_show(steps.get(at))} for at in starts],
        # Null where no model answered, the work was not recognised, or no person made the key.
        "groups": [group(r) for r in parts[:MOST_GROUPS]],
        "groups_left_out": max(0, len(parts) - MOST_GROUPS),
    }


def usage_routes(
    me: Callable[..., Any], access: Callable[[], Access], ledger: Callable[[], Ledger]
) -> APIRouter:
    """For people. Everyone in a workspace may see its usage, as they may its log."""
    from .people import _private, database  # here, so that people.py may import this file

    routes = APIRouter(dependencies=[Depends(_private)])

    @routes.get("/v1/workspaces/{workspace}/usage")
    async def usage(
        workspace: str,
        me: Annotated[Person, Depends(me)],
        period: Period = "month",
        by: Group = "model",
        key: uuid.UUID | None = None,
        person: uuid.UUID | None = None,
    ) -> dict[str, Any]:
        async with database():
            await access().workspace(me, workspace)
            return await read_usage(ledger().pool, workspace, period, by, key, person)

    return routes


def key_usage_route(key_used: Callable[..., Any], ledger: Callable[[], Ledger]) -> APIRouter:
    """For programs. A key that may only call sees only its own usage, and none sees people."""
    routes = APIRouter()

    @routes.get("/v1/usage/history")
    async def history(
        used: Annotated[Key, Depends(key_used)],
        period: Period = "month",
        by: Literal["model", "key", "task", "connection"] = "model",
        key: uuid.UUID | None = None,
    ) -> dict[str, Any]:
        async with ledger_errors():
            return await read_usage(ledger().pool, used.workspace, period, by, used.sees or key)

    return routes
