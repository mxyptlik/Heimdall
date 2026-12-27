"""The log of requests: which key asked, which model answered, why, and what it cost.

It never holds what was asked or answered. Calls Heimdall makes for itself, to see what kind of
work a request is, are left out; their cost stands with the request they were made for.
"""

import csv
import io
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query, Response
from pydantic import AwareDatetime

from .access import Access, Key, Person, missing
from .books import ledger_errors
from .db import Database
from .ledger import Ledger
from .money import nanos_to_usd
from .reader import API as READER
from .receipts import show_receipt

MOST_SHOWN = 100
MOST_SAVED = 10_000
State = Literal["running", "succeeded", "failed", "cancelled", "unknown"]

_ROWS = """
SELECT r.id, r.created_at, r.finished_at, r.state, r.error_code, r.api, r.requested_model,
  r.decision->>'reason' AS reason, r.decision->>'task' AS task,
  r.decision->'reader'->>'cost' AS reading_cost,
  r.api_key_id, k.name AS key_name, k.ending AS key_ending, a.*
FROM core.requests r
LEFT JOIN core.api_keys k ON k.id = r.api_key_id
LEFT JOIN LATERAL (
  SELECT (array_agg(t.model ORDER BY t.created_at DESC, t.state = 'released'))[1] AS model,
    count(*) AS tries,
    CASE WHEN count(*) = count(t.cost_nanos) THEN sum(t.cost_nanos)::bigint END AS cost_nanos,
    sum(t.input_tokens)::bigint AS input_tokens, sum(t.output_tokens)::bigint AS output_tokens
  FROM core.attempts t WHERE t.request_id = r.id
) a ON true
WHERE r.workspace_id = $1 AND r.api <> $2
  AND ($3::uuid IS NULL OR r.api_key_id = $3)
  AND ($4::text IS NULL OR r.state = $4)
  AND ($5::text IS NULL OR EXISTS (
    SELECT 1 FROM core.attempts t WHERE t.request_id = r.id AND t.model = $5))
  AND ($9::uuid IS NULL OR k.created_by = $9)
  AND ($6::timestamptz IS NULL OR r.created_at >= $6)
  AND ($7::uuid IS NULL OR (r.created_at, r.id) < (
    SELECT b.created_at, b.id FROM core.requests b WHERE b.id = $7 AND b.workspace_id = $1))
ORDER BY r.created_at DESC, r.id DESC LIMIT $8
"""


_MODELS = """
SELECT DISTINCT t.model FROM core.attempts t JOIN (
  SELECT id FROM core.requests WHERE workspace_id = $1 AND api <> $2
  ORDER BY created_at DESC, id DESC LIMIT 5000
) r ON r.id = t.request_id ORDER BY t.model
"""


class Filter:
    """What to show, newest first. `before` is the last request of the page before."""

    def __init__(
        self,
        key: uuid.UUID | None = None,
        state: State | None = None,
        model: Annotated[str | None, Query(max_length=200)] = None,
        since: AwareDatetime | None = None,
        before: uuid.UUID | None = None,
        person: uuid.UUID | None = None,
        limit: Annotated[int, Query(ge=1, le=MOST_SHOWN)] = 50,
    ) -> None:
        self.key, self.state, self.model = key, state, model
        self.since, self.before, self.limit = since, before, limit
        self.person = person


def _show(row: Any) -> dict[str, Any]:
    ended: datetime | None = row["finished_at"]
    key = None
    if row["api_key_id"] is not None:
        key = {
            "id": str(row["api_key_id"]),
            "name": row["key_name"],
            "ending": row["key_ending"],
        }
    return {
        "request_id": str(row["id"]),
        "created_at": row["created_at"].astimezone(UTC).isoformat(),
        "seconds": None if ended is None else round((ended - row["created_at"]).total_seconds(), 2),
        "key": key,
        "api": row["api"],
        "state": row["state"],
        "error": row["error_code"],
        "requested_model": row["requested_model"],
        "model": row["model"],
        "tries": row["tries"],
        "reason": row["reason"],
        "task": row["task"],
        "input_tokens": row["input_tokens"],
        "output_tokens": row["output_tokens"],
        # Null until the real cost is known. The most it could cost is counted meanwhile.
        "cost": None if row["cost_nanos"] is None else nanos_to_usd(row["cost_nanos"]),
        "reading_cost": row["reading_cost"],
    }


