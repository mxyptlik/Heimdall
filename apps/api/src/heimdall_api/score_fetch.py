"""Download the shared score file once a day and keep the last good one on disk.

Off unless an address is given: there is no default. `score_file` decides what is good.
A file that cannot be downloaded or is refused changes nothing, so this works offline.
"""

import asyncio
import fcntl
import logging
import os
import stat
import tempfile
import time
from collections.abc import Callable
from datetime import UTC, date, datetime
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import httpx

from . import score_file
from .refresh import MAX_REDIRECTS, REDIRECT_CODES, TIMEOUT_S
from .score_file import MAX_BYTES, Refused, ScoreFile

log = logging.getLogger("heimdall")

EVERY_S = 24 * 60 * 60.0
RETRY_S = 60 * 60.0
"""After a failure, such as having no network at the start."""
LOCK_TRIES = 50
LOCK_WAIT_S = 0.1


def check_url(url: str) -> str:
    """The address, or ValueError. The message never quotes it: it may hold a token."""
    try:
        parts = urlsplit(url)
        port = parts.port  # Raises for a port that is not a number.
    except ValueError:
        raise ValueError("the score file address is not valid") from None
    if port == 0:
        raise ValueError("the score file address must not use port 0")
    if parts.scheme != "https" or not parts.hostname:
        raise ValueError("the score file address must start with https://")
    if parts.username is not None or parts.password is not None:
        raise ValueError("the score file address must not contain a username or password")
    return url


def _today() -> date:
    return datetime.now(UTC).date()


def _read(path: Path, today: date, current: ScoreFile | None = None) -> ScoreFile:
    """Raises Refused or OSError. Only a regular file is read, and nothing is waited for."""
    handle = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
    try:
        if not stat.S_ISREG(os.fstat(handle).st_mode):
            raise Refused("not_a_file")
        with os.fdopen(handle, "rb", closefd=False) as file:
            data = file.read(MAX_BYTES + 1)
    finally:
        os.close(handle)
    return score_file.parse(data, today, current)


def _write(path: Path, data: bytes) -> None:
    """Whole or not at all."""
    handle, name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(handle, "wb") as file:
            file.write(data)
            file.flush()
            os.fsync(file.fileno())
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


def _lock(handle: int) -> None:
    """Raises BlockingIOError rather than wait for ever for another holder."""
    for _ in range(LOCK_TRIES - 1):
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return
        except BlockingIOError:
            time.sleep(LOCK_WAIT_S)
    fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)


def _store(path: Path, data: bytes, scores: ScoreFile, today: date) -> ScoreFile:
    """The file to use: `scores`, now stored, or a better one that another worker stored.

    Workers share `path`, so it is compared and replaced under a lock.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    flags = os.O_RDWR | os.O_CREAT | os.O_NONBLOCK | os.O_NOFOLLOW
    lock = os.open(path.with_name(f"{path.name}.lock"), flags, 0o600)
    try:
        _lock(lock)
        try:
            kept = _read(path, today)
        except (Refused, OSError):
            kept = None
        if kept is not None:
            try:
                score_file.parse(data, today, kept)
            except Refused as exc:
                log.warning("the stored score file is better than the new one: %s", exc)
                return kept
        _write(path, data)
        return scores
    finally:
        os.close(lock)


async def _download(client: httpx.AsyncClient, url: str) -> bytes:
    """Raises Refused. Redirects only on the same host, and no compression.

    `refresh` counts bytes after decoding them, so a small compressed reply could fill memory.
    """
    origin = urlsplit(url)
    current = url
    headers = {"Accept-Encoding": "identity"}
    for _ in range(MAX_REDIRECTS + 1):
        async with client.stream("GET", current, headers=headers, follow_redirects=False) as reply:
            if reply.status_code in REDIRECT_CODES:
                where = reply.headers.get("location")
                if not where:
                    raise Refused("redirect_without_address")
                current = urljoin(current, where)
                if urlsplit(current).port == 0:
                    raise Refused("redirect_to_port_0")
                target = urlsplit(check_url(current))
                if target.hostname != origin.hostname or (target.port or 443) != (
                    origin.port or 443
                ):
                    raise Refused("redirect_to_another_host")
                continue
            if reply.status_code != 200:
                raise Refused(f"status_{reply.status_code}")
            if reply.headers.get("content-encoding", "identity").strip().lower() != "identity":
                raise Refused("compressed")
            data = bytearray()
            async for chunk in reply.aiter_raw():
                data.extend(chunk)
                if len(data) > MAX_BYTES:
                    raise Refused("too_large")
            return bytes(data)
    raise Refused("too_many_redirects")


class ScoreFetch:
    def __init__(
        self,
        url: str | None,
        path: Path,
        client: httpx.AsyncClient,
        changed: Callable[[ScoreFile], None] = lambda _: None,
        today: Callable[[], date] = _today,
        timeout_s: float = TIMEOUT_S,
    ) -> None:
        """`changed` is called on the event loop's thread with each new good file."""
        self._url = check_url(url) if url else None
        self._path = path
        self._client = client
        self._changed = changed
        self._today = today
        self._timeout_s = timeout_s
        self.current: ScoreFile | None = None

    def _take(self, scores: ScoreFile) -> None:
        if scores != self.current:
            self._changed(scores)  # First, so that a failure here is tried again.
            self.current = scores

    async def load(self) -> None:
        """The file kept from before, if it is still good. Does nothing when off.

        It may be megabytes, so it is read and checked off the event loop.
        """
        if self._url is None:
            return
        try:
            kept = await asyncio.to_thread(_read, self._path, self._today(), self.current)
            self._take(kept)
        except FileNotFoundError:
            pass
        except Refused as exc:
            log.warning("the stored score file was refused: %s", exc)
        except Exception as exc:
            log.warning("the stored score file could not be used: %s", type(exc).__name__)

    async def fetch(self) -> bool:
        """Whether a good file was had. Never raises, except to be cancelled."""
        if self._url is None:
            return False
        try:
            async with asyncio.timeout(self._timeout_s):
                data = await _download(self._client, self._url)
            scores = await asyncio.to_thread(score_file.parse, data, self._today(), self.current)
            try:
                scores = await asyncio.to_thread(_store, self._path, data, scores, self._today())
            except OSError as exc:
                log.warning("the score file could not be stored: %s", type(exc).__name__)
            self._take(scores)
        except Refused as exc:
            log.warning("the new score file was not taken: %s", exc)
            return False
        except Exception as exc:
            # Only the kind: the message, as for a bad IDNA name, may quote the address.
            log.warning("fetching the score file failed: %s", type(exc).__name__)
            return False
        return True

    async def keep(self) -> None:
        """Load the kept file, then fetch now and then daily. Returns at once when off."""
        if self._url is None:
            return
        await self.load()  # First, so that a new file is compared with it.
        while True:
            wait = EVERY_S if await self.fetch() else RETRY_S
            await asyncio.sleep(wait)
