"""The connection-routing migrations apply freshly, and 0021 removes offers safely."""

import asyncio
import hashlib
import json
import uuid
from datetime import UTC, datetime
from pathlib import Path

import asyncpg
import pytest

from heimdall_api import db

from .conftest import new_database

MIGRATIONS = Path(__file__).parents[1] / "migrations"
REMOVE_OFFERS = MIGRATIONS / "0021_remove_embedding_rerank_offers.sql"
CONNECTION_MIGRATIONS = (
    "0016_connections.sql",
    "0017_plan_usage.sql",
    "0018_attempt_connection.sql",
    "0019_session_connection.sql",
    "0020_calculated_cost.sql",
    "0021_remove_embedding_rerank_offers.sql",
    "0022_routing_policy.sql",
    "0023_session_connections.sql",
    "0025_plan_usage_probe.sql",
    "0026_session_connection_ticket.sql",
    "0027_session_pin_ticket.sql",
    "0028_session_task_ticket.sql",
    "0029_connection_models_off.sql",
    "0030_plan_usage_ran_out.sql",
    "0032_plan_usage_ran_out_at.sql",
    "0034_plan_usage_ran_out_at_after_renewal.sql",
)


async def test_connection_migrations_0016_to_0021_apply_freshly_with_their_schema() -> None:
    async with new_database() as database:
        pool = await db.connect(database.url)
        try:
            await db.migrate(pool)
            applied = {row["name"] for row in await pool.fetch("SELECT name FROM core.migrations")}
            assert set(CONNECTION_MIGRATIONS) <= applied

            tables = {
                row["table_name"]
                for row in await pool.fetch(
                    "SELECT table_name FROM information_schema.tables WHERE table_schema = 'core'"
                )
            }
            assert {
                "connections",
                "plan_usage",
                "offers",
                "offer_changes",
                "session_connections",
            } <= tables

            columns = {
                (row["table_name"], row["column_name"])
                for row in await pool.fetch(
                    "SELECT table_name, column_name FROM information_schema.columns"
                    " WHERE table_schema = 'core'"
                    " AND table_name IN ("
                    "  'connections', 'plan_usage', 'attempts', 'sessions', 'session_connections')"
                )
            }
            expected = (
                ("connections", "credential"),
                ("connections", "auto_switch"),
                ("plan_usage", "renews_at"),
                ("plan_usage", "next_check_at"),
                ("plan_usage", "revision"),
                ("attempts", "connection_id"),
                ("attempts", "connection_provider"),
                ("attempts", "connection_reason"),
                ("attempts", "connection_paid_by"),
                ("attempts", "connection_fallback"),
                ("attempts", "cost_source"),
                ("sessions", "connection_id"),
                ("sessions", "written_by_request"),
                ("sessions", "written_ticket"),
                ("sessions", "revision"),
                ("sessions", "committed_model"),
                ("sessions", "committed_effort"),
                ("sessions", "committed_task"),
                ("sessions", "committed_task_id"),
                ("sessions", "committed_connection_id"),
                ("sessions", "committed_ticket"),
                ("session_connections", "connection_id"),
                ("session_connections", "written_by_request"),
                ("session_connections", "revision"),
                ("session_connections", "updated_at"),
                ("session_connections", "written_ticket"),
                ("session_connections", "committed_connection_id"),
                ("session_connections", "committed_ticket"),
            )
            assert set(expected) <= columns

            ticket_columns = {
                (row["table_name"], row["column_name"]): (
                    row["data_type"],
                    row["is_nullable"],
                    row["column_default"],
                )
                for row in await pool.fetch(
                    "SELECT table_name, column_name, data_type, is_nullable, column_default"
                    " FROM information_schema.columns"
                    " WHERE table_schema = 'core' AND column_name = 'written_ticket'"
                    " AND table_name IN ('sessions', 'session_connections')"
                )
            }
            assert set(ticket_columns) == {
                ("sessions", "written_ticket"),
                ("session_connections", "written_ticket"),
            }
            assert all(
                value[:2] == ("bigint", "NO") and value[2] == "0"
                for value in ticket_columns.values()
            )
            sequence = await pool.fetchval(
                "SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace"
                " WHERE n.nspname = 'core' AND c.relname = 'session_connection_ticket'"
                " AND c.relkind = 'S'"
            )
            assert sequence == 1

            constraint = await pool.fetchval(
                "SELECT pg_get_constraintdef(oid) FROM pg_constraint"
                " WHERE conname = 'attempts_cost_source_check'"
            )
            assert constraint is not None
            for source in ("response", "lookup", "calculated"):
                assert f"'{source}'" in constraint

            delete_rule = await pool.fetchval(
                "SELECT confdeltype FROM pg_constraint"
                " WHERE conname = 'session_connections_connection_id_fkey'"
            )
            assert delete_rule == b"n"  # ON DELETE SET NULL
        finally:
            await pool.close()


