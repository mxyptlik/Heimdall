"""Connection attribution on receipts and usage, including plan-to-paid fallback."""

import asyncio
import json
import uuid
from collections.abc import AsyncIterator, Coroutine
from dataclasses import replace
from typing import Any, cast

import pytest

from heimdall_api import db
from heimdall_api.calls import Call, Calls, Plan
from heimdall_api.formats import FORMATS
from heimdall_api.ledger import Attribution, Hold, Ledger
from heimdall_api.provider import OpenRouter, ProviderRefused
from heimdall_api.receipts import explain_connection, show_receipt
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
    model: str = "test/model",
    api: str = "chat",
    requested_model: str = "auto",
    cost_nanos: int | None = 100_000_000,
    held_nanos: int = 200_000_000,
    api_key_id: uuid.UUID | None = None,
    connection_id: uuid.UUID | None = None,
    provider: str | None = None,
    reason: str | None = None,
    paid_by: str | None = None,
    fallback: bool = False,
) -> tuple[uuid.UUID, uuid.UUID]:
    request_id, attempt_id = uuid.uuid4(), uuid.uuid4()
    await pool.execute(
        "INSERT INTO core.requests"
        " (id, workspace_id, body_hash, requested_model, state, api, decision, api_key_id)"
        " VALUES ($1, $2, $3, $4, 'succeeded', $5, $6::jsonb, $7)",
        request_id,
        workspace,
        b"body-hash",
        requested_model,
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
        " VALUES ($1, $2, $3, $4, 'settled', $5, $6, $4, 10, 5, now(), now(), $7,"
        "  $8, $9, $10, $11, $12)",
        attempt_id,
        request_id,
        workspace,
        model,
        held_nanos,
        cost_nanos,
        api_key_id,
        connection_id,
        provider,
        reason,
        paid_by,
        fallback,
    )
    return request_id, attempt_id


def _spawn[T](work: Coroutine[Any, Any, T]) -> asyncio.Task[T]:
    return asyncio.create_task(work)


class NoRest:
    def rest(self, model: str, *, not_private: bool = False, **_: Any) -> None:
        return None


async def test_attempt_connection_columns_survive_connection_deletion(
    pool: db.Database,
) -> None:
    columns = await pool.fetch(
        "SELECT column_name, data_type, is_nullable, column_default"
        " FROM information_schema.columns"
        " WHERE table_schema = 'core' AND table_name = 'attempts'"
        " AND column_name LIKE 'connection_%' ORDER BY column_name"
    )
    assert {
        r["column_name"]: (r["data_type"], r["is_nullable"], r["column_default"]) for r in columns
    } == {
        "connection_fallback": ("boolean", "NO", "false"),
        "connection_id": ("uuid", "YES", None),
        "connection_paid_by": ("text", "YES", None),
        "connection_provider": ("text", "YES", None),
        "connection_reason": ("text", "YES", None),
    }

    workspace = await make_workspace(pool)
    connection_id = uuid.uuid4()
    secret = "secret-provider-key-for-migration-test"
    await pool.execute(
        "INSERT INTO core.connections"
        " (id, workspace_id, provider, label, credential, ending)"
        " VALUES ($1, $2, 'openrouter', 'Paid', $3, 'test')",
        connection_id,
        workspace,
        secret,
    )
    _, attempt_id = await add_attempt(
        pool,
        workspace,
        connection_id=connection_id,
        provider="openrouter",
        reason="cheapest",
        paid_by="use",
    )
    await pool.execute("DELETE FROM core.connections WHERE id = $1", connection_id)
    row = await pool.fetchrow("SELECT * FROM core.attempts WHERE id = $1", attempt_id)
    assert row is not None
    assert (
        row["connection_id"],
        row["connection_provider"],
        row["connection_reason"],
        row["connection_paid_by"],
        row["connection_fallback"],
    ) == (connection_id, "openrouter", "cheapest", "use", False)

    _, legacy_id = await add_attempt(pool, workspace)
    legacy = await pool.fetchrow("SELECT * FROM core.attempts WHERE id = $1", legacy_id)
    assert legacy is not None
    assert (
        legacy["connection_id"],
        legacy["connection_provider"],
        legacy["connection_reason"],
        legacy["connection_paid_by"],
        legacy["connection_fallback"],
    ) == (None, None, None, None, False)