async def read_log(pool: Database, workspace: str, wanted: Filter) -> dict[str, Any]:
    async with pool.heavy(workspace):
        rows = await pool.fetch(
            _ROWS,
            workspace,
            READER,
            wanted.key,
            wanted.state,
            wanted.model,
            wanted.since,
            wanted.before,
            wanted.limit + 1,
            wanted.person,
        )
    shown = [_show(r) for r in rows[: wanted.limit]]
    more = len(rows) > wanted.limit
    return {
        "requests": shown,
        "currency": "USD",
        "next": shown[-1]["request_id"] if more else None,
    }


_COLUMNS = (
    "created_at", "request_id", "state", "error", "requested_model", "model", "task", "key",
    "input_tokens", "output_tokens", "cost", "reading_cost", "seconds",
)  # fmt: skip


_FORMULA = ("=", "+", "-", "@", "\t", "\r")


def _cell(value: Any) -> Any:
    """Spreadsheets run text that begins like this as a formula, and callers choose some of it."""
    return f"'{value}" if isinstance(value, str) and value.startswith(_FORMULA) else value


def to_csv(requests: list[dict[str, Any]]) -> str:
    text = io.StringIO()
    out = csv.writer(text)
    out.writerow(_COLUMNS)
    for each in requests:
        row = {**each, "key": each["key"] and each["key"]["name"]}
        out.writerow([_cell(row[c]) for c in _COLUMNS])
    return text.getvalue()


def log_routes(
    me: Callable[..., Any], access: Callable[[], Access], ledger: Callable[[], Ledger]
) -> APIRouter:
    """For people. Everyone in a workspace may read its log."""
    from .people import _private, database  # here, so that people.py may import this file

    routes = APIRouter(
        prefix="/v1/workspaces/{workspace}/requests", dependencies=[Depends(_private)]
    )
    Me = Annotated[Person, Depends(me)]

    @routes.get("")
    async def every(
        workspace: str, me: Me, wanted: Annotated[Filter, Depends(Filter)]
    ) -> dict[str, Any]:
        async with database():
            await access().workspace(me, workspace)
            return await read_log(ledger().pool, workspace, wanted)

    @routes.get("/csv")
    async def save(workspace: str, me: Me, wanted: Annotated[Filter, Depends(Filter)]) -> Response:
        """The latest requests as a file for a spreadsheet, with the same filters."""
        wanted.limit = MOST_SAVED
        async with database():
            await access().workspace(me, workspace)
            found = await read_log(ledger().pool, workspace, wanted)
        named = {
            "Content-Disposition": 'attachment; filename="heimdall-requests.csv"',
            "Cache-Control": "no-store",
        }
        return Response(to_csv(found["requests"]), media_type="text/csv", headers=named)

    @routes.get("/models")
    async def models(workspace: str, me: Me) -> dict[str, Any]:
        """The models in the latest requests, to choose from when filtering."""
        async with database():
            await access().workspace(me, workspace)
            async with ledger().pool.heavy(workspace):
                rows = await ledger().pool.fetch(_MODELS, workspace, READER)
        return {"models": [r["model"] for r in rows]}

    @routes.get("/{request_id}")
    async def one(workspace: str, request_id: uuid.UUID, me: Me) -> dict[str, Any]:
        async with database():
            await access().workspace(me, workspace)
            found = await ledger().receipt(workspace, request_id)
        if found is None:
            raise missing("request")
        return show_receipt(found)

    return routes


def key_log_route(key_used: Callable[..., Any], ledger: Callable[[], Ledger]) -> APIRouter:
    """For programs. A key that may only call sees only its own requests."""
    routes = APIRouter()

    @routes.get("/v1/requests")
    async def every(
        key: Annotated[Key, Depends(key_used)], wanted: Annotated[Filter, Depends(Filter)]
    ) -> dict[str, Any]:
        wanted.key = key.sees or wanted.key
        async with ledger_errors():
            return await read_log(ledger().pool, key.workspace, wanted)

    return routes