async def test_removing_embedding_and_rerank_offers_also_clears_their_change_log() -> None:
    async with new_database() as database:
        pool = await db.connect(database.url)
        try:
            await db.migrate(pool)
            stored = (
                ("openai", "chat-model", "chat"),
                ("openrouter", "cohere/rerank-4", "reranking"),
                ("openrouter", "text-embedding-3-small", "embedding"),
                ("opencode-zen", "embed-plural", "embeddings"),
                ("vercel", "rerank-short", "rerank"),
            )
            for connection, offer_id, kind in stored:
                await pool.execute(
                    "INSERT INTO core.offers"
                    " (connection, id, offer, content_hash, first_seen, last_seen)"
                    " VALUES ($1, $2, $3::jsonb, decode(repeat('00', 32), 'hex'), now(), now())",
                    connection,
                    offer_id,
                    json.dumps({"kind": kind}),
                )
                await pool.execute(
                    "INSERT INTO core.offer_changes (at, connection, offer_id, what, fields)"
                    " VALUES (now(), $1, $2, 'new', '{}'::jsonb)",
                    connection,
                    offer_id,
                )

            await pool.execute(REMOVE_OFFERS.read_text(encoding="utf-8"))

            offers = await pool.fetch("SELECT connection, id FROM core.offers ORDER BY id")
            assert [(row["connection"], row["id"]) for row in offers] == [("openai", "chat-model")]
            changes = await pool.fetch(
                "SELECT connection, offer_id FROM core.offer_changes ORDER BY offer_id"
            )
            assert [(row["connection"], row["offer_id"]) for row in changes] == [
                ("openai", "chat-model")
            ]
        finally:
            await pool.close()


async def _apply_through(pool: db.Database, last: str) -> None:
    async with pool.acquire() as conn:
        await conn.execute("CREATE SCHEMA IF NOT EXISTS core")
        await conn.execute(
            "CREATE TABLE IF NOT EXISTS core.migrations"
            " (name text PRIMARY KEY, sha256 text NOT NULL,"
            " applied_at timestamptz DEFAULT now())"
        )
        for file in sorted(MIGRATIONS.glob("*.sql")):
            if file.name > last:
                break
            sql = file.read_text(encoding="utf-8")
            await conn.execute(sql)
            await conn.execute(
                "INSERT INTO core.migrations (name, sha256) VALUES ($1, $2)",
                file.name,
                hashlib.sha256(sql.encode()).hexdigest(),
            )


async def _apply_between(pool: db.Database, after: str, through: str) -> None:
    """The migrations numbered above `after` and up to `through`, so later ones change nothing."""
    for file in sorted(MIGRATIONS.glob("*.sql")):
        if after < file.name[:4] <= through:
            await pool.execute(file.read_text(encoding="utf-8"))


