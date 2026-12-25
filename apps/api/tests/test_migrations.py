"""The connection-routing migrations apply freshly, and 0021 removes offers safely."""

import hashlib
import json
import uuid
from pathlib import Path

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
    "0023_session_connections.sql",
    "0025_plan_usage_probe.sql",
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
                ("session_connections", "connection_id"),
                ("session_connections", "written_by_request"),
                ("session_connections", "revision"),
                ("session_connections", "updated_at"),
            )
            assert set(expected) <= columns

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
