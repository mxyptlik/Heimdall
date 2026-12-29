"""Answering a model request: check it, choose a model, hold the money, then send it."""

import asyncio
import hashlib
import json
import re
import uuid
from collections.abc import Callable, Coroutine, Mapping, Sequence
from dataclasses import replace
from functools import partial
from typing import Any

from fastapi import Request, Response

from . import caller
from .access import Access, Key
from .books import (
    book,
    database_errors,
    key_limit_reached,
    ledger_errors,
    own_limit_reached,
)
from .calls import Call, Calls, Plan
from .connection_policy import ConnectionPolicy
from .connection_service import (
    NO_SUITABLE_CONNECTION,
    ConnectionService,
    Serving,
)
from .connection_service import (
    named_connection as parse_named_connection,
)
from .db import ANY_DB_ERRORS
from .errors import ApiError, invalid
from .formats import Format, Json
from .gates import customer_refuses
from .guard import read_body
from .judge import Judge
from .ledger import Balance, ConnectionMemory, Hold, Ledger, Replay, own_key
from .live import AUTO_NAMES, LiveRouter
from .model_identity import resolve_model_id
from .model_listing import servable
from .money import nanos_to_usd
from .plan import PlanRules, make_plan, parse, serialise, serving_fields, work_of
from .policy import policy_snapshot, policy_why
from .pool import Choice, Model
from .preferences import OFF, Preferences, PreferenceStore, connection_policy_for, narrowed
from .reader import Readers, TaskReader
from .routing import AUTO, Ask, Pin, Router, session_keys

_KEY = re.compile(r"[\x21-\x7e]{1,200}")
_TASK = re.compile(r"[a-z0-9-]{1,40}")
MOST_IGNORED = 100
"""How many left-out fields a receipt names."""


def replayed(earlier: Replay, stream: bool) -> Response:
    return Response(
        earlier.response,
        media_type="text/event-stream" if stream else "application/json",
        headers={
            "Heimdall-Request-Id": str(earlier.request_id),
            "Idempotency-Replayed": "true",
        },
    )


def _shorter(names: Sequence[str]) -> list[str]:
    more = len(names) - MOST_IGNORED
    return [*names[:MOST_IGNORED], *([f"and {more} more"] if more > 0 else [])]


async def _still_there(request: Request) -> None:
    if await request.is_disconnected():
        raise ApiError(499, "CANCELLED", "The caller left before anything was sent.")


