"""Reserve, then settle. The cap is enforced by one conditional database update.

A call holds its worst-case cost before it is sent. A known cost replaces the hold. An
unknown cost keeps the whole hold as spent, because silence never proves a call was free.
"""

import asyncio
import hashlib
import json
import uuid
from collections.abc import Awaitable, Callable, Collection
from contextlib import suppress
from dataclasses import dataclass, field
from typing import Any, Literal

import asyncpg

from .db import ANY_DB_ERRORS, BATCH, Database

RESPONSE_TTL_HOURS = 24
PAID_WAIT_S = 4.0
"""The longest a refused fallback waits for plan calls to let go of their holds."""

type Pause = Callable[[float], Awaitable[bool]]
"""Waits that many seconds, or less and answers True when the caller has left."""


class OverCap(Exception):
    may_free = False
    """Only holds of plan calls still running stand in the way, so room may open shortly."""


class OverKeyLimit(OverCap):
    """The workspace has money left, but this key may not spend more of it."""


class OverOwnLimit(OverCap):
    """The call would pass the workspace's limit for spending on its own provider keys."""


class Suspended(Exception):
    """The workspace was suspended after the call was let in."""


class KeyRevoked(Exception):
    """The API key stopped working after the call was let in."""


class TooManyRunning(Exception):
    """The workspace already has its limit of calls in progress."""


class KeyReused(Exception):
    """The idempotency key was already used with a different request."""


class StillRunning(Exception):
    pass


class OutcomeUnknown(Exception):
    """The first call may have been billed and has no answer to return."""


class ResponseExpired(Exception):
    pass


MOST_TASKS_SHOWN = 200

_REFUSALS: dict[str, type[Exception]] = {
    "HD001": Suspended,
    "HD002": KeyRevoked,
    "HD003": OverCap,
    "HD004": OverKeyLimit,
    "HD005": TooManyRunning,
    "HD006": LookupError,
    "HD007": OverOwnLimit,
}


@dataclass(frozen=True)
class Hold:
    request_id: uuid.UUID
    attempt_id: uuid.UUID
    api_key: uuid.UUID | None = None
    """The key that asked, which must still work when the money is held."""


@dataclass(frozen=True)
class Attribution:
    """A snapshot of the connection that served an attempt, so history survives deletion."""

    connection_id: uuid.UUID | None = None
    provider: str | None = None
    reason: str | None = None
    paid_by: str | None = None
    fallback: bool = False

    def is_empty(self) -> bool:
        return (
            self.connection_id is None
            and self.provider is None
            and self.reason is None
            and self.paid_by is None
            and not self.fallback
        )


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
    billing_source: str | None = None
    """Who the provider says paid, such as "go" for a plan's allowance. None if it did not."""


type FinalState = Literal["succeeded", "cancelled", "unknown"]
type CostSource = Literal["response", "lookup", "calculated"]


@dataclass(frozen=True)
class Ending:
    """How a request ended, whatever it cost."""

    state: FinalState
    error_code: str | None = None
    response: bytes | None = None
    signs: tuple[str, ...] = ()
    """What the answer itself shows about how it went."""


@dataclass(frozen=True)
class Work:
    """What a request means for the log of tasks in its conversation."""

    current: uuid.UUID | None
    """The task going on until now, if there was one."""
    starts: bool
    """Whether another one starts here."""
    kind: str | None
    started_as: str | None
    sure: float | None
    said: bool
    """Whether the user said something, rather than a tool."""
    signs: tuple[str, ...] | None = None
    """What this request shows about the one before it. None when it shows nothing."""
    turns: int = 0
    """How many answers the conversation holds, to tell a next step from a second try."""


Before = tuple[str, str | None, str | None] | tuple[str, str | None, str | None, uuid.UUID | None]
"""The model, effort and task (and optionally connection) a conversation was on."""


@dataclass(frozen=True)
class Session:
    """Which model a conversation is to stay on, and which connection served it."""

    key: bytes
    model: str
    effort: str | None
    task: str | None
    before: Before | None = None
    """The model, effort, task and connection it was on, to go back to if this call is refused."""
    work: Work | None = None
    connection_id: uuid.UUID | None = None
    """The provider connection serving this conversation, if known."""


@dataclass
class ConnectionMemory:
    """The sticky connection memory one request reads and writes in core.session_connections.

    ``before`` is S0: the committed pre-request connection, ignoring another request's pending
    write. ``snapshot_revision`` is the row's revision when read (None when there was no row),
    and ``revision`` is the revision this request currently owns after writing, or None when it
    does not own the row. ``attempted`` holds the connections actually tried in this request.
    ``allowed_providers`` is the effective workspace+key connection allowlist (None means any),
    ``named_connection`` is the connection the caller named, and ``ticket`` orders concurrent
    claims so an older request never clobbers a newer one.
    """

    key: bytes
    before: uuid.UUID | None = None
    snapshot_revision: int | None = None
    revision: int | None = None
    snapshotted: bool = False
    connection_id: uuid.UUID | None = None
    attempted: set[uuid.UUID] = field(default_factory=set)
    workspace: str = ""
    allowed_providers: frozenset[str] | None = None
    named_connection: uuid.UUID | None = None
    api_key: uuid.UUID | None = None
    own: bytes | None = None
    """Where this conversation's last successful connection is also noted, once it has an answer.

    ``key`` is the opening's, which conversations that open alike share.
    """
    own_connection: uuid.UUID | None = None
    """What was noted there before this request."""
    ticket: int | None = None
    pin_model: str | None = None
    pin_effort: str | None = None
    pin_task: str | None = None
    pin_task_id: uuid.UUID | None = None
    pin_connection_id: uuid.UUID | None = None
    pin_desired: bool = False
    pin_written: bool = False

    def mark_attempted(self, connection_id: uuid.UUID | None) -> None:
        if connection_id is not None:
            self.attempted.add(connection_id)


def own_key(answered: bytes) -> bytes:
    """A key no older server looks under: it would take its row for the conversation's own."""
    return hashlib.sha256(b"own-connection" + answered).digest()


@dataclass(frozen=True)
class Lookup:
    """A call whose cost should be asked for again."""

    attempt_id: uuid.UUID
    generation_id: str
    age_seconds: float
    workspace_id: str | None = None
    connection_id: uuid.UUID | None = None
    provider: str | None = None


@dataclass(frozen=True)
class Balance:
    cap_nanos: int
    held_nanos: int
    spent_nanos: int
    of_key: bool = False
    """Whether this is one API key's own limit rather than the workspace's cap."""
    own_key: bool = False
    """Whether this is the workspace's limit on spending with its own provider keys."""
    unlimited: bool = False

    @property
    def left_nanos(self) -> int:
        return self.cap_nanos - self.held_nanos - self.spent_nanos


@dataclass(frozen=True)
class OwnBalance:
    """What the workspace's own provider keys have cost, apart from the operator's cap."""

    limit_nanos: int | None
    held_nanos: int
    spent_nanos: int


