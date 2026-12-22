"""Reserve, then settle. The cap is enforced by one conditional database update.

A call holds its worst-case cost before it is sent. A known cost replaces the hold. An
unknown cost keeps the whole hold as spent, because silence never proves a call was free.
"""

import uuid
from dataclasses import dataclass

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
    provider_request_id: str | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None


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
        self, workspace: str, model: str, hold_nanos: int, body_hash: bytes, key: str | None
    ) -> Hold | Replay:
        """Claim the key and hold the money together, or do neither."""
        hold = Hold(uuid.uuid4(), uuid.uuid4())
        async with self._pool.acquire(timeout=10) as conn, conn.transaction():
            claimed = await conn.fetchval(
                "INSERT INTO core.requests"
                " (id, workspace_id, idempotency_key, body_hash, requested_model, state)"
                " VALUES ($1, $2, $3, $4, $5, 'running')"
                " ON CONFLICT (workspace_id, idempotency_key) DO NOTHING RETURNING id",
                hold.request_id,
                workspace,
                key,
                body_hash,
                model,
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

    async def settle(self, hold: Hold, usage: Usage, response: bytes) -> None:
        """Replace the hold with the real cost, even if a crash sweep already ran."""
        async with self._pool.acquire(timeout=10) as conn, conn.transaction():
            attempt = await self._lock(conn, hold)
            if attempt["state"] not in ("held", "unknown"):
                return
            await self._move(conn, attempt, usage.cost_nanos)
            await conn.execute(
                "UPDATE core.attempts SET state = 'settled', cost_nanos = $2, served_model = $3,"
                " provider_request_id = $4, input_tokens = $5, output_tokens = $6,"
                " finished_at = now() WHERE id = $1",
                hold.attempt_id,
                usage.cost_nanos,
                usage.served_model,
                usage.provider_request_id,
                usage.input_tokens,
                usage.output_tokens,
            )
            await self._succeed(conn, hold, response)

    async def settle_unknown(
        self, hold: Hold, error_code: str, response: bytes | None = None
    ) -> None:
        """The call may have been billed: count the whole hold as spent."""
        async with self._pool.acquire(timeout=10) as conn, conn.transaction():
            attempt = await self._lock(conn, hold)
            if attempt["state"] not in ("held", "unknown"):
                return
            await self._mark_unknown(conn, attempt, error_code)
            if response is not None:
                await self._succeed(conn, hold, response)

    async def release(self, hold: Hold, error_code: str) -> None:
        """The call certainly cost nothing: free the hold and let the key be retried."""
        async with self._pool.acquire(timeout=10) as conn, conn.transaction():
            attempt = await self._lock(conn, hold)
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
                    await self._mark_unknown(conn, attempt, "ABANDONED")
                    swept += 1
            await conn.execute(
                "UPDATE core.requests SET response = NULL"
                " WHERE response IS NOT NULL AND response_expires_at <= now()"
            )
        return swept

    @staticmethod
    async def _lock(conn: asyncpg.pool.PoolConnectionProxy, hold: Hold) -> asyncpg.Record:
        row = await conn.fetchrow(
            "SELECT * FROM core.attempts WHERE id = $1 FOR UPDATE", hold.attempt_id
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

    async def _mark_unknown(
        self, conn: asyncpg.pool.PoolConnectionProxy, attempt: asyncpg.Record, error_code: str
    ) -> None:
        if attempt["state"] == "held":
            await self._move(conn, attempt, attempt["held_nanos"])
            await conn.execute(
                "UPDATE core.attempts SET state = 'unknown', finished_at = now() WHERE id = $1",
                attempt["id"],
            )
        await conn.execute(
            "UPDATE core.requests SET state = 'unknown', error_code = $2, finished_at = now()"
            " WHERE id = $1",
            attempt["request_id"],
            error_code,
        )

    @staticmethod
    async def _succeed(conn: asyncpg.pool.PoolConnectionProxy, hold: Hold, response: bytes) -> None:
        await conn.execute(
            "UPDATE core.requests SET state = 'succeeded', error_code = NULL, finished_at = now(),"
            " response = CASE WHEN idempotency_key IS NULL THEN NULL ELSE $2::bytea END,"
            " response_expires_at = now() + make_interval(hours => $3) WHERE id = $1",
            hold.request_id,
            response,
            RESPONSE_TTL_HOURS,
        )
