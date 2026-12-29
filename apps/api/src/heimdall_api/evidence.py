"""What the stored evidence says about each model, by kind of work, for one workspace.

Stage 1 of docs/design-outcome-judge.md. It reads decisions, signs, reported results and costs,
never what was asked or answered, and changes no pick. The router chose who got which work, so
this is observation and not a comparison.
"""

import asyncio
import math
from collections import Counter
from collections.abc import Awaitable, Callable, Iterable
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends

from .access import Access, Person
from .db import Database
from .errors import ApiError
from .judge import judge_figures
from .ledger import Ledger
from .money import nanos_to_usd
from .reader import API as READER
from .signs import COMPLAINT, TROUBLE

type Period = Literal["week", "month", "quarter"]
_DAYS = {"week": 7, "month": 30, "quarter": 90}
MOST_REQUESTS = 20_000
"""Only the newest this many requests of the period are read."""
MOST_COUNTED = 10
"""Repeats are not independent: one key, and one conversation, counts this often in a bucket."""
MINIMUM = 30
"""Under this many counted samples, no rate is shown."""
MOST_AT_ONCE = 2
"""Reads running on one server. The pool is shared with model requests, which must get through."""
MOST_NAMED = 100
"""Rows of kinds that callers named. A caller can name any number of kinds."""
NOTE = (
    "This is observation, not a comparison: the router chose which model got which work."
    " Results are the ones callers reported."
)

# A kind is the reader's only if the first request that gave its work a kind was read, and it
# still has that kind: a caller can name a kind, and later requests carry it on.
_EVIDENCE = """
WITH recent AS MATERIALIZED (
  -- jsonb_to_record opens each stored decision once, not once for every field.
  SELECT id, task_id, api_key_id, created_at, signs, d.task, d.model, d.effort,
    d.task_from AS source
  FROM core.requests
  LEFT JOIN LATERAL jsonb_to_record(decision)
    AS d(task text, model text, effort text, task_from text) ON true
  WHERE workspace_id = $1 AND created_at >= $2 AND api <> $3 AND state = 'succeeded'
  ORDER BY created_at DESC, id DESC LIMIT $4
),
works AS MATERIALIZED (
  SELECT t.id, t.conversation, f.task, f.source
  FROM (SELECT DISTINCT task_id FROM recent WHERE task_id IS NOT NULL) w
  JOIN core.tasks t ON t.id = w.task_id AND t.workspace_id = $1
  LEFT JOIN LATERAL (
    SELECT q.decision->>'task' AS task, q.decision->>'task_from' AS source
    FROM core.requests q WHERE q.task_id = w.task_id AND q.decision->>'task' IS NOT NULL
    ORDER BY q.created_at, q.id LIMIT 1
  ) f ON true
),
seen AS MATERIALIZED (
  SELECT r.id, r.created_at, r.task, r.model, r.effort, r.api_key_id AS key,
    coalesce(w.conversation, r.id) AS conversation,
    CASE
      WHEN r.task IS NULL THEN NULL
      WHEN r.source IN ('reader', 'earlier') AND w.source = 'reader' AND w.task = r.task
        THEN 'reader'
      WHEN r.source = 'reader' AND r.task_id IS NULL THEN 'reader'
      ELSE 'caller'
    END AS origin,
    coalesce(o.tests, o.users) AS verdict, coalesce(o.judged, false) AS judged,
    r.signs IS NOT NULL AS followed,
    coalesce(r.signs && $5::text[], false) AS troubled,
    coalesce($6 = ANY(r.signs), false) AS complained,
    coalesce(a.cost, 0) AS cost
  FROM recent r
  LEFT JOIN works w ON w.id = r.task_id
  LEFT JOIN LATERAL (
    SELECT max(result) FILTER (WHERE source = 'tests') AS tests,
      max(result) FILTER (WHERE source = 'user') AS users,
      bool_or(source = 'judge') AS judged
    FROM core.outcomes WHERE request_id = r.id
  ) o ON true
  LEFT JOIN LATERAL (
    SELECT sum(coalesce(cost_nanos, CASE WHEN state = 'unknown' THEN held_nanos END)) AS cost
    FROM core.attempts WHERE request_id = r.id
  ) a ON true
),
-- Reports and signs are capped each on their own, so that requests with neither take no place:
-- first by conversation, then by key among what is left. No joins: estimates of these are poor.
talked AS (
  SELECT *,
    verdict IS NOT NULL AND row_number() OVER (
      PARTITION BY origin, task, model, effort, verdict IS NOT NULL, conversation
      ORDER BY created_at DESC, id DESC) <= $7 AS told,
    followed AND row_number() OVER (
      PARTITION BY origin, task, model, effort, followed, conversation
      ORDER BY created_at DESC, id DESC) <= $7 AS watched
  FROM seen
),
capped AS (
  SELECT *,
    told AND count(*) FILTER (WHERE told) OVER (
      PARTITION BY origin, task, model, effort, key ORDER BY created_at DESC, id DESC) <= $7
      AS counted,
    watched AND count(*) FILTER (WHERE watched) OVER (
      PARTITION BY origin, task, model, effort, key ORDER BY created_at DESC, id DESC) <= $7
      AS signed
  FROM talked
)
SELECT origin, task, model, effort,
  count(*) AS requests,
  count(*) FILTER (WHERE verdict IS NULL AND NOT troubled AND NOT complained) AS unknown,
  count(*) FILTER (WHERE judged) AS judge_reports,
  count(*) FILTER (WHERE counted) AS reports,
  count(*) FILTER (WHERE counted AND verdict = 'success') AS successes,
  coalesce(sum(cost) FILTER (WHERE counted), 0)::bigint AS cost,
  count(*) FILTER (WHERE signed) AS followed,
  count(*) FILTER (WHERE signed AND troubled) AS trouble,
  count(*) FILTER (WHERE signed AND complained) AS complaints
FROM capped
GROUP BY origin, task, model, effort
"""


