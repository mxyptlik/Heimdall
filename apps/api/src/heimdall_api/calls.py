"""One provider call from start to finish, whole or streamed.

Each call ends in exactly one ledger entry, whether it succeeds, fails, is cut off by the
provider or is cancelled by the caller.
"""

import asyncio
import codecs
import hashlib
import inspect
import json
import logging
import math
import re
import uuid
from collections.abc import Awaitable, Callable, Coroutine, Mapping
from contextlib import suppress
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from decimal import Decimal
from email.utils import parsedate_to_datetime
from functools import partial
from typing import Any, Protocol

import httpx
from fastapi import Request, Response
from starlette.background import BackgroundTask
from starlette.types import Receive, Scope, Send

from .adapters import Route, adapter_for
from .books import book, ledger_down
from .bounded import decoded
from .choosing import costs_nothing
from .connection_policy import ConnectionPolicy
from .connection_service import MODEL_RETRY_S, PROVIDER_BUSY, ConnectionService
from .connections import BY_ID
from .costs import cost_of
from .db import ANY_DB_ERRORS, DB_ERRORS
from .errors import ApiError
from .formats import Format, Outcome
from .formats import bridge as bridged
from .formats.bridge import Bridge
from .formats.chat import Chat
from .judge import Sample
from .ledger import (
    PAID_WAIT_S,
    Attribution,
    ConnectionMemory,
    CostSource,
    Ending,
    FinalState,
    Hold,
    KeyRevoked,
    Ledger,
    OverCap,
    Session,
    Suspended,
    TooManyRunning,
)
from .model_unavailable import model_unavailable
from .offer import Offer
from .pool import Model
from .provider import (
    MAX_REPLY_BYTES,
    OpenRouter,
    ProviderRefused,
    ProviderUncertain,
    Upstream,
    read_all,
)
from .refusal import MOST_BODY, message_in, said_by
from .signs import CUT_OFF, EMPTY
from .sse import EventTooLarge, Splitter, data_of

CUT_OFF_FROM = 1000
"""Output tokens. An answer cut off before that was meant to be short."""
log = logging.getLogger("heimdall")


class Rests(Protocol):
    def rest(
        self,
        model: str,
        *,
        not_private: bool = False,
        workspace: str | None = None,
        for_s: int | None = None,
    ) -> None: ...


class Sender(Protocol):
    async def open(
        self, fmt: Format, body: bytes, *, stream: bool, sent: asyncio.Event | None = None
    ) -> Upstream: ...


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
    connection_id: uuid.UUID | None = None
    connection_provider: str | None = None
    connection_reason: str | None = None
    connection_paid_by: str | None = None
    connection_fallback: bool = False
    pricing: Model | Offer | None = field(default=None, repr=False)
    """Prices for a provider that reports tokens but no dollar cost. Never holds a secret."""
    route: Route | None = field(default=None, repr=False, compare=False)
    """The ephemeral route for a chosen connection. Never part of a decision or receipt."""
    serving: Any = field(default=None, repr=False, compare=False)
    """The connection service's resolution, kept for same-model failover."""
    replan: Callable[[Any], "Plan"] | None = field(default=None, repr=False, compare=False)
    """Rebuilds this plan for another connection, when one is chosen."""
    connection_memory: ConnectionMemory | None = field(default=None, repr=False, compare=False)
    """The conversation's sticky connection memory for this request, if any."""
    bridge: Bridge | None = None
    """Set when the request is sent as Chat and the reply turned back."""

    @property
    def no_training(self) -> bool:
        return bool(self.decision["data_collection"] == "deny")

    @property
    def attribution(self) -> Attribution | None:
        found = Attribution(
            self.connection_id,
            self.connection_provider,
            self.connection_reason,
            self.connection_paid_by,
            self.connection_fallback,
        )
        return None if found.is_empty() else found


@dataclass(frozen=True)
class Call:
    fmt: Format
    hold: Hold
    plan: Plan
    backups: tuple[Callable[[], Plan | None | Awaitable[Plan | None]], ...]
    """What to try next, in order, after an outage that certainly cost nothing."""
    keep_reply: bool
    ignored: tuple[str, ...] = ()
    allowed: Callable[[str], Awaitable[bool]] | None = None
    """Whether the workspace still allows a model, asked before a backup is used."""
    refresh: Callable[[], Awaitable[tuple[ConnectionPolicy, bool] | None]] | None = None
    """Reloads the workspace/key policy and privacy setting just before failover."""
    workspace: str | None = None
    """Who is asking."""
    sample: Sample | None = field(default=None, repr=False, compare=False)
    """What is held for the judge, if this request was drawn for it."""
    gone: asyncio.Task[None] | None = field(default=None, repr=False, compare=False)
    """Done once the caller has left, where something already listens for that."""
    request: Request | None = field(default=None, repr=False, compare=False)

    @property
    def wire(self) -> Format:
        """The format of what the provider is sent and answers in."""
        return self.fmt if self.plan.bridge is None else Chat()

    @property
    def headers(self) -> dict[str, str]:
        # The full list is on the receipt. A header has to stay short.
        ignored = self.ignored + (() if self.plan.bridge is None else self.plan.bridge.left_out)
        left_out = {"Heimdall-Ignored": ", ".join(ignored[:10])} if ignored else {}
        return {
            **left_out,
            "Heimdall-Request-Id": str(self.hold.request_id),
            "Heimdall-Model": self.plan.model,
            "Heimdall-Reason": str(self.plan.decision["reason"]),
            "Idempotency-Replayed": "false",
        }