async def test_0023_upgrades_a_seeded_0021_database_and_backfills_connections() -> None:
    async with new_database() as database:
        pool = await db.connect(database.url)
        try:
            await _apply_through(pool, "0021_remove_embedding_rerank_offers.sql")
            await pool.execute(
                "INSERT INTO core.workspaces (id, cap_nanos) VALUES ('ws-old', $1)", 10**9
            )
            connection_id = uuid.uuid4()
            await pool.execute(
                "INSERT INTO core.connections"
                " (id, workspace_id, provider, label, credential, ending)"
                " VALUES ($1, 'ws-old', 'openai', 'OpenAI', 'ciphertext', '0001')",
                connection_id,
            )
            connected_key, plain_key = b"c" * 32, b"p" * 32
            await pool.execute(
                "INSERT INTO core.sessions (workspace_id, key, model, connection_id)"
                " VALUES ('ws-old', $1, 'maker/model', $2)",
                connected_key,
                connection_id,
            )
            await pool.execute(
                "INSERT INTO core.sessions (workspace_id, key, model)"
                " VALUES ('ws-old', $1, 'maker/model')",
                plain_key,
            )

            await db.migrate(pool)

            rows = await pool.fetch(
                "SELECT key, connection_id, written_by_request, revision"
                " FROM core.session_connections ORDER BY key"
            )
            assert len(rows) == 1
            assert rows[0]["key"] == connected_key
            assert rows[0]["connection_id"] == connection_id
            assert rows[0]["written_by_request"] is None
            assert rows[0]["revision"] == 0

            await pool.execute("DELETE FROM core.connections WHERE id = $1", connection_id)
            cleared = await pool.fetchrow(
                "SELECT connection_id FROM core.session_connections WHERE key = $1",
                connected_key,
            )
            assert cleared is not None and cleared["connection_id"] is None
        finally:
            await pool.close()


async def test_routing_policy_migration_0022_applies_freshly_with_defaults() -> None:
    async with new_database() as database:
        pool = await db.connect(database.url)
        try:
            await db.migrate(pool)
            applied = {row["name"] for row in await pool.fetch("SELECT name FROM core.migrations")}
            assert "0022_routing_policy.sql" in applied
            columns = {
                (row["table_name"], row["column_name"]): (
                    row["data_type"],
                    row["is_nullable"],
                    row["column_default"],
                )
                for row in await pool.fetch(
                    "SELECT table_name, column_name, data_type, is_nullable, column_default"
                    " FROM information_schema.columns"
                    " WHERE table_schema = 'core'"
                    " AND ((table_name = 'preferences'"
                    "   AND column_name IN ('pinned_model', 'connection_mode',"
                    "                       'connection_targets'))"
                    "  OR (table_name = 'api_keys' AND column_name = 'connection_targets'))"
                )
            }
            assert columns[("preferences", "pinned_model")] == ("text", "YES", None)
            assert columns[("preferences", "connection_mode")][:2] == ("text", "NO")
            assert "'any'" in str(columns[("preferences", "connection_mode")][2])
            assert columns[("preferences", "connection_targets")][:2] == ("jsonb", "NO")
            assert "[]" in str(columns[("preferences", "connection_targets")][2])
            assert columns[("api_keys", "connection_targets")][:2] == ("jsonb", "NO")
            assert "[]" in str(columns[("api_keys", "connection_targets")][2])

            admitted = await pool.fetchval(
                "SELECT pg_get_function_result(p.oid) FROM pg_proc p"
                " JOIN pg_namespace n ON n.oid = p.pronamespace"
                " WHERE n.nspname = 'core' AND p.proname = 'admit_key'"
            )
            assert "connection_targets" in str(admitted)

            await pool.execute("INSERT INTO core.workspaces (id, cap_nanos) VALUES ('ws', 1)")
            await pool.execute("INSERT INTO core.preferences (workspace_id) VALUES ('ws')")
            row = await pool.fetchrow("SELECT * FROM core.preferences WHERE workspace_id = 'ws'")
            assert row is not None
            assert (row["pinned_model"], row["connection_mode"]) == (None, "any")
            assert json.loads(row["connection_targets"]) == []
            with pytest.raises(Exception, match="connection_mode"):
                await pool.execute(
                    "UPDATE core.preferences SET connection_mode = 'not-a-mode'"
                    " WHERE workspace_id = 'ws'"
                )
        finally:
            await pool.close()


