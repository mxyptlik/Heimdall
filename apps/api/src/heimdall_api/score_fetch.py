"""Download the shared score file once a day and keep the last good one on disk.

Off unless an address is given: there is no default. `score_file` decides what is good.
A file that cannot be downloaded or is refused changes nothing, so this works offline.
"""

import asyncio
import logging
import os
import tempfile
from collections.abc import Callable
from datetime import UTC, date, datetime
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from . import score_file
from .refresh import TIMEOUT_S, FetchError, _raw
from .score_file import MAX_BYTES, Refused, ScoreFile

log = logging.getLogger("heimdall")

EVERY_S = 24 * 60 * 60.0
RETRY_S = 60 * 60.0
"""After a failure, such as having no network at the start."""


def check_url(url: str) -> str:
    """The address, or ValueError. The message never quotes it: it may hold a token."""
    try:
        parts = urlsplit(url)
        _ = parts.port  # Raises for a port that is not a number.
    except ValueError:
        raise ValueError("the score file address is not valid") from None
    if parts.scheme != "https" or not parts.hostname:
        raise ValueError("the score file address must start with https://")
    if parts.username is not None or parts.password is not None:
        raise ValueError("the score file address must not contain a username or password")
    return url


def _today() -> date:
    return datetime.now(UTC).date()


def _write(path: Path, data: bytes) -> None:
    """Whole or not at all. Each writer has its own temporary file, as workers share `path`."""
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(handle, "wb") as file:
            file.write(data)
            file.flush()
            os.fsync(file.fileno())
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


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

    def load(self) -> None:
        """The file kept from before, if it is still good. Does nothing when off."""
        if self._url is None or not self._path.exists():
            return
        try:
            self._take(score_file.read(self._path, self._today(), self.current))
        except Refused as exc:
            log.warning("the stored score file was refused: %s", exc)
        except Exception as exc:
            log.warning("the stored score file could not be used: %s", type(exc).__name__)

    async def fetch(self) -> bool:
        """Whether a good file was had. Never raises, except to be cancelled."""
        if self._url is None:
            return False
        try:
            data = await _raw(self._client, self._url, MAX_BYTES, self._timeout_s, None)
            scores = await asyncio.to_thread(score_file.parse, data, self._today(), self.current)
            try:
                await asyncio.to_thread(_write, self._path, data)
            except OSError as exc:
                log.warning("the score file could not be stored: %s", type(exc).__name__)
            self._take(scores)
        except (Refused, FetchError) as exc:
            log.warning("the new score file was not taken: %s", exc)
            return False
        except Exception as exc:
            # Only the kind: the message may quote the address.
            log.warning("fetching the score file failed: %s", type(exc).__name__)
            return False
        return True

    async def keep(self) -> None:
        """Fetch now and then daily. Returns at once when off."""
        if self._url is None:
            return
        while True:
            wait = EVERY_S if await self.fetch() else RETRY_S
            await asyncio.sleep(wait)
