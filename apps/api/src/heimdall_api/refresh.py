"""Fetching each provider's offer list and keeping the stored offers up to date."""

import asyncio
import json
import logging
import random
import uuid
from collections.abc import Callable, Iterable, Mapping
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Protocol
from urllib.parse import SplitResult, urljoin, urlsplit

import httpx

from .db import Database
from .offer_store import OfferStore, RefreshResult
from .sources._common import Reading as Reading

log = logging.getLogger("heimdall")

TIMEOUT_S = 30.0
MAX_BYTES = 32 * 1024 * 1024
MAX_DEPTH = 128
MAX_REDIRECTS = 5
REDIRECT_CODES = frozenset({301, 302, 303, 307, 308})
RECENT = timedelta(seconds=60)
"""A second button press within this time returns the last result without asking again."""
DEFAULT_INTERVAL = timedelta(hours=1)
DEFAULT_LEASE = timedelta(seconds=60)
READ_ERRORS = (
    ValueError,
    TypeError,
    KeyError,
    IndexError,
    AttributeError,
    ArithmeticError,
    RecursionError,
)


class Source(Protocol):
    """What one provider connection's reader looks like."""

    @property
    def connection(self) -> str: ...

    @property
    def url(self) -> str: ...

    def read(self, reply: object, read_at: datetime) -> Reading: ...


class FetchError(Exception):
    """A reply that could not be fetched or understood, with a message for people."""


class Refresher:
    """Reads due connections and keeps offers, changes and reading state up to date."""

    def __init__(
        self,
        pool: Database,
        sources: Iterable[Source],
        client: httpx.AsyncClient,
        *,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        interval: timedelta = DEFAULT_INTERVAL,
        lease: timedelta = DEFAULT_LEASE,
        random_fraction: Callable[[], float] = random.random,
        max_bytes: int = MAX_BYTES,
        keys: Mapping[str, str] | None = None,
    ) -> None:
        if lease <= timedelta(0):
            raise ValueError("the lease must be positive")
        self._sources: dict[str, Source] = {}
        for source in sources:
            if source.connection in self._sources:
                raise ValueError(f"two sources for connection {source.connection!r}")
            self._sources[source.connection] = source
        self._client = client
        self._clock = clock
        self._lease = lease
        self._max_bytes = max_bytes
        self._keys = dict(keys or {})
        self.store = OfferStore(pool, interval=interval, random_fraction=random_fraction)

    async def run_due(self) -> list[RefreshResult]:
        """Reads every connection whose next reading is due, one at a time."""
        connections = list(self._sources)
        if not connections:
            return []
        await self.store.ensure(connections)
        found: list[RefreshResult] = []
        for connection in await self.store.due(connections, self._now()):
            result = await self._refresh(connection)
            if result is not None:
                found.append(result)
        return found

    async def refresh(self, connection: str) -> RefreshResult:
        """Reads one connection now, unless it was read within the last minute."""
        source = self._source(connection)
        await self.store.ensure([connection])
        now = self._now()
        recent = await self.store.recent(connection, now, RECENT)
        if recent is not None:
            return recent
        token = uuid.uuid4()
        if await self.store.claim(connection, token, now, now + self._lease):
            return await self._read(source, token)
        return await self._wait_for_result(source)

    async def _refresh(self, connection: str) -> RefreshResult | None:
        source = self._source(connection)
        token = uuid.uuid4()
        now = self._now()
        if not await self.store.claim(connection, token, now, now + self._lease):
            return None
        return await self._read(source, token)

    async def _wait_for_result(self, source: Source) -> RefreshResult:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + self._lease.total_seconds() + 5.0
        while loop.time() < deadline:
            now = self._now()
            recent = await self.store.recent(source.connection, now, RECENT)
            if recent is not None:
                return recent
            token = uuid.uuid4()
            if await self.store.claim(source.connection, token, now, now + self._lease):
                return await self._read(source, token)
            await asyncio.sleep(0.05)
        raise TimeoutError(f"another refresh of {source.connection!r} is still running")

    async def _read(self, source: Source, token: uuid.UUID) -> RefreshResult:
        at = self._now()
        try:
            headers = self._headers(source)
            reply = await download(
                self._client, source.url, max_bytes=self._max_bytes, headers=headers
            )
            reading = _check_reading(source.connection, source.read(reply, at))
        except (FetchError, *READ_ERRORS) as exc:
            message = _explain(exc)
            log.warning("reading %s failed: %s", source.connection, message)
            return await self.store.fail_reading(source.connection, token, at, message)
        return await self.store.apply_reading(
            source.connection, token, at, reading.offers, reading.skipped
        )

    def _headers(self, source: Source) -> dict[str, str]:
        if not getattr(source, "needs_key", False):
            return {}
        key = self._keys.get(source.connection)
        if not key:
            raise FetchError(f"The {source.connection} list needs an API key.")
        auth = getattr(source, "auth", "none")
        if auth == "anthropic":
            return {"x-api-key": key, "anthropic-version": "2023-06-01"}
        if auth == "google":
            return {"x-goog-api-key": key, "Authorization": f"Bearer {key}"}
        return {"Authorization": f"Bearer {key}"}

    def _source(self, connection: str) -> Source:
        source = self._sources.get(connection)
        if source is None:
            raise ValueError(f"there is no source for connection {connection!r}")
        return source

    def _now(self) -> datetime:
        now = self._clock()
        if now.tzinfo is None:
            raise ValueError("the clock must return an aware datetime")
        return now.astimezone(UTC)


