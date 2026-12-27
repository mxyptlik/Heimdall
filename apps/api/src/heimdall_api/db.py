"""Database pool and forward-only migrations, kept apart from the TypeScript tables."""

import asyncio
import hashlib
from collections import Counter
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import asyncpg

from .errors import ApiError

_PACKAGED = Path(__file__).parent / "migrations"
_SOURCE = Path(__file__).parents[2] / "migrations"
_LOCK = 7_203_114_902
# A migration may take far longer than a request's statement may. It still may not wait long for
# a table's lock: everything asking for the table after it would wait too.
_MIGRATION_S = 3600
_LOCK_WAIT = "10s"


ACQUIRE_S = 5
# Lists and totals can each run for as long as a statement may. They wait their turn here, holding
# no connection, so that the rest of the pool stays free for model requests.
HEAVY_AT_ONCE = 4
HEAVY_PER_WORKSPACE = 2
HEAVY_WAIT_S = 10
DB_ERRORS = (
    OSError,
    TimeoutError,
    asyncpg.PostgresConnectionError,
    asyncpg.InterfaceError,
    asyncpg.InternalClientError,  # raised when a connection dies between two steps
    asyncpg.exceptions.InsufficientResourcesError,  # too many connections, disk or memory full
    asyncpg.exceptions.OperatorInterventionError,  # shutting down, starting, statement timeout
    asyncpg.exceptions.TransactionRollbackError,  # deadlock, serialization
    asyncpg.exceptions.LockNotAvailableError,
    asyncpg.exceptions.IdleInTransactionSessionTimeoutError,
    asyncpg.exceptions.IdleSessionTimeoutError,
    asyncpg.exceptions.ReadOnlySQLTransactionError,  # writing to a standby during a failover
    asyncpg.exceptions.PostgresSystemError,
    asyncpg.exceptions.ObjectNotInPrerequisiteStateError,  # not accepting connections
    asyncpg.exceptions.InvalidCatalogNameError,  # the database is not there
    asyncpg.exceptions.InvalidAuthorizationSpecificationError,  # the login is refused
)
"""The database cannot be used now, wherever only the database can have raised these. A fault in
a statement or in the data is not one of them."""
ANY_DB_ERRORS = (*DB_ERRORS, asyncpg.PostgresError)
"""For work that must go on, or tidy up, whatever the database said."""
NOT_AN_OUTAGE: tuple[type[Exception], ...] = (
    asyncpg.DataError,  # a value that cannot be sent or stored is a fault here
    asyncpg.exceptions._base.DataError,
)
BUSY_RETRY_S = 5
_BUSY_SAYS = {
    "DATABASE_UNAVAILABLE": "The server is busy. Please try again in a few seconds.",
    "LEDGER_UNAVAILABLE": "Spending cannot be checked, so nothing was sent.",
}


def busy_reply(code: str = "DATABASE_UNAVAILABLE") -> ApiError:
    """The one answer for a database that cannot be used now: try again, nothing was billed."""
    return ApiError(503, code, _BUSY_SAYS[code], retry_after=BUSY_RETRY_S)


BATCH = 1000
BATCHES = 20
"""A clean-up changes at most this much in one pass; the next pass goes on."""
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
        self._heavy = asyncio.Semaphore(HEAVY_AT_ONCE)
        self._heavy_of: dict[str, asyncio.Semaphore] = {}
        self._heavy_callers: Counter[str] = Counter()

    @asynccontextmanager
    async def heavy(self, workspace: str) -> AsyncIterator[None]:
        """A turn to run a read that may be slow. Every list or total over requests needs one."""
        own = self._heavy_of.setdefault(workspace, asyncio.Semaphore(HEAVY_PER_WORKSPACE))
        self._heavy_callers[workspace] += 1
        held: list[asyncio.Semaphore] = []
        try:
            try:
                async with asyncio.timeout(HEAVY_WAIT_S):
                    for turn in (own, self._heavy):
                        await turn.acquire()
                        held.append(turn)
            except TimeoutError as exc:
                message = "Reports are being worked out. Please try again in a few seconds."
                raise ApiError(429, "REPORT_BUSY", message, retry_after=5) from exc
            yield
        finally:
            for turn in held:
                turn.release()
            self._heavy_callers[workspace] -= 1
            if not self._heavy_callers[workspace]:
                del self._heavy_callers[workspace], self._heavy_of[workspace]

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

    async def batched(self, sql: str, *args: Any) -> None:
        """Run a clean-up in short statements, so that a large backlog still shrinks.

        The last parameter of `sql` is the most rows one statement may change.
        """
        for _ in range(BATCHES):
            done = await self.execute(sql, *args, BATCH)
            if int(done.rsplit(" ", 1)[-1]) < BATCH:
                return

    def terminate(self) -> None:
        self._pool.terminate()

    async def close(self) -> None:
        await self._pool.close()


async def _nothing(_: object) -> None:
    """Nothing here changes a connection's settings, so there is nothing to put back.

    The usual reset is one more message for every statement. An open transaction is still undone.
    """


async def _open(*args: Any, **kwargs: Any) -> Any:
    """A server that cannot be reached is a lost connection, whatever the system calls it."""
    try:
        return await asyncpg.connect(*args, **kwargs)
    except (ConnectionError, TimeoutError):
        raise
    except OSError as exc:  # A name not found, or several addresses that all failed.
        raise ConnectionError(str(exc)) from exc


async def connect(url: str) -> Database:
    return Database(
        await asyncpg.create_pool(
            url,
            min_size=1,
            max_size=10,
            timeout=5,
            command_timeout=10,
            reset=_nothing,
            connect=_open,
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
