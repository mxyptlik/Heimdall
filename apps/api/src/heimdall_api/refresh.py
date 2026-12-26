"""Fetching each provider's offer list and keeping the stored offers up to date."""

import asyncio
import json
import logging
import random
import uuid
import zlib
from collections.abc import AsyncIterable, Awaitable, Callable, Iterable, Mapping
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from hashlib import sha256
from typing import Protocol
from urllib.parse import SplitResult, urlencode, urljoin, urlsplit

import asyncpg
import httpx

from .db import Database
from .offer_store import LostLease, OfferStore, ReadingState, RefreshResult
from .sources import REFERENCES, fill
from .sources._common import Paging
from .sources._common import Reading as Reading

log = logging.getLogger("heimdall")

TIMEOUT_S = 30.0
MAX_BYTES = 32 * 1024 * 1024
MAX_DEPTH = 128
MAX_REDIRECTS = 5
MAX_PAGES = 10
MAX_PAGED_ENTRIES = 2000
MAX_PAGED_BYTES = 4 * 1024 * 1024
"""Limits for one provider's list that comes in pages, all pages together."""
REDIRECT_CODES = frozenset({301, 302, 303, 307, 308})
RECENT = timedelta(seconds=60)
"""A second button press within this time returns the last result without asking again."""
DEFAULT_INTERVAL = timedelta(hours=1)
DEFAULT_LEASE = timedelta(seconds=60)
ALERT_AFTER = (timedelta(days=1), fill.LONGEST)
"""When a reference list has been unreadable this long, someone has to know."""
STORE_ERRORS = (
    OSError,
    asyncpg.PostgresError,
    asyncpg.InterfaceError,
    asyncpg.InternalClientError,
)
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


class _TooLarge(FetchError):
    pass


async def _log_alert(message: str) -> None:
    log.error(message)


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
        alert: Callable[[str], Awaitable[None]] = _log_alert,
        references: bool = False,
    ) -> None:
        """`references` reads the price and fact lists even with no source that needs them."""
        if lease <= timedelta(0):
            raise ValueError("the lease must be positive")
        self._sources: dict[str, Source] = {}
        for source in sources:
            if source.connection in self._sources:
                raise ValueError(f"two sources for connection {source.connection!r}")
            self._sources[source.connection] = source
        needed = fill.PROVIDERS.keys() & self._sources.keys()
        self._references: dict[str, Source] = (
            {source.connection: source for source in REFERENCES} if needed or references else {}
        )
        self._client = client
        self._clock = clock
        self._lease = lease
        self._max_bytes = max_bytes
        self._keys = dict(keys or {})
        self._alert = alert
        self.store = OfferStore(
            pool, interval=interval, random_fraction=random_fraction, clock=clock
        )

    async def run_due(self) -> list[RefreshResult]:
        """Reads every connection whose next reading is due, one at a time."""
        connections = [*self._sources, *self._references]
        if not connections:
            return []
        await self.store.ensure(connections)
        found: list[RefreshResult] = []
        for connection in await self.store.due(connections, self._now()):
            try:
                result = await self._refresh(connection)
            except LostLease:
                # Another process took over. The other connections still need their turn.
                log.warning("reading %s took longer than its lease", connection)
                continue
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
        if source.connection not in self._references:
            return await self._read_list(source, token)
        before = await self.store.state(source.connection)
        result = await self._read_list(source, token)
        if not result.ok and (message := _overdue(source.connection, before, result.at)):
            try:
                await self._alert(message)
            except Exception as exc:
                log.error("%s (the alert was not sent: %s)", message, type(exc).__name__)
        return result

    async def _read_list(self, source: Source, token: uuid.UUID) -> RefreshResult:
        at = self._now()
        began = asyncio.get_running_loop().time()
        try:
            headers = self._headers(source)
            if (paging := getattr(source, "paging", None)) is not None:
                reply = await download_pages(
                    self._client,
                    source.url,
                    paging,
                    max_bytes=min(self._max_bytes, MAX_PAGED_BYTES),
                    headers=headers,
                )
            else:
                reply = await download(
                    self._client, source.url, max_bytes=self._max_bytes, headers=headers
                )
            if (follow := getattr(source, "follow", None)) is not None:
                url, digest = follow(reply, at)
                # Both downloads share one time limit, so that they end well within the lease.
                left = TIMEOUT_S - (asyncio.get_running_loop().time() - began)
                reply = await download(
                    self._client, url, max_bytes=self._max_bytes, timeout_s=left, digest=digest
                )
            # Reading a long list takes a while too, so it also leaves the loop free.
            reading = _check_reading(
                source.connection, await asyncio.to_thread(source.read, reply, at)
            )
        except (FetchError, *READ_ERRORS) as exc:
            message = _explain(exc)
            return await self._failed(source, token, at, message)
        try:
            return await self.store.apply_reading(
                source.connection, token, at, reading.offers, reading.skipped
            )
        except (*STORE_ERRORS, *READ_ERRORS) as exc:
            # A list that is refused, or takes too long, must not stop the other connections.
            message = f"The list could not be stored ({type(exc).__name__})."
            return await self._failed(source, token, at, message)

    async def _failed(
        self, source: Source, token: uuid.UUID, at: datetime, message: str
    ) -> RefreshResult:
        log.warning("reading %s failed: %s", source.connection, message)
        return await self.store.fail_reading(source.connection, token, at, message)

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
            # Google's native list refuses a request that also carries Authorization.
            return {"x-goog-api-key": key}
        return {"Authorization": f"Bearer {key}"}

    def _source(self, connection: str) -> Source:
        source = self._sources.get(connection) or self._references.get(connection)
        if source is None:
            raise ValueError(f"there is no source for connection {connection!r}")
        return source

    def _now(self) -> datetime:
        now = self._clock()
        if now.tzinfo is None:
            raise ValueError("the clock must return an aware datetime")
        return now.astimezone(UTC)


