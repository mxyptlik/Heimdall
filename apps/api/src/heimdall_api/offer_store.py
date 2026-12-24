"""Offers kept in PostgreSQL: the current list, the change log and each reading's state.

The stored offer is in the shape `offer.Offer` describes. Its hash and comparison leave out
`read_at`, so a new reading that changes nothing does not look like a change.
"""

import json
import random
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from hashlib import sha256
from typing import Literal

import asyncpg
from pydantic import BaseModel

from .db import Database
from .offer import Offer

type Json = None | bool | int | float | str | list[Json] | dict[str, Json]
type _Conn = asyncpg.pool.PoolConnectionProxy
ChangeKind = Literal["new", "changed", "gone", "back"]
CHANGE_KINDS: tuple[ChangeKind, ...] = ("new", "changed", "gone", "back")

DEFAULT_INTERVAL = timedelta(hours=1)
MAX_FAILURE_WAIT = timedelta(hours=6)
LOW_LIMIT = 3
"""How many low readings in a row prove a provider really cut its list."""
MISSED_LIMIT = 2
"""How many successful readings in a row must leave an offer out before it is gone."""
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
        return {
            "connection": self.connection,
            "at": self.at.isoformat(),
            "ok": self.ok,
            "offers": self.offers,
            "new": self.new,
            "changed": self.changed,
            "gone": self.gone,
            "back": self.back,
            "error": self.error,
            "skipped": [[name, reason] for name, reason in self.skipped],
        }

    @classmethod
    def from_json(cls, data: object) -> "RefreshResult":
        if not isinstance(data, dict):
            raise ValueError("a saved refresh result must be an object")

        def text(key: str) -> str:
            value = data.get(key)
            if not isinstance(value, str):
                raise ValueError(f"refresh result {key} must be text")
            return value

        def count(key: str) -> int:
            value = data.get(key, 0)
            if isinstance(value, bool) or not isinstance(value, int):
                raise ValueError(f"refresh result {key} must be a whole number")
            return value

        ok = data.get("ok")
        if not isinstance(ok, bool):
            raise ValueError("refresh result ok must be true or false")
        error = data.get("error")
        if error is not None and not isinstance(error, str):
            raise ValueError("refresh result error must be text or null")
        raw_skipped = data.get("skipped", [])
        if not isinstance(raw_skipped, list):
            raise ValueError("refresh result skipped must be a list")
        skipped: list[tuple[str, str]] = []
        for item in raw_skipped:
            if (
                not isinstance(item, list)
                or len(item) != 2
                or not isinstance(item[0], str)
                or not isinstance(item[1], str)
            ):
                raise ValueError("each skipped entry must be a name and a reason")
            skipped.append((item[0], item[1]))
        return cls(
            connection=text("connection"),
            at=datetime.fromisoformat(text("at")),
            ok=ok,
            offers=count("offers"),
            new=count("new"),
            changed=count("changed"),
            gone=count("gone"),
            back=count("back"),
            error=error,
            skipped=tuple(skipped),
        )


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
    ) -> None:
        if interval <= timedelta(0):
            raise ValueError("the interval must be positive")
        self._pool = pool
        self._interval = interval
        self._random_fraction = random_fraction

    async def ensure(self, connections: Sequence[str]) -> None:
        """Makes sure each connection has a reading state row."""
        if not connections:
            return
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
        last_try = _time(row["last_try"])
        lease_until = _time(row["lease_until"])
        if last_try is None:
            return None
        if lease_until is not None and lease_until > now:
            return None
        if last_try < now - within:
            return None
        return RefreshResult.from_json(_db_json(row["last_result"]))

    async def fail_reading(
        self, connection: str, token: uuid.UUID, at: datetime, error: str
    ) -> RefreshResult:
        """Records a reading that could not be fetched or read. No offer changes."""
        async with self._pool.acquire() as conn, conn.transaction():
            state = await conn.fetchrow(
                "SELECT failures, short_streak, lease_token FROM core.offer_readings"
                " WHERE connection = $1 FOR UPDATE",
                connection,
            )
            if state is None or state["lease_token"] != token:
                raise LostLease(connection)
            failures = _integer(state["failures"]) + 1
            streak = _integer(state["short_streak"])
            result = RefreshResult(connection, at, ok=False, error=error)
            await _save_failure(
                conn,
                connection,
                at,
                error,
                self._failure_at(at, failures),
                failures,
                streak,
                result,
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
        canonical = [_canonical(offer) for offer in offers]
        digests = [_digest(offer) for offer in canonical]
        async with self._pool.acquire() as conn, conn.transaction():
            state = await conn.fetchrow(
                "SELECT last_success, failures, short_streak, lease_token"
                " FROM core.offer_readings WHERE connection = $1 FOR UPDATE",
                connection,
            )
            if state is None or state["lease_token"] != token:
                raise LostLease(connection)
            rows = await conn.fetch(
                "SELECT id, offer, missed, gone_at FROM core.offers WHERE connection = $1",
                connection,
            )
            present = [row for row in rows if row["gone_at"] is None]
            first = _time(state["last_success"]) is None
            failures = _integer(state["failures"])
            streak = _integer(state["short_streak"])
            low = not first and len(present) > 0 and len(offers) * 2 < len(present)
            if low and streak + 1 < LOW_LIMIT:
                return await self._refuse(
                    conn, connection, at, offers, present, skipped, failures, streak
                )
            return await self._save_reading(
                conn,
                connection,
                at,
                offers,
                canonical,
                digests,
                rows,
                present,
                skipped,
                first,
                streak + 1 if low else 0,
            )

    async def _refuse(
        self,
        conn: _Conn,
        connection: str,
        at: datetime,
        offers: Sequence[Offer],
        present: Sequence[asyncpg.Record],
        skipped: Sequence[tuple[str, str]],
        failures: int,
        streak: int,
    ) -> RefreshResult:
        streak += 1
        message = (
            f"The list lost more than half its offers: {len(offers)} of {len(present)}"
            f" still present, seen {streak} of {LOW_LIMIT} times."
        )
        result = RefreshResult(
            connection,
            at,
            ok=False,
            offers=len(offers),
            error=message,
            skipped=tuple(skipped),
        )
        failures += 1
        await _save_failure(
            conn,
            connection,
            at,
            message,
            self._failure_at(at, failures),
            failures,
            streak,
            result,
        )
        return result

    async def _save_reading(
        self,
        conn: _Conn,
        connection: str,
        at: datetime,
        offers: Sequence[Offer],
        canonical: Sequence[dict[str, Json]],
        digests: Sequence[bytes],
        rows: Sequence[asyncpg.Record],
        present: Sequence[asyncpg.Record],
        skipped: Sequence[tuple[str, str]],
        first: bool,
        streak: int,
    ) -> RefreshResult:
        existing = {str(row["id"]): row for row in rows}
        inserts: list[tuple[str, str, bytes]] = []
        updates: list[tuple[str, str, bytes]] = []
        touches: list[str] = []
        changes: list[tuple[str, str, dict[str, Json]]] = []
        present_ids = {str(row["id"]) for row in present}
        seen_ids: set[str] = set()
        new_count = changed_count = gone_count = back_count = 0
        for offer, canon, digest in zip(offers, canonical, digests, strict=True):
            seen_ids.add(offer.id)
            text = json.dumps(canon, sort_keys=True, ensure_ascii=False)
            prev = existing.get(offer.id)
            if prev is None:
                inserts.append((offer.id, text, digest))
                if not first:
                    changes.append((offer.id, "new", {}))
                    new_count += 1
                continue
            old = _stored_offer(prev["offer"])
            fields = {} if first else _differences(_content(old), _content(canon))
            if prev["gone_at"] is not None:
                updates.append((offer.id, text, digest))
                changes.append((offer.id, "back", {}))
                back_count += 1
                if fields:
                    changes.append((offer.id, "changed", fields))
                    changed_count += 1
            elif fields:
                updates.append((offer.id, text, digest))
                changes.append((offer.id, "changed", fields))
                changed_count += 1
            else:
                touches.append(offer.id)
        missing_once: list[str] = []
        gone_now: list[str] = []
        if not first:
            for row in present:
                model_id = str(row["id"])
                if model_id in seen_ids:
                    continue
                if _integer(row["missed"]) + 1 >= MISSED_LIMIT:
                    gone_now.append(model_id)
                    changes.append((model_id, "gone", {}))
                    gone_count += 1
                else:
                    missing_once.append(model_id)
        if inserts:
            await conn.execute(
                "INSERT INTO core.offers"
                " (connection, id, offer, content_hash, first_seen, last_seen)"
                " SELECT $1, u.id, u.offer::jsonb, u.hash, $2, $2"
                " FROM unnest($3::text[], $4::text[], $5::bytea[]) AS u(id, offer, hash)",
                connection,
                at,
                [item[0] for item in inserts],
                [item[1] for item in inserts],
                [item[2] for item in inserts],
            )
        if updates:
            await conn.execute(
                "UPDATE core.offers o SET offer = u.offer::jsonb, content_hash = u.hash,"
                " last_seen = $2, missed = 0, gone_at = NULL"
                " FROM unnest($3::text[], $4::text[], $5::bytea[]) AS u(id, offer, hash)"
                " WHERE o.connection = $1 AND o.id = u.id",
                connection,
                at,
                [item[0] for item in updates],
                [item[1] for item in updates],
                [item[2] for item in updates],
            )
        if touches:
            await conn.execute(
                "UPDATE core.offers SET last_seen = $2, missed = 0"
                " WHERE connection = $1 AND id = ANY($3::text[])",
                connection,
                at,
                touches,
            )
        if missing_once:
            await conn.execute(
                "UPDATE core.offers SET missed = missed + 1"
                " WHERE connection = $1 AND id = ANY($2::text[])",
                connection,
                missing_once,
            )
        if gone_now:
            await conn.execute(
                "UPDATE core.offers SET missed = missed + 1, gone_at = $2"
                " WHERE connection = $1 AND id = ANY($3::text[])",
                connection,
                at,
                gone_now,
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
                [json.dumps(item[2], sort_keys=True, ensure_ascii=False) for item in changes],
            )
        present_ids = (present_ids | seen_ids) - set(gone_now)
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
            json.dumps(result.as_json(), sort_keys=True, ensure_ascii=False),
        )
        return result

    def _failure_at(self, at: datetime, failures: int) -> datetime:
        delay = self._interval
        for _ in range(max(0, failures - 1)):
            if delay >= MAX_FAILURE_WAIT:
                break
            delay *= 2
        return at + min(delay, MAX_FAILURE_WAIT)

    def _jittered_interval(self) -> timedelta:
        fraction = min(max(self._random_fraction(), 0.0), 1.0)
        return self._interval * (LEAST_FACTOR + 0.2 * fraction)

    async def present(self, connection: str) -> list[Offer]:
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
        items = [_plain(item) for item in value]
        return sorted(items, key=_json_key)
    if isinstance(value, (list, tuple)):
        return [_plain(item) for item in value]
    if isinstance(value, Decimal):
        return "0" if value == 0 else str(value.normalize())
    if isinstance(value, datetime):
        return value.isoformat()
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    raise TypeError(f"cannot store {type(value).__name__} as an offer")


