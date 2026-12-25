"""Offers kept in PostgreSQL: the current list, the change log and each reading's state.

The stored offer is in the shape `offer.Offer` describes. Its hash and comparison leave out
`read_at`, so a new reading that changes nothing does not look like a change.

What a provider leaves out is filled when offers are read, never in what is stored. So a filled
fact cannot outlive its source or pass for the provider's own.
"""

import json
import random
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from functools import lru_cache
from hashlib import sha256
from typing import Literal, cast

import asyncpg
from pydantic import BaseModel, TypeAdapter

from .db import Database
from .offer import Offer
from .sources import fill, model_prices, models_dev

type Json = None | bool | int | float | str | list[Json] | dict[str, Json]
type _Conn = asyncpg.pool.PoolConnectionProxy
type ChangeKind = Literal["new", "changed", "gone", "back"]
CHANGE_KINDS: tuple[ChangeKind, ...] = ("new", "changed", "gone", "back")

DEFAULT_INTERVAL = timedelta(hours=1)
MAX_FAILURE_WAIT = timedelta(hours=6)
LOW_LIMIT = 3
"""How many low readings in a row prove a provider really cut its list."""
MISSED_LIMIT = 2
"""How many successful readings in a row must leave an offer out before it is gone.

Reference rows (model-prices and models.dev) use the same one-reading tolerance: a withdrawn
price or fact lingers for one further successful reading before it becomes gone. This protects
against a transient omission in a full list and matches the existing offer lifecycle.
"""
LEAST_FACTOR = 0.9
"""A good reading is due again after the interval, plus or minus a tenth."""


class LostLease(RuntimeError):
    """Another process has taken over this connection's reading."""


@dataclass(frozen=True)
class OfferChange:
    at: datetime
    connection: str
    offer_id: str
    what: ChangeKind
    fields: dict[str, Json]


@dataclass(frozen=True)
class RefreshResult:
    """What one reading did, or why it failed."""

    connection: str
    at: datetime
    ok: bool
    offers: int = 0
    new: int = 0
    changed: int = 0
    gone: int = 0
    back: int = 0
    error: str | None = None
    skipped: tuple[tuple[str, str], ...] = ()

    def as_json(self) -> dict[str, Json]:
        plain = cast(dict[str, Json], _RESULT.dump_python(self, mode="json"))
        plain["at"] = self.at.isoformat()
        return plain

    @classmethod
    def from_json(cls, data: object) -> "RefreshResult":
        return _RESULT.validate_python(data)


_RESULT = TypeAdapter(RefreshResult)


@dataclass(frozen=True)
class ReadingState:
    connection: str
    last_try: datetime | None
    last_success: datetime | None
    last_error: str | None
    offer_count: int
    next_due: datetime | None
    failures: int
    last_result: RefreshResult | None


