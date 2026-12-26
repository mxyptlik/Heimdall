"""Keep this process's models in step with what providers sell now.

Every worker process does this for itself, from the offers that any of them stored. A reading that
fails or comes back empty leaves the models as they were.
"""

import asyncio
import logging
from collections.abc import Callable, Mapping, Sequence
from contextlib import suppress
from datetime import UTC, date, datetime
from typing import Any

from .books import DB_ERRORS
from .catalog import Catalog
from .connection_service import NO_SUITABLE_CONNECTION
from .discovery import Discovered, Sightings, discover
from .errors import ApiError
from .offer import Offer
from .offer_store import OfferStore
from .pool import Model
from .score_file import ScoreFile
from .score_file import apply as with_scores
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
    routing = found.routing  # Its version names the score file behind the ranking.
    return (
        routing.version,
        routing.cards,
        routing.known,
        found.listing,
        found.matching,
        found.public,
    )


class Rediscovery:
    def __init__(
        self,
        base: Catalog,
        store: OfferStore,
        apply: Callable[[Discovered], None],
        *,
        cards: Sequence[Mapping[str, Any]] = (),
    ) -> None:
        """`base` is the scorecard's catalog. `apply` is called on the event loop's thread.

        `cards` are all of the scorecard's, needed only with a score file.
        """
        self._cards = cards
        self._scores: ScoreFile | None = None
        self._wake = asyncio.Event()
        self._base = base
        self._store = store
        self._apply = apply
        self._offers: dict[str, list[Offer]] = {}
        """The last offers each source had."""
        self._applied: Discovered | None = None
        self._seen: (
            tuple[date, tuple[tuple[str, datetime | None], ...], ScoreFile | None] | None
        ) = None

    def set_scores(self, scores: ScoreFile) -> None:
        """Rank with this file from the next check on, which `keep` then makes at once.

        Call it on the event loop's thread. A check that is under way goes on with the file it
        started with, and remembers that one, so the next check sees this one as new.
        """
        self._scores = scores
        self._wake.set()

    async def check(self) -> None:
        """Find the models again, if a list, the day or the score file changed."""
        today = datetime.now(UTC).date()
        read = await self._store.readings()
        scores = self._scores
        seen = today, tuple((r.connection, r.last_success) for r in read), scores
        if seen == self._seen:
            return
        offers = dict(self._offers)
        for source in SOURCES:
            if found := await self._store.present(source.connection):
                offers[source.connection] = found
        every = [offer for found in offers.values() for offer in found]
        if every or scores is not None:
            sightings = await self._sightings()
            result = await asyncio.to_thread(self._find, every, today, sightings, scores)
            # Lists are read every hour and seldom differ. Applying clears what was worked out.
            if self._applied is None or _what(result) != _what(self._applied):
                self._apply(result)
                self._applied = result
        self._offers, self._seen = offers, seen

    def _find(
        self, offers: list[Offer], today: date, seen: Sightings, scores: ScoreFile | None
    ) -> Discovered:
        base = self._base if scores is None else with_scores(self._base, scores, self._cards)
        return discover(base, offers, today, seen)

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
            with suppress(TimeoutError):
                await asyncio.wait_for(self._wake.wait(), CHECK_SECONDS)
            self._wake.clear()
            await self.try_check()
