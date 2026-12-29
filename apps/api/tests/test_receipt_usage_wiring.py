"""Receipts and usage connection attribution: explanations, snapshots, scope and flow."""

import asyncio
import json
import uuid
from collections.abc import AsyncIterator, Coroutine
from typing import Any, cast

import httpx
import pytest
from starlette.requests import Request
from starlette.types import Scope

from heimdall_api import db
from heimdall_api.calls import Call, Calls, Plan
from heimdall_api.formats import FORMATS, Format
from heimdall_api.leaving import erase_deleted
from heimdall_api.ledger import Hold, Ledger
from heimdall_api.provider import OpenRouter, ProviderRefused, Upstream
from heimdall_api.receipts import show_receipt
from heimdall_api.usage import read_usage

from .conftest import Database, Gateway
from .test_step4 import (
    SignIn,
    address,
    browser,
    gateway,
    new_key,
    new_workspace,
    signed_in,
)

__all__ = ["browser", "gateway", "signed_in"]

NANOS = 1_000_000_000
COST = 100_000_000


@pytest.fixture
async def pool(database: Database) -> AsyncIterator[db.Database]:
    found = await db.connect(database.url)
    await db.migrate(found)
    try:
        yield found
    finally:
        await found.close()


async def make_workspace(pool: db.Database) -> str:
    workspace = f"ws-{uuid.uuid4().hex[:12]}"
    await pool.execute(
        "INSERT INTO core.workspaces (id, cap_nanos) VALUES ($1, $2)",
        workspace,
        1_000 * NANOS,
    )
    return workspace


async def add_attempt(
    pool: db.Database,
    workspace: str,
    *,
    request_id: uuid.UUID | None = None,
    model: str = "test/model",
    api: str = "chat",
    state: str = "settled",
    cost_nanos: int | None = COST,
    held_nanos: int = 200_000_000,
    api_key_id: uuid.UUID | None = None,
    connection_id: uuid.UUID | None = None,
    provider: str | None = None,
    reason: str | None = None,
    paid_by: str | None = None,
    fallback: bool = False,
) -> tuple[uuid.UUID, uuid.UUID]:
    rid = request_id or uuid.uuid4()
    attempt_id = uuid.uuid4()
    if request_id is None:
        await pool.execute(
            "INSERT INTO core.requests"
            " (id, workspace_id, body_hash, requested_model, state, api, decision, api_key_id)"
            " VALUES ($1, $2, $3, $4, 'succeeded', $5, $6::jsonb, $7)",
            rid,
            workspace,
            b"body-hash",
            "auto",
            api,
            json.dumps({"reason": "test"}),
            api_key_id,
        )
    await pool.execute(
        "INSERT INTO core.attempts"
        " (id, request_id, workspace_id, model, state, held_nanos, cost_nanos, served_model,"
        "  input_tokens, output_tokens, lease_expires_at, finished_at, api_key_id,"
        "  connection_id, connection_provider, connection_reason, connection_paid_by,"
        "  connection_fallback)"
        " VALUES ($1, $2, $3, $4, $5, $6, $7, $4, 10, 5, now(), now(), $8,"
        "  $9, $10, $11, $12, $13)",
        attempt_id,
        rid,
        workspace,
        model,
        state,
        held_nanos,
        cost_nanos,
        api_key_id,
        connection_id,
        provider,
        reason,
        paid_by,
        fallback,
    )
    return rid, attempt_id