async def test_ledger_reserve_and_replace_record_connection_attribution(
    pool: db.Database,
) -> None:
    workspace = await make_workspace(pool)
    ledger = Ledger(pool, 60)
    plan_connection, paid_connection = uuid.uuid4(), uuid.uuid4()

    hold = Hold(uuid.uuid4(), uuid.uuid4())
    attribution = Attribution(plan_connection, "opencode-go", "plan", "plan")
    claimed = await ledger.reserve(
        workspace,
        "test/model",
        10_000_000,
        b"first",
        None,
        "chat",
        "auto",
        {},
        None,
        hold=hold,
        attribution=attribution,
    )
    assert claimed is hold
    first = await pool.fetchrow("SELECT * FROM core.attempts WHERE id = $1", hold.attempt_id)
    assert first is not None
    assert (
        first["connection_id"],
        first["connection_provider"],
        first["connection_reason"],
        first["connection_paid_by"],
        first["connection_fallback"],
    ) == (plan_connection, "opencode-go", "plan", "plan", False)

    legacy = Hold(uuid.uuid4(), uuid.uuid4())
    await ledger.reserve(
        workspace, "test/model", 10_000_000, b"legacy", None, "chat", "auto", {}, None, hold=legacy
    )
    legacy_row = await pool.fetchrow("SELECT * FROM core.attempts WHERE id = $1", legacy.attempt_id)
    assert legacy_row is not None
    assert (
        legacy_row["connection_id"],
        legacy_row["connection_provider"],
        legacy_row["connection_reason"],
        legacy_row["connection_paid_by"],
        legacy_row["connection_fallback"],
    ) == (None, None, None, None, False)

    fresh = replace(hold, attempt_id=uuid.uuid4())
    await ledger.replace(
        hold,
        "test/paid",
        20_000_000,
        {"model": "test/paid"},
        None,
        fresh=fresh,
        attribution=Attribution(paid_connection, "openrouter", "plan_exhausted", "use", True),
    )
    released = await pool.fetchrow("SELECT * FROM core.attempts WHERE id = $1", hold.attempt_id)
    replacement = await pool.fetchrow("SELECT * FROM core.attempts WHERE id = $1", fresh.attempt_id)
    assert released is not None and replacement is not None
    assert released["state"] == "released"
    assert (released["connection_id"], released["connection_provider"]) == (
        plan_connection,
        "opencode-go",
    )
    assert replacement["state"] == "held"
    assert (
        replacement["connection_id"],
        replacement["connection_provider"],
        replacement["connection_reason"],
        replacement["connection_paid_by"],
        replacement["connection_fallback"],
    ) == (paid_connection, "openrouter", "plan_exhausted", "use", True)


async def test_receipt_explains_connection_and_plan_exhausted_fallback(
    pool: db.Database,
) -> None:
    workspace = await make_workspace(pool)
    ledger = Ledger(pool, 60)
    for reason, word in (
        ("sticky", "conversation"),
        ("plan", "plan"),
        ("cheapest", "cheapest"),
        ("named", "named"),
    ):
        connection_id = uuid.uuid4()
        request_id, _ = await add_attempt(
            pool,
            workspace,
            connection_id=connection_id,
            provider="opencode-go",
            reason=reason,
            paid_by="plan",
        )
        found = await ledger.receipt(workspace, request_id)
        assert found is not None
        (attempt,) = show_receipt(found)["attempts"]
        assert attempt["connection"] == {
            "id": str(connection_id),
            "provider": "opencode-go",
            "reason": reason,
            "paid_by": "plan",
            "fallback": False,
        }
        assert attempt["connection_id"] == str(connection_id)
        assert attempt["connection_provider"] == "opencode-go"
        assert attempt["connection_fallback"] is False
        assert word in attempt["why"].lower()
        assert attempt["connection_explanation"] == attempt["why"]
        assert attempt["fallback_why"] is None

    paid_connection = uuid.uuid4()
    fallback_request, _ = await add_attempt(
        pool,
        workspace,
        connection_id=paid_connection,
        provider="openrouter",
        reason="plan_exhausted",
        paid_by="use",
        fallback=True,
    )
    found = await ledger.receipt(workspace, fallback_request)
    assert found is not None
    (attempt,) = show_receipt(found)["attempts"]
    assert attempt["connection"] == {
        "id": str(paid_connection),
        "provider": "openrouter",
        "reason": "plan_exhausted",
        "paid_by": "use",
        "fallback": True,
    }
    assert attempt["connection_fallback"] is True
    assert "plan ran out" in attempt["why"].lower()
    assert "plan ran out" in attempt["fallback_why"].lower()
    assert "paid" in attempt["fallback_why"].lower()

    legacy_request, _ = await add_attempt(pool, workspace)
    found = await ledger.receipt(workspace, legacy_request)
    assert found is not None
    (attempt,) = show_receipt(found)["attempts"]
    assert attempt["connection"] is None
    assert attempt["connection_id"] is None
    assert attempt["connection_provider"] is None
    assert attempt["connection_reason"] is None
    assert attempt["connection_paid_by"] is None
    assert attempt["connection_fallback"] is False
    assert attempt["why"] is None and attempt["fallback_why"] is None


