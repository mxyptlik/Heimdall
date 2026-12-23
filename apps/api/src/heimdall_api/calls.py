"""One provider call from start to finish, whole or streamed.

Each call ends in exactly one ledger entry, whether it succeeds, fails, is cut off by the
provider or is cancelled by the caller.
"""

import asyncio
import json
import logging
from collections.abc import Coroutine
from contextlib import suppress
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Protocol

import httpx
from fastapi import Request, Response
from starlette.types import Receive, Scope, Send

from .books import DB_ERRORS, book
from .errors import ApiError
from .formats import Format, Outcome
from .ledger import Ending, FinalState, Hold, Ledger, OverCap, Session, Suspended, TooManyRunning
from .provider import OpenRouter, ProviderRefused, ProviderUncertain, Upstream, read_all
from .routing import Router
from .sse import EventTooLarge, Splitter, data_of

log = logging.getLogger("heimdall")


class Spawn(Protocol):
    def __call__[T](self, work: Coroutine[Any, Any, T]) -> asyncio.Task[T]: ...


@dataclass(frozen=True)
class Plan:
    """One way to send a request: to which model, and at what worst-case cost."""

    model: str
    effort: str | None
    payload: bytes
    held_nanos: int
    decision: dict[str, Any]
    session: Session | None


@dataclass(frozen=True)
class Call:
    fmt: Format
    hold: Hold
    plan: Plan
    backup: Plan | None
    keep_reply: bool
    ignored: tuple[str, ...] = ()

    @property
    def headers(self) -> dict[str, str]:
        # The full list is on the receipt. A header has to stay short.
        left_out = {"Heimdall-Ignored": ", ".join(self.ignored[:10])} if self.ignored else {}
        return {
            **left_out,
            "Heimdall-Request-Id": str(self.hold.request_id),
            "Heimdall-Model": self.plan.model,
            "Heimdall-Reason": str(self.plan.decision["reason"]),
            "Idempotency-Replayed": "false",
        }


def _refused(exc: ProviderRefused) -> ApiError:
    if exc.status == 429:
        return ApiError(429, "PROVIDER_BUSY", "The provider is busy. Try again shortly.")
    if exc.reason:
        return ApiError(400, "PROVIDER_REJECTED", f"The provider rejected this: {exc.reason}")
    return ApiError(502, "PROVIDER_REFUSED", "The provider did not accept the request.")


_FAILED = "The provider failed part-way."
# Unreachable, not offered, or too busy: another model may still be able to answer.
_UNAVAILABLE = (None, 404, 429)


async def _caller_gone(request: Request) -> None:
    while (await request.receive())["type"] != "http.disconnect":
        pass