def _in_conversation(plan: Plan, route: Route) -> Route:
    """The route with a name for this conversation, for the adapters that send one.

    It is a hash, so no conversation key or id of ours reaches a provider, and it differs for
    every workspace, API key, connection and conversation.
    """
    memory = plan.connection_memory
    if memory is None or route.session is not None:
        return route
    about = [memory.workspace, str(memory.api_key), str(route.connection_id), memory.key.hex()]
    digest = hashlib.sha256(json.dumps(["provider-session", *about]).encode()).hexdigest()
    return replace(route, session=f"heimdall-{digest[:32]}")


def _carried(plan: Plan) -> dict[str, Any]:
    """What a later try must keep knowing about the ones before it."""
    said = plan.decision.get("plan_ran_out")
    return {} if said is None else {"plan_ran_out": said}


# Refusals that mean "later": only for these is a Retry-After believed.
_LATER = frozenset({429, 503, 529})
MOST_WAIT_S = 600
"""The longest wait taken from a provider. A longer one is cut to this."""


def retry_after_s(exc: ProviderRefused, now: datetime | None = None) -> int | None:
    """The whole seconds the provider asks to wait, from 1 to MOST_WAIT_S, or None.

    Retry-After is a number of seconds or an HTTP date. Anything else, and any wait that is
    over already, counts as not said.
    """
    said = exc.headers.get("retry-after", "").strip()
    if exc.status not in _LATER or not said:
        return None
    if _SECONDS.fullmatch(said):
        seconds = float(said)
    else:
        try:
            when = parsedate_to_datetime(said)
            if when.tzinfo is None:
                return None
            seconds = (when - (now or datetime.now(UTC))).total_seconds()
        except (TypeError, ValueError, OverflowError):
            return None
    return math.ceil(min(seconds, MOST_WAIT_S)) if seconds > 0 else None


def _provider_error(exc: ProviderRefused, plan: Plan, *, midstream: bool = False) -> ApiError:
    """The one answer and the one log line for a provider's error, streamed or not.

    With the server's own key the caller gets our words and the status only. With the workspace's
    own connection the reason is added, when `said_by` finds nothing private in it.
    """
    theirs = None if getattr(plan.serving, "own", False) else said_by(exc, plan)
    why = _why(exc) if theirs is None else f"{_why(exc)}: {theirs}"
    log.warning("%s refused a call: %s", _logged(plan), why)
    if midstream:
        return ApiError(502, "PROVIDER_FAILED", _FAILED + _quoted(exc, plan), billed="maybe")
    if exc.privacy:
        whose = (
            "this workspace refuses companies that store prompts or train on them, and no other"
            " company runs this model. Choose another model, or change that setting in the"
            " workspace."
            if plan.no_training
            else "the privacy settings of the OpenRouter account behind this server do not allow"
            " it. Choose another model, or ask whoever runs the server."
        )
        return ApiError(403, "NO_PRIVATE_HOST", f"{plan.model} was not used: {whose}")
    wait = retry_after_s(exc)
    if exc.status == 429:
        status, code, message = 429, "PROVIDER_BUSY", "The provider is busy. Try again shortly."
    elif exc.reason:
        status, code, message = 400, "PROVIDER_REJECTED", "The provider rejected this."
        wait = None
    else:
        status, code = 502, "PROVIDER_REFUSED"
        message = "The provider did not accept the request."
    if exc.status in (400, 413) and _TOO_LONG.search(exc.reason or ""):
        message = "The request is too long for this model."
    if plan.connection_id is None:
        if exc.status is not None:
            message += f" (provider status {exc.status})"
    else:
        known = BY_ID.get(plan.connection_provider or "")
        name = "The provider" if known is None else known.name
        if _model_refused(plan, exc):
            message = (
                f"{name} says {plan.model} is not available to the key of this connection,"
                " although it may still list it. It is not offered on that connection for"
                f" {MODEL_RETRY_S // 3600} hours."
            )
        elif exc.status == 402 or (exc.status == 403 and _wants_money(exc)):
            message = (
                f"{name} did not accept the request: the account wants a payment method or more"
                " credit."
            )
        elif _key_refused(exc):
            message = (
                f"{name} refused the key of this connection. Check the key, or remove the"
                " connection and add it again."
            )
    return ApiError(status, code, message + _quoted(exc, plan), retry_after=wait)


# What Google says, with a 400, to a key that is not one.
_BAD_KEY = "api key not valid"


def _key_refused(exc: ProviderRefused) -> bool:
    if exc.status == 401:
        return True
    said = exc.reason or message_in(exc.body) or ""
    return exc.status == 400 and said.lower().startswith(_BAD_KEY)


_MONEY = re.compile(r"payment method|credit card|insufficient|balance|billing|credits?\b", re.I)


def _wants_money(exc: ProviderRefused) -> bool:
    return _MONEY.search(message_in(exc.body) or exc.reason or "") is not None


def _quoted(exc: ProviderRefused, plan: Plan) -> str:
    """The provider's reason for the caller. Nothing about the server's own account is."""
    if plan.connection_id is None:
        return ""
    said = said_by(exc, plan)
    return "" if said is None else f" The provider said: {said}"


def _logged_why(exc: ProviderRefused, plan: Plan) -> str:
    """Why, for a log line. A workspace's own model may be named in the reason."""
    said = None if getattr(plan.serving, "own", False) else said_by(exc, plan)
    return _why(exc) if said is None else f"{_why(exc)}: {said}"


def _sent_model(payload: bytes) -> str | None:
    """The model named in the request as it went to the provider."""
    try:
        model = json.loads(payload)["model"]
    except (ValueError, KeyError, TypeError, RecursionError):
        return None
    return model if isinstance(model, str) else None


def _model_refused(plan: Plan, exc: ProviderRefused) -> bool:
    """Whether the workspace's connection refused only this model, not its key or account."""
    if plan.connection_id is None or exc.privacy:
        return False
    body = exc.body if exc.body and len(exc.body) <= MOST_BODY else None
    return model_unavailable(exc.status, _sent_model(plan.payload), body, exc.reason)