async def test_routing_policy_migration_0022_upgrades_existing_rows_without_widening() -> None:
    async with new_database() as database:
        pool = await db.connect(database.url)
        try:
            async with pool.acquire() as conn:
                await conn.execute("CREATE SCHEMA IF NOT EXISTS core")
                for path in sorted(MIGRATIONS.glob("*.sql")):
                    if path.name >= "0022_routing_policy.sql":
                        break
                    await conn.execute(path.read_text(encoding="utf-8"))
                await conn.execute("INSERT INTO core.workspaces (id, cap_nanos) VALUES ('ws', 100)")
                await conn.execute(
                    "INSERT INTO core.preferences"
                    " (workspace_id, setting, models, blocked, no_training)"
                    " VALUES ('ws', 'save', $1, $2, true)",
                    ["anthropic/claude-opus-5.6", "openai/gpt-6.2-sol"],
                    ["google/gemini-3.8-flash"],
                )
                await conn.execute(
                    "INSERT INTO core.api_keys"
                    " (id, workspace_id, name, digest, ending, models)"
                    " VALUES ($1, 'ws', 'app', $2, '1234', $3)",
                    uuid.uuid4(),
                    b"digest",
                    ["anthropic/claude-opus-5.6"],
                )
                await conn.execute(
                    (MIGRATIONS / "0022_routing_policy.sql").read_text(encoding="utf-8")
                )

            prefs = await pool.fetchrow("SELECT * FROM core.preferences WHERE workspace_id = 'ws'")
            assert prefs is not None
            assert prefs["models"] == [
                "anthropic/claude-opus-5.6",
                "openai/gpt-6.2-sol",
            ]
            assert prefs["blocked"] == ["google/gemini-3.8-flash"]
            assert (prefs["pinned_model"], prefs["connection_mode"]) == (None, "any")
            assert json.loads(prefs["connection_targets"]) == []
            key = await pool.fetchrow("SELECT * FROM core.api_keys WHERE workspace_id = 'ws'")
            assert key is not None
            assert key["models"] == ["anthropic/claude-opus-5.6"]
            assert json.loads(key["connection_targets"]) == []
        finally:
            await pool.close()


async def test_0025_upgrades_populated_plan_usage_rows_with_revision_zero() -> None:
    async with new_database() as database:
        pool = await db.connect(database.url)
        try:
            await _apply_through(pool, "0023_session_connections.sql")
            await pool.execute(
                "INSERT INTO core.workspaces (id, cap_nanos) VALUES ('ws-plan', $1)", 10**9
            )
            connection_id = uuid.uuid4()
            await pool.execute(
                "INSERT INTO core.connections"
                " (id, workspace_id, provider, label, credential, ending)"
                " VALUES ($1, 'ws-plan', 'opencode-go', 'Go', 'ciphertext', '0001')",
                connection_id,
            )
            observed = datetime(2026, 12, 25, 12, 0, tzinfo=UTC)
            renews = datetime(2026, 12, 26, 0, 0, tzinfo=UTC)
            check = datetime(2026, 12, 25, 13, 0, tzinfo=UTC)
            windows = [
                {
                    "name": "5_hours",
                    "used": "100",
                    "remaining": "0",
                    "limit": "100",
                    "unit": "percent",
                    "renews_at": renews.isoformat(),
                    "status": "rate-limited",
                    "percent": "100",
                    "key": "rolling",
                }
            ]
            await pool.execute(
                "INSERT INTO core.plan_usage"
                " (connection_id, provider, state, limit_reached, observed_at, renews_at,"
                "  next_check_at, attempts, plan, source, windows, code, kind)"
                " VALUES ($1, 'opencode-go', 'limited', true, $2, $3, $4, 2, 'opencode-go',"
                "  'error', $5::jsonb, '429', 'rate_limit')",
                connection_id,
                observed,
                renews,
                check,
                json.dumps(windows),
            )

            await db.migrate(pool)

            column = await pool.fetchrow(
                "SELECT data_type, is_nullable, column_default"
                " FROM information_schema.columns"
                " WHERE table_schema = 'core' AND table_name = 'plan_usage'"
                " AND column_name = 'revision'"
            )
            assert column is not None
            assert column["data_type"] == "bigint"
            assert column["is_nullable"] == "NO"
            assert column["column_default"] == "0"

            row = await pool.fetchrow(
                "SELECT * FROM core.plan_usage WHERE connection_id = $1", connection_id
            )
            assert row is not None
            assert row["revision"] == 0
            assert row["state"] == "limited"
            assert row["limit_reached"] is True
            assert row["attempts"] == 2
            assert row["observed_at"] == observed
            assert row["renews_at"] == renews
            assert row["next_check_at"] == check
            assert json.loads(row["windows"]) == windows
            assert row["code"] == "429"
            assert row["kind"] == "rate_limit"
        finally:
            await pool.close()