def _json_key(value: Json) -> str:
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
    at: datetime,
    error: str,
    next_due: datetime,
    failures: int,
    streak: int,
    result: RefreshResult,
) -> None:
    await conn.execute(
        "UPDATE core.offer_readings SET last_try = $2, last_error = $3, next_due = $4,"
        " failures = $5, short_streak = $6, lease_until = NULL, lease_token = NULL,"
        " last_result = $7::jsonb WHERE connection = $1",
        connection,
        at,
        error,
        next_due,
        failures,
        streak,
        json.dumps(result.as_json(), sort_keys=True, ensure_ascii=False),
    )


def _as_json(value: object) -> Json:
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, list):
        return [_as_json(item) for item in value]
    if isinstance(value, dict):
        return {str(key): _as_json(item) for key, item in value.items()}
    raise TypeError(f"cannot read {type(value).__name__} as JSON")


def _db_json(value: object) -> Json:
    """asyncpg gives jsonb columns as text, so decode them here."""
    if isinstance(value, str):
        try:
            return _as_json(json.loads(value))
        except ValueError as exc:
            raise ValueError("a stored JSON value is not valid JSON") from exc
    return _as_json(value)


def _stored_offer(value: object) -> dict[str, Json]:
    plain = _db_json(value)
    if not isinstance(plain, dict):
        raise ValueError("a stored offer must be an object")
    return plain


