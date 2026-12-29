"""A large backlog is cleared a batch at a time, and one failing step does not stop the rest."""

import uuid

import asyncpg
import pytest

from heimdall_api import db
from heimdall_api.ledger import Ledger

from .conftest import new_database

ROWS = 1500


async def test_a_backlog_too_large_for_one_statement_is_still_cleared(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(db, "BATCH", 100, raising=False)
    async with new_database() as database:
        setup = await db.connect(database.url)
        await db.migrate(setup)
        await setup.execute("INSERT INTO core.workspaces (id, cap_nanos) VALUES ('w', 1)")
        await setup.execute(
            "INSERT INTO core.requests (id, workspace_id, body_hash, requested_model, state,"
            " response, response_expires_at) SELECT gen_random_uuid(), 'w', 'h', 'm',"
            " 'succeeded', 'answer', now() - interval '1 hour' FROM generate_series(1, $1)",
            ROWS,
        )
        await setup.execute(
            "CREATE FUNCTION slow() RETURNS trigger LANGUAGE plpgsql AS"
            " $$ BEGIN PERFORM pg_sleep(0.001); RETURN NEW; END $$"
        )
        await setup.execute(
            "CREATE TRIGGER slow BEFORE UPDATE ON core.requests"
            " FOR EACH ROW EXECUTE FUNCTION slow()"
        )
        # A statement may take one second here, so the whole backlog at once cannot pass.
        short = db.Database(await asyncpg.create_pool(database.url, command_timeout=1.0))
        try:
            await Ledger(short, 60).sweep()
            left = await setup.fetchval(
                "SELECT count(*) FROM core.requests WHERE response IS NOT NULL"
            )
            assert left == 0
        finally:
            await short.close()
            await setup.close()


async def test_one_failing_step_does_not_starve_the_others() -> None:
    async with new_database() as database:
        pool = await db.connect(database.url)
        await db.migrate(pool)
        try:
            await pool.execute("INSERT INTO core.workspaces (id, cap_nanos) VALUES ('w', 1)")
            await pool.execute(
                "INSERT INTO core.sessions (workspace_id, key, model, used_at)"
                " VALUES ('w', $1, 'm', now() - interval '60 days')",
                uuid.uuid4().bytes,
            )
            await pool.execute(
                "INSERT INTO core.requests (id, workspace_id, body_hash, requested_model, state,"
                " response, response_expires_at)"
                " VALUES (gen_random_uuid(), 'w', 'h', 'm', 'succeeded', 'a',"
                " now() - interval '1h')"
            )
            await pool.execute(
                "CREATE FUNCTION broken() RETURNS trigger LANGUAGE plpgsql AS"
                " $$ BEGIN RAISE EXCEPTION 'broken'; END $$"
            )
            await pool.execute(
                "CREATE TRIGGER broken BEFORE UPDATE ON core.requests"
                " FOR EACH ROW EXECUTE FUNCTION broken()"
            )
            with pytest.raises(asyncpg.RaiseError):
                await Ledger(pool, 60).sweep()
            assert await pool.fetchval("SELECT count(*) FROM core.sessions") == 0
        finally:
            await pool.close()