async def test_receipt_explains_every_choosing_reason_and_unknown_strings(
    pool: db.Database,
) -> None:
    workspace = await make_workspace(pool)
    ledger = Ledger(pool, 60)
    cases = (
        ("named_connection", "plan", False, "named"),
        ("same_conversation", "plan", False, "conversation"),
        ("plan_renews_soonest", "plan", False, "renews soonest"),
        ("cheapest_paid_by_use", "use", False, "cheapest"),
        ("plan_exhausted", "use", True, "plan ran out"),
        ("backup", "use", True, "could not serve"),
        ("future_reason_v2", "use", False, "future_reason_v2"),
    )
    for reason, paid_by, fallback, words in cases:
        connection_id = uuid.uuid4()
        request_id, _ = await add_attempt(
            pool,
            workspace,
            connection_id=connection_id,
            provider="openrouter",
            reason=reason,
            paid_by=paid_by,
            fallback=fallback,
        )
        found = await ledger.receipt(workspace, request_id)
        assert found is not None
        (attempt,) = show_receipt(found)["attempts"]
        assert attempt["connection"] == {
            "id": str(connection_id),
            "provider": "openrouter",
            "reason": reason,
            "paid_by": paid_by,
            "fallback": fallback,
        }
        assert attempt["connection_id"] == str(connection_id)
        assert attempt["connection_provider"] == "openrouter"
        assert attempt["connection_reason"] == reason
        assert attempt["connection_paid_by"] == paid_by
        assert attempt["connection_fallback"] is fallback
        assert words in attempt["why"].lower()
        assert attempt["connection_explanation"] == attempt["why"]
        if fallback:
            assert attempt["fallback_why"] is not None
            assert attempt["fallback_explanation"] == attempt["fallback_why"]
        else:
            assert attempt["fallback_why"] is None

    legacy_request, _ = await add_attempt(pool, workspace)
    found = await ledger.receipt(workspace, legacy_request)
    assert found is not None
    (legacy,) = show_receipt(found)["attempts"]
    assert legacy["connection"] is None
    assert legacy["connection_id"] is None
    assert legacy["connection_provider"] is None
    assert legacy["connection_reason"] is None
    assert legacy["connection_paid_by"] is None
    assert legacy["connection_fallback"] is False
    assert legacy["why"] is None and legacy["fallback_why"] is None


async def test_deleting_a_connection_keeps_receipt_and_usage_snapshots(
    pool: db.Database,
) -> None:
    workspace = await make_workspace(pool)
    ledger = Ledger(pool, 60)
    connection_id = uuid.uuid4()
    secret = "secret-provider-credential-000033334444"
    await pool.execute(
        "INSERT INTO core.connections"
        " (id, workspace_id, provider, label, credential, ending)"
        " VALUES ($1, $2, 'openrouter', 'Paid account', $3, '4444')",
        connection_id,
        workspace,
        secret,
    )
    request_id, _ = await add_attempt(
        pool,
        workspace,
        cost_nanos=COST,
        connection_id=connection_id,
        provider="openrouter",
        reason="named_connection",
        paid_by="use",
    )
    found = await ledger.receipt(workspace, request_id)
    assert found is not None
    before = show_receipt(found)["attempts"][0]
    await pool.execute("DELETE FROM core.connections WHERE id = $1", connection_id)
    found = await ledger.receipt(workspace, request_id)
    assert found is not None
    after = show_receipt(found)["attempts"][0]
    assert after == before
    assert after["connection"] == {
        "id": str(connection_id),
        "provider": "openrouter",
        "reason": "named_connection",
        "paid_by": "use",
        "fallback": False,
    }
    assert "named" in after["why"].lower()

    usage = await read_usage(pool, workspace, "month", "connection")
    (group,) = usage["groups"]
    assert group["id"] == str(connection_id)
    assert group["name"] == "openrouter"
    assert group["provider"] == "openrouter"
    assert group["reason"] == "named_connection"
    assert group["paid_by"] == "use"
    assert group["fallback"] is False
    assert group["connection"]["id"] == str(connection_id)
    assert group["connection"]["provider"] == "openrouter"
    assert group["connection"]["reason"] == "named_connection"
    assert group["connection"]["paid_by"] == "use"
    assert group["connection"]["fallback"] is False
    assert "named" in group["why"].lower()
    assert group["fallback_why"] is None
    assert group["fallback_requests"] == 0
    assert group["fallback_cost"] == "0.000000000"
    text = json.dumps({"usage": usage, "receipt": after})
    assert secret not in text
    assert "4444" not in text