def _offer(value: object) -> Offer:
    return Offer.model_validate(_stored_offer(value))


def _change_kind(value: object) -> ChangeKind:
    if isinstance(value, str):
        for kind in CHANGE_KINDS:
            if value == kind:
                return kind
    raise ValueError(f"unknown change kind {value!r}")


def _change(row: asyncpg.Record) -> OfferChange:
    at = _time(row["at"])
    connection = _text(row["connection"])
    offer_id = _text(row["offer_id"])
    if at is None or connection is None or offer_id is None:
        raise ValueError("a change must have a time, a connection and an offer id")
    fields = _db_json(row["fields"])
    if not isinstance(fields, dict):
        raise ValueError("a change's fields must be an object")
    return OfferChange(at, connection, offer_id, _change_kind(row["what"]), fields)


def _reading_state(row: asyncpg.Record) -> ReadingState:
    connection = _text(row["connection"])
    if connection is None:
        raise ValueError("a reading state must have a connection")
    raw = row["last_result"]
    last = None if raw is None else RefreshResult.from_json(_db_json(raw))
    return ReadingState(
        connection=connection,
        last_try=_time(row["last_try"]),
        last_success=_time(row["last_success"]),
        last_error=_text(row["last_error"]),
        offer_count=_integer(row["offer_count"]),
        next_due=_time(row["next_due"]),
        failures=_integer(row["failures"]),
        last_result=last,
    )


def _integer(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"expected a whole number, found {type(value).__name__}")
    return value


def _time(value: object) -> datetime | None:
    if value is None:
        return None
    if not isinstance(value, datetime):
        raise TypeError(f"expected a time, found {type(value).__name__}")
    return value


def _text(value: object) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError(f"expected text, found {type(value).__name__}")
    return value
