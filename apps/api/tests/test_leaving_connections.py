"""Deleting workspaces and accounts that have provider connections and plan usage."""

import uuid
from datetime import UTC, datetime
from decimal import Decimal

from heimdall_api import db
from heimdall_api.connections import ConnectionStore, _cipher
from heimdall_api.leaving import erase_deleted
from heimdall_api.plan_usage import PlanSnapshot, PlanUsageStore, PlanWindow

from .conftest import Database, Gateway
from .test_step4 import (
    SignIn,
    address,
    browser,  # noqa: F401 - pytest fixture
    call,
    gateway,  # noqa: F401 - pytest fixture
    new_key,
    new_workspace,
    signed_in,  # noqa: F401 - pytest fixture
)
from .test_usage_and_leaving import join

__all__ = ["browser", "gateway", "signed_in"]

SEED = "leaving-connections-secret-0001"
API_KEY = "sk-leaving-test-provider-key-123456"


async def connect_workspace(
    pool: db.Database, workspace: str, created_by: uuid.UUID
) -> tuple[uuid.UUID, str]:
    store = ConnectionStore(pool, SEED)
    connection = await store.create(
        workspace,
        "openai",
        "Leaving test",
        API_KEY,
        created_by,
        auto_switch=False,
    )
    record = await pool.fetchrow(
        "SELECT credential FROM core.connections WHERE id = $1", connection.id
    )
    assert record is not None
    credential = str(record["credential"])
    assert credential != API_KEY and API_KEY not in credential
    assert _cipher(SEED).decrypt(credential.encode("ascii")).decode("utf-8") == API_KEY
    usage = PlanUsageStore(pool)
    await usage.record(
        PlanSnapshot(
            connection_id=connection.id,
            provider="openai",
            windows=(
                PlanWindow(
                    name="credits",
                    used=Decimal("2"),
                    remaining=Decimal("8"),
                    limit=Decimal("10"),
                    unit="usd",
                ),
            ),
            observed_at=datetime.now(UTC),
            plan="credits",
            source="test",
        )
    )
    return connection.id, credential


async def add_task_and_attribute_attempt(
    pool: db.Database,
    workspace: str,
    connection_id: uuid.UUID,
    key_id: str,
) -> uuid.UUID:
    task_id = uuid.uuid4()
    await pool.execute(
        "INSERT INTO core.tasks"
        " (id, workspace_id, conversation, number, kind, started_as, sure, messages)"
        " VALUES ($1, $2, $3, 1, 'code', 'first', 0.9, 1)",
        task_id,
        workspace,
        uuid.uuid4(),
    )
    await pool.execute(
        "UPDATE core.requests SET task_id = $2 WHERE workspace_id = $1", workspace, task_id
    )
    await pool.execute(
        "INSERT INTO core.sessions (workspace_id, key, model, effort, task, task_id)"
        " VALUES ($1, $2, 'test/model', 'medium', 'code', $3)",
        workspace,
        uuid.uuid4().bytes,
        task_id,
    )
    await pool.execute(
        "INSERT INTO core.session_connections"
        " (workspace_id, key, connection_id, written_by_request, revision)"
        " VALUES ($1, $2, $3, $4, 1)",
        workspace,
        uuid.uuid4().bytes,
        connection_id,
        uuid.uuid4(),
    )
    updated = await pool.execute(
        "UPDATE core.attempts SET connection_id = $2, connection_provider = 'openai',"
        " connection_reason = 'only', connection_paid_by = 'use', connection_fallback = false"
        " WHERE workspace_id = $1 AND api_key_id = $3",
        workspace,
        connection_id,
        uuid.UUID(key_id),
    )
    assert updated == "UPDATE 1"
    return task_id