async def test_usage_groups_and_filters_by_connection(pool: db.Database) -> None:
    workspace = await make_workspace(pool)
    key_id = uuid.uuid4()
    await pool.execute(
        "INSERT INTO core.api_keys (id, workspace_id, name, digest, ending)"
        " VALUES ($1, $2, 'app', $3, '1234')",
        key_id,
        workspace,
        uuid.uuid4().bytes,
    )
    plan_connection, paid_connection = uuid.uuid4(), uuid.uuid4()
    for connection_id, provider, reason, paid_by, fallback, cost in (
        (plan_connection, "opencode-go", "sticky", "plan", False, 100_000_000),
        (plan_connection, "opencode-go", "plan", "plan", False, 200_000_000),
        (paid_connection, "openrouter", "plan_exhausted", "use", True, 300_000_000),
    ):
        await add_attempt(
            pool,
            workspace,
            model="test/model",
            cost_nanos=cost,
            api_key_id=key_id,
            connection_id=connection_id,
            provider=provider,
            reason=reason,
            paid_by=paid_by,
            fallback=fallback,
        )
    await add_attempt(pool, workspace, model="test/legacy", cost_nanos=400_000_000)

    found = await read_usage(pool, workspace, "month", "connection")
    assert found["by"] == "connection"
    assert found["total"]["requests"] == 4
    assert found["total"]["cost"] == "1.000000000"
    assert found["total"]["fallback_requests"] == 1
    assert found["total"]["fallback_cost"] == "0.300000000"
    assert found["steps"][-1]["fallback_requests"] == 1
    assert found["steps"][-1]["fallback_cost"] == "0.300000000"

    groups = {g["id"]: g for g in found["groups"]}
    assert set(groups) == {None, str(plan_connection), str(paid_connection)}
    plan_group = groups[str(plan_connection)]
    assert (plan_group["name"], plan_group["provider"], plan_group["paid_by"]) == (
        "opencode-go",
        "opencode-go",
        "plan",
    )
    assert (plan_group["requests"], plan_group["cost"]) == (2, "0.300000000")
    assert plan_group["fallback_requests"] == 0
    assert plan_group["connection"]["fallback"] is False

    paid_group = groups[str(paid_connection)]
    assert (paid_group["name"], paid_group["provider"], paid_group["paid_by"]) == (
        "openrouter",
        "openrouter",
        "use",
    )
    assert (paid_group["requests"], paid_group["cost"]) == (1, "0.300000000")
    assert (paid_group["fallback_requests"], paid_group["fallback_cost"]) == (
        1,
        "0.300000000",
    )
    assert paid_group["connection"]["fallback"] is True

    legacy_group = groups[None]
    assert legacy_group["requests"] == 1
    assert legacy_group["provider"] is None
    assert legacy_group["connection"]["id"] is None

    filtered = await read_usage(pool, workspace, "month", "connection", key=key_id)
    assert (filtered["total"]["requests"], filtered["total"]["cost"]) == (
        3,
        "0.600000000",
    )
    assert filtered["total"]["fallback_requests"] == 1
    for by in ("model", "key", "person", "task"):
        other = await read_usage(pool, workspace, "month", by)
        assert other["total"]["requests"] == 4
        assert other["total"]["fallback_requests"] == 1


async def test_usage_by_connection_orders_equal_groups_with_legacy_last(
    pool: db.Database,
) -> None:
    workspace = await make_workspace(pool)
    connection_id = uuid.uuid4()
    await add_attempt(pool, workspace, cost_nanos=250_000_000)
    await add_attempt(
        pool,
        workspace,
        cost_nanos=250_000_000,
        connection_id=connection_id,
        provider="opencode-go",
        reason="plan",
        paid_by="plan",
    )

    found = await read_usage(pool, workspace, "month", "connection")
    assert [g["id"] for g in found["groups"]] == [str(connection_id), None]
    assert found["total"]["requests"] == 2