def _logged(plan: Plan) -> str:
    """The model's name for a log line, unless only one workspace's own list shows it."""
    return "a workspace's own model" if getattr(plan.serving, "own", False) else plan.model


def _one_host_refused(plan: Plan, exc: ProviderRefused) -> bool:
    """Whether OpenRouter passed on the refusal of the host of this one model.

    It names the host in `provider_name`. A 429 is the account's own limit unless it also says
    the shared pool of that host was full.
    """
    if plan.connection_provider != "openrouter" or exc.status not in _FROM_HOST:
        return False
    if not exc.body or len(exc.body) > MOST_BODY:
        return False
    try:
        metadata = json.loads(exc.body)["error"]["metadata"]
        host, source = metadata.get("provider_name"), metadata.get("limit_source")
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
        return False
    return bool(host) and (exc.status != 429 or source == "upstream_provider_shared_pool")


def _only_this_model(plan: Plan, exc: ProviderRefused) -> bool:
    """Whether a refusal on a connection says nothing about its other models."""
    if _one_host_refused(plan, exc):
        return True
    return _model_refused(plan, exc) or (
        plan.connection_id is not None and exc.status in _ABOUT_ONE
    )


def _why(exc: ProviderRefused) -> str:
    return "privacy rule" if exc.privacy else f"status {exc.status}"


_FAILED = "The provider failed part-way."
# Auth and transient refusals: the connection cools down and another model may still answer.
# Request faults (400, 413, 422) are the caller's request, so they never rest the connection.
_SSE_NUMBER = re.compile(rb"(id|retry): ?[0-9]{0,20}")
_SSE_FIELD = re.compile(rb"[A-Za-z_-]{1,40}(:.*)?")
# Keep-alives such as ": keep-alive" and ": OPENROUTER PROCESSING": words, no digits or links.
_PLAIN_COMMENT = re.compile(rb":[A-Za-z _-]{0,40}")
_PLAIN_KIND = re.compile(r"[a-z_.]{1,60}")
_SECONDS = re.compile(r"[0-9]{1,20}(\.[0-9]{1,9})?")
_UNAVAILABLE = frozenset({None, 401, 403, 404, 408, 425, 429, 500, 502, 503, 504, 529})
# What one request can bring about: the model or what was asked, not the key or the provider.
_ABOUT_ONE = frozenset({403, 404})
_FROM_HOST = frozenset({429, 502, 503})
# Only the model knows how many tokens a text has, so a guess can turn out too low.
_TOO_LONG = re.compile(
    r"context[ _](length|window)|prompt is too long|too many (input )?tokens", re.IGNORECASE
)
LAST_WORDS_S = 5
"""How long to try to tell a caller, who may have stopped reading, that a stream failed."""


def _error_in(said: object) -> object:
    """The error a reply or an event carries, in the places the three formats put one."""
    if not isinstance(said, dict):
        return None
    choices = said.get("choices")
    places = [said, said.get("response"), *(choices if isinstance(choices, list) else [])]
    return next(filter(None, (p.get("error") for p in places if isinstance(p, dict))), None)


def _reported(error: object, plan: Plan) -> ApiError:
    """The answer for an error a provider reported in a reply it had already started."""
    refused = ProviderRefused(None, body=json.dumps({"error": error}).encode())
    return _provider_error(refused, plan, midstream=True)


def _error_shaped(name: bytes | None, said: object) -> bool:
    """Whether an event reports an error, in any place one of the formats puts it."""
    if name == b"error":
        return True
    if not isinstance(said, dict):
        return False
    if said.get("type") in ("error", "response.failed", "response.error") or _error_in(said):
        return True
    response, message, choices = said.get("response"), said.get("message"), said.get("choices")
    if isinstance(message, dict) and message.get("error"):
        return True
    if isinstance(response, dict) and response.get("status") == "failed":
        return True
    return isinstance(choices, list) and any(
        isinstance(c, dict) and c.get("finish_reason") == "error" for c in choices
    )


def _screened(fmt: Format, event: bytes) -> bytes | None:
    """What to pass on of an event: all of it, a part, nothing, or None for a provider's error.

    What is not recognised is left out. A comment that is more than plain words is emptied, as
    its text could name an account.
    """
    kept: list[bytes] = []
    names: list[bytes] = []
    fields = strange = 0
    for line in event.splitlines(keepends=True):
        text = line.rstrip(b"\r\n")
        if text.startswith(b":"):
            if not _PLAIN_COMMENT.fullmatch(text):
                line = b":" + line[len(text) :]
        elif text.startswith(b"data:"):
            fields += 1
        elif text.startswith(b"event:"):
            fields += 1
            names.append(text[6:].removeprefix(b" "))
        elif text and not _SSE_NUMBER.fullmatch(text):
            if not _SSE_FIELD.fullmatch(text):
                strange += 1
            continue  # A field that SSE clients ignore.
        kept.append(line)
    name = names[-1] if names else None
    data = data_of(event)
    said: object = None
    if data is not None and data != b"[DONE]":
        try:
            said = json.loads(data)
        except (ValueError, RecursionError):
            return None
    if _error_shaped(name, said) or (strange and not fields):  # the latter: no stream at all
        return None
    if data is None:
        known = not names
    elif data == b"[DONE]":
        known = name is None
    else:
        known = len(names) <= 1 and fmt.is_event(name, said)
    return b"".join(kept) if known else b""


def _kind(event: bytes) -> str:
    """The type of a left out event for the log, only when it looks like nothing but a type."""
    try:
        kind = json.loads(data_of(event) or b"")["type"]
    except (ValueError, KeyError, TypeError, RecursionError):
        return "no type"
    plain = isinstance(kind, str) and _PLAIN_KIND.fullmatch(kind)
    return str(kind) if plain else "an odd type"


