"""Deleting a connection while a request with a session pin settles."""

import asyncio
import uuid
from typing import Any

import pytest

from heimdall_api import db
from heimdall_api.connections import ConnectionStore
from heimdall_api.ledger import Attribution, ConnectionMemory, Ending, Ledger, Session, Usage

from .conftest import new_database


@pytest.mark.parametrize("deleted", ["the request's own", "a newer pending request's"])
@pytest.mark.parametrize("settle", ["settle", "settle_unknown", "settle_unknown after a sweep"])
@pytest.mark.parametrize("how", ["as the API does", "as a bare statement"])
async def test_deleting_a_connection_while_a_pinned_request_settles(
    how: str, settle: str, deleted: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with new_database() as database:
        pool = await db.connect(database.url)
        try:
            await db.migrate(pool)
            ledger = Ledger(pool, 60)
            connections = ConnectionStore(pool, None)
            await pool.execute("INSERT INTO core.workspaces (id, cap_nanos) VALUES ('w', 1000000)")
            x, y = [
                await pool.fetchval(
                    "INSERT INTO core.connections (workspace_id, provider, credential)"
                    " VALUES ('w', $1, 'x') RETURNING id",
                    provider,
                )
                for provider in ("openai", "vercel")
            ]
            key = uuid.uuid4().bytes

            async def reserve(connection: uuid.UUID) -> tuple[Any, ConnectionMemory]:
                memory = ConnectionMemory(key=key, workspace="w")
                hold = await ledger.reserve(
                    "w",
                    "m",
                    10,
                    b"h",
                    None,
                    "chat",
                    "m",
                    {},
                    Session(key, "m", None, None, connection_id=connection),
                    memory=memory,
                    attribution=Attribution(connection_id=connection),
                )
                return hold, memory

            # An earlier success, so that a sweep leaves the conversation's rows in place.
            hold, memory = await reserve(x)
            await ledger.settle(hold, Usage(1), Ending("succeeded"), memory=memory)
            first = await reserve(x)
            await reserve(y)  # still running
            if settle.endswith("sweep"):
                await pool.execute(
                    "UPDATE core.attempts SET lease_expires_at = now() WHERE id = $1",
                    first[0].attempt_id,
                )
                assert await ledger.sweep() == 1
            gone = x if deleted == "the request's own" else y

            async def delete() -> None:
                if how == "as a bare statement":
                    await pool.execute("DELETE FROM core.connections WHERE id = $1", gone)
                    return
                async with pool.acquire() as conn, conn.transaction():
                    await conn.execute("SELECT 1 FROM core.workspaces FOR NO KEY UPDATE")
                    await connections.delete("w", gone, conn=conn)

            deleting: list[asyncio.Task[None]] = []
            finalize = ledger._finalize_pending_safe

            async def delete_meanwhile(*args: Any, **more: Any) -> bool:
                """Between writing the opening's row and the session pin."""
                done = await finalize(*args, **more)
                deleting.append(asyncio.create_task(delete()))
                await asyncio.sleep(0.4)
                return done

            monkeypatch.setattr(ledger, "_finalize_pending_safe", delete_meanwhile)
            hold, memory = first
            if settle == "settle":
                await ledger.settle(hold, Usage(1), Ending("succeeded"), memory=memory)
            else:
                await ledger.settle_unknown(hold, Ending("succeeded"), memory=memory)
            await deleting[0]

            # The money is what the calls cost, once each; the newer one is still held.
            money = await pool.fetchrow("SELECT held_nanos, spent_nanos FROM core.workspaces")
            assert money is not None
            assert dict(money) == {
                "held_nanos": 10,
                "spent_nanos": 2 if settle == "settle" else 11,
            }
            for table in ("sessions", "session_connections"):
                assert not await pool.fetchval(
                    f"SELECT count(*) FROM core.{table}"  # noqa: S608
                    " WHERE $1 IN (connection_id, committed_connection_id)",
                    gone,
                )
        finally:
            await pool.close()