class Limit:
    """Few heavy reads at once, decided before any of them takes a database connection."""

    def __init__(self) -> None:
        self._running: dict[tuple[str, str], asyncio.Task[Any]] = {}
        self._waiting: Counter[tuple[str, str]] = Counter()

    async def run(
        self, key: tuple[str, str], read: Callable[[], Awaitable[dict[str, Any]]]
    ) -> dict[str, Any]:
        """`key` is the workspace and the period. Callers asking the same share one read."""
        task = self._running.get(key)
        if task is None or task.cancelling():  # One being stopped is not joined.
            if len(self._running) >= MOST_AT_ONCE or any(w == key[0] for w, _ in self._running):
                raise ApiError(
                    429,
                    "REPORT_BUSY",
                    "Reports are being worked out. Please try again in a few seconds.",
                    retry_after=5,
                )
            task = self._running[key] = asyncio.ensure_future(read())
            task.add_done_callback(lambda _: self._running.pop(key, None))
        self._waiting[key] += 1
        try:
            return dict(await asyncio.shield(task))
        finally:
            self._waiting[key] -= 1
            if not self._waiting[key]:
                del self._waiting[key]
                if not task.done():  # Nobody wants it any more: stop it and free its place.
                    task.cancel()
                    await asyncio.wait([task])


def wilson(successes: int, n: int) -> tuple[float, float]:
    """The 95% Wilson score interval for a share. `n` must not be zero."""
    z = 1.959964
    share, spread = successes / n, z * z / n
    middle = (share + spread / 2) / (1 + spread)
    half = z * math.sqrt(share * (1 - share) / n + spread / (4 * n)) / (1 + spread)
    return max(0.0, middle - half), min(1.0, middle + half)