async def test_usage_connection_groups_explain_reasons_and_plan_to_paid_fallback(
    pool: db.Database,
) -> None:
    workspace = await make_workspace(pool)
    plan_connection, paid_connection, named_connection = (
        uuid.uuid4(),
        uuid.uuid4(),
        uuid.uuid4(),
    )
    await add_attempt(
        pool,
        workspace,
        cost_nanos=100_000_000,
        connection_id=plan_connection,
        provider="opencode-go",
        reason="same_conversation",
        paid_by="plan",
    )
    await add_attempt(
        pool,
        workspace,
        cost_nanos=300_000_000,
        connection_id=paid_connection,
        provider="openrouter",
        reason="plan_exhausted",
        paid_by="use",
        fallback=True,
    )
    await add_attempt(
        pool,
        workspace,
        cost_nanos=50_000_000,
        connection_id=named_connection,
        provider="anthropic",
        reason="named_connection",
        paid_by="use",
    )

    found = await read_usage(pool, workspace, "month", "connection")
    assert found["total"]["cost"] == "0.450000000"
    assert found["total"]["fallback_requests"] == 1
    assert found["total"]["fallback_cost"] == "0.300000000"
    groups = {g["id"]: g for g in found["groups"]}

    plan_group = groups[str(plan_connection)]
    assert "conversation" in plan_group["why"].lower()
    assert plan_group["explanation"] == plan_group["why"]
    assert plan_group["connection_explanation"] == plan_group["why"]
    assert plan_group["fallback_why"] is None
    assert plan_group["connection"]["fallback"] is False
    assert plan_group["fallback_requests"] == 0

    paid_group = groups[str(paid_connection)]
    assert paid_group["fallback"] is True
    assert paid_group["fallback_requests"] == 1
    assert paid_group["fallback_cost"] == "0.300000000"
    assert "plan ran out" in paid_group["fallback_why"].lower()
    assert "paid" in paid_group["fallback_why"].lower()
    assert paid_group["connection_fallback_explanation"] == paid_group["fallback_why"]
    assert paid_group["connection"]["fallback"] is True
    assert paid_group["connection"]["fallback_why"] == paid_group["fallback_why"]

    named_group = groups[str(named_connection)]
    assert "named" in named_group["why"].lower()
    assert named_group["fallback_why"] is None


async def test_usage_connection_excludes_released_attempts_and_counts_unknown_holds(
    pool: db.Database,
) -> None:
    workspace = await make_workspace(pool)
    plan_connection, paid_connection = uuid.uuid4(), uuid.uuid4()
    request_id, _ = await add_attempt(
        pool,
        workspace,
        state="released",
        cost_nanos=0,
        connection_id=plan_connection,
        provider="opencode-go",
        reason="plan_renews_soonest",
        paid_by="plan",
    )
    await add_attempt(
        pool,
        workspace,
        request_id=request_id,
        state="settled",
        cost_nanos=100_000_000,
        connection_id=paid_connection,
        provider="openrouter",
        reason="cheapest_paid_by_use",
        paid_by="use",
    )
    await add_attempt(
        pool,
        workspace,
        state="unknown",
        cost_nanos=None,
        held_nanos=50_000_000,
        connection_id=paid_connection,
        provider="openrouter",
        reason="plan_exhausted",
        paid_by="use",
        fallback=True,
    )

    found = await read_usage(pool, workspace, "month", "connection")
    assert found["total"]["requests"] == 2
    assert found["total"]["cost"] == "0.150000000"
    assert found["total"]["fallback_requests"] == 1
    assert found["total"]["fallback_cost"] == "0.050000000"
    groups = {g["id"]: g for g in found["groups"]}
    assert str(plan_connection) not in groups
    paid = groups[str(paid_connection)]
    assert paid["requests"] == 2
    assert paid["cost"] == "0.150000000"
    assert paid["fallback_requests"] == 1
    assert paid["fallback_cost"] == "0.050000000"
    assert paid["fallback"] is True
    assert "plan ran out" in paid["fallback_why"].lower()

    for by in ("model", "key", "person", "task"):
        other = await read_usage(pool, workspace, "month", by)
        assert other["total"]["cost"] == "0.150000000"
        assert other["total"]["fallback_requests"] == 1


