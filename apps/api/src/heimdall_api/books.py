"""Ledger use from the server: turn failures into clear answers and keep the books tidy."""

import asyncio
import logging
from collections.abc import Awaitable, Callable

import asyncpg

from .config import Model
from .errors import ApiError
from .ledger import (
    Hold,
    KeyReused,
    Ledger,
    OutcomeUnknown,
    OverCap,
    Replay,
    ResponseExpired,
    StillRunning,
)
from .provider import OpenRouter

log = logging.getLogger("heimdall")

DB_ERRORS = (
    OSError,
    TimeoutError,
    asyncpg.PostgresError,
    asyncpg.InterfaceError,
    asyncpg.InternalClientError,  # raised when a connection dies between two steps
)
KEEP_BOOKS_SECONDS = 3
# A provider may briefly report zero before a cancelled call's bill is final.
ZERO_COST_TRUSTED_AFTER_S = 600


def ledger_down() -> ApiError:
    return ApiError(503, "LEDGER_UNAVAILABLE", "Spending cannot be checked, so nothing was sent.")


async def reserve(
    ledger: Ledger,
    workspace: str,
    model: Model,
    hold_nanos: int,
    digest: bytes,
    key: str | None,
    api: str,
) -> Hold | Replay:
    try:
        return await ledger.reserve(workspace, model.id, hold_nanos, digest, key, api)
    except OverCap as exc:
        raise ApiError(402, "BUDGET_EXCEEDED", "This request could pass the spending cap.") from exc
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


async def book(action: Callable[[], Awaitable[None]]) -> None:
    """Record the outcome of a finished call. If this fails, the hold stays counted."""
    for delay in (0.0, 0.2, 1.0):
        await asyncio.sleep(delay)
        try:
            await action()
            return
        except DB_ERRORS as exc:
            log.warning("ledger write failed: %s", type(exc).__name__)
    log.error("outcome not recorded; the full hold stays counted against the cap")


async def keep_books(ledger: Ledger, provider: OpenRouter) -> None:
    """Find abandoned calls, and replace assumed costs with real ones."""
    while True:
        try:
            swept = await ledger.sweep()
            if swept:
                log.warning("counted %d abandoned calls as spent", swept)
            for lookup in await ledger.due_lookups():
                usage = await provider.look_up(lookup.generation_id)
                final = usage is not None and (
                    usage.cost_nanos > 0 or lookup.age_seconds > ZERO_COST_TRUSTED_AFTER_S
                )
                if usage is not None and final:
                    await ledger.correct(lookup, usage)
                else:
                    await ledger.postpone(lookup)
        except DB_ERRORS as exc:
            log.warning("bookkeeping failed: %s", type(exc).__name__)
        except Exception:
            log.exception("bookkeeping failed unexpectedly")
        await asyncio.sleep(KEEP_BOOKS_SECONDS)