def _model(row: Any) -> dict[str, Any]:
    reports, successes, followed = row["reports"], row["successes"], row["followed"]
    enough = reports >= MINIMUM
    watched = followed >= MINIMUM
    return {
        "model": row["model"],
        "effort": row["effort"],
        "requests": row["requests"],
        "unknown": row["unknown"],
        "judge_reports": row["judge_reports"],
        "reports": reports,
        "successes": successes,
        "enough_data": enough,
        "pass_rate": round(successes / reports, 4) if enough else None,
        "interval": [round(x, 4) for x in wilson(successes, reports)] if enough else None,
        "cost_per_success": (
            nanos_to_usd(row["cost"] // successes) if enough and successes else None
        ),
        "followed": followed,
        "trouble": row["trouble"],
        "complaints": row["complaints"],
        "trouble_rate": round(row["trouble"] / followed, 4) if watched else None,
        "complaint_rate": round(row["complaints"] / followed, 4) if watched else None,
    }


def _best(models: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The one model with the highest pass rate among those with enough reports."""
    known = [m for m in models if m["enough_data"]]
    if not known:
        return None
    found = max(known, key=lambda m: (m["pass_rate"], m["reports"]))
    return {k: found[k] for k in ("model", "effort", "pass_rate", "interval", "cost_per_success")}


def named(rows: Iterable[Any]) -> tuple[list[dict[str, Any]], int]:
    """The most used rows of kinds that callers named, and how many rows were left out."""
    found = sorted(
        (r for r in rows if r["origin"] == "caller"),
        key=lambda r: (-r["requests"], r["task"], r["model"] or "", r["effort"] or ""),
    )
    kinds: dict[str, list[dict[str, Any]]] = {}
    for r in found[:MOST_NAMED]:
        kinds.setdefault(r["task"], []).append(_model(r))
    shown = [{"task": task, "models": models} for task, models in sorted(kinds.items())]
    return shown, max(0, len(found) - MOST_NAMED)


async def read_evidence(
    pool: Database, workspace: str, period: Period, most: int = MOST_REQUESTS
) -> dict[str, Any]:
    since = datetime.now(UTC) - timedelta(days=_DAYS[period])
    async with pool.acquire() as conn, conn.transaction(readonly=True):
        # A plan made without the values is far slower, and would be taken up after five reads.
        await conn.execute("SET LOCAL plan_cache_mode = force_custom_plan")
        rows = await conn.fetch(
            _EVIDENCE,
            workspace,
            since,
            READER,
            most,
            sorted(TROUBLE),
            COMPLAINT,
            MOST_COUNTED,
        )
        judged, judge_spend = await judge_figures(
            conn, workspace, since, wilson, READER, most, MOST_COUNTED
        )
    kinds: dict[str, list[dict[str, Any]]] = {}
    for r in sorted(rows, key=lambda r: (-r["requests"], r["model"] or "", r["effort"] or "")):
        if r["origin"] == "reader":  # Only those are judged.
            bucket = (r["task"], r["model"], r["effort"])
            kinds.setdefault(r["task"], []).append({**_model(r), "judge": judged.get(bucket)})
    caller_named, left_out = named(rows)
    total = sum(r["requests"] for r in rows)
    return {
        "currency": "USD",
        "period": period,
        "judge_spend": judge_spend,
        "since": since.isoformat(),
        "requests": total,
        "truncated": total >= most,
        "minimum_reports": MINIMUM,
        "most_per_key_or_conversation": MOST_COUNTED,
        "note": NOTE,
        "without_a_kind": sum(r["requests"] for r in rows if r["origin"] is None),
        "kinds": [
            {"task": task, "best": _best(models), "models": models}
            for task, models in sorted(kinds.items())
        ],
        "caller_named": caller_named,
        "caller_named_left_out": left_out,
    }


def evidence_routes(
    me: Callable[..., Any], access: Callable[[], Access], ledger: Callable[[], Ledger]
) -> APIRouter:
    """For people. Everyone in a workspace may see it, as they may its usage and log."""
    from .people import _private, database  # here, so that people.py may import this file

    routes = APIRouter(dependencies=[Depends(_private)])
    limit = Limit()

    @routes.get("/v1/workspaces/{workspace}/evidence")
    async def evidence(
        workspace: str, me: Annotated[Person, Depends(me)], period: Period = "month"
    ) -> dict[str, Any]:
        async with database():
            await access().workspace(me, workspace)
            return await limit.run(
                (workspace, period), lambda: read_evidence(ledger().pool, workspace, period)
            )

    return routes
