"""Ledger use from the server: turn failures into clear answers and keep the books tidy."""

import asyncio
import logging
from collections.abc import AsyncIterator, Awaitable, Callable, Iterable
from contextlib import asynccontextmanager

import httpx

from .access import Access, suspended, unauthenticated
from .adapters import LOOKUP_PROVIDERS, Adapter
from .connection_service import ConnectionService
from .db import ANY_DB_ERRORS, DB_ERRORS, busy_reply
from .errors import ApiError
from .leaving import erase_deleted
from .ledger import (
    KeyReused,
    KeyRevoked,
    Ledger,
    Lookup,
    OutcomeUnknown,
    OverCap,
    OverKeyLimit,
    OverOwnLimit,
    ResponseExpired,
    StillRunning,
    Suspended,
    TooManyRunning,
)
from .provider import OpenRouter
from .refresh import Refresher

log = logging.getLogger("heimdall")

KEEP_BOOKS_SECONDS = 3
OFFER_CHECK_SECONDS = 60
LOOKUP_S = 30
# A provider may briefly report zero before a cancelled call's bill is final.
ZERO_COST_TRUSTED_AFTER_S = 600


def ledger_down() -> ApiError:
    return busy_reply("LEDGER_UNAVAILABLE")


@asynccontextmanager
async def database_errors() -> AsyncIterator[None]:
    """Around work that only reads the database, where any OSError is the database's."""
    try:
        yield
    except DB_ERRORS as exc:
        log.warning("database busy or unreachable: %s", type(exc).__name__)
        raise busy_reply() from exc


def key_limit_reached() -> ApiError:
    message = "This request could pass the spending limit of this API key."
    return ApiError(402, "KEY_LIMIT_EXCEEDED", message)


def own_limit_reached() -> ApiError:
    message = "This request could pass your workspace's own spending limit for its provider keys."
    return ApiError(402, "BUDGET_EXCEEDED", message)


@asynccontextmanager
async def ledger_errors() -> AsyncIterator[None]:
    """Turn ledger refusals and outages into answers for the caller."""
    try:
        yield
    except OverKeyLimit as exc:
        raise key_limit_reached() from exc
    except OverOwnLimit as exc:
        raise own_limit_reached() from exc
    except OverCap as exc:
        raise ApiError(402, "BUDGET_EXCEEDED", "This request could pass the spending cap.") from exc
    except Suspended as exc:
        raise suspended() from exc
    except KeyRevoked as exc:
        raise unauthenticated() from exc
    except TooManyRunning as exc:
        raise ApiError(
            429, "TOO_MANY_RUNNING", "Too many requests are running at once.", retry_after=5
        ) from exc
    except KeyReused as exc:
        raise ApiError(
            422, "IDEMPOTENCY_KEY_REUSED", "That key was used for a different request."
        ) from exc
    except StillRunning as exc:
        raise ApiError(
            409, "REQUEST_IN_PROGRESS", "The first request with that key is still running."
        ) from exc
    except OutcomeUnknown as exc:
        raise ApiError(
            409,
            "OUTCOME_UNKNOWN",
            "The first request may have been billed but has no answer. Use a new key to retry.",
            billed="maybe",
        ) from exc
    except ResponseExpired as exc:
        raise ApiError(
            409,
            "RESPONSE_EXPIRED",
            "That request succeeded; its answer is no longer kept.",
            billed="maybe",
        ) from exc
    except DB_ERRORS as exc:
        log.error("ledger down: %s", type(exc).__name__)
        raise ledger_down() from exc


_later: set[asyncio.Task[bool]] = set()


async def _try(action: Callable[[], Awaitable[None]], delays: Iterable[float]) -> bool:
    for delay in delays:
        await asyncio.sleep(delay)
        try:
            await action()
            return True
        except ANY_DB_ERRORS as exc:
            log.warning("ledger write failed: %s", type(exc).__name__)
    log.error("outcome not recorded; the full hold stays counted against the cap")
    return False


async def book(action: Callable[[], Awaitable[None]]) -> None:
    """Record the outcome of a finished call. Until this works, the hold stays counted.

    The caller waits for the first tries only. The rest go on for an hour in the background.
    """
    if not await _try(action, (0.0, 0.2, 1.0)):
        task = asyncio.create_task(_try(action, (2, 5, 10, 20, *[30] * 120)))
        _later.add(task)
        task.add_done_callback(_later.discard)


async def _look_up(
    ledger: Ledger,
    provider: OpenRouter,
    lookup: Lookup,
    *,
    connections: ConnectionService | None = None,
    client: httpx.AsyncClient | None = None,
    idle_timeout_s: float | None = None,
) -> None:
    try:
        async with asyncio.timeout(LOOKUP_S):
            sender: Adapter = provider
            if lookup.connection_id is not None:
                if (
                    connections is None
                    or client is None
                    or lookup.workspace_id is None
                    or lookup.provider is None
                ):
                    raise LookupError("no adapter is available for this connection")
                sender = await connections.lookup_adapter(
                    lookup.workspace_id,
                    lookup.connection_id,
                    lookup.provider,
                    client,
                    LOOKUP_S if idle_timeout_s is None else idle_timeout_s,
                )
            usage = await sender.look_up(lookup.generation_id)
        final = usage is not None and (
            usage.cost_nanos > 0 or lookup.age_seconds > ZERO_COST_TRUSTED_AFTER_S
        )
        if usage is not None and final:
            await ledger.correct(lookup, usage)
            return
    except Exception as exc:  # One odd reply must not stop the others from being asked for.
        log.warning("a cost lookup failed: %s", type(exc).__name__)
    await ledger.postpone(lookup)


async def keep_books(
    ledger: Ledger,
    access: Access,
    provider: OpenRouter,
    *,
    connections: ConnectionService | None = None,
    client: httpx.AsyncClient | None = None,
    idle_timeout_s: float | None = None,
) -> None:
    """Find abandoned calls, and replace assumed costs with real ones."""
    while True:
        # Each on its own: one that fails every time must not stop the ones after it.
        async with _bookkeeping():
            await access.tidy()
        async with _bookkeeping():
            await erase_deleted(ledger.pool)
        async with _bookkeeping():
            swept = await ledger.sweep()
            if swept:
                log.warning("counted %d abandoned calls as spent", swept)
        async with _bookkeeping():
            for lookup in await ledger.due_lookups(LOOKUP_PROVIDERS):
                await _look_up(
                    ledger,
                    provider,
                    lookup,
                    connections=connections,
                    client=client,
                    idle_timeout_s=idle_timeout_s,
                )
        await asyncio.sleep(KEEP_BOOKS_SECONDS)


@asynccontextmanager
async def _bookkeeping() -> AsyncIterator[None]:
    try:
        yield
    except DB_ERRORS as exc:
        log.warning("bookkeeping failed: %s", type(exc).__name__)
    except Exception:
        log.exception("bookkeeping failed unexpectedly")


async def keep_offers(refresher: Refresher) -> None:
    """Read provider offer lists when they are due."""
    while True:
        try:
            await refresher.run_due()
        except DB_ERRORS as exc:
            log.warning("offer refresh failed: %s", type(exc).__name__)
        except Exception:
            log.exception("offer refresh failed unexpectedly")
        await asyncio.sleep(OFFER_CHECK_SECONDS)
