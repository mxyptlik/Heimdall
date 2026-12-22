"""Reserve, then settle. The cap is enforced by one conditional database update.

A call holds its worst-case cost before it is sent. A known cost replaces the hold. An
unknown cost keeps the whole hold as spent, because silence never proves a call was free.
"""

import uuid
from dataclasses import dataclass
from typing import Literal

import asyncpg

RESPONSE_TTL_HOURS = 24


class OverCap(Exception):
    pass


class KeyReused(Exception):
    """The idempotency key was already used with a different request."""


class StillRunning(Exception):
    pass


class OutcomeUnknown(Exception):
    """The first call may have been billed and has no answer to return."""


class ResponseExpired(Exception):
    pass


@dataclass(frozen=True)
class Hold:
    request_id: uuid.UUID
    attempt_id: uuid.UUID


@dataclass(frozen=True)
class Replay:
    request_id: uuid.UUID
    response: bytes


@dataclass(frozen=True)
class Usage:
    cost_nanos: int
    served_model: str | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    cache_read_tokens: int | None = None
    cache_write_tokens: int | None = None


type FinalState = Literal["succeeded", "cancelled", "unknown"]


@dataclass(frozen=True)
class Ending:
    """How a request ended, whatever it cost."""

    state: FinalState
    error_code: str | None = None
    response: bytes | None = None


@dataclass(frozen=True)
class Lookup:
    """A call whose cost should be asked for again."""

    attempt_id: uuid.UUID
    generation_id: str
    age_seconds: float


@dataclass(frozen=True)
class Balance:
    cap_nanos: int
    held_nanos: int
    spent_nanos: int