def _check_reading(connection: str, reading: object) -> Reading:
    if not isinstance(reading, Reading):
        raise TypeError("the source did not return a Reading")
    seen: set[str] = set()
    for offer in reading.offers:
        if offer.connection != connection:
            raise ValueError(
                f"offer {offer.id!r} says it is from {offer.connection!r}, not {connection!r}"
            )
        if offer.id in seen:
            raise ValueError(f"the reading has two offers with id {offer.id!r}")
        seen.add(offer.id)
    return reading


async def download(
    client: httpx.AsyncClient,
    url: str,
    *,
    max_bytes: int = MAX_BYTES,
    timeout_s: float = TIMEOUT_S,
    headers: Mapping[str, str] | None = None,
) -> object:
    """Reads one JSON reply: https only, same host only, at most max_bytes, exact decimals."""
    try:
        async with asyncio.timeout(timeout_s):
            raw = await _body(client, url, max_bytes, headers)
    except (TimeoutError, httpx.TimeoutException) as exc:
        raise FetchError(f"The reply took longer than {timeout_s:g} seconds.") from exc
    except httpx.HTTPError as exc:
        raise FetchError(f"The provider could not be reached ({type(exc).__name__}).") from exc
    except OSError as exc:
        raise FetchError(f"The provider could not be reached ({type(exc).__name__}).") from exc
    except ValueError as exc:
        raise FetchError(f"The address is not valid: {exc}.") from exc
    return _parse(raw)


async def _body(
    client: httpx.AsyncClient,
    url: str,
    max_bytes: int,
    headers: Mapping[str, str] | None = None,
) -> bytes:
    origin = urlsplit(url)
    if origin.scheme != "https" or not origin.hostname:
        raise FetchError("The address must start with https://.")
    if origin.username is not None or origin.password is not None:
        raise FetchError("The address must not contain a username or password.")
    current = url
    for _ in range(MAX_REDIRECTS + 1):
        async with client.stream("GET", current, headers=headers, follow_redirects=False) as reply:
            if reply.status_code in REDIRECT_CODES:
                where = reply.headers.get("location")
                if not where:
                    raise FetchError(
                        f"The provider answered with a redirect ({reply.status_code})"
                        " and no address."
                    )
                wanted = urljoin(current, where)
                target = urlsplit(wanted)
                if target.scheme != "https":
                    raise FetchError("The provider redirected to an address that is not https.")
                if target.username is not None or target.password is not None:
                    raise FetchError("The address must not contain a username or password.")
                if target.hostname != origin.hostname or _port(target) != _port(origin):
                    raise FetchError("The provider redirected to another host, which is refused.")
                current = wanted
                continue
            if reply.status_code != 200:
                raise FetchError(f"The provider answered with status {reply.status_code}.")
            return await _limited(reply, max_bytes)
    raise FetchError("The provider redirected too many times.")


def _port(parts: SplitResult) -> int:
    return 443 if parts.port is None else parts.port


async def _limited(reply: httpx.Response, max_bytes: int) -> bytes:
    length = reply.headers.get("content-length", "")
    if length.isdigit() and int(length) > max_bytes:
        raise FetchError(_too_large(max_bytes))
    raw = bytearray()
    async for chunk in reply.aiter_bytes():
        raw.extend(chunk)
        if len(raw) > max_bytes:
            raise FetchError(_too_large(max_bytes))
    return bytes(raw)


def _too_large(max_bytes: int) -> str:
    if max_bytes % (1024 * 1024) == 0:
        return f"The reply is larger than {max_bytes // (1024 * 1024)} MB."
    return f"The reply is larger than {max_bytes} bytes."


def _parse(raw: bytes) -> object:
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise FetchError("The reply is not valid UTF-8.") from exc
    if _too_deep(text):
        raise FetchError("The reply is nested too deeply.")
    try:
        return json.loads(text, parse_float=Decimal, parse_constant=_no_constant)
    except RecursionError as exc:
        raise FetchError("The reply is nested too deeply.") from exc
    except ValueError as exc:
        raise FetchError(f"The reply is not valid JSON: {exc}") from exc


def _too_deep(text: str) -> bool:
    depth = 0
    in_string = escaped = False
    for char in text:
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
        elif char == '"':
            in_string = True
        elif char in "[{":
            depth += 1
            if depth > MAX_DEPTH:
                return True
        elif char in "]}":
            depth -= 1
    return False


def _no_constant(name: str) -> Decimal:
    raise ValueError(f"{name} is not a finite number")


def _explain(exc: BaseException) -> str:
    if isinstance(exc, FetchError):
        return str(exc)
    if isinstance(exc, RecursionError):
        return "The reply is nested too deeply."
    words = " ".join(str(exc).split()) or type(exc).__name__
    return f"The reply could not be read: {words[:300]}"