async def test_show_receipt_costs_work_for_records_and_mappings(pool: db.Database) -> None:
    workspace = await make_workspace(pool)
    ledger = Ledger(pool, 60)
    request_id, _ = await add_attempt(pool, workspace, cost_nanos=100_000_000)
    await add_attempt(pool, workspace, request_id=request_id, cost_nanos=250_000_000)
    found = await ledger.receipt(workspace, request_id)
    assert found is not None
    shown = show_receipt(found)
    assert shown["cost"] == "0.350000000"
    assert [a["cost"] for a in shown["attempts"]] == ["0.100000000", "0.250000000"]

    as_mappings: dict[str, Any] = {
        "request": dict(found["request"]),
        "attempts": [dict(a) for a in found["attempts"]],
        "outcomes": found["outcomes"],
    }
    assert show_receipt(as_mappings) == shown

    unknown = dict(found["attempts"][0])
    unknown["cost_nanos"] = None
    incomplete: dict[str, Any] = {
        "request": dict(found["request"]),
        "attempts": [unknown],
        "outcomes": found["outcomes"],
    }
    assert show_receipt(incomplete)["cost"] is None


async def test_usage_connection_route_filters_and_key_scope(
    pool: db.Database, gateway: Gateway, signed_in: SignIn
) -> None:
    email = address("owner")
    workspace = await new_workspace(gateway, email)
    owner, _ = await signed_in(email)
    mine, other = await new_key(owner, workspace), await new_key(owner, workspace)
    mine_id, other_id = uuid.UUID(str(mine["id"])), uuid.UUID(str(other["id"]))
    connection_id = uuid.uuid4()
    secret = "secret-provider-credential-000055556666"
    await pool.execute(
        "INSERT INTO core.connections"
        " (id, workspace_id, provider, label, credential, ending)"
        " VALUES ($1, $2, 'openrouter', 'Paid account', $3, '6666')",
        connection_id,
        workspace,
        secret,
    )
    await add_attempt(
        pool,
        workspace,
        api_key_id=mine_id,
        connection_id=connection_id,
        provider="openrouter",
        reason="cheapest_paid_by_use",
        paid_by="use",
    )
    await add_attempt(
        pool,
        workspace,
        api_key_id=other_id,
        cost_nanos=200_000_000,
        connection_id=connection_id,
        provider="openrouter",
        reason="plan_exhausted",
        paid_by="use",
        fallback=True,
    )

    reply = await owner.get(f"/v1/workspaces/{workspace}/usage", params={"by": "connection"})
    assert reply.status_code == 200, reply.text
    found = reply.json()
    assert found["total"]["requests"] == 2
    assert found["total"]["fallback_requests"] == 1
    (group,) = found["groups"]
    assert group["id"] == str(connection_id)
    assert group["name"] == "Paid account"
    assert group["provider"] == "openrouter"
    # The two calls were chosen for different reasons, so neither is given for both.
    assert group["why"] == "Chose this connection because it is paid by use."
    assert "plan ran out" in group["fallback_why"].lower()
    assert group["fallback_requests"] == 1

    for params in (
        {"period": "decade"},
        {"by": "nothing"},
        {"key": "not-a-uuid"},
        {"person": "not-a-uuid"},
    ):
        bad = await owner.get(f"/v1/workspaces/{workspace}/usage", params=params)
        assert bad.status_code == 400, params

    headers = {"Authorization": f"Bearer {mine['key']}"}
    history = await gateway.client.get(
        "/v1/usage/history", params={"by": "connection"}, headers=headers
    )
    assert history.status_code == 200, history.text
    scoped = history.json()
    assert scoped["total"]["requests"] == 1
    assert scoped["total"]["cost"] == "0.100000000"
    assert scoped["groups"][0]["id"] == str(connection_id)
    for params in (
        {"period": "decade"},
        {"by": "person"},
        {"by": "nothing"},
        {"key": "not-a-uuid"},
    ):
        bad = await gateway.client.get("/v1/usage/history", params=params, headers=headers)
        assert bad.status_code == 400, params
    asked_other = await gateway.client.get(
        "/v1/usage/history", params={"by": "connection", "key": str(other_id)}, headers=headers
    )
    assert asked_other.status_code == 200
    assert asked_other.json()["total"]["requests"] == 1
    for response in (reply, history, asked_other):
        assert secret not in response.text
        assert mine["key"] not in response.text
        assert other["key"] not in response.text


def _sse(data: dict[str, Any] | str, event: str | None = None) -> bytes:
    text = data if isinstance(data, str) else json.dumps(data)
    name = f"event: {event}\n" if event else ""
    return f"{name}data: {text}\n\n".encode()