class OfferStore:
    """Reads and writes the offers, their changes and each connection's reading state."""

    def __init__(
        self,
        pool: Database,
        *,
        interval: timedelta = DEFAULT_INTERVAL,
        random_fraction: Callable[[], float] = random.random,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        if interval <= timedelta(0):
            raise ValueError("the interval must be positive")
        self._pool = pool
        self._interval = interval
        self._random_fraction = random_fraction
        self._clock = clock

    async def ensure(self, connections: Sequence[str]) -> None:
        """Makes sure each connection has a reading state row."""
        if connections:
            await self._pool.execute(
                "INSERT INTO core.offer_readings (connection) SELECT unnest($1::text[])"
                " ON CONFLICT (connection) DO NOTHING",
                list(connections),
            )

    async def claim(
        self, connection: str, token: uuid.UUID, now: datetime, until: datetime
    ) -> bool:
        """Takes the lease for one connection unless another live process holds it."""
        row = await self._pool.fetchrow(
            "WITH ready AS ("
            " SELECT connection FROM core.offer_readings"
            " WHERE connection = $1 AND (lease_until IS NULL OR lease_until <= $4)"
            " FOR UPDATE SKIP LOCKED)"
            " UPDATE core.offer_readings o SET lease_until = $2, lease_token = $3"
            " FROM ready WHERE o.connection = ready.connection RETURNING o.connection",
            connection,
            until,
            token,
            now,
        )
        return row is not None

    async def due(self, connections: Sequence[str], now: datetime) -> list[str]:
        if not connections:
            return []
        rows = await self._pool.fetch(
            "SELECT connection FROM core.offer_readings"
            " WHERE connection = ANY($1::text[]) AND (next_due IS NULL OR next_due <= $2)"
            " ORDER BY connection",
            list(connections),
            now,
        )
        return [str(row["connection"]) for row in rows]

    async def recent(
        self, connection: str, now: datetime, within: timedelta
    ) -> RefreshResult | None:
        """The last result if it is still fresh and nothing is reading now."""
        row = await self._pool.fetchrow(
            "SELECT last_try, last_result, lease_until FROM core.offer_readings"
            " WHERE connection = $1",
            connection,
        )
        if row is None or row["last_result"] is None:
            return None
        last_try: datetime | None = row["last_try"]
        lease_until: datetime | None = row["lease_until"]
        if last_try is None or (lease_until is not None and lease_until > now):
            return None
        if last_try < now - within:
            return None
        return RefreshResult.from_json(_db_json(row["last_result"]))

    async def fail_reading(
        self, connection: str, token: uuid.UUID, at: datetime, error: str
    ) -> RefreshResult:
        """Records a reading that could not be fetched or read. No offer changes."""
        async with self._pool.acquire() as conn, conn.transaction():
            state = await _locked_state(conn, connection, token)
            failures: int = state["failures"] + 1
            streak: int = state["short_streak"]
            result = RefreshResult(connection, at, ok=False, error=error)
            await _save_failure(
                conn, connection, result, self._failure_at(at, failures), failures, streak
            )
            return result

    async def apply_reading(
        self,
        connection: str,
        token: uuid.UUID,
        at: datetime,
        offers: Sequence[Offer],
        skipped: Sequence[tuple[str, str]] = (),
    ) -> RefreshResult:
        """Applies a whole reading in one transaction, or refuses a broken list."""
        async with self._pool.acquire() as conn, conn.transaction():
            state = await _locked_state(conn, connection, token)
            rows = await conn.fetch(
                "SELECT id, offer, missed, gone_at FROM core.offers WHERE connection = $1",
                connection,
            )
            present = [row for row in rows if row["gone_at"] is None]
            first = state["last_success"] is None
            failures: int = state["failures"]
            streak: int = state["short_streak"]
            low = not first and len(present) > 0 and len(offers) * 2 < len(present)
            if low and streak + 1 < LOW_LIMIT:
                streak += 1
                error = (
                    f"The list lost more than half its offers: {len(offers)} of"
                    f" {len(present)} still present, seen {streak} of {LOW_LIMIT} times."
                )
                result = RefreshResult(
                    connection, at, False, len(offers), error=error, skipped=tuple(skipped)
                )
                await _save_failure(
                    conn,
                    connection,
                    result,
                    self._failure_at(at, failures + 1),
                    failures + 1,
                    streak,
                )
                return result
            return await self._save_reading(
                conn,
                connection,
                at,
                offers,
                rows,
                present,
                skipped,
                first,
                streak + 1 if low else 0,
            )

    async def _save_reading(
        self,
        conn: _Conn,
        connection: str,
        at: datetime,
        offers: Sequence[Offer],
        rows: Sequence[asyncpg.Record],
        present: Sequence[asyncpg.Record],
        skipped: Sequence[tuple[str, str]],
        first: bool,
        streak: int,
    ) -> RefreshResult:
        canonical = [_canonical(offer) for offer in offers]
        digests = [_digest(offer) for offer in canonical]
        existing = {str(row["id"]): row for row in rows}
        writes: list[tuple[str, str, bytes]] = []
        touches: list[str] = []
        reference_touches: list[tuple[str, str]] = []
        changes: list[tuple[str, str, dict[str, Json]]] = []
        seen: set[str] = set()
        new_count = changed_count = gone_count = back_count = 0
        for offer, canon, digest in zip(offers, canonical, digests, strict=True):
            seen.add(offer.id)
            prev = existing.get(offer.id)
            fields: dict[str, Json] = {}
            if prev is not None and not first:
                fields = _differences(_content(_stored_offer(prev["offer"])), _content(canon))
            back = prev is not None and prev["gone_at"] is not None
            if prev is not None and not back and not fields:
                if connection == model_prices.CONNECTION:
                    reference_touches.append((offer.id, str(canon["read_at"])))
                else:
                    touches.append(offer.id)
                continue
            writes.append((offer.id, _as_text(canon), digest))
            if prev is None:
                if not first:
                    changes.append((offer.id, "new", {}))
                    new_count += 1
            else:
                if back:
                    changes.append((offer.id, "back", {}))
                    back_count += 1
                if fields:
                    changes.append((offer.id, "changed", fields))
                    changed_count += 1
        missing: list[str] = []
        gone_now: list[str] = []
        if not first:
            for row in present:
                model_id = str(row["id"])
                if model_id in seen:
                    continue
                if row["missed"] + 1 >= MISSED_LIMIT:
                    gone_now.append(model_id)
                    changes.append((model_id, "gone", {}))
                    gone_count += 1
                else:
                    missing.append(model_id)
        if writes:
            await conn.execute(
                "INSERT INTO core.offers"
                " (connection, id, offer, content_hash, first_seen, last_seen)"
                " SELECT $1, u.id, u.offer::jsonb, u.hash, $2, $2"
                " FROM unnest($3::text[], $4::text[], $5::bytea[]) AS u(id, offer, hash)"
                " ON CONFLICT (connection, id) DO UPDATE SET offer = EXCLUDED.offer,"
                " content_hash = EXCLUDED.content_hash, last_seen = EXCLUDED.last_seen,"
                " missed = 0, gone_at = NULL",
                connection,
                at,
                [item[0] for item in writes],
                [item[1] for item in writes],
                [item[2] for item in writes],
            )
        if touches:
            await conn.execute(
                "UPDATE core.offers SET last_seen = $2, missed = 0"
                " WHERE connection = $1 AND id = ANY($3::text[])",
                connection,
                at,
                touches,
            )
        if reference_touches:
            await conn.execute(
                "UPDATE core.offers o SET last_seen = $2, missed = 0,"
                " offer = jsonb_set(o.offer, '{read_at}', to_jsonb(u.read_at), true)"
                " FROM unnest($3::text[], $4::text[]) AS u(id, read_at)"
                " WHERE o.connection = $1 AND o.id = u.id",
                connection,
                at,
                [item[0] for item in reference_touches],
                [item[1] for item in reference_touches],
            )
        if missing or gone_now:
            await conn.execute(
                "UPDATE core.offers SET missed = missed + 1,"
                " gone_at = CASE WHEN id = ANY($3::text[]) THEN $2 ELSE gone_at END"
                " WHERE connection = $1 AND id = ANY($4::text[])",
                connection,
                at,
                gone_now,
                missing + gone_now,
            )
        if changes:
            await conn.execute(
                "INSERT INTO core.offer_changes (at, connection, offer_id, what, fields)"
                " SELECT $1, $2, u.offer_id, u.what, u.fields::jsonb"
                " FROM unnest($3::text[], $4::text[], $5::text[]) AS u(offer_id, what, fields)",
                at,
                connection,
                [item[0] for item in changes],
                [item[1] for item in changes],
                [_as_text(item[2]) for item in changes],
            )
        present_ids = ({str(row["id"]) for row in present} | seen) - set(gone_now)
        result = RefreshResult(
            connection,
            at,
            ok=True,
            offers=len(offers),
            new=new_count,
            changed=changed_count,
            gone=gone_count,
            back=back_count,
            skipped=tuple(skipped),
        )
        await conn.execute(
            "UPDATE core.offer_readings SET last_try = $2, last_success = $2, last_error = NULL,"
            " offer_count = $3, next_due = $4, failures = 0, short_streak = $5,"
            " lease_until = NULL, lease_token = NULL, last_result = $6::jsonb"
            " WHERE connection = $1",
            connection,
            at,
            len(present_ids),
            at + self._jittered_interval(),
            streak,
            _as_text(result.as_json()),
        )
        return result

    def _failure_at(self, at: datetime, failures: int) -> datetime:
        delay = min(self._interval * 2 ** min(max(0, failures - 1), 16), MAX_FAILURE_WAIT)
        return at + delay

    def _jittered_interval(self) -> timedelta:
        fraction = min(max(self._random_fraction(), 0.0), 1.0)
        return self._interval * (LEAST_FACTOR + 0.2 * fraction)

    async def present(self, connection: str) -> list[Offer]:
        """What the connection sells now, with its gaps filled from the reference lists."""
        provider = fill.PROVIDERS.get(connection)
        if provider is None:
            return await self.present_raw(connection)
        now = self._clock()
        rows = await self._pool.fetch(
            "SELECT connection, id, offer::text AS offer, last_seen FROM core.offers"
            " WHERE gone_at IS NULL AND (connection = $1 OR"
            " (connection = ANY($2::text[]) AND starts_with(id, $3 || '/')"
            " AND last_seen >= $4"
            " AND (connection <> $5 OR (offer->>'read_at')::timestamptz >= $4)))"
            " ORDER BY id",
            connection,
            [model_prices.CONNECTION, models_dev.CONNECTION],
            provider,
            now - fill.LONGEST,
            model_prices.CONNECTION,
        )
        found = {(row["connection"], row["id"]): row for row in rows}
        announced: dict[str, list[Offer]] = {}
        for row in rows:
            if row["connection"] != model_prices.CONNECTION:
                continue
            model, at, _ = row["id"].partition(model_prices.AT)
            today = found.get((model_prices.CONNECTION, model))
            # An announcement counts only if the latest reading still made it.
            if at and today is not None and row["last_seen"] == today["last_seen"]:
                announced.setdefault(model, []).append(_offer(row["offer"]))
        filled: list[Offer] = []
        for row in rows:
            if row["connection"] != connection:
                continue
            name = f"{provider}/{row['id']}"
            priced = found.get((model_prices.CONNECTION, name))
            facts = found.get((models_dev.CONNECTION, name))
            filled.append(
                fill.fill(
                    _offer(row["offer"]),
                    None
                    if priced is None
                    else model_prices.in_force(
                        _offer(priced["offer"]), announced.get(name, ()), now
                    ),
                    None if facts is None else _offer(facts["offer"]),
                )
            )
        return filled

    async def present_raw(self, connection: str) -> list[Offer]:
        """Only what the connection itself said."""
        rows = await self._pool.fetch(
            "SELECT offer FROM core.offers WHERE connection = $1 AND gone_at IS NULL ORDER BY id",
            connection,
        )
        return [_offer(row["offer"]) for row in rows]

    async def one(self, connection: str, offer_id: str) -> Offer | None:
        row = await self._pool.fetchrow(
            "SELECT offer FROM core.offers WHERE connection = $1 AND id = $2",
            connection,
            offer_id,
        )
        return None if row is None else _offer(row["offer"])

    async def changes(self, connection: str | None = None, limit: int = 100) -> list[OfferChange]:
        if limit < 1:
            raise ValueError("the limit must be at least 1")
        rows = await self._pool.fetch(
            "SELECT at, connection, offer_id, what, fields FROM core.offer_changes"
            " WHERE ($1::text IS NULL OR connection = $1)"
            " ORDER BY at DESC, id DESC LIMIT $2",
            connection,
            limit,
        )
        return [_change(row) for row in rows]

    async def readings(self) -> list[ReadingState]:
        rows = await self._pool.fetch(
            "SELECT connection, last_try, last_success, last_error, offer_count, next_due,"
            " failures, last_result FROM core.offer_readings ORDER BY connection"
        )
        return [_reading_state(row) for row in rows]

    async def state(self, connection: str) -> ReadingState | None:
        row = await self._pool.fetchrow(
            "SELECT connection, last_try, last_success, last_error, offer_count, next_due,"
            " failures, last_result FROM core.offer_readings WHERE connection = $1",
            connection,
        )
        return None if row is None else _reading_state(row)


async def _locked_state(conn: _Conn, connection: str, token: uuid.UUID) -> asyncpg.Record:
    state = await conn.fetchrow(
        "SELECT last_success, failures, short_streak, lease_token"
        " FROM core.offer_readings WHERE connection = $1 FOR UPDATE",
        connection,
    )
    if state is None or state["lease_token"] != token:
        raise LostLease(connection)
    return state


def _canonical(offer: Offer) -> dict[str, Json]:
    plain = _plain(offer)
    if not isinstance(plain, dict):
        raise TypeError("an offer must be written as an object")
    return plain


def _plain(value: object) -> Json:
    if isinstance(value, BaseModel):
        return _plain(value.model_dump(mode="python"))
    if isinstance(value, dict):
        return {str(key): _plain(item) for key, item in value.items()}
    if isinstance(value, (set, frozenset)):
        return sorted((_plain(item) for item in value), key=_as_text)
    if isinstance(value, (list, tuple)):
        return [_plain(item) for item in value]
    if isinstance(value, Decimal):
        return "0" if value == 0 else str(value.normalize())
    if isinstance(value, datetime):
        return value.isoformat()
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    raise TypeError(f"cannot store {type(value).__name__} as an offer")


def _as_text(value: Json) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False)


