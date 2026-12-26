"""Database pool and forward-only migrations, kept apart from the TypeScript tables."""

import hashlib
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import asyncpg

_PACKAGED = Path(__file__).parent / "migrations"
_SOURCE = Path(__file__).parents[2] / "migrations"
_LOCK = 7_203_114_902
# A migration may take far longer than a request's statement may. It still may not wait long for
# a table's lock: everything asking for the table after it would wait too.
_MIGRATION_S = 3600
_LOCK_WAIT = "10s"


ACQUIRE_S = 5
_CONNECTION_LOST = (
    ConnectionError,
    asyncpg.PostgresConnectionError,
    asyncpg.InterfaceError,
    asyncpg.InternalClientError,  # raised when a connection dies between two steps
)


class Database:
    """A pool that never waits without limit.

    The pool's own shortcuts wait for ever to tidy up a connection that has gone silent. Acquiring
    with a time limit also limits the tidying up.
    """

    def __init__(self, pool: asyncpg.Pool) -> None:
        self._pool = pool

    def acquire(self, *, timeout: float = ACQUIRE_S) -> asyncpg.pool.PoolAcquireContext:
        return self._pool.acquire(timeout=timeout)

    async def _run[T](self, work: Callable[[asyncpg.pool.PoolConnectionProxy], Awaitable[T]]) -> T:
        """Tries again if a pooled connection was already dead, as after a database restart.

        Use it only for statements that may safely run twice.
        """
        try:
            async with self.acquire() as conn:
                return await work(conn)
        except _CONNECTION_LOST:
            async with self.acquire() as conn:
                return await work(conn)

    async def fetch(self, sql: str, *args: Any) -> list[asyncpg.Record]:
        return await self._run(lambda conn: conn.fetch(sql, *args))

    async def fetchrow(self, sql: str, *args: Any) -> asyncpg.Record | None:
        return await self._run(lambda conn: conn.fetchrow(sql, *args))

    async def fetchval(self, sql: str, *args: Any) -> Any:
        return await self._run(lambda conn: conn.fetchval(sql, *args))

    async def execute(self, sql: str, *args: Any) -> str:
        return str(await self._run(lambda conn: conn.execute(sql, *args)))

    def terminate(self) -> None:
        self._pool.terminate()

    async def close(self) -> None:
        await self._pool.close()


async def _nothing(_: object) -> None:
    """Nothing here changes a connection's settings, so there is nothing to put back.

    The usual reset is one more message for every statement. An open transaction is still undone.
    """


async def connect(url: str) -> Database:
    return Database(
        await asyncpg.create_pool(
            url, min_size=1, max_size=10, timeout=5, command_timeout=10, reset=_nothing
        )
    )


async def migrate(pool: Database) -> None:
    directory = _PACKAGED if _PACKAGED.is_dir() else _SOURCE
    files = sorted(directory.glob("*.sql"))
    if not files:
        raise RuntimeError("no migrations found")
    async with pool.acquire() as conn, conn.transaction():
        # Another server may be migrating, for as long as that takes.
        await conn.execute(f"SELECT pg_advisory_xact_lock({_LOCK})", timeout=_MIGRATION_S)
        await conn.execute(f"SET LOCAL lock_timeout = '{_LOCK_WAIT}'")
        await conn.execute("CREATE SCHEMA IF NOT EXISTS core")
        await conn.execute(
            "CREATE TABLE IF NOT EXISTS core.migrations"
            " (name text PRIMARY KEY, sha256 text NOT NULL, applied_at timestamptz DEFAULT now())"
        )
        applied = {
            r["name"]: r["sha256"] for r in await conn.fetch("SELECT * FROM core.migrations")
        }
        for file in files:
            sql = file.read_text(encoding="utf-8")
            digest = hashlib.sha256(sql.encode()).hexdigest()
            if file.name in applied:
                if applied[file.name] != digest:
                    raise RuntimeError(f"migration {file.name} changed after it was applied")
                continue
            await conn.execute(sql, timeout=_MIGRATION_S)
            await conn.execute(
                "INSERT INTO core.migrations (name, sha256) VALUES ($1, $2)", file.name, digest
            )