def _in_its_place(call: Call, event: bytes) -> bytes:
    """Our own error event, for one that reports an error or is no stream."""
    data = data_of(event)
    found: object = None
    if data is not None:
        with suppress(ValueError, RecursionError):
            found = json.loads(data)
    said = _error_in(found) or found or event.decode(errors="replace")
    ours = _reported(said, call.plan)
    return call.fmt.error_event(ours.code, ours.message)


def _read_left_out(fmt: Format, data: bytes, outcome: Outcome) -> None:
    """Keep the usage a left out event carries. It cannot end or fail the stream."""
    state = outcome.finished, outcome.failed
    with suppress(ValueError, ArithmeticError, RecursionError):
        fmt.read_event(data, outcome)
    outcome.finished, outcome.failed = state


async def _close_reply(upstream: Upstream) -> None:
    # A transport cleanup error must never skip settlement or expose the response.
    try:
        await upstream.reply.aclose()
    except Exception as exc:
        log.warning("closing provider stream failed: %s", type(exc).__name__)


async def _caller_gone(request: Request) -> None:
    while (await request.receive())["type"] != "http.disconnect":
        pass


async def _pause(call: "Call", seconds: float) -> bool:
    """Wait, or less when the caller leaves, and say whether they have."""
    gone = call.gone
    if gone is None and call.request is not None:
        gone = asyncio.create_task(_caller_gone(call.request))
    if gone is None:
        await asyncio.sleep(seconds)
        return False
    try:
        done, _ = await asyncio.wait({gone}, timeout=seconds)
        return bool(done)
    finally:
        if gone is not call.gone:
            gone.cancel()


# Answers True when the refusal shows the connection's plan ran out.
RefusalObserver = Callable[[Plan, ProviderRefused], Awaitable[bool | None]]
# Given the reply's raw usage and who asked.
SuccessObserver = Callable[[Plan, Mapping[str, Any], str | None], Awaitable[None]]


async def _judge_whole(
    sample: Sample, content: bytes, request_id: uuid.UUID, cut_off: bool
) -> None:
    sample.whole(content)
    sample.deliver(request_id, cut_off=cut_off)