async def test_calls_fallback_marks_plan_to_paid_connection(pool: db.Database) -> None:
    workspace = await make_workspace(pool)
    ledger = Ledger(pool, 60)
    plan_connection, paid_connection = uuid.uuid4(), uuid.uuid4()
    initial = Plan(
        model="test/plan-model",
        effort=None,
        payload=b"{}",
        held_nanos=10_000_000,
        decision={"data_collection": "allow", "reason": "named_by_caller"},
        session=None,
        connection_id=plan_connection,
        connection_provider="opencode-go",
        connection_reason="plan",
        connection_paid_by="plan",
    )
    hold = Hold(uuid.uuid4(), uuid.uuid4())
    await ledger.reserve(
        workspace,
        initial.model,
        initial.held_nanos,
        b"fallback",
        None,
        "chat",
        "auto",
        initial.decision,
        None,
        hold=hold,
        attribution=initial.attribution,
    )
    paid = replace(
        initial,
        model="test/paid-model",
        decision={**initial.decision, "reason": "backup"},
        connection_id=paid_connection,
        connection_provider="openrouter",
        connection_reason="plan_exhausted",
        connection_paid_by="use",
    )
    call = Call(
        fmt=FORMATS[0],
        hold=hold,
        plan=initial,
        backups=(lambda: paid,),
        keep_reply=True,
    )
    calls = Calls(ledger, cast(OpenRouter, None), NoRest(), 10.0, _spawn)
    moved = await calls._fall_back(call, ProviderRefused(429))
    assert moved is not None
    assert moved.plan.model == "test/paid-model"
    assert moved.plan.connection_fallback is True

    old = await pool.fetchrow("SELECT * FROM core.attempts WHERE id = $1", hold.attempt_id)
    new = await pool.fetchrow("SELECT * FROM core.attempts WHERE id = $1", moved.hold.attempt_id)
    assert old is not None and new is not None
    assert old["state"] == "released"
    assert (
        old["connection_id"],
        old["connection_provider"],
        old["connection_reason"],
        old["connection_paid_by"],
        old["connection_fallback"],
    ) == (plan_connection, "opencode-go", "plan", "plan", False)
    assert new["state"] == "held"
    assert (
        new["connection_id"],
        new["connection_provider"],
        new["connection_reason"],
        new["connection_paid_by"],
        new["connection_fallback"],
    ) == (paid_connection, "openrouter", "plan_exhausted", "use", True)
    await ledger.release(moved.hold, "CANCELLED")


async def test_routes_show_connection_without_leaking_keys(
    pool: db.Database,
    gateway: Gateway,
    signed_in: SignIn,
) -> None:
    email = address("owner")
    workspace = await new_workspace(gateway, email)
    owner, _ = await signed_in(email)
    key = await new_key(owner, workspace)
    secret = "secret-provider-credential-000011112222"
    connection_id = uuid.uuid4()
    await pool.execute(
        "INSERT INTO core.connections"
        " (id, workspace_id, provider, label, credential, ending)"
        " VALUES ($1, $2, 'anthropic', 'Claude plan', $3, '2222')",
        connection_id,
        workspace,
        secret,
    )
    api_key_id = uuid.UUID(str(key["id"]))
    plan_request, _ = await add_attempt(
        pool,
        workspace,
        cost_nanos=100_000_000,
        api_key_id=api_key_id,
        connection_id=connection_id,
        provider="anthropic",
        reason="plan",
        paid_by="plan",
    )
    paid_connection = uuid.uuid4()
    paid_request, _ = await add_attempt(
        pool,
        workspace,
        cost_nanos=250_000_000,
        api_key_id=api_key_id,
        connection_id=paid_connection,
        provider="openrouter",
        reason="plan_exhausted",
        paid_by="use",
        fallback=True,
    )

    reply = await owner.get(f"/v1/workspaces/{workspace}/usage", params={"by": "connection"})
    assert reply.status_code == 200, reply.text
    found = reply.json()
    assert found["by"] == "connection"
    assert (found["total"]["requests"], found["total"]["fallback_requests"]) == (2, 1)
    assert found["total"]["fallback_cost"] == "0.250000000"
    groups = {g["id"]: g for g in found["groups"]}
    assert groups[str(connection_id)]["name"] == "Claude plan"
    assert groups[str(connection_id)]["provider"] == "anthropic"
    assert groups[str(paid_connection)]["provider"] == "openrouter"
    assert groups[str(paid_connection)]["fallback_requests"] == 1

    headers = {"Authorization": f"Bearer {key['key']}"}
    history = await gateway.client.get(
        "/v1/usage/history", params={"by": "connection"}, headers=headers
    )
    assert history.status_code == 200, history.text
    assert history.json()["total"]["fallback_requests"] == 1
    assert history.json()["total"]["fallback_cost"] == "0.250000000"

    receipt = await gateway.client.get(f"/v1/requests/{paid_request}", headers=headers)
    assert receipt.status_code == 200, receipt.text
    (attempt,) = receipt.json()["attempts"]
    assert attempt["connection"]["id"] == str(paid_connection)
    assert attempt["connection"]["fallback"] is True
    assert "plan ran out" in attempt["why"].lower()

    assert (await gateway.client.get(f"/v1/requests/{plan_request}", headers=headers)).json()[
        "attempts"
    ][0]["connection"]["provider"] == "anthropic"
    for response in (reply, history, receipt):
        assert secret not in response.text
        assert key["key"] not in response.text


