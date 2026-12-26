"""Each connection's own model list, read with that connection's key.

A list belongs to one connection of one workspace. It is stored under the connection's id, read
back only together with the workspace that owns the connection, and never written to the shared
offers. A key is sent only to its own provider's fixed list address.

Each list is also kept as one row per offer (`core.connection_models`), derived when the list is
read, which is what serving and listing use. Nothing is cached.
"""

import asyncio
import json
import logging
import random
import re
import uuid
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any, Literal

import asyncpg
import httpx
from pydantic import TypeAdapter

from .catalog import Catalog
from .connections import Connection, ConnectionStore
from .db import Database
from .errors import ApiError
from .offer import Offer
from .offer_store import OfferStore
from .refresh import (
    MAX_PAGED_BYTES,
    MAX_PAGED_ENTRIES,
    READ_ERRORS,
    TIMEOUT_S,
    FetchError,
    download,
    download_pages,
)
from .sources import anthropic, google, openai
from .sources._common import Paging, Reading, word
from .workspace_offers import Derived, Listed, derive

log = logging.getLogger("heimdall")

INTERVAL = timedelta(hours=1)
MAX_FAILURE_WAIT = timedelta(hours=6)
LEASE = timedelta(seconds=60)
KEPT_FOR = timedelta(days=7)
"""How long the last good list may be used after it was read."""
LOW_LIMIT = 3
"""An empty or halved list is believed when it has been seen this many times in a row."""
PER_TICK = 20
TICK_S = 60.0
MAX_CURSOR = 1000
FILL_AT_ONCE = 200
"""Offers filled between two turns of the event loop."""
_LEFT_OUT = "embedding and reranking models are not supported"
"""Why a reader skips an entry it understood. Every other skip means it could not read one."""

ErrorCode = Literal["key_refused", "unreachable", "bad_reply", "too_large", "key_unreadable"]

_OFFERS = TypeAdapter(list[Offer])
_STATUS = re.compile(r"answered with status (\d{3})\.")


@dataclass(frozen=True)
class _ListSource:
    url: str
    entries: str
    read: Callable[[Mapping[str, Any], datetime], Reading]
    headers: Callable[[str], dict[str, str]]
    paging: Paging | None = None
    refusals: frozenset[int] = frozenset({401, 403})


def _bounded(paging: Paging) -> Paging:
    def cursor(page: Mapping[str, Any]) -> str | None:
        found = paging.cursor(page)
        if found is not None and len(found) > MAX_CURSOR:
            raise ValueError("the page cursor is too long")
        return found

    return replace(paging, cursor=cursor)


SOURCES: Mapping[str, _ListSource] = {
    openai.CONNECTION: _ListSource(
        openai.URL,
        "data",
        openai.read_models,
        lambda key: {"Authorization": f"Bearer {key}"},
    ),
    anthropic.CONNECTION: _ListSource(
        anthropic.URL,
        "data",
        anthropic.read_models,
        lambda key: {"x-api-key": key, "anthropic-version": "2023-06-01"},
        _bounded(anthropic.PAGING),
    ),
    google.CONNECTION: _ListSource(
        google.LIST_URL,
        "models",
        google.read_models,
        # The native list takes this header alone.
        lambda key: {"x-goog-api-key": key},
        _bounded(google.PAGING),
        # Google answers 400, not 401, to a key that is not valid.
        frozenset({400, 401, 403}),
    ),
}
"""The providers whose list depends on the key. The other lists are public."""


class _Failed(Exception):
    def __init__(self, code: ErrorCode) -> None:
        super().__init__(code)
        self.code: ErrorCode = code


def _code(exc: FetchError, source: _ListSource) -> ErrorCode:
    message = str(exc)
    if found := _STATUS.search(message):
        status = int(found[1])
        if status in source.refusals:
            return "key_refused"
        return "unreachable" if status == 429 or status >= 500 else "bad_reply"
    if "larger than" in message or "more than" in message:
        return "too_large"
    if "took longer" in message or "could not be reached" in message:
        return "unreachable"
    return "bad_reply"