async def test_0027_upgrades_populated_0026_rows_and_keeps_committed_pins() -> None:
    async with new_database() as database:
        pool = await db.connect(database.url)
        try:
            await _apply_through(pool, "0026_session_connection_ticket.sql")
            await pool.execute("INSERT INTO core.workspaces (id, cap_nanos) VALUES ('ws', 1)")
            committed_connection, pending_connection = uuid.uuid4(), uuid.uuid4()
            for connection_id, label, provider in (
                (committed_connection, "Committed", "openai"),
                (pending_connection, "Pending", "openrouter"),
            ):
                await pool.execute(
                    "INSERT INTO core.connections"
                    " (id, workspace_id, provider, label, credential, ending)"
                    " VALUES ($1, 'ws', $3, $2, 'ciphertext', '0001')",
                    connection_id,
                    label,
                    provider,
                )
            committed_key, pending_key = b"c" * 32, b"p" * 32
            pending_request = uuid.uuid4()
            await pool.execute(
                "INSERT INTO core.session_connections"
                " (workspace_id, key, connection_id, written_by_request, revision,"
                "  written_ticket)"
                " VALUES"
                " ('ws', $1, $3, NULL, 3, 7),"
                " ('ws', $2, $4, $5, 2, 9)",
                committed_key,
                pending_key,
                committed_connection,
                pending_connection,
                pending_request,
            )
            await pool.execute(
                "INSERT INTO core.sessions"
                " (workspace_id, key, model, effort, task, connection_id)"
                " VALUES ('ws', $1, 'model/one', 'high', 'write', $2)",
                committed_key,
                committed_connection,
            )

            await db.migrate(pool)

            applied = {row["name"] for row in await pool.fetch("SELECT name FROM core.migrations")}
            assert "0027_session_pin_ticket.sql" in applied
            committed = await pool.fetchrow(
                "SELECT connection_id, committed_connection_id, committed_ticket,"
                " written_ticket, written_by_request"
                " FROM core.session_connections WHERE key = $1",
                committed_key,
            )
            assert committed is not None
            assert committed["connection_id"] == committed_connection
            assert committed["committed_connection_id"] == committed_connection
            assert committed["committed_ticket"] == 7
            assert committed["written_ticket"] == 7
            assert committed["written_by_request"] is None
            pending = await pool.fetchrow(
                "SELECT connection_id, committed_connection_id, committed_ticket,"
                " written_by_request"
                " FROM core.session_connections WHERE key = $1",
                pending_key,
            )
            assert pending is not None
            assert pending["connection_id"] == pending_connection
            assert pending["committed_connection_id"] is None
            assert pending["committed_ticket"] == 0
            assert pending["written_by_request"] == pending_request

            pin = await pool.fetchrow(
                "SELECT model, effort, task, connection_id, written_by_request,"
                " written_ticket, revision, committed_model, committed_effort,"
                " committed_task, committed_connection_id, committed_ticket"
                " FROM core.sessions WHERE workspace_id = 'ws' AND key = $1",
                committed_key,
            )
            assert pin is not None
            assert (
                pin["committed_model"],
                pin["committed_effort"],
                pin["committed_task"],
                pin["committed_connection_id"],
            ) == ("model/one", "high", "write", committed_connection)
            assert pin["written_by_request"] is None
            assert pin["written_ticket"] == 0
            assert pin["revision"] == 0
            assert pin["committed_ticket"] == 0
            assert await pool.fetchval("SELECT nextval('core.session_connection_ticket')") >= 1
        finally:
            await pool.close()