def whole_reply(name: str) -> bytes:
    if name == "chat":
        return json.dumps(
            {
                "id": "chat-1",
                "object": "chat.completion",
                "model": "test/model",
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": "hello"},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {
                    "prompt_tokens": 9,
                    "completion_tokens": 3,
                    "total_tokens": 12,
                    "cost": 0.0001,
                },
            }
        ).encode()
    if name == "messages":
        return json.dumps(
            {
                "id": "msg-1",
                "type": "message",
                "role": "assistant",
                "model": "test/model",
                "content": [{"type": "text", "text": "hello"}],
                "stop_reason": "end_turn",
                "stop_sequence": None,
                "usage": {"input_tokens": 9, "output_tokens": 3, "cost": 0.0001},
            }
        ).encode()
    return json.dumps(
        {
            "id": "resp-1",
            "object": "response",
            "created_at": 1,
            "model": "test/model",
            "status": "completed",
            "output": [],
            "usage": {
                "input_tokens": 9,
                "output_tokens": 3,
                "total_tokens": 12,
                "cost": 0.0001,
            },
        }
    ).encode()


def stream_reply(name: str) -> bytes:
    if name == "chat":
        return b"".join(
            (
                _sse(
                    {
                        "id": "chat-1",
                        "object": "chat.completion.chunk",
                        "created": 1,
                        "model": "test/model",
                        "choices": [
                            {
                                "index": 0,
                                "delta": {"role": "assistant", "content": "hello"},
                                "finish_reason": None,
                            }
                        ],
                    }
                ),
                _sse(
                    {
                        "id": "chat-1",
                        "object": "chat.completion.chunk",
                        "created": 1,
                        "model": "test/model",
                        "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
                    }
                ),
                _sse(
                    {
                        "id": "chat-1",
                        "object": "chat.completion.chunk",
                        "created": 1,
                        "model": "test/model",
                        "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
                        "usage": {
                            "prompt_tokens": 9,
                            "completion_tokens": 3,
                            "total_tokens": 12,
                            "cost": 0.0001,
                        },
                    }
                ),
                _sse("[DONE]"),
            )
        )
    if name == "messages":
        return b"".join(
            (
                _sse(
                    {
                        "type": "message_start",
                        "message": {
                            "id": "msg-1",
                            "type": "message",
                            "role": "assistant",
                            "model": "test/model",
                            "content": [],
                            "stop_reason": None,
                            "stop_sequence": None,
                            "usage": {"input_tokens": 9, "output_tokens": 1},
                        },
                    },
                    "message_start",
                ),
                _sse(
                    {
                        "type": "content_block_delta",
                        "index": 0,
                        "delta": {"type": "text_delta", "text": "hello"},
                    },
                    "content_block_delta",
                ),
                _sse(
                    {
                        "type": "message_delta",
                        "delta": {"stop_reason": "end_turn", "stop_sequence": None},
                        "usage": {"output_tokens": 3, "cost": 0.0001},
                    },
                    "message_delta",
                ),
                _sse({"type": "message_stop"}, "message_stop"),
            )
        )
    return _sse(
        {
            "type": "response.completed",
            "response": {
                "id": "resp-1",
                "object": "response",
                "created_at": 1,
                "model": "test/model",
                "status": "completed",
                "output": [],
                "usage": {
                    "input_tokens": 9,
                    "output_tokens": 3,
                    "total_tokens": 12,
                    "cost": 0.0001,
                },
            },
        },
        "response.completed",
    )


class FakeProvider:
    def __init__(self, *, refuse_first: bool = False) -> None:
        self.refuse_first = refuse_first
        self.calls = 0

    async def open(
        self, fmt: Format, body: bytes, *, stream: bool, sent: asyncio.Event | None = None
    ) -> Upstream:
        self.calls += 1
        if self.refuse_first and self.calls == 1:
            raise ProviderRefused(429)
        if sent is not None:
            sent.set()
        content = stream_reply(fmt.name) if stream else whole_reply(fmt.name)
        return Upstream(httpx.Response(200, content=content), "gen-fake")


class NoRest:
    def rest(self, model: str, *, not_private: bool = False, **_: Any) -> None:
        return None


def _live_request() -> Request:
    async def receive() -> dict[str, Any]:
        await asyncio.Event().wait()
        return {"type": "http.disconnect"}

    scope: dict[str, Any] = {
        "type": "http",
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": "/",
        "raw_path": b"/",
        "query_string": b"",
        "headers": [],
        "client": ("127.0.0.1", 0),
        "server": ("127.0.0.1", 0),
    }
    return Request(cast(Scope, scope), receive)