class WorkspaceLists:
    """The stored lists. Every read names the workspace that must own the connection."""

    def __init__(self, pool: Database) -> None:
        self._pool = pool

    async def offers_for(
        self, workspace: str, connection_id: uuid.UUID, now: datetime
    ) -> list[Offer] | None:
        """This connection's own list, or None if it has no good list from the last 7 days.

        None also for a connection that belongs to another workspace.
        """
        stored = await self._pool.fetchval(
            "SELECT l.offers FROM core.connection_model_lists l"
            " JOIN core.connections c ON c.id = l.connection_id"
            " WHERE c.workspace_id = $1 AND c.id = $2 AND l.last_success > $3",
            workspace,
            connection_id,
            now - KEPT_FOR,
        )
        return None if stored is None else _OFFERS.validate_json(stored)

    async def states(self, workspace: str, now: datetime) -> dict[uuid.UUID, dict[str, Any]]:
        """How reading went for each of this workspace's connections that has been tried.
        The error is one of the `ErrorCode` words, never anything a provider sent."""
        rows = await self._pool.fetch(
            "SELECT c.id, l.last_success, l.error_code FROM core.connection_model_lists l"
            " JOIN core.connections c ON c.id = l.connection_id"
            " WHERE c.workspace_id = $1 AND l.last_try IS NOT NULL",
            workspace,
        )
        return {
            row["id"]: {
                "last_read": None
                if row["last_success"] is None
                else row["last_success"].astimezone(UTC).isoformat(),
                "error": row["error_code"],
                "out_of_date": row["last_success"] is not None
                and row["last_success"] <= now - KEPT_FOR,
            }
            for row in rows
        }

    async def ids(
        self, workspace: str, connections: Sequence[uuid.UUID], now: datetime
    ) -> dict[str, set[str]]:
        """By provider, what each of these connections' own good lists holds. A connection
        with no such list is not there."""
        rows = await self._pool.fetch(
            "SELECT c.provider, m.offer_id" + _LISTS,
            workspace,
            list(connections),
            now - KEPT_FOR,
        )
        found: dict[str, set[str]] = {}
        for row in rows:
            held = found.setdefault(row["provider"], set())
            if row["offer_id"] is not None:
                held.add(row["offer_id"])
        return found

    async def entries(
        self, workspace: str, connections: Sequence[uuid.UUID], now: datetime
    ) -> list[Any]:
        """The stored rows as they are, for `listed_rows` to read off the event loop."""
        return await self._pool.fetch(
            "SELECT c.provider, m.offer_id, m.card_name, m.card::text AS card,"
            " m.offer::text AS offer" + _LISTS + " AND m.offer_id IS NOT NULL",
            workspace,
            list(connections),
            now - KEPT_FOR,
        )

    async def offers_named(
        self,
        workspace: str,
        connections: Sequence[uuid.UUID],
        now: datetime,
        names: Collection[str],
    ) -> list[Offer]:
        """Only the offers that could be matched to one of these model names."""
        rows = await self._pool.fetch(
            "SELECT m.offer::text AS offer"
            + _LISTS
            + " AND (m.names && $4::text[] OR m.card_name = ANY($4::text[]))"
            " ORDER BY c.provider, m.offer_id",
            workspace,
            list(connections),
            now - KEPT_FOR,
            list(names),
        )
        return [Offer.model_validate_json(row["offer"]) for row in rows]


_LISTS = (
    " FROM core.connection_model_lists l"
    " JOIN core.connections c ON c.id = l.connection_id"
    " LEFT JOIN core.connection_models m ON m.connection_id = l.connection_id"
    " WHERE c.workspace_id = $1 AND c.id = ANY($2::uuid[]) AND l.last_success > $3"
    " AND l.derived_from IS NOT NULL"
)
"""Every read names the workspace that must own the connection."""


def listed_rows(rows: Sequence[Any]) -> list[Listed]:
    """Reads stored rows without validating an `Offer`."""
    # Most offers share their doors, limits and so on, and one object is kept for each.
    kept: dict[str, Any] = {}

    def one(value: Any) -> Any:
        key = json.dumps(value)
        if (made := kept.get(key)) is None:
            made = kept[key] = (
                tuple(SimpleNamespace(**door) for door in value)
                if isinstance(value, list)
                else SimpleNamespace(**value)
            )
        return made

    found = []
    for row in rows:
        stored = json.loads(row["offer"])
        reads, writes = stored.get("reads"), stored.get("writes")
        offer = SimpleNamespace(
            connection=row["provider"],
            id=row["offer_id"],
            canonical_id=stored.get("canonical_id"),
            maker=stored.get("maker"),
            alias_of=stored.get("alias_of"),
            doors=one(stored.get("doors") or []),
            privacy=one(stored["privacy"]),
            limits=one(stored["limits"]),
            can=one(stored["can"]),
            reads=None if reads is None else frozenset(reads),
            writes=None if writes is None else frozenset(writes),
            prices=(),
        )
        found.append(Listed(offer, row["card_name"], row["card"]))
    return found


_STALE = "(l.derived_from IS DISTINCT FROM l.last_success AND l.error_code IS NULL)"
"""An older server saved the list after the rows were derived, so it is read again now."""


