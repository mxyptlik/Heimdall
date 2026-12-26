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
from .discovery import Discovered, discover
from .offer import Offer
from .offer_store import OfferStore
from .sources import SOURCES

log = logging.getLogger("heimdall")

CHECK_SECONDS = 60.0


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
            self._apply(await asyncio.to_thread(discover, self._base, every, today))
        self._offers, self._seen = offers, seen

    async def try_check(self) -> None:
        """`check`, keeping the models as they are if it cannot be done."""
        try:
            await self.check()
        except DB_ERRORS as exc:
            log.warning("finding new models failed: %s", type(exc).__name__)
        except Exception:
            log.exception("finding new models failed unexpectedly")

    async def keep(self) -> None:
        while True:
            await asyncio.sleep(CHECK_SECONDS)
            await self.try_check()