def _overdue(connection: str, before: ReadingState | None, at: datetime) -> str | None:
    """What to say when this failure is the first one past a limit, so each is said once."""
    if before is None or before.last_try is None:
        return f"The {connection} list could not be read. Models that need it cannot be used yet."
    if before.last_success is None:
        return None
    was, now = before.last_try - before.last_success, at - before.last_success
    if not any(was < limit <= now for limit in ALERT_AFTER):
        return None
    if now >= fill.LONGEST:
        return (
            f"The {connection} list has been unreadable for {now.days} days. Models that need it"
            " are no longer used until it is back."
        )
    return (
        f"The {connection} list has been unreadable since {before.last_success:%Y-%m-%d %H:%M} UTC."
        f" The last good copy is used for {fill.LONGEST.days} days, then models that need it stop."
    )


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
    digest: str | None = None,
) -> object:
    """Reads one JSON reply: https only, same host only, at most max_bytes, exact decimals.

    With `digest`, a reply with another SHA-256 is refused.
    """
    raw = await _raw(client, url, max_bytes, timeout_s, headers)
    if digest is not None and sha256(raw).hexdigest() != digest:
        raise FetchError("The reply is not the file that was asked for.")
    # A long list takes seconds, and other requests must not wait for it.
    return await asyncio.to_thread(_parse, raw)


async def download_pages(
    client: httpx.AsyncClient,
    url: str,
    paging: Paging,
    *,
    max_bytes: int = MAX_PAGED_BYTES,
    timeout_s: float = TIMEOUT_S,
    headers: Mapping[str, str] | None = None,
) -> object:
    """Reads every page of a list and joins them into one reply, or fails as a whole.

    `max_bytes` and `timeout_s` are for all pages together. A first page without a list of
    entries is returned as it is, for the reader to report.
    """
    try:
        async with asyncio.timeout(timeout_s):
            return await _pages(client, url, paging, max_bytes, timeout_s, headers)
    except TimeoutError as exc:
        raise FetchError(f"The reply took longer than {timeout_s:g} seconds.") from exc