class WorkspaceListRefresher:
    """Reads due connections one at a time."""

    def __init__(
        self,
        pool: Database,
        connections: ConnectionStore,
        *,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        random_fraction: Callable[[], float] = random.random,
        new_client: Callable[[], httpx.AsyncClient] = httpx.AsyncClient,
        timeout_s: float = TIMEOUT_S,
        offers: OfferStore | None = None,
        base: Catalog | None = None,
    ) -> None:
        """`offers` fills the gaps of a list, and `base` is needed to make its cards."""
        self._offers = offers
        self._base = base
        self._pool = pool
        self._connections = connections
        self._clock = clock
        self._random = random_fraction
        # One client for each reading, so no cookie passes from one workspace's call to another.
        self._new_client = new_client
        self._timeout_s = timeout_s
        self.lists = WorkspaceLists(pool)

    async def run_due(self) -> int:
        """Reads up to PER_TICK due connections, the longest waiting first. Returns how many."""
        if not self._connections.available:
            return 0
        now = self._clock()
        due = await self._pool.fetch(
            "SELECT c.id FROM core.connections c"  # noqa: S608 - fixed text
            " JOIN core.workspaces w ON w.id = c.workspace_id"
            " LEFT JOIN core.connection_model_lists l ON l.connection_id = c.id"
            " WHERE c.enabled AND w.status = 'active' AND w.deleted_at IS NULL"
            " AND c.provider = ANY($1::text[])"
            " AND (l.next_due IS NULL OR l.next_due <= $2 OR " + _STALE + ")"
            " AND (l.lease_until IS NULL OR l.lease_until <= $2)"
            " ORDER BY l.next_due NULLS FIRST, c.created_at, c.id LIMIT $3",
            list(SOURCES),
            now,
            PER_TICK,
        )
        if not due:
            return 0
        enabled = {found.id: found for found in await self._connections.enabled()}
        read = 0
        for row in due:
            connection = enabled.get(row["id"])
            if connection is None:
                continue
            try:
                read += await self._refresh(connection)
            except asyncpg.ForeignKeyViolationError:
                continue  # Removed while it was being claimed.
            except Exception as exc:
                log.warning(
                    "the model list of %s connection %s was not refreshed: %s",
                    connection.provider,
                    connection.id,
                    type(exc).__name__,
                )
        return read

    async def _claim(self, connection_id: uuid.UUID, token: uuid.UUID) -> bool:
        now = self._clock()
        found = await self._pool.fetchval(
            "INSERT INTO core.connection_model_lists AS l (connection_id, lease_until, lease_token)"  # noqa: S608 - fixed text
            " VALUES ($1, $2, $3)"
            " ON CONFLICT (connection_id) DO UPDATE SET lease_until = $2, lease_token = $3"
            " WHERE (l.lease_until IS NULL OR l.lease_until <= $4)"
            " AND (l.next_due IS NULL OR l.next_due <= $4 OR " + _STALE + ")"
            " RETURNING 1",
            connection_id,
            now + LEASE,
            token,
            now,
        )
        return found is not None

    async def _refresh(self, connection: Connection) -> bool:
        token = uuid.uuid4()
        if not await self._claim(connection.id, token):
            return False
        try:
            offers = await self._read(connection)
            await self._save(connection, token, offers)
        except _Failed as exc:
            await self._fail(connection, token, exc.code, exc.code)
        except Exception as exc:
            # Never the message or a traceback: either could hold the key or a reply.
            await self._fail(connection, token, "bad_reply", type(exc).__name__)
        return True

    async def _read(self, connection: Connection) -> list[Offer]:
        source = SOURCES[connection.provider]
        try:
            key = await self._connections.secret_for(connection.workspace, connection.id)
        except ApiError as exc:
            raise _Failed("key_unreadable") from exc
        try:
            async with self._new_client() as client:
                if source.paging is None:
                    reply = await download(
                        client,
                        source.url,
                        max_bytes=MAX_PAGED_BYTES,
                        timeout_s=self._timeout_s,
                        headers=source.headers(key),
                    )
                else:
                    reply = await download_pages(
                        client,
                        source.url,
                        source.paging,
                        max_bytes=MAX_PAGED_BYTES,
                        timeout_s=self._timeout_s,
                        headers=source.headers(key),
                    )
            entries = reply.get(source.entries) if isinstance(reply, dict) else None
            if not isinstance(reply, dict) or not isinstance(entries, list):
                raise _Failed("bad_reply")
            if len(entries) > MAX_PAGED_ENTRIES:
                raise _Failed("too_large")
            reading = await asyncio.to_thread(source.read, reply, self._clock())
        except FetchError as exc:
            raise _Failed(_code(exc, source)) from exc
        except READ_ERRORS as exc:
            raise _Failed("bad_reply") from exc
        # An entry that repeats the key back is dropped, so the key is never stored. Readers
        # lowercase, rewrite and cut some fields, so the key is also looked for in that form.
        needles = [key.casefold(), json.dumps(key)[1:-1].casefold()]
        if len(rewritten := word(key) or "") >= 8:
            needles.append(rewritten)
        offers = []
        for offer in reading.offers:
            stored = offer.model_dump_json().casefold()
            if not any(needle in stored for needle in needles):
                offers.append(offer)
        # A reply that has entries but gives few or no offers was not understood. It must not
        # pass for a list that the provider cut.
        unread = sum(reason != _LEFT_OUT for _, reason in reading.skipped)
        unread += len(reading.offers) - len(offers)
        if entries and (not offers or unread * 2 > len(entries)):
            raise _Failed("bad_reply")
        if len({offer.id for offer in offers}) != len(offers):
            raise _Failed("bad_reply")
        return offers

    async def _derive(self, connection: Connection, offers: list[Offer]) -> list[Derived]:
        filled = offers
        if self._offers is not None:
            filled = []
            for at in range(0, len(offers), FILL_AT_ONCE):
                part = offers[at : at + FILL_AT_ONCE]
                filled += await self._offers.fill_gaps(connection.provider, part)
                await asyncio.sleep(0)
        return await asyncio.to_thread(derive, self._base, filled, self._clock().date())

    async def _save(self, connection: Connection, token: uuid.UUID, offers: list[Offer]) -> None:
        rows = await self._derive(connection, offers)
        now = self._clock()
        fraction = min(max(self._random(), 0.0), 1.0)
        due = now + INTERVAL * (0.9 + 0.2 * fraction)
        stored = (await asyncio.to_thread(_OFFERS.dump_json, offers)).decode()
        async with self._pool.acquire() as conn, conn.transaction():
            row = await conn.fetchrow(
                "SELECT jsonb_array_length(offers) AS count, short_streak"
                " FROM core.connection_model_lists"
                " WHERE connection_id = $1 AND lease_token = $2 FOR UPDATE",
                connection.id,
                token,
            )
            if row is None:
                return  # Removed, or another process has taken over.
            previous: int | None = row["count"]
            low = not offers or (previous is not None and len(offers) * 2 < previous)
            if not low or row["short_streak"] + 1 >= LOW_LIMIT:
                await conn.execute(
                    "UPDATE core.connection_model_lists SET offers = $3::jsonb,"
                    " last_success = $4, last_try = $4, error_code = NULL, failures = 0,"
                    " short_streak = 0, next_due = $5, lease_until = NULL, lease_token = NULL,"
                    " derived_from = $4"
                    " WHERE connection_id = $1 AND lease_token = $2",
                    connection.id,
                    token,
                    stored,
                    now,
                    due,
                )
                await conn.execute(
                    "DELETE FROM core.connection_models WHERE connection_id = $1", connection.id
                )
                await conn.executemany(
                    "INSERT INTO core.connection_models"
                    " (connection_id, offer_id, names, card_name, card, offer)"
                    " VALUES ($1, $2, $3, $4, $5::jsonb, $6::jsonb)",
                    [
                        (
                            connection.id,
                            row.offer_id,
                            row.names,
                            row.card_name,
                            None if row.card is None else json.dumps(row.card, default=str),
                            row.offer,
                        )
                        for row in rows
                    ],
                )
                return
        await self._fail(connection, token, "bad_reply", "short list", short=True)

    async def _fail(
        self,
        connection: Connection,
        token: uuid.UUID,
        code: ErrorCode,
        why: str,
        *,
        short: bool = False,
    ) -> None:
        """Keeps the last good list, and waits 1 h, doubling to 6 h."""
        log.warning(
            "reading the model list of %s connection %s failed: %s",
            connection.provider,
            connection.id,
            why,
        )
        await self._pool.execute(
            "UPDATE core.connection_model_lists SET last_try = $3::timestamptz, error_code = $4,"
            " failures = failures + 1,"
            " short_streak = CASE WHEN $5::boolean THEN short_streak + 1 ELSE 0 END,"
            " next_due = $3::timestamptz"
            "  + least($6::interval * power(2, least(failures, 16)), $7::interval),"
            " lease_until = NULL, lease_token = NULL"
            " WHERE connection_id = $1 AND lease_token = $2",
            connection.id,
            token,
            self._clock(),
            code,
            short,
            INTERVAL,
            MAX_FAILURE_WAIT,
        )


async def keep_workspace_lists(
    refresher: WorkspaceListRefresher, *, every_s: float = TICK_S
) -> None:
    """Runs until cancelled. A new connection has no row yet, so it is read at the next tick."""
    while True:
        try:
            await refresher.run_due()
        except Exception as exc:
            log.warning("model lists were not refreshed: %s", type(exc).__name__)
        await asyncio.sleep(every_s)