def _plan(
    connection_id: uuid.UUID,
    provider: str,
    reason: str,
    paid_by: str,
    *,
    fallback: bool = False,
) -> Plan:
    return Plan(
        model="test/model",
        effort=None,
        payload=b"{}",
        held_nanos=10_000_000,
        decision={"data_collection": "allow", "reason": "named_by_caller"},
        session=None,
        connection_id=connection_id,
        connection_provider=provider,
        connection_reason=reason,
        connection_paid_by=paid_by,
        connection_fallback=fallback,
    )


async def test_plan_attribution_flows_to_receipt_and_usage_in_all_formats(
    pool: db.Database,
) -> None:
    workspace = await make_workspace(pool)
    ledger = Ledger(pool, 60)
    choices = (
        ("named_connection", "plan", False),
        ("same_conversation", "plan", False),
        ("plan_renews_soonest", "plan", False),
        ("cheapest_paid_by_use", "use", False),
        ("plan_exhausted", "use", True),
        ("backup", "use", True),
    )
    index = 0
    for fmt in FORMATS:
        for stream in (False, True):
            reason, paid_by, fallback = choices[index]
            index += 1
            provider = "opencode-go" if paid_by == "plan" else "openrouter"
            connection_id = uuid.uuid4()
            plan = _plan(connection_id, provider, reason, paid_by, fallback=fallback)
            hold = Hold(uuid.uuid4(), uuid.uuid4())
            claimed = await ledger.reserve(
                workspace,
                plan.model,
                plan.held_nanos,
                uuid.uuid4().bytes,
                None,
                fmt.name,
                "auto",
                plan.decision,
                None,
                hold=hold,
                attribution=plan.attribution,
            )
            assert claimed is hold
            tasks: list[asyncio.Task[Any]] = []

            def spawn[T](
                work: Coroutine[Any, Any, T], bucket: list[asyncio.Task[Any]] = tasks
            ) -> asyncio.Task[T]:
                task = asyncio.create_task(work)
                bucket.append(task)
                return task

            calls = Calls(
                ledger,
                cast(OpenRouter, FakeProvider()),
                NoRest(),
                10.0,
                spawn,
            )
            call = Call(fmt=fmt, hold=hold, plan=plan, backups=(), keep_reply=True)
            if stream:
                request = _live_request()
                response = await calls.stream(call, request)
                sent: list[dict[str, Any]] = []

                async def send(message: Any, bucket: list[dict[str, Any]] = sent) -> None:
                    bucket.append(message)

                await response(request.scope, request.receive, send)
                assert any(
                    message.get("type") == "http.response.body" and message.get("body")
                    for message in sent
                )
            else:
                reply = await calls.whole(call)
                assert reply.status_code == 200
            await asyncio.gather(*tasks)

            found = await ledger.receipt(workspace, hold.request_id)
            assert found is not None
            shown = show_receipt(found)
            assert shown["state"] == "succeeded"
            (attempt,) = shown["attempts"]
            assert shown["cost"] == attempt["cost"] == "0.000100000"
            assert attempt["connection"] == {
                "id": str(connection_id),
                "provider": provider,
                "reason": reason,
                "paid_by": paid_by,
                "fallback": fallback,
            }
            assert attempt["why"] is not None
            assert attempt["connection_explanation"] == attempt["why"]
            if fallback:
                assert attempt["fallback_why"] is not None
            else:
                assert attempt["fallback_why"] is None

            usage = await read_usage(pool, workspace, "month", "connection")
            group = next(g for g in usage["groups"] if g["id"] == str(connection_id))
            assert group["provider"] == provider
            assert group["connection"]["id"] == str(connection_id)
            assert group["why"] == attempt["why"]
            assert group["fallback_requests"] == (1 if fallback else 0)
            assert group["fallback_cost"] == ("0.000100000" if fallback else "0.000000000")
            if fallback:
                assert group["fallback_why"] is not None