def _content(offer: dict[str, Json]) -> dict[str, Json]:
    return {key: value for key, value in offer.items() if key != "read_at"}


def _digest(offer: dict[str, Json]) -> bytes:
    text = json.dumps(_content(offer), sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return sha256(text.encode("utf-8")).digest()


def _differences(old: dict[str, Json], new: dict[str, Json], prefix: str = "") -> dict[str, Json]:
    found: dict[str, Json] = {}
    for key in sorted(old.keys() | new.keys()):
        name = f"{prefix}.{key}" if prefix else key
        before, after = old.get(key), new.get(key)
        if isinstance(before, dict) and isinstance(after, dict):
            found.update(_differences(before, after, name))
        elif before != after:
            found[name] = {"old": before, "new": after}
    return found


async def _save_failure(
    conn: _Conn,
    connection: str,
    result: RefreshResult,
    next_due: datetime,
    failures: int,
    streak: int,
) -> None:
    await conn.execute(
        "UPDATE core.offer_readings SET last_try = $2, last_error = $3, next_due = $4,"
        " failures = $5, short_streak = $6, lease_until = NULL, lease_token = NULL,"
        " last_result = $7::jsonb WHERE connection = $1",
        connection,
        result.at,
        result.error,
        next_due,
        failures,
        streak,
        _as_text(result.as_json()),
    )


def _db_json(value: object) -> Json:
    """asyncpg gives jsonb columns as text, so decode them here."""
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError as exc:
            raise ValueError("a stored JSON value is not valid JSON") from exc
    return cast(Json, value)


def _stored_offer(value: object) -> dict[str, Json]:
    plain = _db_json(value)
    if not isinstance(plain, dict):
        raise ValueError("a stored offer must be an object")
    return plain


@lru_cache(maxsize=2048)
def _offer(value: str) -> Offer:
    """Offers rarely change but are read for every request, so the reading of each is kept."""
    return Offer.model_validate(_stored_offer(value))


def _change_kind(value: object) -> ChangeKind:
    if isinstance(value, str) and value in CHANGE_KINDS:
        return value
    raise ValueError(f"unknown change kind {value!r}")


def _change(row: asyncpg.Record) -> OfferChange:
    fields = _db_json(row["fields"])
    if not isinstance(fields, dict):
        raise ValueError("a change's fields must be an object")
    return OfferChange(
        row["at"], row["connection"], row["offer_id"], _change_kind(row["what"]), fields
    )


def _reading_state(row: asyncpg.Record) -> ReadingState:
    raw = row["last_result"]
    return ReadingState(
        connection=row["connection"],
        last_try=row["last_try"],
        last_success=row["last_success"],
        last_error=row["last_error"],
        offer_count=row["offer_count"],
        next_due=row["next_due"],
        failures=row["failures"],
        last_result=None if raw is None else RefreshResult.from_json(_db_json(raw)),
    )