class Ledger:
    def __init__(self, pool: asyncpg.Pool, lease_seconds: float) -> None:
        self._pool = pool
        self._lease = lease_seconds

    async def set_cap(self, workspace: str, cap_nanos: int) -> None:
        await self._pool.execute(
            "INSERT INTO core.workspaces (id, cap_nanos) VALUES ($1, $2)"
            " ON CONFLICT (id) DO UPDATE SET cap_nanos = excluded.cap_nanos",
            workspace,
            cap_nanos,
        )

    async def balance(self, workspace: str) -> Balance:
        row = await self._pool.fetchrow(
            "SELECT cap_nanos, held_nanos, spent_nanos FROM core.workspaces WHERE id = $1",
            workspace,
        )
        if row is None:
            raise LookupError("unknown workspace")
        return Balance(row["cap_nanos"], row["held_nanos"], row["spent_nanos"])

    async def reserve(
        self,
        workspace: str,
        model: str,
        hold_nanos: int,
        body_hash: bytes,
        key: str | None,
        api: str,
    ) -> Hold | Replay:
        """Claim the key and hold the money together, or do neither."""
        hold = Hold(uuid.uuid4(), uuid.uuid4())
        async with self._pool.acquire(timeout=10) as conn, conn.transaction():
            claimed = await conn.fetchval(
                "INSERT INTO core.requests"
                " (id, workspace_id, idempotency_key, body_hash, requested_model, state, api)"
                " VALUES ($1, $2, $3, $4, $5, 'running', $6)"
                " ON CONFLICT (workspace_id, idempotency_key) DO NOTHING RETURNING id",
                hold.request_id,
                workspace,
                key,
                body_hash,
                model,
                api,
            )
            if claimed is None:
                return await self._earlier(conn, workspace, key, body_hash)
            held = await conn.fetchval(
                "UPDATE core.workspaces SET held_nanos = held_nanos + $2"
                " WHERE id = $1 AND held_nanos + spent_nanos + $2 <= cap_nanos RETURNING id",
                workspace,
                hold_nanos,
            )
            if held is None:
                raise OverCap  # rolls the claim back, so the key stays usable
            await conn.execute(
                "INSERT INTO core.attempts"
                " (id, request_id, workspace_id, model, state, held_nanos, lease_expires_at)"
                " VALUES ($1, $2, $3, $4, 'held', $5, now() + make_interval(secs => $6))",
                hold.attempt_id,
                hold.request_id,
                workspace,
                model,
                hold_nanos,
                self._lease,
            )
        return hold

    @staticmethod
    async def _earlier(
        conn: asyncpg.pool.PoolConnectionProxy, workspace: str, key: str | None, body_hash: bytes
    ) -> Replay:
        row = await conn.fetchrow(
            "SELECT id, body_hash, state, response,"
            " response_expires_at <= now() AS expired FROM core.requests"
            " WHERE workspace_id = $1 AND idempotency_key = $2",
            workspace,
            key,
        )
        if row is None:  # the first call was just released; a retry will succeed
            raise StillRunning
        if row["body_hash"] != body_hash:
            raise KeyReused
        if row["state"] == "running":
            raise StillRunning
        if row["state"] != "succeeded":
            raise OutcomeUnknown
        if row["response"] is None or row["expired"]:
            raise ResponseExpired
        return Replay(row["id"], row["response"])

    async def accepted(self, hold: Hold, generation_id: str) -> None:
        """Note the provider's id at once, so even a crash leaves a way to find the cost."""
        await self._pool.execute(
            "UPDATE core.attempts SET provider_request_id = $2 WHERE id = $1",
            hold.attempt_id,
            generation_id,
        )

    async def settle(self, hold: Hold, usage: Usage, ending: Ending) -> None:
        """Replace the hold with the real cost, even if a crash sweep already ran."""
        async with self._pool.acquire(timeout=10) as conn, conn.transaction():
            attempt = await self._lock(conn, hold.attempt_id)
            if attempt["state"] not in ("held", "unknown"):
                return
            await self._charge(conn, attempt, usage, "response")
            await self._end(conn, hold.request_id, ending)

    async def settle_unknown(self, hold: Hold, ending: Ending) -> None:
        """The call may have been billed: count the whole hold as spent."""
        async with self._pool.acquire(timeout=10) as conn, conn.transaction():
            attempt = await self._lock(conn, hold.attempt_id)
            if attempt["state"] not in ("held", "unknown"):
                return
            await self._mark_unknown(conn, attempt)
            await self._end(conn, hold.request_id, ending)

    async def due_lookups(self) -> list[Lookup]:
        rows = await self._pool.fetch(
            "SELECT id, provider_request_id,"
            " extract(epoch FROM now() - created_at)::float8 AS age FROM core.attempts"
            " WHERE state = 'unknown' AND provider_request_id IS NOT NULL"
            " AND next_lookup_at <= now() AND created_at > now() - interval '24 hours'"
            " ORDER BY next_lookup_at LIMIT 20"
        )
        return [Lookup(r["id"], r["provider_request_id"], r["age"]) for r in rows]

    async def postpone(self, lookup: Lookup) -> None:
        await self._pool.execute(
            "UPDATE core.attempts SET lookups = lookups + 1,"
            " next_lookup_at = now() + least(5 * power(2, lookups), 3600) * interval '1 second'"
            " WHERE id = $1",
            lookup.attempt_id,
        )

    async def correct(self, lookup: Lookup, usage: Usage) -> None:
        """Replace an assumed cost with the one the provider later confirmed."""
        async with self._pool.acquire(timeout=10) as conn, conn.transaction():
            attempt = await self._lock(conn, lookup.attempt_id)
            if attempt["state"] == "unknown":
                await self._charge(conn, attempt, usage, "lookup")

    async def release(self, hold: Hold, error_code: str) -> None:
        """The call certainly cost nothing: free the hold and let the key be retried."""
        async with self._pool.acquire(timeout=10) as conn, conn.transaction():
            attempt = await self._lock(conn, hold.attempt_id)
            if attempt["state"] not in ("held", "unknown"):
                return
            await self._move(conn, attempt, 0)
            await conn.execute(
                "UPDATE core.attempts SET state = 'released', cost_nanos = 0,"
                " finished_at = now() WHERE id = $1",
                hold.attempt_id,
            )
            await conn.execute(
                "UPDATE core.requests SET state = 'failed', error_code = $2,"
                " idempotency_key = NULL, finished_at = now() WHERE id = $1",
                hold.request_id,
                error_code,
            )

    async def sweep(self) -> int:
        """Count calls abandoned by a crash as spent, and drop expired answers."""
        swept = 0
        async with self._pool.acquire(timeout=10) as conn:
            while True:
                async with conn.transaction():
                    attempt = await conn.fetchrow(
                        "SELECT * FROM core.attempts"
                        " WHERE state = 'held' AND lease_expires_at <= now()"
                        " ORDER BY lease_expires_at LIMIT 1 FOR UPDATE SKIP LOCKED"
                    )
                    if attempt is None:
                        break
                    await self._mark_unknown(conn, attempt)
                    ending = Ending("unknown", "ABANDONED")
                    await self._end(conn, attempt["request_id"], ending)
                    swept += 1
            await conn.execute(
                "UPDATE core.requests SET response = NULL"
                " WHERE response IS NOT NULL AND response_expires_at <= now()"
            )
        return swept

    @staticmethod
    async def _lock(
        conn: asyncpg.pool.PoolConnectionProxy, attempt_id: uuid.UUID
    ) -> asyncpg.Record:
        row = await conn.fetchrow(
            "SELECT * FROM core.attempts WHERE id = $1 FOR UPDATE", attempt_id
        )
        if row is None:
            raise LookupError("unknown attempt")
        return row

    @staticmethod
    async def _move(
        conn: asyncpg.pool.PoolConnectionProxy, attempt: asyncpg.Record, cost_nanos: int
    ) -> None:
        was_held = attempt["state"] == "held"
        await conn.execute(
            "UPDATE core.workspaces SET held_nanos = held_nanos - $2,"
            " spent_nanos = spent_nanos + $3 WHERE id = $1",
            attempt["workspace_id"],
            attempt["held_nanos"] if was_held else 0,
            cost_nanos if was_held else cost_nanos - attempt["held_nanos"],
        )

    async def _charge(
        self,
        conn: asyncpg.pool.PoolConnectionProxy,
        attempt: asyncpg.Record,
        usage: Usage,
        source: Literal["response", "lookup"],
    ) -> None:
        await self._move(conn, attempt, usage.cost_nanos)
        await conn.execute(
            "UPDATE core.attempts SET state = 'settled', cost_nanos = $2, cost_source = $3,"
            " served_model = coalesce($4, served_model), input_tokens = $5, output_tokens = $6,"
            " cache_read_tokens = $7, cache_write_tokens = $8,"
            " finished_at = coalesce(finished_at, now()) WHERE id = $1",
            attempt["id"],
            usage.cost_nanos,
            source,
            usage.served_model,
            usage.input_tokens,
            usage.output_tokens,
            usage.cache_read_tokens,
            usage.cache_write_tokens,
        )

    async def _mark_unknown(
        self, conn: asyncpg.pool.PoolConnectionProxy, attempt: asyncpg.Record
    ) -> None:
        if attempt["state"] == "held":
            await self._move(conn, attempt, attempt["held_nanos"])
            await conn.execute(
                "UPDATE core.attempts SET state = 'unknown', finished_at = now(),"
                " next_lookup_at = now() + interval '2 seconds' WHERE id = $1",
                attempt["id"],
            )

    @staticmethod
    async def _end(
        conn: asyncpg.pool.PoolConnectionProxy, request_id: uuid.UUID, ending: Ending
    ) -> None:
        await conn.execute(
            "UPDATE core.requests SET state = $2, error_code = $3, finished_at = now(),"
            " response = CASE WHEN idempotency_key IS NULL THEN NULL ELSE $4::bytea END,"
            " response_expires_at = now() + make_interval(hours => $5) WHERE id = $1",
            request_id,
            ending.state,
            ending.error_code,
            ending.response,
            RESPONSE_TTL_HOURS,
        )