class Ledger:
    def __init__(self, pool: Database, lease_seconds: float, own_key_spend: bool = False) -> None:
        self.pool = self._pool = pool
        self.own_key_spend = own_key_spend
        self._lease = lease_seconds
        self._memories: dict[uuid.UUID, ConnectionMemory] = {}

    async def balance(self, workspace: str) -> Balance:
        row = await self._pool.fetchrow(
            "SELECT cap_nanos, held_nanos - own_held_nanos AS held_nanos,"
            " spent_nanos - own_spent_nanos AS spent_nanos FROM core.workspaces WHERE id = $1",
            workspace,
        )
        if row is None:
            raise LookupError("unknown workspace")
        return Balance(row["cap_nanos"], row["held_nanos"], row["spent_nanos"])

    async def own_balance(self, workspace: str) -> OwnBalance:
        row = await self._pool.fetchrow(
            "SELECT own_cap_nanos, own_held_nanos,"
            " own_spent_nanos - own_covered_nanos AS counted"
            " FROM core.workspaces WHERE id = $1",
            workspace,
        )
        if row is None:
            raise LookupError("unknown workspace")
        return OwnBalance(row["own_cap_nanos"], row["own_held_nanos"], row["counted"])

    def _own(self, attribution: Attribution | None) -> str:
        """How the database is to count a hold: "" for the operator's cap, "use" for the
        workspace's own limit, "plan" for a plan connection, which no money limit refuses."""
        if not self.own_key_spend or attribution is None or attribution.connection_id is None:
            return ""
        return "plan" if attribution.paid_by == "plan" else "use"

    @staticmethod
    def _refusal(exc: asyncpg.PostgresError) -> Exception | None:
        kind = _REFUSALS.get(exc.sqlstate or "")
        if kind is None:
            return None
        if kind is LookupError:
            return LookupError("unknown attempt")
        return kind()

    async def own_connection(self, workspace: str, own: bytes) -> uuid.UUID | None:
        """The connection that last served exactly this conversation, if noted."""
        found: uuid.UUID | None = await self._pool.fetchval(
            "SELECT committed_connection_id FROM core.session_connections"
            " WHERE workspace_id = $1 AND key = $2",
            workspace,
            own,
        )
        return found

    async def _hold_connections(
        self, conn: asyncpg.pool.PoolConnectionProxy, workspace: str
    ) -> None:
        """Lock the workspace, then all its connections, before any conversation row is locked.

        Deleting a connection locks it and then rewrites the conversation rows naming it. A
        settlement holding such a row must never still be waiting for a connection. The
        workspace comes first, as in deleting and reordering through the API: a call a sweep
        already closed does not lock it while settling.
        """
        await conn.execute(
            "SELECT 1 FROM core.workspaces WHERE id = $1 FOR NO KEY UPDATE", workspace
        )
        await conn.execute(
            "SELECT 1 FROM core.connections WHERE workspace_id = $1 ORDER BY id FOR KEY SHARE",
            workspace,
        )

    async def _note_own(
        self, conn: asyncpg.pool.PoolConnectionProxy, memory: ConnectionMemory
    ) -> None:
        """Note what served a successful request. It is never pending, so never rolled back."""
        if memory.own is None or memory.connection_id is None or memory.ticket is None:
            return
        await self._claim_key(conn, memory.workspace, memory.own)
        await conn.execute(
            "INSERT INTO core.session_connections AS sc"
            " (workspace_id, key, connection_id, committed_connection_id,"
            "  revision, updated_at, written_ticket, committed_ticket)"
            " SELECT $1, $2, c.id, c.id, 1, now(), $4, $4 FROM core.connections c"
            " WHERE c.id = $3 AND c.workspace_id = $1"
            " ON CONFLICT (workspace_id, key) DO UPDATE"
            " SET connection_id = excluded.connection_id,"
            " committed_connection_id = excluded.connection_id,"
            " written_ticket = excluded.written_ticket,"
            " committed_ticket = excluded.committed_ticket,"
            " revision = sc.revision + 1, updated_at = now()"
            " WHERE sc.committed_ticket <= excluded.committed_ticket",
            memory.workspace,
            memory.own,
            memory.connection_id,
            memory.ticket,
        )

    async def _call(self, sql: str, *args: Any) -> asyncpg.Record | None:
        """Run one ledger function, turning its SQLSTATE refusals back into exceptions."""
        try:
            async with self._pool.acquire(timeout=10) as conn:
                return await conn.fetchrow(sql, *args)
        except asyncpg.PostgresError as exc:
            known = self._refusal(exc)
            if known is None:
                raise
            raise known from exc

    async def reserve(
        self,
        workspace: str,
        model: str,
        hold_nanos: int,
        body_hash: bytes,
        key: str | None,
        api: str,
        requested: str,
        decision: dict[str, Any],
        session: Session | None,
        *,
        hold: Hold | None = None,
        attribution: Attribution | None = None,
        memory: ConnectionMemory | None = None,
    ) -> Hold | Replay:
        """Claim the key and hold the money together, or do neither.

        Give `hold` to know what to `undo` if the database fails before it answers.
        `attribution` records which connection served the attempt and why.
        `memory` is the conversation's connection memory, written optimistically here under
        this request's token and a CAS revision.
        """
        hold = hold or Hold(uuid.uuid4(), uuid.uuid4())
        work = session.work if session is not None else None
        sql = (
            "SELECT core.reserve($1, $2, $3, $4, $5, $6, $7, $8, $9, $10::jsonb,"
            " $11, $12, $13, $14, $15, $16, $17, $18, $19, $20, $21, $22, $23, $24, $25)"
            " AS claimed"
        )
        args = (
            hold.request_id,
            hold.attempt_id,
            workspace,
            model,
            hold_nanos,
            body_hash,
            key,
            api,
            requested,
            json.dumps(decision),
            hold.api_key,
            session.key if session is not None else None,
            session.model if session is not None else None,
            session.effort if session is not None else None,
            session.task if session is not None else None,
            work is not None,
            work.current if work is not None else None,
            work.starts if work is not None else None,
            work.kind if work is not None else None,
            work.started_as if work is not None else None,
            work.sure if work is not None else None,
            work.said if work is not None else None,
            list(work.signs) if work is not None and work.signs is not None else None,
            work.turns if work is not None else 0,
            self._lease,
        )
        has_attribution = attribution is not None and not attribution.is_empty()
        chosen_memory = memory
        if session is not None and chosen_memory is None:
            before = (
                session.before[3]
                if session.before is not None and len(session.before) > 3
                else None
            )
            chosen_memory = ConnectionMemory(key=session.key, before=before, workspace=workspace)
        if chosen_memory is not None and chosen_memory.api_key is None:
            chosen_memory.api_key = hold.api_key
        if not has_attribution and session is None and chosen_memory is None:
            row = await self._call(sql, *args)
        else:
            try:
                async with self._pool.acquire(timeout=10) as conn, conn.transaction():
                    if payer := self._own(attribution):
                        await conn.execute("SELECT set_config('heimdall.own_key', $1, true)", payer)
                    row = await conn.fetchrow(sql, *args)
                    if row is not None and row["claimed"]:
                        if has_attribution:
                            assert attribution is not None  # noqa: S101
                            await conn.execute(
                                "UPDATE core.attempts SET connection_id = $2,"
                                " connection_provider = $3, connection_reason = $4,"
                                " connection_paid_by = $5, connection_fallback = $6"
                                " WHERE id = $1",
                                hold.attempt_id,
                                attribution.connection_id,
                                attribution.provider,
                                attribution.reason,
                                attribution.paid_by,
                                attribution.fallback,
                            )
                        owned_connection = False
                        chosen = None
                        if chosen_memory is not None:
                            if not chosen_memory.workspace:
                                chosen_memory.workspace = workspace
                            chosen = (
                                attribution.connection_id
                                if attribution is not None and attribution.connection_id is not None
                                else session.connection_id
                                if session is not None
                                else None
                            )
                            if chosen is not None and await self._write_pending(
                                conn, workspace, hold.request_id, chosen_memory, chosen
                            ):
                                owned_connection = True
                                chosen_memory.mark_attempted(chosen)
                        if session is not None and chosen_memory is not None:
                            self._remember_pin(chosen_memory, session)
                            chosen_memory.pin_task_id = None
                            if work is not None:
                                chosen_memory.pin_task_id = await conn.fetchval(
                                    "SELECT task_id FROM core.requests WHERE id = $1",
                                    hold.request_id,
                                )
                            chosen_memory.pin_written = False
                            if chosen is None or owned_connection:
                                await self._write_pin_pending(
                                    conn, workspace, hold.request_id, chosen_memory
                                )
            except asyncpg.PostgresError as exc:
                known = self._refusal(exc)
                if known is None:
                    raise
                raise known from exc
        if row is None or not row["claimed"]:
            async with self._pool.acquire(timeout=10) as conn:
                return await self._earlier(conn, workspace, key, body_hash, hold.api_key)
        if chosen_memory is not None:
            self._memories[hold.request_id] = chosen_memory
        return hold

    @staticmethod
    def _remember_pin(memory: ConnectionMemory, session: Session) -> None:
        memory.pin_model = session.model
        memory.pin_effort = session.effort
        memory.pin_task = session.task
        memory.pin_connection_id = session.connection_id
        memory.pin_desired = True

    async def _ticket(
        self, conn: asyncpg.pool.PoolConnectionProxy, memory: ConnectionMemory
    ) -> int:
        if memory.ticket is None:
            memory.ticket = int(
                await conn.fetchval("SELECT nextval('core.session_connection_ticket')")
            )
        return memory.ticket

    @staticmethod
    async def _claim_key(
        conn: asyncpg.pool.PoolConnectionProxy, workspace: str, key: bytes
    ) -> None:
        await conn.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended($1, 0))",
            f"{workspace}:{key.hex()}",
        )

    @staticmethod
    async def _lock_connections(
        conn: asyncpg.pool.PoolConnectionProxy,
        workspace: str,
        candidates: list[uuid.UUID | None],
    ) -> set[uuid.UUID]:
        """Lock known candidate connections in id order, returning those still live here."""
        valid: set[uuid.UUID] = set()
        for connection_id in sorted({c for c in candidates if c is not None}):
            found = await conn.fetchval(
                "SELECT id FROM core.connections WHERE id = $1 AND workspace_id = $2 FOR KEY SHARE",
                connection_id,
                workspace,
            )
            if found is not None:
                valid.add(connection_id)
        return valid

    @staticmethod
    async def _lock_tasks(
        conn: asyncpg.pool.PoolConnectionProxy,
        workspace: str,
        candidates: list[uuid.UUID | None],
    ) -> set[uuid.UUID]:
        """Lock known candidate tasks in id order, returning those still live here."""
        valid: set[uuid.UUID] = set()
        for task_id in sorted({c for c in candidates if c is not None}):
            found = await conn.fetchval(
                "SELECT id FROM core.tasks WHERE id = $1 AND workspace_id = $2 FOR KEY SHARE",
                task_id,
                workspace,
            )
            if found is not None:
                valid.add(task_id)
        return valid

    async def _write_pin_pending(
        self,
        conn: asyncpg.pool.PoolConnectionProxy,
        workspace: str,
        request_id: uuid.UUID,
        memory: ConnectionMemory,
    ) -> bool:
        """Write the conversation pin under this ticket while it owns the pending write."""
        await self._claim_key(conn, workspace, memory.key)
        ticket = await self._ticket(conn, memory)
        found = await conn.fetchval(
            "INSERT INTO core.sessions"
            " (workspace_id, key, model, effort, task, task_id, connection_id, used_at,"
            "  written_by_request, written_ticket, revision)"
            " VALUES ($1, $2, $3, $4, $5, $6,"
            "  (SELECT c.id FROM core.connections c"
            "   WHERE c.id = $7 AND c.workspace_id = $1),"
            "  now(), $8, $9, 1)"
            " ON CONFLICT (workspace_id, key) DO UPDATE"
            " SET committed_model = CASE WHEN core.sessions.written_by_request IS NULL"
            "   THEN coalesce(core.sessions.committed_model, core.sessions.model)"
            "   ELSE core.sessions.committed_model END,"
            "  committed_effort = CASE WHEN core.sessions.written_by_request IS NULL"
            "   THEN coalesce(core.sessions.committed_effort, core.sessions.effort)"
            "   ELSE core.sessions.committed_effort END,"
            "  committed_task = CASE WHEN core.sessions.written_by_request IS NULL"
            "   THEN coalesce(core.sessions.committed_task, core.sessions.task)"
            "   ELSE core.sessions.committed_task END,"
            "  committed_task_id = CASE WHEN core.sessions.written_by_request IS NULL"
            "   THEN coalesce(core.sessions.committed_task_id, core.sessions.task_id)"
            "   ELSE core.sessions.committed_task_id END,"
            "  committed_connection_id = CASE WHEN core.sessions.written_by_request IS NULL"
            "   THEN coalesce(core.sessions.committed_connection_id, core.sessions.connection_id)"
            "   ELSE core.sessions.committed_connection_id END,"
            "  committed_ticket = CASE WHEN core.sessions.written_by_request IS NULL"
            "   THEN greatest(core.sessions.committed_ticket, core.sessions.written_ticket)"
            "   ELSE core.sessions.committed_ticket END,"
            "  model = excluded.model, effort = excluded.effort,"
            "  task = coalesce(excluded.task, core.sessions.task),"
            "  task_id = coalesce(excluded.task_id, core.sessions.task_id),"
            "  connection_id = excluded.connection_id, used_at = now(),"
            "  written_by_request = excluded.written_by_request,"
            "  written_ticket = excluded.written_ticket,"
            "  revision = core.sessions.revision + 1"
            " WHERE core.sessions.committed_ticket <= excluded.written_ticket"
            "  AND core.sessions.written_ticket <= excluded.written_ticket"
            " RETURNING revision",
            workspace,
            memory.key,
            memory.pin_model,
            memory.pin_effort,
            memory.pin_task,
            memory.pin_task_id,
            memory.pin_connection_id,
            request_id,
            ticket,
        )
        if found is None:
            return False
        memory.pin_written = True
        return True

    async def _commit_session_pin(
        self,
        conn: asyncpg.pool.PoolConnectionProxy,
        workspace: str,
        request_id: uuid.UUID,
        memory: ConnectionMemory,
        *,
        allow_fallback: bool = False,
    ) -> bool:
        """Commit a successful request's auto pin unless a newer success already won."""
        if not memory.pin_desired or memory.ticket is None:
            return False
        await self._claim_key(conn, workspace, memory.key)
        ticket = memory.ticket
        target = memory.pin_connection_id
        before_connection = memory.before
        existing = await conn.fetchrow(
            "SELECT committed_connection_id, committed_task_id FROM core.sessions"
            " WHERE workspace_id = $1 AND key = $2",
            workspace,
            memory.key,
        )
        valid_connections = await self._lock_connections(
            conn,
            workspace,
            [
                target,
                before_connection,
                existing["committed_connection_id"] if existing is not None else None,
            ],
        )
        valid_tasks = await self._lock_tasks(
            conn,
            workspace,
            [
                memory.pin_task_id,
                existing["committed_task_id"] if existing is not None else None,
            ],
        )
        row = await conn.fetchrow(
            "SELECT written_by_request, written_ticket, committed_ticket, revision,"
            " committed_connection_id, committed_task_id"
            " FROM core.sessions WHERE workspace_id = $1 AND key = $2 FOR UPDATE",
            workspace,
            memory.key,
        )
        model, effort, task = memory.pin_model, memory.pin_effort, memory.pin_task
        target_valid = target if target is not None and target in valid_connections else None
        if row is None:
            baseline_connection = (
                before_connection
                if before_connection is not None and before_connection in valid_connections
                else None
            )
        else:
            row_connection = row["committed_connection_id"]
            baseline_connection = (
                row_connection
                if row_connection is not None and row_connection in valid_connections
                else None
            )
        connection = target_valid if target_valid is not None else baseline_connection
        advance_ticket = target_valid is not None
        row_task = row["committed_task_id"] if row is not None else None
        preserved_task = row_task if row_task is not None and row_task in valid_tasks else None
        pin_task = memory.pin_task_id if memory.pin_task_id in valid_tasks else None
        committed_ticket_sql = (
            "greatest(committed_ticket, $8)" if advance_ticket else "committed_ticket"
        )
        commit_set = (
            " model = $3, effort = $4,"
            " task = coalesce($5, committed_task),"
            " task_id = coalesce($6::uuid, $9::uuid),"
            " connection_id = $7::uuid, used_at = now(),"
            " written_by_request = NULL, written_ticket = $8, revision = revision + 1,"
            " committed_model = $3, committed_effort = $4,"
            " committed_task = coalesce($5, committed_task),"
            " committed_task_id = coalesce($6::uuid, $9::uuid),"
            f" committed_connection_id = $7::uuid,"
            f" committed_ticket = {committed_ticket_sql}"
        )
        committed_set = (
            " committed_model = $3, committed_effort = $4,"
            " committed_task = coalesce($5, committed_task),"
            " committed_task_id = coalesce($6::uuid, $9::uuid),"
            " committed_connection_id = $7::uuid,"
            f" committed_ticket = {committed_ticket_sql}"
        )
        if row is None:
            if not allow_fallback:
                return False
            resolved_task = pin_task if pin_task is not None else preserved_task
            await conn.execute(
                "INSERT INTO core.sessions"
                " (workspace_id, key, model, effort, task, task_id, connection_id, used_at,"
                "  written_by_request, written_ticket, revision, committed_model,"
                "  committed_effort, committed_task, committed_task_id,"
                "  committed_connection_id, committed_ticket)"
                " VALUES ($1, $2, $3, $4, $5, $6, $7, now(), NULL, $8, 1,"
                "  $3, $4, $5, $6, $7, $9)",
                workspace,
                memory.key,
                model,
                effort,
                task,
                resolved_task,
                connection,
                ticket,
                ticket if advance_ticket else 0,
            )
            return True
        writer = row["written_by_request"]
        active_ticket = int(row["written_ticket"])
        committed_ticket = int(row["committed_ticket"])
        revision = int(row["revision"])
        values = [
            workspace,
            memory.key,
            model,
            effort,
            task,
            pin_task,
            connection,
            ticket,
            preserved_task,
        ]
        own = writer == request_id and active_ticket == ticket
        if own:
            await conn.execute(
                "UPDATE core.sessions SET" + commit_set + " WHERE workspace_id = $1 AND key = $2"
                " AND written_by_request = $10 AND written_ticket = $8",
                *values,
                request_id,
            )
            return True
        pending = writer is not None
        if pending:
            if ticket < committed_ticket or not allow_fallback:
                return False
            if active_ticket < ticket:
                updated = await conn.fetchval(
                    "UPDATE core.sessions SET"
                    + commit_set
                    + " WHERE workspace_id = $1 AND key = $2"
                    " AND written_by_request = $10 AND revision = $11"
                    " RETURNING revision",
                    *values,
                    writer,
                    revision,
                )
            elif advance_ticket:
                updated = await conn.fetchval(
                    "UPDATE core.sessions SET"
                    + committed_set
                    + " WHERE workspace_id = $1 AND key = $2"
                    " AND written_by_request = $10 AND revision = $11"
                    " RETURNING revision",
                    *values,
                    writer,
                    revision,
                )
            else:
                updated = await conn.fetchval(
                    "UPDATE core.sessions SET"
                    " committed_model = $3, committed_effort = $4,"
                    " committed_task = coalesce($5, committed_task),"
                    " committed_task_id = coalesce($6::uuid, $8::uuid),"
                    " committed_connection_id = $7::uuid,"
                    " committed_ticket = committed_ticket"
                    " WHERE workspace_id = $1 AND key = $2"
                    " AND written_by_request = $9 AND revision = $10"
                    " RETURNING revision",
                    workspace,
                    memory.key,
                    model,
                    effort,
                    task,
                    pin_task,
                    connection,
                    preserved_task,
                    writer,
                    revision,
                )
            return updated is not None
        if active_ticket > ticket or committed_ticket > ticket:
            return False
        if not allow_fallback:
            return False
        updated = await conn.fetchval(
            "UPDATE core.sessions SET" + commit_set + " WHERE workspace_id = $1 AND key = $2"
            " AND written_by_request IS NULL AND revision = $10"
            " RETURNING revision",
            *values,
            revision,
        )
        return updated is not None

    async def _write_pending(
        self,
        conn: asyncpg.pool.PoolConnectionProxy,
        workspace: str,
        request_id: uuid.UUID,
        memory: ConnectionMemory,
        connection_id: uuid.UUID,
    ) -> bool:
        """Write a request's optimistic connection with a CAS revision."""
        await self._claim_key(conn, workspace, memory.key)
        if memory.ticket is None:
            memory.ticket = int(
                await conn.fetchval("SELECT nextval('core.session_connection_ticket')")
            )
        if not memory.snapshotted:
            row = await conn.fetchrow(
                "SELECT connection_id, committed_connection_id, written_by_request, revision"
                " FROM core.session_connections"
                " WHERE workspace_id = $1 AND key = $2 FOR UPDATE",
                workspace,
                memory.key,
            )
            if row is None:
                memory.snapshot_revision = None
            else:
                if memory.before is None:
                    if row["committed_connection_id"] is not None:
                        memory.before = row["committed_connection_id"]
                    elif row["written_by_request"] is None:
                        memory.before = row["connection_id"]
                memory.snapshot_revision = int(row["revision"])
            memory.snapshotted = True
        if memory.snapshot_revision is None:
            found = await conn.fetchval(
                "INSERT INTO core.session_connections"
                " (workspace_id, key, connection_id, written_by_request, revision, updated_at,"
                "  written_ticket)"
                " SELECT $1, $2, c.id, $4, 1, now(), $5 FROM core.connections c"
                " WHERE c.id = $3 AND c.workspace_id = $1"
                " ON CONFLICT (workspace_id, key) DO NOTHING RETURNING revision",
                workspace,
                memory.key,
                connection_id,
                request_id,
                memory.ticket,
            )
        else:
            found = await conn.fetchval(
                "UPDATE core.session_connections sc"
                " SET connection_id = $3, written_by_request = $4,"
                " revision = sc.revision + 1, updated_at = now(), written_ticket = $6"
                " WHERE sc.workspace_id = $1 AND sc.key = $2 AND sc.revision = $5"
                " AND EXISTS (SELECT 1 FROM core.connections c"
                "  WHERE c.id = $3 AND c.workspace_id = $1)"
                " RETURNING sc.revision",
                workspace,
                memory.key,
                connection_id,
                request_id,
                memory.snapshot_revision,
                memory.ticket,
            )
        memory.connection_id = connection_id
        if found is None:
            memory.revision = None
            return False
        memory.revision = int(found)
        return True

    async def _update_pending(
        self,
        conn: asyncpg.pool.PoolConnectionProxy,
        workspace: str,
        request_id: uuid.UUID,
        memory: ConnectionMemory | None,
        connection_id: uuid.UUID | None,
    ) -> bool:
        """Update this request's own pending connection after a same-model failover."""
        if memory is None or connection_id is None:
            return False
        previous = memory.connection_id
        memory.connection_id = connection_id
        if memory.revision is None:
            return False
        await self._claim_key(conn, workspace, memory.key)
        found = await conn.fetchval(
            "UPDATE core.session_connections sc"
            " SET connection_id = $3, written_by_request = $4,"
            " revision = sc.revision + 1, updated_at = now(), written_ticket = $6"
            " WHERE sc.workspace_id = $1 AND sc.key = $2"
            " AND sc.written_by_request = $4 AND sc.revision = $5"
            " AND EXISTS (SELECT 1 FROM core.connections c"
            "  WHERE c.id = $3 AND c.workspace_id = $1)"
            " RETURNING sc.revision",
            workspace,
            memory.key,
            connection_id,
            request_id,
            memory.revision,
            memory.ticket or 0,
        )
        if found is None and previous is not None:
            # The row was committed as our own last value and no newer ticket owns it;
            # reacquire it so this still-latest request can update its session pin.
            found = await conn.fetchval(
                "UPDATE core.session_connections sc"
                " SET connection_id = $3, written_by_request = $4,"
                " revision = sc.revision + 1, updated_at = now(), written_ticket = $5"
                " WHERE sc.workspace_id = $1 AND sc.key = $2"
                " AND sc.written_by_request IS NULL AND sc.connection_id = $6"
                " AND sc.written_ticket <= $5"
                " AND EXISTS (SELECT 1 FROM core.connections c"
                "  WHERE c.id = $3 AND c.workspace_id = $1)"
                " RETURNING sc.revision",
                workspace,
                memory.key,
                connection_id,
                request_id,
                memory.ticket or 0,
                previous,
            )
        if found is None:
            memory.revision = None
            return False
        memory.revision = int(found)
        return True

    async def _finalize_pending_safe(
        self,
        conn: asyncpg.pool.PoolConnectionProxy,
        workspace: str,
        request_id: uuid.UUID,
        memory: ConnectionMemory | None,
        connection_id: uuid.UUID | None = None,
        *,
        allow_fallback: bool = False,
    ) -> bool:
        """Finalize without recreating a connection that has since been deleted."""
        if memory is None:
            return False
        await self._claim_key(conn, workspace, memory.key)
        target = memory.connection_id if connection_id is None else connection_id
        ticket = memory.ticket or 0
        existing = await conn.fetchrow(
            "SELECT committed_connection_id FROM core.session_connections"
            " WHERE workspace_id = $1 AND key = $2",
            workspace,
            memory.key,
        )
        valid_connections = await self._lock_connections(
            conn,
            workspace,
            [
                target,
                memory.before,
                existing["committed_connection_id"] if existing is not None else None,
            ],
        )
        target_valid = target if target is not None and target in valid_connections else None
        row = await conn.fetchrow(
            "SELECT connection_id, committed_connection_id, written_by_request,"
            " written_ticket, committed_ticket, revision"
            " FROM core.session_connections"
            " WHERE workspace_id = $1 AND key = $2 FOR UPDATE",
            workspace,
            memory.key,
        )
        if target_valid is None:
            if row is None:
                memory.revision = None
                memory.connection_id = None
                return False
            baseline = row["committed_connection_id"]
            baseline_valid = (
                baseline if baseline is not None and baseline in valid_connections else None
            )
            owns = (
                memory.revision is not None
                and row["written_by_request"] == request_id
                and int(row["revision"]) == memory.revision
            )
            if owns:
                if baseline_valid is not None:
                    found = await conn.fetchval(
                        "UPDATE core.session_connections"
                        " SET connection_id = $3, written_by_request = NULL,"
                        " written_ticket = $4, revision = revision + 1, updated_at = now()"
                        " WHERE workspace_id = $1 AND key = $2"
                        " AND written_by_request = $5 AND revision = $6"
                        " RETURNING revision",
                        workspace,
                        memory.key,
                        baseline_valid,
                        ticket,
                        request_id,
                        memory.revision,
                    )
                    memory.revision = None
                    memory.connection_id = baseline_valid if found is not None else None
                    if found is not None:
                        return True
                else:
                    found = await conn.fetchval(
                        "DELETE FROM core.session_connections"
                        " WHERE workspace_id = $1 AND key = $2"
                        " AND written_by_request = $3 AND revision = $4"
                        " RETURNING key",
                        workspace,
                        memory.key,
                        request_id,
                        memory.revision,
                    )
                    memory.revision = None
                    memory.connection_id = None
                    if found is not None:
                        return True
                return False
            memory.revision = None
            if not allow_fallback:
                return False
            if row["written_by_request"] is None and baseline_valid is not None:
                memory.connection_id = baseline_valid
                if ticket > int(row["written_ticket"]) and ticket >= int(row["committed_ticket"]):
                    updated = await conn.fetchval(
                        "UPDATE core.session_connections"
                        " SET written_ticket = $3, revision = revision + 1, updated_at = now()"
                        " WHERE workspace_id = $1 AND key = $2"
                        " AND written_by_request IS NULL AND revision = $4"
                        " RETURNING revision",
                        workspace,
                        memory.key,
                        ticket,
                        int(row["revision"]),
                    )
                    if updated is not None:
                        return True
            elif (
                row["written_by_request"] is None
                and row["connection_id"] is None
                and baseline_valid is None
            ):
                await conn.execute(
                    "DELETE FROM core.session_connections"
                    " WHERE workspace_id = $1 AND key = $2"
                    " AND written_by_request IS NULL AND revision = $3",
                    workspace,
                    memory.key,
                    int(row["revision"]),
                )
            return False
        if memory.revision is not None:
            found = await conn.fetchval(
                "UPDATE core.session_connections sc"
                " SET connection_id = $3,"
                " committed_connection_id = CASE WHEN $6::bigint >= sc.committed_ticket"
                "  THEN $3::uuid ELSE sc.committed_connection_id END,"
                " committed_ticket = greatest(sc.committed_ticket, $6::bigint),"
                " written_by_request = NULL, revision = sc.revision + 1,"
                " updated_at = now(), written_ticket = $6::bigint"
                " WHERE sc.workspace_id = $1 AND sc.key = $2"
                " AND sc.written_by_request = $4 AND sc.revision = $5"
                " RETURNING sc.revision",
                workspace,
                memory.key,
                target_valid,
                request_id,
                memory.revision,
                ticket,
            )
            if found is not None:
                memory.revision = None
                memory.connection_id = target_valid
                return True
            memory.revision = None
        if not allow_fallback:
            return False
        return await self._commit_serving(conn, workspace, memory, target_valid)

    async def _commit_serving(
        self,
        conn: asyncpg.pool.PoolConnectionProxy,
        workspace: str,
        memory: ConnectionMemory,
        target: uuid.UUID | None,
    ) -> bool:
        """Commit a successful request's serving connection without clobbering a newer success."""
        if target is None:
            return False
        await self._claim_key(conn, workspace, memory.key)
        ticket = memory.ticket or 0
        valid_connections = await self._lock_connections(conn, workspace, [target])
        if target not in valid_connections:
            return False
        row = await conn.fetchrow(
            "SELECT written_by_request, written_ticket, committed_ticket, revision"
            " FROM core.session_connections"
            " WHERE workspace_id = $1 AND key = $2 FOR UPDATE",
            workspace,
            memory.key,
        )
        if row is None:
            await conn.execute(
                "INSERT INTO core.session_connections"
                " (workspace_id, key, connection_id, committed_connection_id,"
                "  written_by_request, revision, updated_at, written_ticket, committed_ticket)"
                " VALUES ($1, $2, $3, $3, NULL, 1, now(), $4, $4)",
                workspace,
                memory.key,
                target,
                ticket,
            )
            memory.revision = None
            memory.connection_id = target
            return True
        active_ticket = int(row["written_ticket"])
        committed_ticket = int(row["committed_ticket"])
        revision = int(row["revision"])
        writer = row["written_by_request"]
        if writer is not None:
            if active_ticket < ticket:
                if ticket < committed_ticket:
                    return False
                updated = await conn.fetchval(
                    "UPDATE core.session_connections"
                    " SET connection_id = $3, committed_connection_id = $3,"
                    " written_by_request = NULL, written_ticket = $4,"
                    " committed_ticket = greatest(committed_ticket, $4),"
                    " revision = revision + 1, updated_at = now()"
                    " WHERE workspace_id = $1 AND key = $2"
                    " AND written_by_request = $5 AND revision = $6"
                    " RETURNING revision",
                    workspace,
                    memory.key,
                    target,
                    ticket,
                    writer,
                    revision,
                )
                if updated is None:
                    return False
                memory.revision = None
                memory.connection_id = target
                return True
            if ticket < committed_ticket:
                return False
            # Older success while a newer request is pending: remember it committed without
            # disturbing the newer pending value, so a later newer failure can restore it.
            updated = await conn.fetchval(
                "UPDATE core.session_connections"
                " SET committed_connection_id = $3, committed_ticket = $4"
                " WHERE workspace_id = $1 AND key = $2"
                " AND written_by_request = $5 AND revision = $6"
                " RETURNING revision",
                workspace,
                memory.key,
                target,
                ticket,
                writer,
                revision,
            )
            if updated is None:
                return False
            memory.connection_id = target
            return True
        if active_ticket > ticket or committed_ticket > ticket:
            return False
        updated = await conn.fetchval(
            "UPDATE core.session_connections"
            " SET connection_id = $3, committed_connection_id = $3,"
            " written_by_request = NULL, written_ticket = $4,"
            " committed_ticket = greatest(committed_ticket, $4),"
            " revision = revision + 1, updated_at = now()"
            " WHERE workspace_id = $1 AND key = $2"
            " AND written_by_request IS NULL AND revision = $5"
            " RETURNING revision",
            workspace,
            memory.key,
            target,
            ticket,
            revision,
        )
        if updated is None:
            return False
        memory.revision = None
        memory.connection_id = target
        return True

    async def _stored_allowed_providers(
        self,
        conn: asyncpg.pool.PoolConnectionProxy,
        workspace: str,
        api_key: uuid.UUID | None,
    ) -> frozenset[str] | None:
        """Read the stored workspace+key connection allowlist, safely defaulting to any."""
        from .connection_policy import (
            ConnectionMode,
            ConnectionPolicy,
            ConnectionTarget,
            ConnectionTargetError,
            read_targets,
        )

        row = await conn.fetchrow(
            "SELECT connection_mode, connection_targets"
            " FROM core.preferences WHERE workspace_id = $1",
            workspace,
        )
        mode: ConnectionMode = "any"
        targets: tuple[ConnectionTarget, ...] = ()
        try:
            if row is not None:
                if row["connection_mode"] in ("any", "prefer", "only"):
                    mode = row["connection_mode"]
                targets = read_targets(row["connection_targets"])
            key_targets: tuple[ConnectionTarget, ...] = ()
            if api_key is not None:
                raw = await conn.fetchval(
                    "SELECT connection_targets FROM core.api_keys"
                    " WHERE id = $1 AND workspace_id = $2",
                    api_key,
                    workspace,
                )
                key_targets = read_targets(raw) if raw is not None else ()
        except ConnectionTargetError:
            # A corrupt stored allowlist fails closed instead of aborting rollback.
            return frozenset()
        return ConnectionPolicy(mode, targets, key_targets).allowed_providers

    async def _may_restore(
        self,
        conn: asyncpg.pool.PoolConnectionProxy,
        workspace: str,
        connection_id: uuid.UUID,
        memory: ConnectionMemory,
        api_key: uuid.UUID | None,
    ) -> bool:
        """Whether S0 may still be restored as sticky memory under current policy and settings."""
        from .connections import BY_ID

        row = await conn.fetchrow(
            "SELECT id, provider, enabled, auto_switch FROM core.connections"
            " WHERE id = $1 AND workspace_id = $2",
            connection_id,
            workspace,
        )
        if row is None or not row["enabled"]:
            return False
        allowed = memory.allowed_providers
        stored = await self._stored_allowed_providers(conn, workspace, api_key)
        if stored is not None:
            allowed = stored if allowed is None else allowed & stored
        if allowed is not None and row["provider"] not in allowed:
            return False
        preferences = await conn.fetchrow(
            "SELECT no_training FROM core.preferences WHERE workspace_id = $1",
            workspace,
        )
        if preferences is not None and preferences["no_training"]:
            private = await conn.fetchval(
                "SELECT 1 FROM core.offers"
                " WHERE connection = $1 AND gone_at IS NULL"
                " AND offer->'privacy'->>'trains_on_data' = 'none'"
                " AND offer->'privacy'->>'keeps_data' = 'none'"
                " LIMIT 1",
                row["provider"],
            )
            if private is None:
                return False
        provider = BY_ID.get(row["provider"])
        if provider is None:
            return False
        if provider.paid_by == "use" and not row["auto_switch"]:
            # An explicit name overrides auto_switch for that request only.
            if memory.named_connection != connection_id:
                return False
        return True

    async def _roll_back_pending(
        self,
        conn: asyncpg.pool.PoolConnectionProxy,
        workspace: str,
        request_id: uuid.UUID,
        memory: ConnectionMemory | None,
        *,
        ignore_attempted: bool = False,
        api_key: uuid.UUID | None = None,
    ) -> tuple[bool, uuid.UUID | None]:
        """Restore S0 or clear, only while this request still owns the pending write.

        Returns whether this request's write was still current, and the restored connection.
        """
        if memory is None or memory.revision is None:
            return False, None
        await self._claim_key(conn, workspace, memory.key)
        pre = await conn.fetchrow(
            "SELECT connection_id, committed_connection_id"
            " FROM core.session_connections WHERE workspace_id = $1 AND key = $2",
            workspace,
            memory.key,
        )
        valid_connections = await self._lock_connections(
            conn,
            workspace,
            [
                memory.before,
                pre["connection_id"] if pre is not None else None,
                pre["committed_connection_id"] if pre is not None else None,
            ],
        )
        row = await conn.fetchrow(
            "SELECT connection_id, committed_connection_id, committed_ticket,"
            " written_by_request, revision"
            " FROM core.session_connections"
            " WHERE workspace_id = $1 AND key = $2 FOR UPDATE",
            workspace,
            memory.key,
        )
        if (
            row is None
            or row["written_by_request"] != request_id
            or int(row["revision"]) != memory.revision
        ):
            memory.revision = None
            return False, None
        committed = row["committed_connection_id"]
        candidates: list[uuid.UUID] = []
        if committed is not None:
            candidates.append(committed)
        if memory.before is not None and memory.before not in candidates:
            candidates.append(memory.before)
        target: uuid.UUID | None = None
        for candidate in candidates:
            if candidate not in valid_connections:
                continue
            if not (ignore_attempted or candidate not in memory.attempted):
                continue
            if await self._may_restore(
                conn,
                workspace,
                candidate,
                memory,
                api_key if api_key is not None else memory.api_key,
            ):
                target = candidate
                break
        if target is not None:
            committed_ticket = int(row["committed_ticket"]) if committed == target else 0
            found = await conn.fetchval(
                "UPDATE core.session_connections"
                " SET connection_id = $3, committed_connection_id = $3,"
                " committed_ticket = $4, written_by_request = NULL,"
                " revision = revision + 1, updated_at = now(), written_ticket = 0"
                " WHERE workspace_id = $1 AND key = $2"
                " AND written_by_request = $5 AND revision = $6"
                " RETURNING revision",
                workspace,
                memory.key,
                target,
                committed_ticket,
                request_id,
                memory.revision,
            )
            memory.revision = None
            memory.connection_id = target if found is not None else None
            return found is not None, target if found is not None else None
        found = await conn.fetchval(
            "DELETE FROM core.session_connections"
            " WHERE workspace_id = $1 AND key = $2"
            " AND written_by_request = $3 AND revision = $4"
            " RETURNING key",
            workspace,
            memory.key,
            request_id,
            memory.revision,
        )
        memory.revision = None
        memory.connection_id = None
        return found is not None, None

    async def _hold(
        self,
        conn: asyncpg.pool.PoolConnectionProxy,
        hold: Hold,
        workspace: str,
        model: str,
        nanos: int,
        attribution: Attribution | None = None,
    ) -> None:
        # Each refusal rolls everything back, so the idempotency key stays usable. The row stays
        # locked from here, so two calls cannot both take the last slot.
        limits = await conn.fetchrow(
            "UPDATE core.workspaces SET held_nanos = held_nanos + $2 WHERE id = $1"
            " RETURNING status, concurrent_requests,"
            " (held_nanos - own_held_nanos) + (spent_nanos - own_spent_nanos) <= cap_nanos"
            "  AS within_cap",
            workspace,
            nanos,
        )
        if limits is None or limits["status"] != "active":
            raise Suspended
        # Revoking a key locks the same row, so it is either seen here or comes after this call.
        within_limit = True
        if hold.api_key is not None:
            # A new period starts from nothing spent. Nothing goes back to an earlier period.
            within_limit = await conn.fetchval(
                "UPDATE core.api_keys SET held_nanos = held_nanos + $2,"
                " spent_nanos = CASE WHEN period_start < core.period_start(limit_period)"
                "  THEN 0 ELSE spent_nanos END,"
                " period_start = greatest(period_start, core.period_start(limit_period))"
                " WHERE id = $1 AND revoked_at IS NULL AND paused_at IS NULL"
                " AND (expires_at IS NULL OR expires_at > now())"
                " RETURNING coalesce(held_nanos"
                "  + greatest(0, spent_nanos - core.covered_of_key(id)) <= limit_nanos, true)",
                hold.api_key,
                nanos,
            )
            if within_limit is None:
                raise KeyRevoked
        payer = self._own(attribution)
        if payer != "plan":  # No money limit applies to a plan connection.
            if not payer:
                within = limits["within_cap"]
            else:
                within = await conn.fetchval(
                    "SELECT core.own_within_limit($1, $2)", workspace, nanos
                )
            if not (within and within_limit):
                refused: OverCap = (
                    OverKeyLimit() if within else OverOwnLimit() if payer else OverCap()
                )
                refused.may_free = await self._plan_holds_in_the_way(
                    conn, hold, workspace, nanos, payer, within, within_limit
                )
                raise refused
        running = await conn.fetchval(
            "SELECT count(*) FROM core.attempts WHERE workspace_id = $1 AND state = 'held'",
            workspace,
        )
        if running >= limits["concurrent_requests"]:
            raise TooManyRunning
        await conn.execute(
            "INSERT INTO core.attempts"
            " (id, request_id, workspace_id, model, state, held_nanos, lease_expires_at,"
            "  api_key_id, connection_id, connection_provider, connection_reason,"
            "  connection_paid_by, connection_fallback, own_key)"
            " VALUES ($1, $2, $3, $4, 'held', $5, now() + make_interval(secs => $6), $7,"
            "  $8, $9, $10, $11, $12, $13)",
            hold.attempt_id,
            hold.request_id,
            workspace,
            model,
            nanos,
            self._lease,
            hold.api_key,
            attribution.connection_id if attribution is not None else None,
            attribution.provider if attribution is not None else None,
            attribution.reason if attribution is not None else None,
            attribution.paid_by if attribution is not None else None,
            attribution.fallback if attribution is not None else False,
            bool(payer),
        )

    async def _plan_holds_in_the_way(
        self,
        conn: asyncpg.pool.PoolConnectionProxy,
        hold: Hold,
        workspace: str,
        nanos: int,
        payer: str,
        within: bool,
        within_limit: bool,
    ) -> bool:
        """Whether every limit just passed would hold without the running plan calls' holds.

        It only says whether waiting can help. No limit is ever passed on the strength of it.
        """
        plans = await conn.fetchrow(
            "SELECT coalesce(sum(held_nanos) FILTER (WHERE own_key), 0)::bigint AS own,"
            " coalesce(sum(held_nanos) FILTER (WHERE NOT own_key), 0)::bigint AS cap,"
            " coalesce(sum(held_nanos) FILTER (WHERE api_key_id = $2), 0)::bigint AS key"
            " FROM core.attempts WHERE workspace_id = $1 AND state = 'held'"
            " AND connection_paid_by = 'plan'",
            workspace,
            hold.api_key,
        )
        assert plans is not None  # noqa: S101 - a sum always gives one row
        # The workspace and key already count this hold, and are rolled back with it.
        if not within:
            if payer:
                fits = await conn.fetchval(
                    "SELECT core.own_within_limit($1, $2)", workspace, nanos - plans["own"]
                )
            else:
                fits = await conn.fetchval(
                    "SELECT (held_nanos - own_held_nanos) + (spent_nanos - own_spent_nanos)"
                    " - $2 <= cap_nanos FROM core.workspaces WHERE id = $1",
                    workspace,
                    plans["cap"],
                )
            if not fits:
                return False
        if within_limit:
            return True
        return bool(
            await conn.fetchval(
                "SELECT held_nanos - $2 + greatest(0, spent_nanos - core.covered_of_key(id))"
                " <= limit_nanos FROM core.api_keys WHERE id = $1",
                hold.api_key,
                plans["key"],
            )
        )

    async def tasks(
        self, workspace: str, request_id: uuid.UUID, only: uuid.UUID | None = None
    ) -> dict[str, Any] | None:
        """The log of the conversation a request belongs to, or None without such a request.

        `only` hides requests made with any other key.
        """
        async with self._pool.acquire(timeout=10) as conn:
            request = await conn.fetchrow(
                "SELECT t.conversation FROM core.requests r"
                " LEFT JOIN core.tasks t ON t.id = r.task_id"
                " WHERE r.id = $1 AND r.workspace_id = $2"
                " AND ($3::uuid IS NULL OR r.api_key_id = $3)",
                request_id,
                workspace,
                only,
            )
            if request is None:
                return None
            tasks = await conn.fetch(
                "SELECT * FROM core.tasks WHERE conversation = $1 AND workspace_id = $2"
                " ORDER BY number DESC LIMIT $3",
                request["conversation"],
                workspace,
                MOST_TASKS_SHOWN,
            )
            ids = [t["id"] for t in tasks]
            # A released call was refused, so that model did not work on it.
            models = await conn.fetch(
                "SELECT r.task_id, a.model, count(*) AS calls,"
                " CASE WHEN count(*) = count(a.cost_nanos) THEN sum(a.cost_nanos)::bigint END"
                " AS cost_nanos FROM core.requests r JOIN core.attempts a ON a.request_id = r.id"
                " WHERE r.task_id = ANY($1) AND a.state <> 'released'"
                " GROUP BY r.task_id, a.model ORDER BY calls DESC, a.model",
                ids,
            )
            signs = await conn.fetch(
                "SELECT r.task_id, s.name, count(*) AS n FROM core.requests r,"
                " unnest(r.signs) AS s(name) WHERE r.task_id = ANY($1)"
                " GROUP BY r.task_id, s.name ORDER BY s.name",
                ids,
            )
            outcomes = await conn.fetch(
                "SELECT r.task_id, o.result, count(*) AS n FROM core.requests r"
                " JOIN core.outcomes o ON o.request_id = r.id"
                " WHERE r.task_id = ANY($1) GROUP BY r.task_id, o.result",
                ids,
            )
        return {"tasks": tasks[::-1], "models": models, "outcomes": outcomes, "signs": signs}

    async def replay(
        self, workspace: str, key: str, body_hash: bytes, api_key: uuid.UUID | None = None
    ) -> Replay | None:
        """The stored answer if this key has been used, or None if it is new."""
        async with self._pool.acquire(timeout=10) as conn:
            used = await conn.fetchval(
                "SELECT 1 FROM core.requests WHERE workspace_id = $1 AND idempotency_key = $2",
                workspace,
                key,
            )
            return await self._earlier(conn, workspace, key, body_hash, api_key) if used else None

    async def session(self, workspace: str, *keys: bytes) -> asyncpg.Record | None:
        """What is saved under the first of these keys that is known."""
        return await self._pool.fetchrow(
            "SELECT key,"
            " CASE WHEN written_by_request IS NOT NULL THEN committed_model"
            "  ELSE model END AS model,"
            " CASE WHEN written_by_request IS NOT NULL THEN committed_effort"
            "  ELSE effort END AS effort,"
            " CASE WHEN written_by_request IS NOT NULL THEN committed_task"
            "  ELSE task END AS task,"
            " CASE WHEN written_by_request IS NOT NULL THEN committed_task_id"
            "  ELSE task_id END AS task_id,"
            " CASE WHEN written_by_request IS NOT NULL THEN committed_connection_id"
            "  ELSE connection_id END AS connection_id,"
            " extract(epoch FROM now() - used_at)::float8 AS idle_seconds"
            " FROM core.sessions WHERE workspace_id = $1 AND key = ANY($2::bytea[])"
            " AND (written_by_request IS NULL OR committed_model IS NOT NULL)"
            " ORDER BY array_position($2::bytea[], key) LIMIT 1",
            workspace,
            list(keys),
        )

    async def replace(
        self,
        hold: Hold,
        model: str,
        hold_nanos: int,
        decision: dict[str, Any],
        session: Session | None,
        *,
        fresh: Hold,
        attribution: Attribution | None = None,
        memory: ConnectionMemory | None = None,
        wait: Pause | None = None,
        until: float | None = None,
    ) -> None:
        """Swap a call that certainly cost nothing for one to another model, in one step.

        With `wait`, a refusal that only running plan calls cause is tried again until `until`
        on the event loop's clock. No database connection is held in between.
        """
        loop = asyncio.get_running_loop()
        if until is None:
            until = loop.time() + PAID_WAIT_S
        pause, yielded = 0.05, False
        while True:
            try:
                await self._swap(
                    hold,
                    model,
                    hold_nanos,
                    decision,
                    session,
                    fresh=fresh,
                    attribution=attribution,
                    memory=memory,
                )
                return
            except OverCap as refused:
                left = until - loop.time()
                if wait is None or not refused.may_free or left <= 0:
                    raise
                if not yielded:
                    # Two calls that ran out together would otherwise wait for each other.
                    await self._give_up_hold(hold)
                    yielded = True
                if await wait(min(pause, left)):
                    raise
                pause = min(pause * 2, 0.5)

    async def _give_up_hold(self, hold: Hold) -> None:
        """Hold nothing for a call that certainly cost nothing. It stays open."""
        async with self._pool.acquire(timeout=10) as conn, conn.transaction():
            attempt = await self._lock(conn, hold.attempt_id)
            if attempt["state"] != "held":
                return
            await self._move(conn, attempt, 0)
            await conn.execute(
                "UPDATE core.attempts SET held_nanos = 0 WHERE id = $1", attempt["id"]
            )

    async def _swap(
        self,
        hold: Hold,
        model: str,
        hold_nanos: int,
        decision: dict[str, Any],
        session: Session | None,
        *,
        fresh: Hold,
        attribution: Attribution | None,
        memory: ConnectionMemory | None,
    ) -> None:
        stored = memory or self._memories.get(hold.request_id)
        if stored is None and session is not None and session.connection_id is not None:
            before = (
                session.before[3]
                if session.before is not None and len(session.before) > 3
                else None
            )
            stored = ConnectionMemory(key=session.key, before=before, snapshotted=False)
        async with self._pool.acquire(timeout=10) as conn, conn.transaction():
            attempt = await self._lock(conn, hold.attempt_id)
            if attempt["state"] != "held":
                raise LookupError("the first attempt is already closed")
            if stored is not None and not stored.workspace:
                stored.workspace = attempt["workspace_id"]
            await self._free(conn, attempt)
            await self._hold(
                conn, fresh, attempt["workspace_id"], model, hold_nanos, attribution=attribution
            )
            await conn.execute(
                "UPDATE core.requests SET decision = $2::jsonb WHERE id = $1",
                hold.request_id,
                json.dumps(decision),
            )
            chosen = (
                attribution.connection_id
                if attribution is not None and attribution.connection_id is not None
                else session.connection_id
                if session is not None
                else None
            )
            if stored is not None:
                if session is not None:
                    self._remember_pin(stored, session)
                    if stored.pin_task_id is None:
                        stored.pin_task_id = await conn.fetchval(
                            "SELECT task_id FROM core.requests WHERE id = $1", hold.request_id
                        )
                if await self._update_pending(
                    conn, attempt["workspace_id"], hold.request_id, stored, chosen
                ):
                    if session is not None:
                        await self._write_pin_pending(
                            conn, attempt["workspace_id"], hold.request_id, stored
                        )
                    if chosen is not None:
                        stored.mark_attempted(chosen)
        if stored is not None:
            self._memories[hold.request_id] = stored

    async def _free(self, conn: asyncpg.pool.PoolConnectionProxy, attempt: asyncpg.Record) -> None:
        await self._move(conn, attempt, 0)
        await conn.execute(
            "UPDATE core.attempts SET state = 'released', cost_nanos = 0,"
            " finished_at = now() WHERE id = $1",
            attempt["id"],
        )

    async def receipt(
        self, workspace: str, request_id: uuid.UUID, only: uuid.UUID | None = None
    ) -> dict[str, Any] | None:
        """What happened to one request. `only` hides requests made with any other key."""
        async with self._pool.acquire(timeout=10) as conn:
            request = await conn.fetchrow(
                "SELECT * FROM core.requests WHERE id = $1 AND workspace_id = $2"
                " AND ($3::uuid IS NULL OR api_key_id = $3)",
                request_id,
                workspace,
                only,
            )
            if request is None:
                return None
            attempts = await conn.fetch(
                "SELECT * FROM core.attempts WHERE request_id = $1 ORDER BY created_at", request_id
            )
            outcomes = await conn.fetch(
                "SELECT source, result FROM core.outcomes WHERE request_id = $1 ORDER BY source",
                request_id,
            )
            judged = await conn.fetchrow(
                "SELECT judge, host FROM core.judgements WHERE request_id = $1", request_id
            )
        return {
            "request": request,
            "attempts": attempts,
            "outcomes": [dict(o) for o in outcomes],
            "judge": None if judged is None else dict(judged),
        }

    async def record_outcome(
        self,
        workspace: str,
        request_id: uuid.UUID,
        source: str,
        result: str,
        only: uuid.UUID | None = None,
    ) -> bool:
        done = await self._pool.fetchval(
            "INSERT INTO core.outcomes (request_id, source, result)"
            " SELECT id, $3, $4 FROM core.requests WHERE id = $1 AND workspace_id = $2"
            " AND ($5::uuid IS NULL OR api_key_id = $5)"
            " ON CONFLICT (request_id, source) DO UPDATE"
            " SET result = excluded.result, created_at = now() RETURNING request_id",
            request_id,
            workspace,
            source,
            result,
            only,
        )
        return done is not None

    @staticmethod
    async def _earlier(
        conn: asyncpg.pool.PoolConnectionProxy,
        workspace: str,
        key: str | None,
        body_hash: bytes,
        api_key: uuid.UUID | None,
    ) -> Replay:
        row = await conn.fetchrow(
            "SELECT id, body_hash, state, response, api_key_id,"
            " response_expires_at <= now() AS expired FROM core.requests"
            " WHERE workspace_id = $1 AND idempotency_key = $2",
            workspace,
            key,
        )
        if row is None:  # the first call was just released; a retry will succeed
            raise StillRunning
        # An answer belongs to the API key that asked. A replaced secret keeps the same id.
        if row["api_key_id"] not in (None, api_key) or row["body_hash"] != body_hash:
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

    async def settle(
        self,
        hold: Hold,
        usage: Usage,
        ending: Ending,
        cost_source: CostSource = "response",
        *,
        memory: ConnectionMemory | None = None,
    ) -> None:
        """Replace the hold with the real cost, even if a crash sweep already ran."""
        stored = memory or self._memories.get(hold.request_id)
        sql = (
            "SELECT core.settle($1, $2, false, $3, $4, $5, $6, $7, $8, $9, $10,"
            " $11, $12::text[], $13, $14)"
        )
        args = (
            hold.attempt_id,
            hold.request_id,
            usage.cost_nanos,
            usage.served_model,
            usage.input_tokens,
            usage.output_tokens,
            usage.cache_read_tokens,
            usage.cache_write_tokens,
            ending.state,
            ending.error_code,
            ending.response,
            list(ending.signs),
            RESPONSE_TTL_HOURS,
            cost_source,
        )
        # Switched off, who paid is not kept: that would take a transaction of its own.
        source = usage.billing_source if self.own_key_spend else None
        if stored is None and source is None:
            await self._call(sql, *args)
            return
        confirmed_success = ending.state == "succeeded"
        try:
            async with self._pool.acquire(timeout=10) as conn, conn.transaction():
                if source is not None:
                    # Before settling, so that the cost is counted as covered or not at once.
                    await conn.execute(
                        "UPDATE core.attempts SET billing_source = $2 WHERE id = $1"
                        " AND (state IN ('held', 'unknown')"
                        "  OR (state = 'settled' AND cost_source = 'lookup'))",
                        hold.attempt_id,
                        source,
                    )
                await conn.fetchrow(sql, *args)
                if stored is not None:
                    await self._hold_connections(conn, stored.workspace)
                    await self._finalize_pending_safe(
                        conn,
                        stored.workspace,
                        hold.request_id,
                        stored,
                        allow_fallback=confirmed_success,
                    )
                    if confirmed_success:
                        await self._note_own(conn, stored)
                    await self._commit_session_pin(
                        conn,
                        stored.workspace,
                        hold.request_id,
                        stored,
                        allow_fallback=confirmed_success,
                    )
        except asyncpg.PostgresError as exc:
            known = self._refusal(exc)
            if known is None:
                raise
            raise known from exc
        self._memories.pop(hold.request_id, None)

    async def settle_unknown(
        self, hold: Hold, ending: Ending, *, memory: ConnectionMemory | None = None
    ) -> None:
        """The call may have been billed: count the whole hold as spent."""
        stored = memory or self._memories.get(hold.request_id)
        sql = (
            "SELECT core.settle($1, $2, true, NULL, NULL, NULL, NULL, NULL, NULL, $3,"
            " $4, $5, $6::text[], $7)"
        )
        args = (
            hold.attempt_id,
            hold.request_id,
            ending.state,
            ending.error_code,
            ending.response,
            list(ending.signs),
            RESPONSE_TTL_HOURS,
        )
        if stored is None:
            await self._call(sql, *args)
            return
        confirmed_success = ending.state == "succeeded"
        try:
            async with self._pool.acquire(timeout=10) as conn, conn.transaction():
                await conn.fetchrow(sql, *args)
                await self._hold_connections(conn, stored.workspace)
                await self._finalize_pending_safe(
                    conn,
                    stored.workspace,
                    hold.request_id,
                    stored,
                    allow_fallback=confirmed_success,
                )
                if confirmed_success:
                    await self._note_own(conn, stored)
                await self._commit_session_pin(
                    conn,
                    stored.workspace,
                    hold.request_id,
                    stored,
                    allow_fallback=confirmed_success,
                )
        except asyncpg.PostgresError as exc:
            known = self._refusal(exc)
            if known is None:
                raise
            raise known from exc
        self._memories.pop(hold.request_id, None)

    async def due_lookups(self, providers: Collection[str]) -> list[Lookup]:
        """Unknown costs to ask about now: those of `providers`, and calls with no connection.

        Others can never answer. Their rows are not touched, so the whole hold stays counted.
        """
        rows = await self._pool.fetch(
            "SELECT id, provider_request_id,"
            " extract(epoch FROM now() - coalesce(finished_at, created_at))::float8 AS age,"
            " workspace_id, connection_id, connection_provider"
            " FROM core.attempts"
            " WHERE state = 'unknown' AND provider_request_id IS NOT NULL"
            " AND next_lookup_at <= now()"
            " AND (connection_id IS NULL OR connection_provider = ANY($1::text[]))"
            " AND coalesce(finished_at, created_at) > now() - interval '24 hours'"
            " ORDER BY next_lookup_at LIMIT 20",
            list(providers),
        )
        return [
            Lookup(
                r["id"],
                r["provider_request_id"],
                r["age"],
                r["workspace_id"],
                r["connection_id"],
                r["connection_provider"],
            )
            for r in rows
        ]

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

    async def undo(
        self, hold: Hold, session: Session | None, *, memory: ConnectionMemory | None = None
    ) -> None:
        """Release a hold that may never have been made, for a call that was never sent."""
        with suppress(LookupError):
            await self.release(hold, "NOT_SENT", session, memory=memory)

    async def release(
        self,
        hold: Hold,
        error_code: str,
        session: Session | None = None,
        *,
        memory: ConnectionMemory | None = None,
    ) -> None:
        """The call certainly cost nothing: free the hold and let the key be retried."""
        stored = memory or self._memories.get(hold.request_id)
        async with self._pool.acquire(timeout=10) as conn, conn.transaction():
            attempt = await self._lock(conn, hold.attempt_id)
            if attempt["state"] not in ("held", "unknown"):
                return
            await self._free(conn, attempt)
            await conn.execute(
                "UPDATE core.requests SET state = 'failed', error_code = $2,"
                " idempotency_key = NULL, finished_at = now() WHERE id = $1",
                hold.request_id,
                error_code,
            )
            owned, restored = await self._roll_back_pending(
                conn,
                attempt["workspace_id"],
                hold.request_id,
                stored,
                ignore_attempted=error_code == "NOT_SENT",
                api_key=hold.api_key,
            )
            if session is not None:
                pin_owned = stored is not None and stored.pin_written
                if stored is None or owned or pin_owned:
                    await self._go_back(
                        conn,
                        attempt["workspace_id"],
                        session,
                        connection=restored,
                        set_connection=owned,
                        memory=stored,
                        request_id=hold.request_id,
                    )
                if session.work is not None:
                    await self._unlog(conn, hold.request_id, session.work)
        self._memories.pop(hold.request_id, None)

    async def _go_back(
        self,
        conn: asyncpg.pool.PoolConnectionProxy,
        workspace: str,
        session: Session,
        *,
        connection: uuid.UUID | None = None,
        set_connection: bool = False,
        memory: ConnectionMemory | None = None,
        request_id: uuid.UUID | None = None,
    ) -> None:
        """The model never answered, so the conversation is still on the one before it."""
        await self._claim_key(conn, workspace, session.key)
        row = await conn.fetchrow(
            "SELECT model, effort, task, task_id, connection_id, written_by_request,"
            " written_ticket, committed_model, committed_effort, committed_task,"
            " committed_task_id, committed_connection_id"
            " FROM core.sessions"
            " WHERE workspace_id = $1 AND key = $2 FOR UPDATE",
            workspace,
            session.key,
        )
        if row is None:
            return
        ticket = memory.ticket or 0 if memory is not None else 0
        if memory is not None and memory.pin_written:
            if (
                request_id is None
                or row["written_by_request"] != request_id
                or int(row["written_ticket"]) != ticket
            ):
                return
        elif memory is not None:
            return
        elif row["model"] != session.model:
            return
        task_id: uuid.UUID | None = row["task_id"]
        if row["committed_model"] is not None:
            model = row["committed_model"]
            effort = row["committed_effort"]
            task = row["committed_task"]
            task_id = row["committed_task_id"]
            target: uuid.UUID | None = row["committed_connection_id"]
            if set_connection:
                target = connection
        elif session.before is not None and not (memory is not None and memory.snapshotted):
            before = session.before
            model, effort, task = before[0], before[1], before[2]
            target = before[3] if len(before) > 3 else None
            if set_connection:
                target = connection
        else:
            model = effort = task = None
            task_id = None
            target = None
        if model is None:
            if memory is not None and memory.pin_written:
                await conn.execute(
                    "DELETE FROM core.sessions WHERE workspace_id = $1 AND key = $2"
                    " AND written_by_request = $3 AND written_ticket = $4",
                    workspace,
                    session.key,
                    request_id,
                    ticket,
                )
            else:
                await conn.execute(
                    "DELETE FROM core.sessions WHERE workspace_id = $1 AND key = $2 AND model = $3",
                    workspace,
                    session.key,
                    session.model,
                )
            if memory is not None:
                memory.pin_written = False
            return
        if memory is not None and memory.pin_written:
            await conn.execute(
                "UPDATE core.sessions SET model = $3, effort = $4, task = $5,"
                " task_id = $6,"
                " connection_id = (SELECT c.id FROM core.connections c"
                "  WHERE c.id = $7::uuid AND c.workspace_id = $1),"
                " used_at = now(), written_by_request = NULL, written_ticket = 0,"
                " revision = revision + 1"
                " WHERE workspace_id = $1 AND key = $2"
                " AND written_by_request = $8 AND written_ticket = $9",
                workspace,
                session.key,
                model,
                effort,
                task,
                task_id,
                target,
                request_id,
                ticket,
            )
        else:
            await conn.execute(
                "UPDATE core.sessions SET model = $3, effort = $4, task = $5,"
                " connection_id = (SELECT c.id FROM core.connections c"
                "  WHERE c.id = $6::uuid AND c.workspace_id = $1),"
                " used_at = now(), written_by_request = NULL, written_ticket = 0,"
                " revision = revision + 1"
                " WHERE workspace_id = $1 AND key = $2 AND model = $7",
                workspace,
                session.key,
                model,
                effort,
                task,
                target,
                session.model,
            )
        if memory is not None:
            memory.pin_written = False

    @staticmethod
    async def _unlog(
        conn: asyncpg.pool.PoolConnectionProxy, request_id: uuid.UUID, work: Work
    ) -> None:
        """Nothing was done, so it leaves the log. A task that others joined meanwhile stays."""
        task = await conn.fetchval("SELECT task_id FROM core.requests WHERE id = $1", request_id)
        if task is None:
            return
        await conn.execute("UPDATE core.requests SET task_id = NULL WHERE id = $1", request_id)
        await conn.execute(
            "UPDATE core.tasks SET messages = messages - $2 WHERE id = $1", task, int(work.said)
        )
        if task == work.current or await conn.fetchval(
            "SELECT EXISTS (SELECT 1 FROM core.requests WHERE task_id = $1)", task
        ):
            return
        await conn.execute(
            "UPDATE core.sessions SET task_id = $2,"
            " committed_task_id = CASE WHEN committed_task_id = $1 THEN $2"
            "  ELSE committed_task_id END"
            " WHERE task_id = $1"
            " AND (committed_task_id IS NULL OR committed_task_id = $1)",
            task,
            work.current,
        )
        await conn.execute("DELETE FROM core.tasks WHERE id = $1", task)

    async def sweep(self) -> int:
        """Count calls abandoned by a crash as spent, and drop expired answers.

        Each step is tried whatever happened to the others; the first failure is raised at the end.
        """
        swept, failed = 0, None
        try:
            async with self._pool.acquire(timeout=10) as conn:
                while swept < BATCH:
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
        except ANY_DB_ERRORS as exc:
            failed = exc
        try:
            await self._pool.batched(
                "UPDATE core.requests SET response = NULL WHERE ctid = ANY(ARRAY(SELECT ctid FROM "
                "core.requests x WHERE x.response IS NOT NULL AND x.response_expires_at <= now() "
                "LIMIT $1 FOR UPDATE SKIP LOCKED))"
            )
        except ANY_DB_ERRORS as exc:
            failed = failed or exc
        try:
            await self._pool.batched(
                "DELETE FROM core.sessions WHERE ctid = ANY(ARRAY(SELECT ctid FROM core.sessions "
                "x WHERE x.used_at < now() - interval '30 days' AND x.written_by_request IS NULL "
                "LIMIT $1 FOR UPDATE SKIP LOCKED))"
            )
        except ANY_DB_ERRORS as exc:
            failed = failed or exc
        try:
            await self._pool.batched(
                "DELETE FROM core.session_connections WHERE ctid = ANY(ARRAY(SELECT ctid FROM "
                "core.session_connections x WHERE x.updated_at < now() - interval '30 days' AND "
                "x.written_by_request IS NULL LIMIT $1 FOR UPDATE SKIP LOCKED))"
            )
        except ANY_DB_ERRORS as exc:
            failed = failed or exc
        try:
            await self._pool.batched(
                "DELETE FROM core.session_connections WHERE ctid = ANY(ARRAY(SELECT ctid FROM "
                "core.session_connections x WHERE x.written_by_request IS NOT NULL AND "
                "x.committed_connection_id IS NULL AND NOT EXISTS (SELECT 1 FROM core.requests r "
                "WHERE r.id = x.written_by_request AND r.state = 'running') LIMIT $1 FOR UPDATE "
                "SKIP LOCKED))"
            )
        except ANY_DB_ERRORS as exc:
            failed = failed or exc
        try:
            await self._pool.batched(
                "UPDATE core.session_connections SET connection_id = committed_connection_id, "
                "written_by_request = NULL, written_ticket = 0, revision = revision + 1, "
                "updated_at = now() WHERE ctid = ANY(ARRAY(SELECT ctid FROM "
                "core.session_connections x WHERE x.written_by_request IS NOT NULL AND "
                "x.committed_connection_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM "
                "core.requests r WHERE r.id = x.written_by_request AND r.state = 'running') LIMIT "
                "$1 FOR UPDATE SKIP LOCKED))"
            )
        except ANY_DB_ERRORS as exc:
            failed = failed or exc
        try:
            await self._pool.batched(
                "UPDATE core.sessions SET model = committed_model, effort = committed_effort, "
                "task = committed_task, task_id = committed_task_id, connection_id = "
                "committed_connection_id, written_by_request = NULL, written_ticket = 0, revision "
                "= revision + 1 WHERE ctid = ANY(ARRAY(SELECT ctid FROM core.sessions x WHERE "
                "x.written_by_request IS NOT NULL AND x.committed_model IS NOT NULL AND NOT "
                "EXISTS (SELECT 1 FROM core.requests r WHERE r.id = x.written_by_request AND "
                "r.state = 'running') LIMIT $1 FOR UPDATE SKIP LOCKED))"
            )
        except ANY_DB_ERRORS as exc:
            failed = failed or exc
        try:
            await self._pool.batched(
                "DELETE FROM core.sessions WHERE ctid = ANY(ARRAY(SELECT ctid FROM core.sessions "
                "x WHERE x.written_by_request IS NOT NULL AND x.committed_model IS NULL AND NOT "
                "EXISTS (SELECT 1 FROM core.requests r WHERE r.id = x.written_by_request AND "
                "r.state = 'running') LIMIT $1 FOR UPDATE SKIP LOCKED))"
            )
        except ANY_DB_ERRORS as exc:
            failed = failed or exc
        if failed is not None:
            raise failed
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
        # What it counts as spent so far: its real cost if known, or else its whole hold.
        counted = attempt["cost_nanos"] if attempt["state"] == "settled" else attempt["held_nanos"]
        await conn.execute(
            "UPDATE core.workspaces SET held_nanos = held_nanos - $2,"
            " spent_nanos = spent_nanos + $3 WHERE id = $1",
            attempt["workspace_id"],
            attempt["held_nanos"] if was_held else 0,
            cost_nanos if was_held else cost_nanos - counted,
        )
        if attempt["api_key_id"] is None:
            return
        # A cost counts in the period its call ended in, so a late correction of an earlier
        # period changes nothing here. The workspace's row is locked first everywhere.
        await conn.execute(
            "UPDATE core.api_keys SET held_nanos = held_nanos - $2,"
            " spent_nanos = greatest(0,"
            "  CASE WHEN period_start < core.period_start(limit_period) THEN 0 ELSE spent_nanos END"
            "  + CASE WHEN $4::timestamptz IS NULL"
            "    OR $4 >= greatest(period_start, core.period_start(limit_period))"
            "   THEN $3::bigint ELSE 0 END),"
            " period_start = greatest(period_start, core.period_start(limit_period))"
            " WHERE id = $1",
            attempt["api_key_id"],
            attempt["held_nanos"] if was_held else 0,
            cost_nanos if was_held else cost_nanos - counted,
            None if was_held else attempt["finished_at"],
        )

    async def _charge(
        self,
        conn: asyncpg.pool.PoolConnectionProxy,
        attempt: asyncpg.Record,
        usage: Usage,
        source: CostSource,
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
            " response_expires_at = now() + make_interval(hours => $5),"
            " signs = nullif($6::text[], '{}') WHERE id = $1",
            request_id,
            ending.state,
            ending.error_code,
            ending.response,
            RESPONSE_TTL_HOURS,
            list(ending.signs),
        )