async def test_a_flagged_switch_does_not_claim_the_plan_ran_out(pool: db.Database) -> None:
    workspace = await make_workspace(pool)
    request_id, _ = await add_attempt(
        pool,
        workspace,
        connection_id=uuid.uuid4(),
        provider="openrouter",
        reason="cheapest_paid_by_use",
        paid_by="use",
        fallback=True,
    )
    found = await Ledger(pool, 60).receipt(workspace, request_id)
    assert found is not None
    (attempt,) = show_receipt(found)["attempts"]
    assert "could not serve" in attempt["fallback_why"]
    assert "ran out" not in attempt["fallback_why"]


async def test_usage_gives_only_a_reason_true_for_the_whole_group(pool: db.Database) -> None:
    workspace = await make_workspace(pool)
    connection_id = uuid.uuid4()
    for reason in ("plan_exhausted", "cheapest_paid_by_use"):
        await add_attempt(
            pool,
            workspace,
            connection_id=connection_id,
            provider="openrouter",
            reason=reason,
            paid_by="use",
            fallback=True,
        )
    (group,) = (await read_usage(pool, workspace, "month", "connection"))["groups"]
    assert group["reason"] is None
    assert group["why"] == "Chose this connection because it is paid by use."
    assert "could not serve" in group["fallback_why"]
    assert "ran out" not in group["fallback_why"]


async def test_usage_names_the_last_connection_tried_for_a_refused_request(
    pool: db.Database,
) -> None:
    workspace = await make_workspace(pool)
    first, last = uuid.uuid4(), uuid.uuid4()
    request_id, attempt_id = await add_attempt(
        pool, workspace, connection_id=first, provider="opencode-go", cost_nanos=0
    )
    await pool.execute("UPDATE core.requests SET state = 'failed' WHERE id = $1", request_id)
    await pool.execute("UPDATE core.attempts SET state = 'released' WHERE id = $1", attempt_id)
    await pool.execute(
        "INSERT INTO core.attempts (id, request_id, workspace_id, model, state, held_nanos,"
        " cost_nanos, lease_expires_at, finished_at, connection_id, connection_provider,"
        " connection_fallback, created_at)"
        " SELECT $2, request_id, workspace_id, 'test/other', 'released', held_nanos, 0, now(),"
        " now(), $3, 'openrouter', true, created_at + interval '1 second'"
        " FROM core.attempts WHERE id = $1",
        attempt_id,
        uuid.uuid4(),
        last,
    )
    found = await read_usage(pool, workspace, "month", "connection")
    (group,) = found["groups"]
    assert group["id"] == str(last)
    assert (group["requests"], group["failed"], group["cost"]) == (1, 1, "0.000000000")
    assert found["total"]["fallback_requests"] == 0
    by_model = await read_usage(pool, workspace, "month", "model")
    assert [g["id"] for g in by_model["groups"]] == [None]
    assert by_model["total"] == found["total"]


@pytest.mark.parametrize(
    "reason", [None, "backup", "fallback", "plan_exhausted", "plan_ran_out", "cheapest_paid_by_use"]
)
@pytest.mark.parametrize("paid_by", ["plan", "use"])
def test_switch_sentences_hold_when_the_new_connection_also_refused(
    reason: str | None, paid_by: str
) -> None:
    why, fallback_why = explain_connection(reason, paid_by, True)
    assert fallback_why is not None and "tried" in fallback_why
    for said in (why, fallback_why):
        assert said is not None
        assert "was used" not in said and "was sent" not in said