class Calls:
    def __init__(
        self,
        ledger: Ledger,
        provider: OpenRouter,
        router: Rests,
        timeout_s: float,
        spawn: Spawn,
        observe_refusal: RefusalObserver | None = None,
        *,
        observe_success: SuccessObserver | None = None,
        client: httpx.AsyncClient | None = None,
        idle_timeout_s: float | None = None,
        connections: ConnectionService | None = None,
    ) -> None:
        self._ledger = ledger
        self._provider = provider
        self._router = router
        self._timeout = timeout_s
        self._spawn = spawn
        self._observe_refusal = observe_refusal
        self._observe_success = observe_success
        self._client = client
        self._idle_timeout_s = idle_timeout_s
        self._connections = connections

    async def _observe(self, call: Call, exc: ProviderRefused) -> None:
        """Tell the plan usage recorder about a refusal, without ever failing the call."""
        # A host's limit on one model says nothing about the account's allowance.
        if self._observe_refusal is None or _one_host_refused(call.plan, exc):
            return
        try:
            ran_out = await self._observe_refusal(call.plan, exc)
            if call.plan.connection_paid_by == "plan":
                # Kept with the decision, so the receipt can say why a paid one was tried.
                # One plan refusing without proof makes it, and every later one, unproven.
                said = call.plan.decision.get("plan_ran_out")
                call.plan.decision["plan_ran_out"] = bool(ran_out) and said is not False
        except asyncio.CancelledError:
            raise
        except Exception as error:
            log.warning("plan usage observation failed: %s", type(error).__name__)

    async def _succeed(self, call: Call, outcome: Outcome) -> None:
        """Tell the plan usage recorder about a successful call, without failing it."""
        if self._observe_success is None:
            return
        try:
            await self._observe_success(call.plan, outcome.usage, call.workspace)
        except asyncio.CancelledError:
            raise
        except Exception as error:
            log.warning("plan usage success observation failed: %s", type(error).__name__)

    @staticmethod
    def _mark_attempted(plan: Plan) -> None:
        if plan.connection_memory is not None:
            plan.connection_memory.mark_attempted(plan.connection_id)

    @staticmethod
    def _not_attempted(plan: Plan) -> None:
        if plan.connection_memory is not None and plan.connection_id is not None:
            plan.connection_memory.attempted.discard(plan.connection_id)

    def _rest_connection(self, plan: Plan, exc: ProviderRefused) -> None:
        """Cool the connection down after a transient/auth refusal, never a request fault.

        It waits as long as the provider's Retry-After says, when it says one.

        A process-shared in-memory cooldown on the shared ConnectionService is used so one
        request's refusal is respected by the next request without a database round trip.
        """
        if _only_this_model(plan, exc):
            if self._connections is not None and plan.connection_id is not None:
                if _model_refused(plan, exc):
                    self._connections.withdraw_model(plan.connection_id, plan.model)
                    self._spawn(self._connections.keep_withdrawn(plan.connection_id, plan.model))
                else:
                    self._connections.rest_model(
                        plan.connection_id, plan.model, for_s=retry_after_s(exc)
                    )
            return
        if exc.status == 402 and isinstance(plan.pricing, Offer) and costs_nothing(plan.pricing):
            if self._connections is not None and plan.connection_id is not None:
                self._connections.rest_free(plan.connection_id)
            return
        if exc.status not in _UNAVAILABLE:
            return
        self._rest_transient_connection(plan, retry_after_s(exc), rate_limited=exc.status == 429)

    def _rest_transient_connection(
        self, plan: Plan, for_s: int | None = None, *, rate_limited: bool = False
    ) -> None:
        if self._connections is not None and plan.connection_id is not None:
            self._connections.rest_connection(
                plan.connection_id, for_s=for_s, rate_limited=rate_limited
            )

    def _sender(self, plan: Plan) -> Sender:
        """The adapter for this plan: its route's own adapter, or the legacy provider."""
        if plan.route is None:
            return self._provider
        if self._client is None:
            raise ApiError(
                503,
                "CONNECTIONS_UNAVAILABLE",
                "Connecting provider accounts is not set up on this server.",
            )
        idle = self._timeout if self._idle_timeout_s is None else self._idle_timeout_s
        return adapter_for(self._client, _in_conversation(plan, plan.route), idle)

    async def whole(self, call: Call, request: Request | None = None) -> Response:
        # Finishes even if the caller leaves: it is paid for either way. `request` only ends a
        # wait for room to pay, before anything more is sent.
        call = replace(call, request=request)
        return await asyncio.shield(self._spawn(self._whole(call)))

    async def _whole(self, call: Call) -> Response:
        outcome = Outcome()
        try:
            async with asyncio.timeout(self._timeout):
                try:
                    sender = self._sender(call.plan)
                except ApiError as exc:
                    self._not_attempted(call.plan)
                    await self._release(call, exc.code)
                    raise
                self._mark_attempted(call.plan)
                upstream = await sender.open(call.wire, call.plan.payload, stream=False)
                try:
                    self._note(call, upstream)
                    content = await read_all(upstream.reply)
                finally:
                    await _close_reply(upstream)
            call.wire.read(json.loads(content, parse_float=Decimal), outcome)
            reply = json.loads(content)
            if outcome.failed or not outcome.finished or not call.wire.is_reply(reply):
                await self._finish(call, outcome, "unknown", "PROVIDER_FAILED", None)
                raise _reported(_error_in(reply) or reply, call.plan)
            if call.plan.bridge is not None:
                content = bridged.whole(call.plan.bridge, content)
        except ProviderRefused as exc:
            await self._observe(call, exc)
            try:
                backup = await self._fall_back(call, exc)
            except ApiError:
                await self._release(call, "PROVIDER_REFUSED")
                raise
            except ANY_DB_ERRORS as error:  # Refused, so nothing is owed: free the hold.
                await self._release(call, "PROVIDER_REFUSED")
                if isinstance(error, DB_ERRORS):
                    raise ledger_down() from error
                raise
            if backup is not None:
                return await self._whole(backup)
            await self._release(call, "NO_PRIVATE_HOST" if exc.privacy else "PROVIDER_REFUSED")
            raise _provider_error(exc, call.plan) from exc
        except (
            ProviderUncertain,
            TimeoutError,
            ValueError,
            ArithmeticError,
            RecursionError,
        ) as exc:
            if isinstance(exc, (ProviderUncertain, TimeoutError)):
                self._rest_transient_connection(call.plan)
            await self._note_id(call, getattr(exc, "generation_id", None))
            await self._finish(call, outcome, "unknown", "PROVIDER_FAILED", None)
            raise ApiError(502, "PROVIDER_FAILED", _FAILED, billed="maybe") from exc
        await self._finish(call, outcome, "succeeded", None, content)
        await self._succeed(call, outcome)
        after = None
        if call.sample is not None:
            # Runs once the reply has been sent, so judging never delays it.
            after = BackgroundTask(
                _judge_whole, call.sample, content, call.hold.request_id, outcome.cut_off
            )
        return Response(
            content, media_type="application/json", headers=call.headers, background=after
        )

    async def stream(self, call: Call, request: Request) -> Response:
        """Wait for the provider to accept, then relay its events as they arrive."""
        gone = asyncio.create_task(_caller_gone(request))
        call = replace(call, gone=gone)
        opening = self._spawn(self._open_stream(call, gone))
        try:
            call, upstream = await asyncio.shield(opening)
        except asyncio.CancelledError:
            # The shielded opener may still return an accepted, billable stream.
            gone.cancel()
            self._spawn(self._abandon_opening(opening))
            raise
        except BaseException:
            gone.cancel()
            raise
        return _Relay(self, call, upstream, gone)

    async def _abandon_opening(self, opening: asyncio.Task[tuple[Call, Upstream]]) -> None:
        try:
            call, upstream = await opening
        except ApiError:
            return  # The opener already settled or released it.
        await self._abandon(call, upstream)

    async def _abandon(self, call: Call, upstream: Upstream) -> None:
        await _close_reply(upstream)
        await self._finish(call, Outcome(), "cancelled", "CANCELLED", None)

    async def _open_stream(self, call: Call, gone: asyncio.Task[None]) -> tuple[Call, Upstream]:
        sent = asyncio.Event()
        try:
            sender = self._sender(call.plan)
        except ApiError as exc:
            self._not_attempted(call.plan)
            await self._release(call, exc.code)
            raise
        opening = asyncio.create_task(
            sender.open(call.wire, call.plan.payload, stream=True, sent=sent)
        )
        await asyncio.wait(
            {opening, gone}, timeout=self._timeout, return_when=asyncio.FIRST_COMPLETED
        )
        if not opening.done():
            left = gone.done()
            opening.cancel()
            with suppress(asyncio.CancelledError, ProviderRefused, ProviderUncertain):
                late = await opening
                await _close_reply(late)
            if not left:
                self._rest_transient_connection(call.plan)
            if not sent.is_set():
                if left:
                    self._not_attempted(call.plan)
                    await self._release(call, "CANCELLED")
                    raise ApiError(499, "CANCELLED", "The call was stopped.")
                self._mark_attempted(call.plan)
                try:
                    moved = await self._fail_over_connection(call)
                except (ApiError, *ANY_DB_ERRORS):
                    moved = None
                if moved is not None:
                    return await self._open_stream(moved, gone)
                self._not_attempted(call.plan)
                await self._release(call, "PROVIDER_FAILED")
                raise ApiError(502, "PROVIDER_FAILED", "The call was stopped.")
            state: FinalState = "cancelled" if left else "unknown"
            code = "CANCELLED" if left else "PROVIDER_FAILED"
            self._mark_attempted(call.plan)
            await self._finish(call, Outcome(), state, code, None)
            raise ApiError(499 if left else 502, code, "The call was stopped.", billed="maybe")
        try:
            upstream = opening.result()
        except ProviderRefused as exc:
            self._mark_attempted(call.plan)
            self._rest_connection(call.plan, exc)
            await self._observe(call, exc)
            try:
                backup = None if gone.done() else await self._fall_back(call, exc)
            except ApiError:
                await self._release(call, "PROVIDER_REFUSED")
                raise
            except ANY_DB_ERRORS as error:
                await self._release(call, "PROVIDER_REFUSED")
                if isinstance(error, DB_ERRORS):
                    raise ledger_down() from error
                raise
            if backup is not None:
                return await self._open_stream(backup, gone)
            await self._release(call, "NO_PRIVATE_HOST" if exc.privacy else "PROVIDER_REFUSED")
            raise _provider_error(exc, call.plan) from exc
        except ProviderUncertain as exc:
            self._mark_attempted(call.plan)
            self._rest_transient_connection(call.plan)
            await self._note_id(call, exc.generation_id)
            await self._finish(call, Outcome(), "unknown", "PROVIDER_FAILED", None)
            raise ApiError(502, "PROVIDER_FAILED", _FAILED, billed="maybe") from exc
        except ApiError as exc:
            self._not_attempted(call.plan)
            await self._release(call, exc.code)
            raise
        except (TimeoutError, ValueError, ArithmeticError, RecursionError) as exc:
            self._mark_attempted(call.plan)
            if isinstance(exc, TimeoutError):
                self._rest_transient_connection(call.plan)
            await self._finish(call, Outcome(), "unknown", "PROVIDER_FAILED", None)
            raise ApiError(502, "PROVIDER_FAILED", _FAILED, billed="maybe") from exc
        self._mark_attempted(call.plan)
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
        except Exception as exc:
            outcome.failed = True
            log.warning("stream failed unexpectedly: %s", type(exc).__name__)
        finally:
            # Closing the connection is what tells the provider to stop.
            await _close_reply(upstream)
        if outcome.finished and not outcome.failed and not left:
            reply = bytes(kept) if call.keep_reply else None
            await self._finish(call, outcome, "succeeded", None, reply)
            await self._succeed(call, outcome)
        elif left:
            await self._finish(call, outcome, "cancelled", "CANCELLED", None)
        else:
            await self._finish(call, outcome, "unknown", "PROVIDER_FAILED", None)
        with suppress(OSError):  # which includes running out of time
            async with asyncio.timeout(LAST_WORDS_S):
                await send({"type": "http.response.body", "body": b"", "more_body": False})
            if call.sample is not None and outcome.finished and not (outcome.failed or left):
                call.sample.deliver(call.hold.request_id, cut_off=outcome.cut_off)

    async def _pump(
        self, call: Call, upstream: Upstream, outcome: Outcome, kept: bytearray, send: Send
    ) -> None:
        splitter = Splitter()
        told = False  # whether the caller has had our error event, after which nothing follows
        left_out = False
        first = True
        bridge = call.plan.bridge
        turned = None if bridge is None else bridged.events(bridge)
        delivered = False

        async def pass_on(event: bytes) -> None:
            if event:
                if call.keep_reply:
                    kept.extend(event)
                await send({"type": "http.response.body", "body": event, "more_body": True})

        async def relay(event: bytes) -> None:
            nonlocal told, left_out, first, delivered
            if delivered:
                return
            if first:
                first, event = False, event.removeprefix(codecs.BOM_UTF8)
            out = b"" if told else _screened(call.wire, event)
            unknown = out == b"" and not told
            if out is None:
                outcome.failed = True
                told, out = True, _in_its_place(call, event)
            elif not out and not told and not left_out:
                left_out = True
                log.warning("left out an event from %s: %s", _logged(call.plan), _kind(event))
            data = data_of(event)
            if data is not None and unknown:
                if turned is None:
                    _read_left_out(call.wire, data, outcome)
                else:
                    try:
                        _read_left_out(call.wire, data, outcome)
                    except Exception as exc:
                        log.warning(
                            "could not read a left out event from %s: %s",
                            _logged(call.plan),
                            type(exc).__name__,
                        )
            elif data is not None:
                try:
                    call.wire.read_event(data, outcome)
                except Exception as exc:
                    if turned is None:
                        if isinstance(exc, (ValueError, ArithmeticError, RecursionError)):
                            await pass_on(out)
                        raise
                    outcome.failed = True
                    log.warning(
                        "could not read a translated stream event from %s: %s",
                        _logged(call.plan),
                        type(exc).__name__,
                    )
                    if not told:
                        told, out = True, _in_its_place(call, b'{"error":{}}')
                if call.sample is not None and turned is None:
                    call.sample.event(data)
                if outcome.failed and not told:  # failed by the format's own reading
                    told, out = True, _in_its_place(call, event)
            if turned is not None and out and not told:
                try:
                    made = turned.feed(out)
                except Exception as exc:
                    outcome.failed = True
                    told = True
                    log.warning(
                        "could not translate a stream from %s: %s",
                        _logged(call.plan),
                        type(exc).__name__,
                    )
                    out = _in_its_place(call, b'{"error":{}}')
                else:
                    if call.sample is not None:
                        for part in filter(None, map(data_of, made)):
                            call.sample.event(part)
                    out = b"".join(made)
            await pass_on(out)
            # Chat may report usage or finish before buffered tool calls reach the caller.
            if turned is not None and not told and out and data == b"[DONE]":
                delivered = True

        try:
            async with asyncio.timeout(self._timeout):
                async for chunk in decoded(upstream.reply, None, compressed_max=MAX_REPLY_BYTES):
                    for event in splitter.feed(chunk):
                        await relay(event)
                        if delivered:
                            return
                for event in splitter.rest():
                    await relay(event)
        except (
            httpx.HTTPError,
            TimeoutError,
            EventTooLarge,
            AttributeError,
            TypeError,
            LookupError,
            ValueError,
            ArithmeticError,
            RecursionError,
        ) as exc:
            outcome.failed = True
            self._rest_transient_connection(call.plan)
            log.warning("stream ended early: %s", type(exc).__name__)
        except OSError:
            outcome.failed = True
            return  # the caller's connection broke while writing
        if turned is not None and not delivered:
            outcome.failed = True
        if not told and (outcome.failed or not outcome.finished):
            # The provider vanished: say so, rather than let a cut answer look complete.
            event = call.fmt.error_event("PROVIDER_FAILED", _FAILED)
            with suppress(OSError):
                async with asyncio.timeout(LAST_WORDS_S):
                    await send({"type": "http.response.body", "body": event, "more_body": True})

    def _note(self, call: Call, upstream: Upstream) -> None:
        self._spawn(self._note_id(call, upstream.generation_id))

    async def _note_id(self, call: Call, generation_id: str | None) -> None:
        if generation_id is not None:
            await book(lambda: self._ledger.accepted(call.hold, generation_id))

    async def _fall_back(self, call: Call, exc: ProviderRefused) -> Call | None:
        """After a certain refusal, try another connection first, then a backup model."""
        self._rest_connection(call.plan, exc)
        unpaid: list[str] = []
        # One wait for room to pay, however many ways are tried.
        until = asyncio.get_running_loop().time() + PAID_WAIT_S
        moved = await self._fail_over_connection(call, unpaid, until)
        if moved is not None:
            return moved
        if (
            unpaid
            and self._ledger.own_key_spend
            and (exc.status in _UNAVAILABLE or exc.status == 402)
        ):
            pass  # A connection that sells the model was never tried, only for money.
        elif _only_this_model(call.plan, exc):
            pass  # Only this connection refused the model, so nothing wider rests.
        # No money on the workspace's own account: its other connections may still pay.
        elif exc.status in _UNAVAILABLE or (
            exc.status == 402 and call.plan.connection_id is not None
        ):
            theirs = exc.privacy and call.plan.no_training
            # A refusal of the workspace's own account says nothing about anyone else's,
            # nor does one that its request may have brought about.
            mine = call.plan.connection_id is not None or theirs or exc.status in _ABOUT_ONE
            own = call.workspace if mine else None
            self._router.rest(
                call.plan.model, not_private=theirs, workspace=own, for_s=retry_after_s(exc)
            )
        elif not (exc.status in (400, 413) and _TOO_LONG.search(exc.reason or "")):
            return None
        first = call.plan.decision.get("instead_of", call.plan.model)
        for tried, make in enumerate(call.backups, 1):
            try:
                made = make()
                if inspect.isawaitable(made):
                    made = await made
            except ApiError as error:
                if error.code != PROVIDER_BUSY:
                    raise
                continue  # This backup's connections are rate limited; try the next.
            if made is None:
                continue
            plan = made
            if plan.connection_memory is None and call.plan.connection_memory is not None:
                plan = replace(plan, connection_memory=call.plan.connection_memory)
            if not (call.allowed is None or await call.allowed(plan.model)):
                continue
            plan = replace(
                plan, decision={**plan.decision, **_carried(call.plan), "instead_of": first}
            )
            fallback = (
                plan.connection_fallback
                or call.plan.connection_fallback
                or (call.plan.connection_paid_by == "plan" and plan.connection_paid_by == "use")
            )
            if fallback:
                plan = replace(plan, connection_fallback=True)
            fresh = replace(call.hold, attempt_id=uuid.uuid4())
            try:
                if plan.connection_memory is None:
                    await self._ledger.replace(
                        call.hold,
                        plan.model,
                        plan.held_nanos,
                        plan.decision,
                        plan.session,
                        fresh=fresh,
                        attribution=plan.attribution,
                        wait=partial(_pause, call),
                        until=until,
                    )
                else:
                    await self._ledger.replace(
                        call.hold,
                        plan.model,
                        plan.held_nanos,
                        plan.decision,
                        plan.session,
                        fresh=fresh,
                        attribution=plan.attribution,
                        wait=partial(_pause, call),
                        until=until,
                        memory=plan.connection_memory,
                    )
            except OverCap:
                continue  # A cheaper one may still fit.
            except (Suspended, KeyRevoked, TooManyRunning, LookupError):
                return None
            except ANY_DB_ERRORS:
                # It may have been saved all the same, and will not be sent.
                if plan.connection_memory is None:
                    await book(partial(self._ledger.undo, fresh, plan.session))
                else:
                    await book(
                        partial(
                            self._ledger.undo,
                            fresh,
                            plan.session,
                            memory=plan.connection_memory,
                        )
                    )
                return None
            log.warning(
                "%s unavailable (%s); using backup",
                _logged(call.plan),
                _logged_why(exc, call.plan),
            )
            return replace(call, hold=fresh, plan=plan, backups=call.backups[tried:])
        return None

    async def _fail_over_connection(
        self, call: Call, unpaid: list[str] | None = None, until: float | None = None
    ) -> Call | None:
        """Move to the next eligible connection for the same model after a certain refusal."""
        if (
            self._connections is None
            or call.plan.route is None
            or call.plan.serving is None
            or call.plan.replan is None
        ):
            return None
        if call.allowed is not None and not await call.allowed(call.plan.model):
            return None
        policy: ConnectionPolicy | None = None
        no_training: bool | None = None
        if call.refresh is not None:
            updated = await call.refresh()
            if updated is None:
                return None
            policy, no_training = updated
        serving = call.plan.serving
        while True:
            try:
                next_serving = await self._connections.failover(
                    serving,
                    connection_policy=policy,
                    no_training=no_training,
                )
            except ApiError:
                return None
            if next_serving is None:
                return None
            try:
                candidate = call.plan.replan(next_serving)
            except ApiError:
                serving = next_serving
                continue
            fallback = (
                call.plan.connection_fallback
                or next_serving.fallback
                or (call.plan.connection_paid_by == "plan" and next_serving.choice.paid_by == "use")
            )
            decision = {**candidate.decision, **_carried(call.plan)}
            if "instead_of" in call.plan.decision and "instead_of" not in decision:
                decision["instead_of"] = call.plan.decision["instead_of"]
            new_plan = replace(
                candidate,
                connection_fallback=fallback,
                decision=decision,
            )
            if new_plan.connection_memory is None and call.plan.connection_memory is not None:
                new_plan = replace(new_plan, connection_memory=call.plan.connection_memory)
            fresh = replace(call.hold, attempt_id=uuid.uuid4())
            try:
                if new_plan.connection_memory is None:
                    await self._ledger.replace(
                        call.hold,
                        new_plan.model,
                        new_plan.held_nanos,
                        new_plan.decision,
                        new_plan.session,
                        fresh=fresh,
                        attribution=new_plan.attribution,
                        wait=partial(_pause, call),
                        until=until,
                    )
                else:
                    await self._ledger.replace(
                        call.hold,
                        new_plan.model,
                        new_plan.held_nanos,
                        new_plan.decision,
                        new_plan.session,
                        fresh=fresh,
                        attribution=new_plan.attribution,
                        wait=partial(_pause, call),
                        until=until,
                        memory=new_plan.connection_memory,
                    )
            except OverCap:
                if unpaid is not None:
                    unpaid.append(new_plan.model)
                serving = next_serving
                continue
            except (Suspended, KeyRevoked, TooManyRunning, LookupError):
                return None
            except ANY_DB_ERRORS:
                if new_plan.connection_memory is None:
                    await book(partial(self._ledger.undo, fresh, new_plan.session))
                else:
                    await book(
                        partial(
                            self._ledger.undo,
                            fresh,
                            new_plan.session,
                            memory=new_plan.connection_memory,
                        )
                    )
                return None
            log.warning("%s refused on one connection; using another", _logged(call.plan))
            return replace(call, hold=fresh, plan=new_plan)

    async def _release(self, call: Call, code: str) -> None:
        if call.plan.connection_memory is None:
            await book(lambda: self._ledger.release(call.hold, code, call.plan.session))
        else:
            await book(
                lambda: self._ledger.release(
                    call.hold, code, call.plan.session, memory=call.plan.connection_memory
                )
            )

    async def _finish(
        self,
        call: Call,
        outcome: Outcome,
        state: FinalState,
        error_code: str | None,
        reply: bytes | None,
    ) -> None:
        usage = call.wire.usage(outcome)
        source: CostSource = "response"
        if usage is None and outcome.finished:
            usage = cost_of(call.wire, outcome, call.plan.pricing)
            if usage is not None:
                source = "calculated"
        written = None if usage is None else usage.output_tokens
        seen = []
        # Below that, the caller wanted a short answer.
        if outcome.cut_off and (written or 0) >= CUT_OFF_FROM:
            seen.append(CUT_OFF)
        if state == "succeeded" and written == 0:
            seen.append(EMPTY)
        ending = Ending(state, error_code, reply, tuple(seen))
        if usage is not None and usage.cost_nanos == 0 and not outcome.finished:
            usage = None  # An early zero is not the bill of a call that was cut short.
        if usage is None:
            if call.plan.connection_memory is None:
                await book(lambda: self._ledger.settle_unknown(call.hold, ending))
            else:
                await book(
                    lambda: self._ledger.settle_unknown(
                        call.hold, ending, memory=call.plan.connection_memory
                    )
                )
            return
        if usage.cost_nanos > call.plan.held_nanos:
            log.error("provider billed more than the hold for attempt %s", call.hold.attempt_id)
        if call.plan.connection_memory is None:
            await book(lambda: self._ledger.settle(call.hold, usage, ending, source))
        else:
            await book(
                lambda: self._ledger.settle(
                    call.hold, usage, ending, source, memory=call.plan.connection_memory
                )
            )


class _Relay(Response):
    """Sends events as they arrive, and notices at once when the caller leaves."""

    def __init__(
        self, calls: Calls, call: Call, upstream: Upstream, gone: asyncio.Task[None]
    ) -> None:
        super().__init__(
            media_type="text/event-stream",
            headers={**call.headers, "Cache-Control": "no-store", "X-Accel-Buffering": "no"},
        )
        del self.headers["content-length"]
        self._calls = calls
        self._call = call
        self._upstream = upstream
        self._gone = gone

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        try:
            await send({"type": "http.response.start", "status": 200, "headers": self.raw_headers})
        except BaseException:
            self._gone.cancel()
            await asyncio.shield(
                self._calls._spawn(self._calls._abandon(self._call, self._upstream))
            )
            raise
        work = self._calls._spawn(self._calls.relay(self._call, self._upstream, self._gone, send))
        try:
            await asyncio.shield(work)
        finally:
            self._gone.cancel()