async def test_0028_upgrades_populated_0027_rows_with_committed_task_id() -> None:
    async with new_database() as database:
        pool = await db.connect(database.url)
        try:
            await _apply_through(pool, "0027_session_pin_ticket.sql")
            await pool.execute("INSERT INTO core.workspaces (id, cap_nanos) VALUES ('ws', 1)")
            connection_id = uuid.uuid4()
            await pool.execute(
                "INSERT INTO core.connections"
                " (id, workspace_id, provider, label, credential, ending)"
                " VALUES ($1, 'ws', 'openai', 'OpenAI', 'ciphertext', '0001')",
                connection_id,
            )
            committed_task, pending_task = uuid.uuid4(), uuid.uuid4()
            for task_id, number in ((committed_task, 1), (pending_task, 2)):
                await pool.execute(
                    "INSERT INTO core.tasks"
                    " (id, workspace_id, conversation, number, messages)"
                    " VALUES ($1, 'ws', $2, $3, 1)",
                    task_id,
                    uuid.UUID("11111111-1111-1111-1111-111111111111"),
                    number,
                )
            committed_key, pending_key = b"c" * 32, b"p" * 32
            pending_request = uuid.uuid4()
            await pool.execute(
                "INSERT INTO core.sessions"
                " (workspace_id, key, model, effort, task, task_id, connection_id)"
                " VALUES"
                " ('ws', $1, 'model/one', 'high', 'write', $3, $5),"
                " ('ws', $2, 'model/two', 'low', 'chat', $4, $5)",
                committed_key,
                pending_key,
                committed_task,
                pending_task,
                connection_id,
            )
            await pool.execute(
                "UPDATE core.sessions SET written_by_request = $2, written_ticket = 4"
                " WHERE workspace_id = 'ws' AND key = $1",
                pending_key,
                pending_request,
            )

            await db.migrate(pool)

            applied = {row["name"] for row in await pool.fetch("SELECT name FROM core.migrations")}
            assert "0028_session_task_ticket.sql" in applied
            column = await pool.fetchrow(
                "SELECT data_type, is_nullable, column_default"
                " FROM information_schema.columns"
                " WHERE table_schema = 'core' AND table_name = 'sessions'"
                " AND column_name = 'committed_task_id'"
            )
            assert column is not None
            assert (column["data_type"], column["is_nullable"], column["column_default"]) == (
                "uuid",
                "YES",
                None,
            )
            delete_rule = await pool.fetchval(
                "SELECT confdeltype FROM pg_constraint"
                " WHERE conname = 'sessions_committed_task_id_fkey'"
            )
            assert delete_rule == b"n"

            committed = await pool.fetchrow(
                "SELECT task_id, committed_task_id, written_by_request"
                " FROM core.sessions WHERE workspace_id = 'ws' AND key = $1",
                committed_key,
            )
            assert committed is not None
            assert committed["task_id"] == committed_task
            assert committed["committed_task_id"] == committed_task
            assert committed["written_by_request"] is None
            pending = await pool.fetchrow(
                "SELECT task_id, committed_task_id, written_by_request"
                " FROM core.sessions WHERE workspace_id = 'ws' AND key = $1",
                pending_key,
            )
            assert pending is not None
            assert pending["task_id"] == pending_task
            assert pending["committed_task_id"] is None
            assert pending["written_by_request"] == pending_request
        finally:
            await pool.close()


async def test_0029_only_adds_a_column_and_leaves_existing_data_unchanged() -> None:
    tables = ("workspaces", "connections", "sessions", "session_connections")
    async with new_database() as database:
        pool = await db.connect(database.url)
        try:
            await _apply_through(pool, "0028_session_task_ticket.sql")
            await pool.execute("INSERT INTO core.workspaces (id, cap_nanos) VALUES ('ws', 1)")
            connection_id = uuid.uuid4()
            await pool.execute(
                "INSERT INTO core.connections"
                " (id, workspace_id, provider, label, credential, ending)"
                " VALUES ($1, 'ws', 'openai', 'OpenAI', 'ciphertext', '0001')",
                connection_id,
            )
            await pool.execute(
                "INSERT INTO core.sessions (workspace_id, key, model, connection_id)"
                " VALUES ('ws', $1, 'model/one', $2)",
                b"k" * 32,
                connection_id,
            )

            async def shape() -> set[tuple[str, str, str, str, str | None]]:
                rows = await pool.fetch(
                    "SELECT table_name, column_name, data_type, is_nullable, column_default"
                    " FROM information_schema.columns WHERE table_schema = 'core'"
                    " AND table_name <> 'connection_model_lists'"  # 0031, a new table
                )
                return {tuple(row.values()) for row in rows}

            async def rows() -> dict[str, list[dict[str, object]]]:
                return {
                    table: [
                        dict(row)
                        for row in await pool.fetch(f"SELECT * FROM core.{table} t ORDER BY t")  # noqa: S608
                    ]
                    for table in tables
                }

            shape_before, rows_before = await shape(), await rows()
            await _apply_between(pool, "0028", "0032")
            shape_after, rows_after = await shape(), await rows()

            assert shape_before <= shape_after
            assert shape_after - shape_before == {
                ("connections", "models_off", "ARRAY", "NO", "'{}'::text[]"),
                ("plan_usage", "ran_out", "boolean", "NO", "false"),  # 0030
                ("plan_usage", "ran_out_at", "timestamp with time zone", "YES", None),  # 0032
            }
            assert rows_after["connections"][0].pop("models_off") == []
            assert rows_after == rows_before
        finally:
            await pool.close()