class Answers:
    """Exactly one of `live` and `table` makes the choice."""

    def __init__(
        self,
        ledger: Ledger,
        access: Access,
        preferences: PreferenceStore,
        calls: Calls,
        reader: Readers | TaskReader | None,
        live: LiveRouter | None,
        table: Router | None,
        models: Mapping[str, Model],
        spawn: Callable[[Coroutine[Any, Any, Any]], asyncio.Task[Any]],
        connections: ConnectionService | None = None,
        judge: Judge | None = None,
    ) -> None:
        self._ledger = ledger
        self._access = access
        self._preferences = preferences
        self._calls = calls
        self.readers = reader if isinstance(reader, Readers) else Readers(reader)
        self._live = live
        self._table = table
        self._models = models
        self._spawn = spawn
        self._connections = connections
        self._judge = judge

    async def preferences(self, key: Key) -> Preferences:
        """What the workspace chose, kept to what this key may use."""
        async with ledger_errors():
            store: PreferenceStore = self._preferences
            chosen = await store.get(key.workspace)
        return narrowed(chosen, key)

    async def reachable(self, workspace: str, chosen: Preferences) -> set[str] | None:
        """The models that can serve this workspace now, or None if that cannot be told.

        Unlike `/v1/models`, a used-up plan counts: this is what the backup warning reads.
        """
        if self._live is None or self._connections is None:
            return None
        policy = chosen.connection_policy
        found = await servable(self._connections, workspace, chosen.rules, policy, at_once=True)
        # With no connections the server's own models serve.
        return set(self._live.allowed(chosen.rules)) if found is None else found

    async def preferences_and_balance(
        self, key: Key, sessions: Sequence[bytes] = ()
    ) -> tuple[Preferences, Balance, tuple[Pin, bytes] | None]:
        async with ledger_errors():
            store: PreferenceStore = self._preferences
            chosen, balance, saved = await store.with_balance(key, sessions)
        return narrowed(chosen, key), balance, saved

    async def _read_task(
        self, live: LiveRouter, key: Key, ask: Ask, wishes: Preferences, before: str | None
    ) -> tuple[Ask, Json]:
        """The task as the caller named it, or else as the workspace's reader sees it, if any.

        `before` is the task until now. It stays unless the reader says that new work starts:
        that is asked separately, because small follow-ups can look like another kind of work.
        """
        first = not ask.turns.assistant_turns
        if ask.task is not None:
            # Unknown when the conversation went on but its earlier work was never read.
            new = None if before is None and not first else ask.task != before
            return ask, {"task_from": "caller", "new_task": new, "task_before": before}
        # A tool result continues the same work, so there is nothing new to read.
        if ask.model != AUTO or ask.turns.tool_result_last:
            return ask, {}
        choice = wishes.task_reader
        reader = self.readers.chosen(choice)
        # Recorded only when the workspace chose, so the record says what it asked for.
        chose = {} if choice is None else {"reader_choice": choice}
        if reader is None:
            gone = choice is not None and choice != OFF
            return ask, {**chose, "reader_unavailable": True} if gone else chose
        live.decide(ask, None, wishes)  # Raises before the reading is paid for if nothing fits.
        found = await reader.read(
            key.workspace,
            ask.turns.last_user_text,
            ask.turns.earlier,
            task=before,
            by=key.id,
        )
        if found is None:
            return ask, {**chose, "reader": "failed"}
        cost = None if found.cost_nanos is None else nanos_to_usd(found.cost_nanos)
        said = {"model": found.model, "task": found.task, "share": found.share, "cost": cost}
        new = True if first else found.new
        shown = {
            **chose,
            "reader": said,
            "new_task": new,
            "task_before": before,
            "uses_earlier_work": None if first else found.uses_earlier,
            "complaint": None if first else found.complaint,
        }
        task = before if before is not None and new is False else found.task
        if task is None:
            return ask, shown
        return replace(ask, task=task), {**shown, "task_from": "reader"}

    async def answer(self, fmt: Format, request: Request, secret: str, key: str | None) -> Response:
        live, table, models = self._live, self._table, self._models
        if key is not None and not _KEY.fullmatch(key):
            raise invalid("Idempotency-Key must be 1-200 characters.")
        async with ledger_errors():
            api_key = await self._access.admit_key(secret)
        workspace_id = api_key.workspace
        task = request.headers.get("heimdall-task")
        if task is not None and not _TASK.fullmatch(task):
            raise invalid("Heimdall-Task must be lower-case letters, digits and hyphens.")
        risk = request.headers.get("heimdall-risk", "normal")
        if risk not in ("normal", "high"):
            raise invalid("Heimdall-Risk must be 'normal' or 'high'.")
        named_connection = parse_named_connection(request.headers.get("heimdall-connection"))
        raw = await read_body(request)
        body, ignored = parse(raw, fmt)
        if fmt.name == "messages" and "anthropic-beta" in request.headers:
            ignored = [*ignored, "anthropic-beta"]
        about = json.dumps([fmt.name, task, risk]).encode()
        digest = hashlib.sha256(about + b"\n" + raw).digest()
        ledger: Ledger = self._ledger
        stream = body.get("stream", False)
        if key is not None:
            async with ledger_errors():
                earlier = await ledger.replay(workspace_id, key, digest, api_key.id)
            if earlier is not None:
                return replayed(earlier, stream)

        asked = fmt.take_limit(body)
        turns = fmt.turns(body)
        requested_model = body["model"]
        wanted, setting, alias_used = requested_model, None, None
        if wanted in AUTO_NAMES:
            if live is not None:
                wanted, setting = AUTO, AUTO_NAMES[wanted]
        elif wanted != AUTO:
            resolved = resolve_model_id(wanted)
            wanted, alias_used = resolved.resolved, resolved.alias_used
        # The same text can be written as is or escaped, which makes it up to six times longer.
        size = (len(serialise(body)) if b"\\u" in raw else len(raw)) - turns.media_bytes
        hour_cache = b'"1h"' in raw
        ask = Ask(wanted, task, risk == "high", size, asked, turns, hour_cache, fmt.effort(body))
        named = fmt.session_id(body) or caller.conversation(request.headers) or fmt.user_id(body)
        own = caller.own_name(request.headers)
        keys = session_keys(own, named, turns)
        pin = before = None
        # An answer before the first message is a greeting, not a conversation to go on with.
        looks = turns.first_reply or (own is not None and turns.assistant_turns)
        asking_about = keys if ask.model == AUTO and looks else []
        reading: Json = {}
        wishes, balance, saved = await self.preferences_and_balance(api_key, asking_about)
        connection_policy = connection_policy_for(wishes, api_key)
        if saved is not None:
            pin, under = saved
            before = pin if under == keys[0] else None
        memory: ConnectionMemory | None = None
        if keys:
            async with ledger_errors():
                store: PreferenceStore = self._preferences
                memory = await store.connection_for(workspace_id, keys)
            if memory is not None:
                if keys[0] != keys[-1]:  # The first answer is known.
                    memory.own = own_key(keys[0])
                    async with ledger_errors():
                        memory.own_connection = await self._ledger.own_connection(
                            workspace_id, memory.own
                        )
                memory.allowed_providers = connection_policy.allowed_providers
                memory.named_connection = named_connection
                memory.api_key = api_key.id
        if before is not None and memory is not None:
            before = replace(before, connection_id=memory.own_connection or memory.before)
        sticky_connection = (
            (memory.own_connection or memory.before)
            if memory is not None and (looks or named is not None)
            else None
        )
        routing: LiveRouter | None = None
        if live is not None:
            before_task = pin.task if pin else None
            ask, reading = await self._read_task(live, api_key, ask, wishes, before_task)
            if reading.get("reader"):  # Reading took a while, and the rules may have changed.
                wishes, balance, _ = await self.preferences_and_balance(api_key)
                connection_policy = connection_policy_for(wishes, api_key)
                if memory is not None:
                    memory.allowed_providers = connection_policy.allowed_providers
            left = None if balance.unlimited else balance.left_nanos
            held = balance.held_nanos
            mine = live.for_workspace(workspace_id)
            routing = mine
            through_plan: frozenset[str] | None = None
            if self._connections is not None:
                async with database_errors():
                    routing, through_plan = await self._connections.view_for(
                        mine,
                        workspace_id,
                        format_name=fmt.name,
                        ask=ask,
                        no_training=wishes.no_training,
                        named_connection=named_connection,
                        conversation_connection=sticky_connection,
                        connection_policy=connection_policy,
                        pinned=wishes.pinned_model,
                        # No money limit refuses a plan, so it rules out no model a plan serves.
                        find_plan_served=self._ledger.own_key_spend and left is not None,
                    )
            try:
                decide = partial(
                    routing.decide, ask, pin, wishes, setting, left, held, through_plan
                )
                # A view over the workspace's offers is this request's own, and big, so it is
                # looked through off the event loop. The shared router changes on the loop.
                if self._connections is None or routing is mine:
                    chosen = decide()
                else:
                    chosen = await self._connections.off_loop(decide)
            except ApiError as exc:
                if balance.of_key and exc.code == "BUDGET_EXCEEDED":
                    raise key_limit_reached() from exc
                if balance.own_key and exc.code == "BUDGET_EXCEEDED":
                    raise own_limit_reached() from exc
                raise
        else:
            assert table is not None  # noqa: S101 - load_settings makes one of them
            if wishes.limited:  # Saved by another server since this one started.
                message = "This server cannot keep to this workspace's list of models."
                raise ApiError(503, "LIST_NOT_SUPPORTED", message)
            chosen = table.for_workspace(workspace_id).decide(ask, pin)
        record = {
            **chosen.record,
            **reading,
            "caller": caller.describe(request.headers),
            "ignored_fields": _shorter(ignored),
        }

        async def or_wait_for_plan(refused: ApiError) -> ApiError:
            """A table ignores money and plans, so a refusal may only mean a plan is resting.

            With published scores the router has already said so.
            """
            if (
                table is None
                or self._connections is None
                or not self._ledger.own_key_spend
                or balance.unlimited
                or not (refused.status == 402 or refused.code == NO_SUITABLE_CONNECTION)
            ):
                return refused
            async with database_errors():
                waiting = await self._connections.plan_wait(
                    workspace_id,
                    models=list(models) if ask.model == AUTO else [ask.model],
                    format_name=fmt.name,
                    ask=ask,
                    no_training=wishes.no_training,
                    named_connection=named_connection,
                    conversation_connection=sticky_connection,
                    connection_policy=connection_policy,
                )
            return waiting or refused

        serving: Serving | None = None
        if self._connections is not None:
            try:
                async with database_errors():
                    serving = await self._connections.resolve(
                        workspace_id,
                        model=chosen.choice.model,
                        format_name=fmt.name,
                        ask=ask,
                        no_training=wishes.no_training,
                        named_connection=named_connection,
                        conversation_connection=sticky_connection,
                        connection_policy=connection_policy,
                    )
            except ApiError as exc:
                raise await or_wait_for_plan(exc) from exc
        if serving is None:
            memory = None
        snapshot = policy_snapshot(
            wishes,
            api_key,
            requested_model=requested_model,
            resolved_model=chosen.choice.model,
            alias_used=alias_used,
            connection_policy=connection_policy,
            connection_choice=None if serving is None else serving.choice,
        )
        record = {
            **record,
            **snapshot,
            "policy": snapshot,
            "policy_why": policy_why(snapshot),
        }
        rules = PlanRules(
            models,
            wishes.no_training,
            record,
            keys[0] if keys and ask.model == AUTO else None,
            before,
            # Nothing new was said, so it is still the work it was, also under a newer key.
            ask.task or (pin.task if pin else None),
            live is not None,
            fmt.media(body),
            ask.input_tokens,
            work_of(ask, pin, reading) if keys and ask.model == AUTO else None,
            **serving_fields(serving),
            connection_memory=memory,
        )
        plan = make_plan(fmt, body, chosen.choice, asked, rules)

        async def _fresh_state() -> tuple[Preferences, ConnectionPolicy] | None:
            try:
                fresh_key = await self._access.key_for(secret)
                now_wishes = await self.preferences(fresh_key)
                fresh_policy = connection_policy_for(now_wishes, fresh_key)
            except ApiError:
                return None
            if memory is not None:
                memory.allowed_providers = fresh_policy.allowed_providers
            return now_wishes, fresh_policy

        async def backup(choice: Choice) -> Plan | None:
            state = await _fresh_state()
            if state is None:
                return None
            now_wishes, fresh_policy = state
            if now_wishes.no_training and not wishes.no_training:
                return None  # The backup would be sent under the old rule.
            if customer_refuses(choice.model, now_wishes.rules) is not None:
                return None
            session = "switched" if chosen.session in ("stayed", "locked") else chosen.session
            instead = {**record, "reason": "backup", "session": session}
            if routing is not None:
                instead["expected_cost"] = routing.expected_cost(choice, ask)
            backup_serving: Serving | None = None
            if self._connections is not None:
                try:
                    backup_serving = await self._connections.resolve(
                        workspace_id,
                        model=choice.model,
                        format_name=fmt.name,
                        ask=ask,
                        no_training=now_wishes.no_training,
                        named_connection=named_connection,
                        conversation_connection=sticky_connection,
                        connection_policy=fresh_policy,
                    )
                except ApiError as exc:
                    if exc.code == NO_SUITABLE_CONNECTION:
                        return None
                    raise
            try:
                return make_plan(
                    fmt,
                    body,
                    choice,
                    asked,
                    replace(
                        rules,
                        record=instead,
                        no_training=now_wishes.no_training,
                        **serving_fields(backup_serving),
                    ),
                )
            except ApiError as exc:
                if exc.code == NO_SUITABLE_CONNECTION:
                    return None
                raise

        # Made only when needed, because each holds a full copy of the request.
        backups = tuple(partial(backup, choice) for choice in chosen.backups)

        async def allowed(model: str) -> bool:
            """Asked again just before a failover or backup: a refusal can take minutes."""
            state = await _fresh_state()
            if state is None:
                return False
            now_wishes, fresh_policy = state
            if now_wishes.no_training and not wishes.no_training:
                return False  # The backup would be sent under the old rule.
            if customer_refuses(model, now_wishes.rules) is not None:
                return False
            if self._connections is None:
                return True
            try:
                return await self._connections.can_serve(
                    workspace_id,
                    model=model,
                    format_name=fmt.name,
                    ask=ask,
                    no_training=now_wishes.no_training,
                    named_connection=None,
                    conversation_connection=sticky_connection,
                    connection_policy=fresh_policy,
                )
            except ApiError:
                return False

        async def refreshed() -> tuple[ConnectionPolicy, bool] | None:
            state = await _fresh_state()
            if state is None:
                return None
            now_wishes, fresh_policy = state
            return fresh_policy, now_wishes.no_training

        await _still_there(request)
        hold = Hold(uuid.uuid4(), uuid.uuid4(), api_key.id)
        try:
            async with ledger_errors():
                try:
                    claim = await ledger.reserve(
                        workspace_id,
                        plan.model,
                        plan.held_nanos,
                        digest,
                        key,
                        fmt.name,
                        body["model"],
                        plan.decision,
                        plan.session,
                        hold=hold,
                        attribution=plan.attribution,
                        memory=memory,
                    )
                except ANY_DB_ERRORS:
                    # It may have been saved all the same, and nothing will be sent for it.
                    if memory is not None and plan.connection_id is not None:
                        memory.attempted.discard(plan.connection_id)
                    self._spawn(book(lambda: ledger.undo(hold, plan.session, memory=memory)))
                    raise
        except ApiError as exc:
            raise await or_wait_for_plan(exc) from exc
        if isinstance(claim, Replay):
            return replayed(claim, stream)
        call = Call(
            fmt,
            claim,
            plan,
            backups,
            key is not None,
            tuple(ignored),
            allowed=allowed,
            refresh=refreshed,
            workspace=workspace_id,
            sample=(
                self._judge.offer(workspace_id, wishes, connection_policy, turns, fmt.name)
                if self._judge is not None and ask.model == AUTO and named_connection is None
                else None
            ),
        )
        calls: Calls = self._calls
        return await (calls.stream(call, request) if stream else calls.whole(call, request))
