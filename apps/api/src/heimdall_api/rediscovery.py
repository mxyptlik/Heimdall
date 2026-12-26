"""Keep this process's models in step with what providers sell now.

Every worker process does this for itself, from the offers that any of them stored. A reading that
fails or comes back empty leaves the models as they were.
"""

import asyncio
import logging
from collections.abc import Callable
from datetime import UTC, date, datetime

from .books import DB_ERRORS
from .catalog import Catalog
from .connection_service import NO_SUITABLE_CONNECTION
from .discovery import Discovered, Sightings, discover
from .errors import ApiError
from .offer import Offer
from .offer_store import OfferStore
from .pool import Model
from .sources import SOURCES

log = logging.getLogger("heimdall")

CHECK_SECONDS = 60.0
STARTUP_SECONDS = 10.0
"""The longest a start waits for the first check. It is tried again a minute later."""


class Priced(dict[str, Model]):
    """What prices a call when no connection's offer does."""

    def __missing__(self, name: str) -> Model:
        # A model that only a connection reaches, and that connection is gone.
        message = f"No connection can serve {name} now."
        raise ApiError(503, NO_SUITABLE_CONNECTION, message)


def _what(found: Discovered) -> tuple[object, ...]:
    """Everything that applying a result changes."""
    return found.routing.cards, found.routing.known, found.listing, found.matching, found.public


class Rediscovery:
    def __init__(
        self, base: Catalog, store: OfferStore, apply: Callable[[Discovered], None]
    ) -> None:
        """`base` is the scorecard's catalog. `apply` is called on the event loop's thread."""
        self._base = base
        self._store = store
        self._apply = apply
        self._offers: dict[str, list[Offer]] = {}
        """The last offers each source had."""
        self._applied: Discovered | None = None
        self._seen: tuple[date, tuple[tuple[str, datetime | None], ...]] | None = None

    async def check(self) -> None:
        """Find the models again, if a list was read or the day changed since the last time."""
        today = datetime.now(UTC).date()
        read = await self._store.readings()
        seen = today, tuple((r.connection, r.last_success) for r in read)
        if seen == self._seen:
            return
        offers = dict(self._offers)
        for source in SOURCES:
            if found := await self._store.present(source.connection):
                offers[source.connection] = found
        every = [offer for found in offers.values() for offer in found]
        if every:
            sightings = await self._sightings()
            result = await asyncio.to_thread(discover, self._base, every, today, sightings)
            # Lists are read every hour and seldom differ. Applying clears what was worked out.
            if self._applied is None or _what(result) != _what(self._applied):
                self._apply(result)
                self._applied = result
        self._offers, self._seen = offers, seen

    async def _sightings(self) -> Sightings:
        """When each offer was first seen. A source's first reading is told apart."""
        if (pool := getattr(self._store, "_pool", None)) is None:
            return {}  # A store without a database, as some tests use.
        rows = await pool.fetch(
            "SELECT connection, id, first_seen,"
            " first_seen = min(first_seen) OVER (PARTITION BY connection) AS first_reading"
            " FROM core.offers"
        )
        return {(r["connection"], r["id"]): (r["first_seen"], r["first_reading"]) for r in rows}

    async def try_check(self) -> None:
        """`check`, keeping the models as they are if it cannot be done."""
        try:
            await self.check()
        except DB_ERRORS as exc:
            log.warning("finding new models failed: %s", type(exc).__name__)
        except Exception:
            log.exception("finding new models failed unexpectedly")

    async def first_check(self) -> None:
        try:
            await asyncio.wait_for(self.try_check(), STARTUP_SECONDS)
        except TimeoutError:
            log.warning("finding new models took too long at the start")

    async def keep(self) -> None:
        while True:
            await asyncio.sleep(CHECK_SECONDS)
            await self.try_check()