async def _pages(
    client: httpx.AsyncClient,
    url: str,
    paging: Paging,
    max_bytes: int,
    timeout_s: float,
    headers: Mapping[str, str] | None,
) -> object:
    query: dict[str, str | int] = dict([paging.size])
    seen: set[str] = set()
    entries: list[object] = []
    envelope: dict[str, object] = {}
    left = max_bytes
    for number in range(MAX_PAGES):
        address = f"{url}?{urlencode(query)}"
        try:
            raw = await _raw(client, address, left, timeout_s, headers)
        except _TooLarge as exc:
            raise FetchError(_too_large(max_bytes)) from exc
        left -= len(raw)
        page = await asyncio.to_thread(_parse, raw)
        found = page.get(paging.entries) if isinstance(page, dict) else None
        if not isinstance(page, dict) or not isinstance(found, list):
            if number == 0:
                return page
            raise FetchError("A later page of the list is not a list of models.")
        entries.extend(found)
        if len(entries) > MAX_PAGED_ENTRIES:
            raise FetchError(f"The list has more than {MAX_PAGED_ENTRIES} entries.")
        envelope.update(page)
        cursor = paging.cursor(page)
        if cursor is None:
            return {**envelope, paging.entries: entries}
        if cursor in seen:
            raise FetchError("The list repeated a page cursor.")
        seen.add(cursor)
        query[paging.cursor_param] = cursor
    raise FetchError(f"The list has more than {MAX_PAGES} pages.")


async def _raw(
    client: httpx.AsyncClient,
    url: str,
    max_bytes: int,
    timeout_s: float,
    headers: Mapping[str, str] | None,
) -> bytes:
    try:
        async with asyncio.timeout(timeout_s):
            return await _body(client, url, max_bytes, headers)
    except (TimeoutError, httpx.TimeoutException) as exc:
        raise FetchError(f"The reply took longer than {timeout_s:g} seconds.") from exc
    except httpx.HTTPError as exc:
        raise FetchError(f"The provider could not be reached ({type(exc).__name__}).") from exc
    except OSError as exc:
        raise FetchError(f"The provider could not be reached ({type(exc).__name__}).") from exc
    except ValueError as exc:
        raise FetchError(f"The address is not valid: {exc}.") from exc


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
    # Only what `_limited` can decode with a cap on its output.
    asked = httpx.Headers(headers)
    asked["Accept-Encoding"] = "gzip, deflate"
    for _ in range(MAX_REDIRECTS + 1):
        async with client.stream("GET", current, headers=asked, follow_redirects=False) as reply:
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
    """The decoded body, never holding much more than max_bytes of it.

    httpx's own decoding has no output limit, so the raw bytes are decoded here.
    """
    length = reply.headers.get("content-length", "")
    if length.isdigit() and int(length) > max_bytes:
        raise _TooLarge(_too_large(max_bytes))
    named = reply.headers.get("content-encoding", "").lower().split(",")
    codings = [word.strip() for word in named if word.strip() not in ("", "identity")]
    if len(codings) > 1 or (codings and codings[0] not in ("gzip", "x-gzip", "deflate")):
        raise FetchError("The reply is compressed in a way that is not supported.")
    coding = codings[0] if codings else None
    # A reply made in memory (a stand-in) counts as read already; its stream still holds it.
    source = reply.stream if reply.is_stream_consumed else reply.aiter_raw()
    if not isinstance(source, AsyncIterable):
        raise FetchError("The reply could not be read.")
    raw = bytearray()
    decoder = None
    received = 0
    async for chunk in source:
        if not chunk:
            continue
        # Compressed data that yields nothing must end too. Headers and framing add a little.
        received += len(chunk)
        if received > max_bytes + 64 * 1024:
            raise _TooLarge(_too_large(max_bytes))
        if coding is not None:
            if decoder is None:
                decoder = zlib.decompressobj(_window(coding, chunk))
            try:
                # One byte over the room left is enough to know the reply is too large.
                chunk = decoder.decompress(chunk, max_bytes - len(raw) + 1)
            except zlib.error as exc:
                raise FetchError("The compressed reply is damaged.") from exc
        raw.extend(chunk)
        if len(raw) > max_bytes:
            raise _TooLarge(_too_large(max_bytes))
        if decoder is not None and decoder.eof:
            break
    if decoder is not None and not decoder.eof:
        raise FetchError("The compressed reply ended early.")
    return bytes(raw)


def _window(coding: str, first: bytes) -> int:
    """zlib's window setting. "deflate" is sent both with and without the zlib header."""
    if coding != "deflate":
        return 16 + zlib.MAX_WBITS
    wrapped = first[0] & 0x0F == 8 and (len(first) < 2 or (first[0] * 256 + first[1]) % 31 == 0)
    return zlib.MAX_WBITS if wrapped else -zlib.MAX_WBITS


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