async def test_deleting_a_workspace_erases_connections_plan_usage_and_history(
    gateway: Gateway, signed_in: SignIn, database: Database
) -> None:
    email = address("owner")
    workspace = await new_workspace(gateway, email)
    owner, owner_id = await signed_in(email)
    key = await new_key(owner, workspace)
    assert (await call(gateway, key["key"])).status_code == 200

    pool = await db.connect(database.url)
    try:
        connection_id, credential = await connect_workspace(pool, workspace, uuid.UUID(owner_id))
        task_id = await add_task_and_attribute_attempt(pool, workspace, connection_id, key["id"])
        assert (
            await pool.fetchval(
                "SELECT count(*) FROM core.plan_usage WHERE connection_id = $1", connection_id
            )
            == 1
        )
        assert await pool.fetchval(
            "SELECT count(*) FROM core.connections WHERE id = $1", connection_id
        )
        assert await pool.fetchval("SELECT count(*) FROM core.tasks WHERE id = $1", task_id)
        for table in ("sessions", "session_connections", "requests", "attempts"):
            assert await pool.fetchval(
                f"SELECT count(*) FROM core.{table} WHERE workspace_id = $1",  # noqa: S608
                workspace,
            ), table

        deleted = await owner.post(f"/v1/workspaces/{workspace}/delete", json={"typed": "Acme"})
        assert deleted.status_code == 204
        await pool.execute(
            "UPDATE core.workspaces SET deleted_at = now() - interval '1 hour' WHERE id = $1",
            workspace,
        )
        await pool.execute(
            "UPDATE core.attempts SET state = 'settled' WHERE workspace_id = $1", workspace
        )
        await erase_deleted(pool)

        assert not await pool.fetch("SELECT 1 FROM core.workspaces WHERE id = $1", workspace)
        assert not await pool.fetch("SELECT 1 FROM core.connections WHERE id = $1", connection_id)
        assert not await pool.fetch("SELECT 1 FROM core.tasks WHERE id = $1", task_id)
        for table in ("sessions", "session_connections", "requests", "attempts"):
            rows = await pool.fetch(
                f"SELECT 1 FROM core.{table} WHERE workspace_id = $1",  # noqa: S608
                workspace,
            )
            assert not rows, table
        assert not await pool.fetch(
            "SELECT 1 FROM core.plan_usage WHERE connection_id = $1", connection_id
        )
        assert not await pool.fetch(
            "SELECT 1 FROM core.connections WHERE credential = $1", credential
        )
        assert not await pool.fetch(
            "SELECT 1 FROM core.plan_usage p LEFT JOIN core.connections c"
            " ON c.id = p.connection_id WHERE c.id IS NULL"
        )
    finally:
        await pool.close()


async def test_deleting_a_connection_creator_keeps_the_connection_for_the_workspace(
    gateway: Gateway, signed_in: SignIn, database: Database
) -> None:
    email = address("owner")
    workspace = await new_workspace(gateway, email)
    owner, owner_id = await signed_in(email)
    other, other_id = await join(owner, workspace, signed_in, "admin")
    key = await new_key(owner, workspace)
    assert (await call(gateway, key["key"])).status_code == 200

    pool = await db.connect(database.url)
    try:
        connection_id, credential = await connect_workspace(pool, workspace, uuid.UUID(owner_id))
        await add_task_and_attribute_attempt(pool, workspace, connection_id, key["id"])

        promoted = await owner.patch(
            f"/v1/workspaces/{workspace}/members/{other_id}", json={"role": "owner"}
        )
        assert promoted.status_code == 204
        left = await owner.post("/auth/delete-account", json={"typed": email})
        assert left.status_code == 204

        assert not await pool.fetch("SELECT 1 FROM core.accounts WHERE id = $1", owner_id)
        connection = await pool.fetchrow(
            "SELECT created_by, credential FROM core.connections WHERE id = $1",
            connection_id,
        )
        assert connection is not None
        assert connection["created_by"] is None
        assert connection["credential"] == credential
        assert (
            await pool.fetchval(
                "SELECT count(*) FROM core.plan_usage WHERE connection_id = $1", connection_id
            )
            == 1
        )
        assert (
            await pool.fetchval(
                "SELECT count(*) FROM core.attempts WHERE workspace_id = $1 AND connection_id = $2",
                workspace,
                connection_id,
            )
            == 1
        )

        assert (await owner.get("/auth/me")).status_code == 401
        assert (await owner.get(f"/v1/workspaces/{workspace}")).status_code == 401
        assert (await call(gateway, key["key"])).status_code == 401
        assert (await other.get(f"/v1/workspaces/{workspace}")).status_code == 200
        members = (await other.get(f"/v1/workspaces/{workspace}/members")).json()["members"]
        assert [member["id"] for member in members] == [other_id]
    finally:
        await pool.close()