async def test_plan_to_paid_fallback_through_calls_reaches_receipt_and_usage(
    pool: db.Database,
) -> None:
    workspace = await make_workspace(pool)
    ledger = Ledger(pool, 60)
    plan_connection, paid_connection = uuid.uuid4(), uuid.uuid4()
    initial = _plan(plan_connection, "opencode-go", "plan_renews_soonest", "plan")
    paid = _plan(paid_connection, "openrouter", "plan_exhausted", "use")
    hold = Hold(uuid.uuid4(), uuid.uuid4())
    claimed = await ledger.reserve(
        workspace,
        initial.model,
        initial.held_nanos,
        uuid.uuid4().bytes,
        None,
        "chat",
        "auto",
        initial.decision,
        None,
        hold=hold,
        attribution=initial.attribution,
    )
    assert claimed is hold
    tasks: list[asyncio.Task[Any]] = []

    def spawn[T](work: Coroutine[Any, Any, T]) -> asyncio.Task[T]:
        task = asyncio.create_task(work)
        tasks.append(task)
        return task

    calls = Calls(
        ledger,
        cast(OpenRouter, FakeProvider(refuse_first=True)),
        NoRest(),
        10.0,
        spawn,
    )
    call = Call(
        fmt=FORMATS[0],
        hold=hold,
        plan=initial,
        backups=(lambda: paid,),
        keep_reply=True,
    )
    reply = await calls.whole(call)
    assert reply.status_code == 200
    await asyncio.gather(*tasks)

    found = await ledger.receipt(workspace, hold.request_id)
    assert found is not None
    shown = show_receipt(found)
    attempts = shown["attempts"]
    assert len(attempts) == 2
    released, settled = attempts
    assert released["state"] == "released"
    assert released["connection"] == {
        "id": str(plan_connection),
        "provider": "opencode-go",
        "reason": "plan_renews_soonest",
        "paid_by": "plan",
        "fallback": False,
    }
    assert settled["state"] == "settled"
    assert settled["connection"] == {
        "id": str(paid_connection),
        "provider": "openrouter",
        "reason": "plan_exhausted",
        "paid_by": "use",
        "fallback": True,
    }
    assert "plan ran out" in settled["fallback_why"].lower()
    assert shown["cost"] == "0.000100000"

    usage = await read_usage(pool, workspace, "month", "connection")
    assert usage["total"]["requests"] == 1
    assert usage["total"]["fallback_requests"] == 1
    assert usage["total"]["fallback_cost"] == "0.000100000"
    (group,) = usage["groups"]
    assert group["id"] == str(paid_connection)
    assert group["fallback"] is True
    assert "plan ran out" in group["fallback_why"].lower()


async def test_leaving_clears_connection_creator_and_erases_connections(
    pool: db.Database, gateway: Gateway, signed_in: SignIn
) -> None:
    email = address("owner")
    workspace = await new_workspace(gateway, email)
    owner, owner_id = await signed_in(email)
    helper_email = address("helper")
    invite = await owner.post(
        f"/v1/workspaces/{workspace}/invitations",
        json={"email": helper_email, "role": "owner"},
    )
    assert invite.status_code == 201
    helper, _ = await signed_in(helper_email)
    connection_id = uuid.uuid4()
    await pool.execute(
        "INSERT INTO core.connections"
        " (id, workspace_id, provider, label, credential, ending, created_by)"
        " VALUES ($1, $2, 'openrouter', 'Paid account', $3, '1234', $4)",
        connection_id,
        workspace,
        "encrypted-secret",
        owner_id,
    )

    gone = await owner.post("/auth/delete-account", json={"typed": email})
    assert gone.status_code == 204, gone.text
    kept = await pool.fetchrow(
        "SELECT created_by FROM core.connections WHERE id = $1", connection_id
    )
    assert kept is not None and kept["created_by"] is None

    deleted = await helper.post(f"/v1/workspaces/{workspace}/delete", json={"typed": "Acme"})
    assert deleted.status_code == 204, deleted.text
    await pool.execute(
        "UPDATE core.workspaces SET deleted_at = now() - interval '1 hour' WHERE id = $1",
        workspace,
    )
    await erase_deleted(pool)
    assert (
        await pool.fetchrow("SELECT 1 FROM core.connections WHERE id = $1", connection_id) is None
    )
    assert await pool.fetchrow("SELECT 1 FROM core.workspaces WHERE id = $1", workspace) is None