async def test_0030_only_adds_a_column_and_old_readings_prove_nothing() -> None:
    async with new_database() as database:
        pool = await db.connect(database.url)
        try:
            await _apply_through(pool, "0029_connection_models_off.sql")
            await pool.execute("INSERT INTO core.workspaces (id, cap_nanos) VALUES ('ws', 1)")
            connection_id = uuid.uuid4()
            await pool.execute(
                "INSERT INTO core.connections"
                " (id, workspace_id, provider, label, credential, ending)"
                " VALUES ($1, 'ws', 'openai', 'OpenAI', 'ciphertext', '0001')",
                connection_id,
            )
            await pool.execute(
                "INSERT INTO core.plan_usage (connection_id, provider, source, code)"
                " VALUES ($1, 'openai', 'error', '402')",
                connection_id,
            )
            [before] = [dict(row) for row in await pool.fetch("SELECT * FROM core.plan_usage")]

            await _apply_between(pool, "0029", "0032")

            [after] = [dict(row) for row in await pool.fetch("SELECT * FROM core.plan_usage")]
            assert after == {**before, "ran_out": False, "ran_out_at": None}
        finally:
            await pool.close()


async def test_a_migration_slower_than_a_request_statement_may_be(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "0001_slow.sql").write_text("SELECT pg_sleep(0.6); CREATE TABLE core.slow ();")
    monkeypatch.setattr(db, "_PACKAGED", tmp_path)
    async with new_database() as database:
        pool = db.Database(await asyncpg.create_pool(database.url, command_timeout=0.2))
        try:
            # The second server waits its turn for longer than a statement may run too.
            await asyncio.gather(db.migrate(pool), db.migrate(pool))
            assert await pool.fetchval("SELECT count(*) FROM core.migrations") == 1
        finally:
            await pool.close()


async def test_a_migration_gives_up_a_table_lock_it_cannot_get(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A waiting ALTER TABLE holds up every later reader of the table, so it may not wait long."""
    (tmp_path / "0001_alter.sql").write_text("ALTER TABLE public.busy ADD COLUMN more int;")
    monkeypatch.setattr(db, "_PACKAGED", tmp_path)
    monkeypatch.setattr(db, "_LOCK_WAIT", "200ms")
    async with new_database() as database:
        pool = await db.connect(database.url)
        other = await asyncpg.connect(database.url)
        try:
            await other.execute("CREATE TABLE public.busy (id int)")
            async with other.transaction():
                await other.fetch("SELECT * FROM public.busy")
                with pytest.raises(asyncpg.LockNotAvailableError):
                    await asyncio.wait_for(db.migrate(pool), 5)
        finally:
            await other.close()
            await pool.close()


async def test_the_judge_migration_applies_after_a_later_numbered_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for file in MIGRATIONS.glob("*.sql"):
        if file.name != "0039_judge.sql":
            (tmp_path / file.name).write_bytes(file.read_bytes())
    async with new_database() as database:
        pool = await db.connect(database.url)
        try:
            with monkeypatch.context() as patch:
                patch.setattr(db, "_PACKAGED", tmp_path)
                await db.migrate(pool)
            await db.migrate(pool)
            assert await pool.fetchval("SELECT to_regclass('core.judgements') IS NOT NULL")
        finally:
            await pool.close()
