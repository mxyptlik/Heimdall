"""Check provider readers and the refresher against live endpoints.

Needs internet and TEST_DATABASE_URL. It creates and drops its own temporary database.
OpenCode Go, OpenCode Zen, OpenRouter and Vercel are public; Anthropic needs a key and is skipped.
models.dev is metadata only and is checked as a parser, never stored as a provider connection.
"""

import asyncio
import os
import time
import uuid
from collections import Counter
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any, cast
from urllib.parse import urlsplit, urlunsplit

import asyncpg
import httpx

from heimdall_api import db
from heimdall_api.offer_store import OfferStore
from heimdall_api.refresh import Refresher, download
from heimdall_api.sources import SOURCES, models_dev


async def main() -> None:
    async with httpx.AsyncClient(timeout=httpx.Timeout(30.0, connect=10.0)) as client:
        print("== live provider sources ==", flush=True)
        for source in SOURCES:
            if source.needs_key:
                print(source.connection, "SKIP needs key", flush=True)
                continue
            started = time.monotonic()
            try:
                reply = await download(client, source.url)
                reading = source.read(reply, datetime.now(UTC))
                paths: Counter[str] = Counter(
                    path for offer in reading.offers for path in offer.not_understood
                )
                print(
                    source.connection,
                    "OK",
                    "offers",
                    len(reading.offers),
                    "skipped",
                    len(reading.skipped),
                    "unique_ids",
                    len({offer.id for offer in reading.offers}),
                    "not_understood_paths",
                    paths.most_common(10),
                    "secs",
                    round(time.monotonic() - started, 2),
                    flush=True,
                )
            except Exception as exc:  # A live check names a broken source and goes on.
                print(source.connection, "FAIL", type(exc).__name__, str(exc)[:300], flush=True)
        print("== live models.dev metadata parser (not a provider) ==", flush=True)
        try:
            raw = await download(client, models_dev.URL)
            if not isinstance(raw, Mapping):
                raise TypeError("models.dev did not return an object")
            metadata = models_dev.read_models(cast(Mapping[str, Any], raw), datetime.now(UTC))
            unknown: Counter[str] = Counter(
                path for offer in metadata.offers for path in offer.not_understood
            )
            print(
                "models-dev",
                "OK",
                "entries",
                len(metadata.offers),
                "skipped",
                len(metadata.skipped),
                "unique_ids",
                len({offer.id for offer in metadata.offers}),
                "not_understood_paths",
                unknown.most_common(10),
                flush=True,
            )
        except Exception as exc:
            print("models-dev", "FAIL", type(exc).__name__, str(exc)[:300], flush=True)
        print("== live refresh into temp database ==", flush=True)
        base = os.environ["TEST_DATABASE_URL"]
        admin = await asyncpg.connect(base)
        name = "heimdall_live_" + uuid.uuid4().hex[:10]
        await admin.execute(f'CREATE DATABASE "{name}"')
        url = urlunsplit(urlsplit(base)._replace(path=f"/{name}"))
        pool = await db.connect(url)
        try:
            await db.migrate(pool)
            public = [source for source in SOURCES if not source.needs_key]
            refresher = Refresher(pool, public, client)
            due = await refresher.run_due()
            store = OfferStore(pool)
            print(
                "connections_in_store",
                sorted(state.connection for state in await store.readings()),
                flush=True,
            )
            for source in public:
                state = await store.state(source.connection)
                offers = await store.present(source.connection)
                print(
                    source.connection,
                    "state_offers",
                    state.offer_count if state is not None else None,
                    "stored",
                    len(offers),
                    "last_error",
                    state.last_error if state is not None else None,
                    flush=True,
                )
            print(
                "run_due_results",
                [(r.connection, r.ok, r.offers, r.new, r.error) for r in due],
                flush=True,
            )
        finally:
            await pool.close()
            await admin.execute(f'DROP DATABASE "{name}" WITH (FORCE)')
            await admin.close()


if __name__ == "__main__":
    asyncio.run(main())
