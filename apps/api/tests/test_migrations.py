"""The connection-routing migrations apply freshly, and 0021 removes offers safely."""

import json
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
            assert {"connections", "plan_usage", "offers", "offer_changes"} <= tables

            columns = {
                (row["table_name"], row["column_name"])
                for row in await pool.fetch(
                    "SELECT table_name, column_name FROM information_schema.columns"
                    " WHERE table_schema = 'core'"
                    " AND table_name IN ('connections', 'plan_usage', 'attempts', 'sessions')"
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
            )
            assert set(expected) <= columns

            constraint = await pool.fetchval(
                "SELECT pg_get_constraintdef(oid) FROM pg_constraint"
                " WHERE conname = 'attempts_cost_source_check'"
            )
            assert constraint is not None
            for source in ("response", "lookup", "calculated"):
                assert f"'{source}'" in constraint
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