class Calls:
    def __init__(
        self,
        ledger: Ledger,
        provider: OpenRouter,
        router: Router,
        timeout_s: float,
        spawn: Spawn,
    ) -> None:
        self._ledger = ledger
        self._provider = provider
        self._router = router
        self._timeout = timeout_s
        self._spawn = spawn

    async def whole(self, call: Call) -> Response:
        # Finishes even if the caller leaves: it is paid for either way.
        return await asyncio.shield(self._spawn(self._whole(call)))

    async def _whole(self, call: Call) -> Response:
        outcome = Outcome()
        try:
            async with asyncio.timeout(self._timeout):
                upstream = await self._provider.open(call.fmt, call.plan.payload, stream=False)
                try:
                    self._note(call, upstream)
                    content = await read_all(upstream.reply)
                finally:
                    await upstream.reply.aclose()
            call.fmt.read(json.loads(content, parse_float=Decimal), outcome)
        except ProviderRefused as exc:
            backup = await self._fall_back(call, exc)
            if backup is not None:
                return await self._whole(backup)
            await self._release(call, exc)
            raise _refused(exc) from exc
        except (ProviderUncertain, TimeoutError, ValueError, RecursionError) as exc:
            await self._finish(call, outcome, "unknown", "PROVIDER_FAILED", None)
            raise ApiError(502, "PROVIDER_FAILED", _FAILED, billed="maybe") from exc
        if outcome.failed or not outcome.finished:
            await self._finish(call, outcome, "unknown", "PROVIDER_FAILED", None)
            raise ApiError(502, "PROVIDER_FAILED", _FAILED, billed="maybe")
        await self._finish(call, outcome, "succeeded", None, content)
        return Response(content, media_type="application/json", headers=call.headers)

    async def stream(self, call: Call, request: Request) -> Response:
        """Wait for the provider to accept, then relay its events as they arrive."""
        gone = asyncio.create_task(_caller_gone(request))
        opening = self._spawn(self._open_stream(call, gone))
        try:
            call, upstream = await asyncio.shield(opening)
        except BaseException:
            gone.cancel()
            raise
        return _Relay(self, call, upstream, gone)

    async def _open_stream(self, call: Call, gone: asyncio.Task[None]) -> tuple[Call, Upstream]:
        opening = asyncio.create_task(self._provider.open(call.fmt, call.plan.payload, stream=True))
        await asyncio.wait(
            {opening, gone}, timeout=self._timeout, return_when=asyncio.FIRST_COMPLETED
        )
        if not opening.done():
            left = gone.done()
            opening.cancel()
            with suppress(asyncio.CancelledError, ProviderRefused, ProviderUncertain):
                late = await opening
                await late.reply.aclose()
            state: FinalState = "cancelled" if left else "unknown"
            code = "CANCELLED" if left else "PROVIDER_FAILED"
            await self._finish(call, Outcome(), state, code, None)
            raise ApiError(499 if left else 502, code, "The call was stopped.", billed="maybe")
        try:
            upstream = opening.result()
        except ProviderRefused as exc:
            backup = None if gone.done() else await self._fall_back(call, exc)
            if backup is not None:
                return await self._open_stream(backup, gone)
            await self._release(call, exc)
            raise _refused(exc) from exc
        except ProviderUncertain as exc:
            await self._finish(call, Outcome(), "unknown", "PROVIDER_FAILED", None)
            raise ApiError(502, "PROVIDER_FAILED", _FAILED, billed="maybe") from exc
        self._note(call, upstream)
        return call, upstream

    async def relay(
        self, call: Call, upstream: Upstream, gone: asyncio.Task[None], send: Send
    ) -> None:
        outcome = Outcome()
        kept = bytearray()
        pump = asyncio.create_task(self._pump(call, upstream, outcome, kept, send))
        left = False
        try:
            await asyncio.wait({pump, gone}, return_when=asyncio.FIRST_COMPLETED)
            left = not pump.done()
            if left:
                pump.cancel()
            with suppress(asyncio.CancelledError):
                await pump
        except Exception:
            log.exception("stream failed unexpectedly")
        finally:
            # Closing the connection is what tells the provider to stop.
            await upstream.reply.aclose()
        if outcome.finished and not outcome.failed:
            reply = bytes(kept) if call.keep_reply else None
            await self._finish(call, outcome, "succeeded", None, reply)
        elif left:
            await self._finish(call, outcome, "cancelled", "CANCELLED", None)
        else:
            await self._finish(call, outcome, "unknown", "PROVIDER_FAILED", None)
        with suppress(OSError):
            await send({"type": "http.response.body", "body": b"", "more_body": False})

    async def _pump(
        self, call: Call, upstream: Upstream, outcome: Outcome, kept: bytearray, send: Send
    ) -> None:
        splitter = Splitter()
        try:
            async with asyncio.timeout(self._timeout):
                async for chunk in upstream.reply.aiter_bytes():
                    for event in splitter.feed(chunk):
                        data = data_of(event)
                        if data is not None:
                            call.fmt.read_event(data, outcome)
                        if call.keep_reply:
                            kept += event
                        await send({"type": "http.response.body", "body": event, "more_body": True})
        except (httpx.HTTPError, TimeoutError, EventTooLarge, ValueError, RecursionError) as exc:
            log.warning("stream ended early: %s", type(exc).__name__)
        except OSError:
            return  # the caller's connection broke while writing
        if not outcome.finished and not outcome.failed:
            # The provider vanished: say so, rather than let a cut answer look complete.
            event = call.fmt.error_event("PROVIDER_FAILED", _FAILED)
            with suppress(OSError):
                await send({"type": "http.response.body", "body": event, "more_body": True})

    def _note(self, call: Call, upstream: Upstream) -> None:
        async def note(generation_id: str) -> None:
            with suppress(*DB_ERRORS):
                await self._ledger.accepted(call.hold, generation_id)

        if upstream.generation_id is not None:
            self._spawn(note(upstream.generation_id))

    async def _fall_back(self, call: Call, exc: ProviderRefused) -> Call | None:
        """After an outage that certainly cost nothing, hold and prepare the backup model."""
        if exc.status not in _UNAVAILABLE:
            return None
        self._router.rest(call.plan.model)
        plan = call.backup
        if plan is None:
            return None
        decision = {**plan.decision, "instead_of": call.plan.model}
        try:
            hold = await self._ledger.replace(
                call.hold, plan.model, plan.held_nanos, decision, plan.session
            )
        except (OverCap, Suspended, TooManyRunning, LookupError, *DB_ERRORS):
            return None
        log.warning("%s unavailable (status %s); using backup", call.plan.model, exc.status)
        return Call(call.fmt, hold, plan, None, call.keep_reply)

    async def _release(self, call: Call, exc: ProviderRefused) -> None:
        log.warning("provider refused a call: status %s", exc.status)
        await book(lambda: self._ledger.release(call.hold, "PROVIDER_REFUSED"))

    async def _finish(
        self,
        call: Call,
        outcome: Outcome,
        state: FinalState,
        error_code: str | None,
        reply: bytes | None,
    ) -> None:
        ending = Ending(state, error_code, reply)
        usage = call.fmt.usage(outcome)
        if usage is None:
            await book(lambda: self._ledger.settle_unknown(call.hold, ending))
            return
        if usage.cost_nanos > call.plan.held_nanos:
            log.error("provider billed more than the hold for attempt %s", call.hold.attempt_id)
        await book(lambda: self._ledger.settle(call.hold, usage, ending))


class _Relay(Response):
    """Sends events as they arrive, and notices at once when the caller leaves."""

    def __init__(
        self, calls: Calls, call: Call, upstream: Upstream, gone: asyncio.Task[None]
    ) -> None:
        super().__init__(
            media_type="text/event-stream",
            headers={**call.headers, "Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )
        del self.headers["content-length"]
        self._calls = calls
        self._call = call
        self._upstream = upstream
        self._gone = gone

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        await send({"type": "http.response.start", "status": 200, "headers": self.raw_headers})
        work = self._calls._spawn(self._calls.relay(self._call, self._upstream, self._gone, send))
        try:
            await asyncio.shield(work)
        finally:
            self._gone.cancel()
