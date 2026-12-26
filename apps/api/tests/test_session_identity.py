"""Conversations that open alike part as soon as their first answers differ."""

import asyncio
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import httpx
import pytest

from heimdall_api import db
from heimdall_api.formats.chat import Chat
from heimdall_api.ledger import Attribution, ConnectionMemory, Ending, Ledger, Usage
from heimdall_api.routing import session_keys

from .conftest import new_database
from .test_integration_e2e import (
    KEYS,
    chat_body,
    database_url,  # noqa: F401 - fixture
    offer,
    receipt_for,
    reply_for,
    running_app,
)

OPENING = [{"role": "user", "content": "hi"}]


@asynccontextmanager
async def two_connections(
    database_url: str,  # noqa: F811
    tmp_path: Path,
) -> AsyncIterator[tuple[Any, ...]]:
    """An app with a dear and a cheap connection, and a way to ask which served."""
    async with running_app(database_url, tmp_path) as world:
        dear = await world.connect(
            "openai", KEYS["openai"], offers=[offer("openai", usd_in="5", usd_out="10")]
        )
        cheap = await world.connect("vercel", "sk-vercel-e2e-secret-0005", offers=[offer("vercel")])

        async def served(messages: list[dict[str, Any]], named: object = None) -> str:
            response = await world.client.post(
                "/v1/chat/completions",
                json=chat_body(messages=messages),
                headers={} if named is None else {"Heimdall-Connection": str(named)},
            )
            assert response.status_code == 200, response.text
            found, _ = await receipt_for(world, response)
            return str(found["attempts"][-1]["connection_id"])

        yield world, served, str(dear.id), str(cheap.id)


def turns(reply: str, *, tool: bool = False) -> list[dict[str, Any]]:
    """A conversation after its first answer. With `tool`, it is in the middle of a tool call."""
    found: list[dict[str, Any]] = [
        {"role": "user", "content": "hi"},
        {"role": "assistant", "content": reply},
        {"role": "user", "content": "look"},
    ]
    if tool:
        call = {"id": "c1", "type": "function", "function": {"name": "f", "arguments": "{}"}}
        found += [
            {"role": "assistant", "content": None, "tool_calls": [call]},
            {"role": "tool", "tool_call_id": "c1", "content": "found"},
        ]
    return found


async def test_conversations_that_open_alike_keep_their_own_connection(
    database_url: str,  # noqa: F811
    tmp_path: Path,
) -> None:
    async with two_connections(database_url, tmp_path) as (_, served, dear, cheap):
        await served(OPENING)
        assert await served(turns("first answer"), dear) == dear
        assert await served(turns("second answer"), cheap) == cheap
        assert await served(turns("first answer", tool=True)) == dear
        assert await served(turns("second answer", tool=True)) == cheap


async def test_a_parallel_second_turn_stays_with_the_conversation(
    database_url: str,  # noqa: F811
    tmp_path: Path,
) -> None:
    async with two_connections(database_url, tmp_path) as (world, served, dear, _):
        await served(OPENING, dear)
        arrived, go = asyncio.Event(), asyncio.Event()

        async def held(request: httpx.Request) -> httpx.Response:
            if not arrived.is_set():
                arrived.set()
                await go.wait()
            return httpx.Response(200, json=reply_for(request.url.path))

        world.upstream.respond = held
        first = asyncio.create_task(served(turns("hello", tool=True)))
        await arrived.wait()
        twin = await served(turns("hello", tool=True))
        go.set()
        assert (await first, twin) == (dear, dear)


@pytest.mark.parametrize("changed", ["edited", ""])
async def test_a_changed_first_answer_stays_on_the_latest_connection(
    changed: str,
    database_url: str,  # noqa: F811
    tmp_path: Path,
) -> None:
    async with two_connections(database_url, tmp_path) as (_, served, dear, _cheap):
        await served(OPENING)
        assert await served(turns("hello"), dear) == dear
        for reply in (changed, changed, "hello"):
            assert await served(turns(reply, tool=True)) == dear


async def test_a_conversation_keeps_its_provider_session_after_parting(
    database_url: str,  # noqa: F811
    tmp_path: Path,
) -> None:
    async with running_app(database_url, tmp_path) as world:
        await world.connect("opencode-go", KEYS["opencode-go"], offers=[offer("opencode-go")])
        sent = []
        opening = [{"role": "user", "content": "hi"}]
        for messages in (opening, turns("hello"), turns("hello", tool=True)):
            response = await world.client.post(
                "/v1/chat/completions", json=chat_body(messages=messages)
            )
            assert response.status_code == 200, response.text
            sent.append(world.upstream.requests[-1].headers["x-opencode-session"])
        assert len(set(sent)) == 1
        # A server of the previous version would take a row under this key for the
        # conversation's own, and name a different provider session after it.
        answered = session_keys(None, None, Chat().turns({"messages": turns("hello")}))[0]
        assert not await world.pool.fetchval(
            "SELECT count(*) FROM core.session_connections WHERE key = $1", answered
        )


async def opening_row(world: Any) -> bytes:
    """The one row there is after a first request."""
    key: bytes = await world.pool.fetchval("SELECT key FROM core.session_connections")
    return key


async def old_server_moves(world: Any, key: bytes, to: str) -> None:
    """What the previous version writes when a request succeeds: the opening's row only."""
    await world.pool.execute(
        "UPDATE core.session_connections SET connection_id = $2, committed_connection_id = $2,"
        " written_ticket = t, committed_ticket = t, revision = revision + 1"
        " FROM (SELECT nextval('core.session_connection_ticket') AS t) n WHERE key = $1",
        key,
        uuid.UUID(to),
    )


async def test_a_later_move_by_an_older_server_outlasts_the_note(
    database_url: str,  # noqa: F811
    tmp_path: Path,
) -> None:
    async with two_connections(database_url, tmp_path) as (world, served, dear, cheap):
        await served(OPENING)
        key = await opening_row(world)
        assert await served(turns("hello"), cheap) == cheap
        await old_server_moves(world, key, dear)
        assert await served(turns("hello", tool=True)) == dear
        # This server's own later success is the newest again.
        assert await served(turns("hello"), cheap) == cheap
        assert await served(turns("other"), dear) == dear
        assert await served(turns("hello", tool=True)) == cheap


async def test_an_older_servers_move_is_remembered_after_this_server_writes_over_it(
    database_url: str,  # noqa: F811
    tmp_path: Path,
) -> None:
    async with two_connections(database_url, tmp_path) as (world, served, dear, cheap):
        await served(OPENING)
        key = await opening_row(world)
        assert await served(turns("hello"), cheap) == cheap
        await old_server_moves(world, key, cheap)
        assert await served(turns("other"), dear) == dear
        # As the previous version would: what the opening's row says.
        assert await served(turns("hello", tool=True)) == dear


@pytest.mark.parametrize("settle", ["settle", "settle_unknown"])
@pytest.mark.parametrize("held", ["a newer pending request's", "the old note's"])
async def test_deleting_a_connection_during_a_success_does_not_deadlock(
    held: str, settle: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with new_database() as database:
        pool = await db.connect(database.url)
        try:
            await db.migrate(pool)
            ledger = Ledger(pool, 60)
            await pool.execute("INSERT INTO core.workspaces (id, cap_nanos) VALUES ('w', 1000000)")
            x, y = [
                await pool.fetchval(
                    "INSERT INTO core.connections (workspace_id, provider, credential)"
                    " VALUES ('w', $1, 'x') RETURNING id",
                    provider,
                )
                for provider in ("openai", "vercel")
            ]
            key, own = uuid.uuid4().bytes, uuid.uuid4().bytes

            async def reserve(
                connection: uuid.UUID, note: bytes | None = own
            ) -> tuple[Any, ConnectionMemory]:
                memory = ConnectionMemory(key=key, workspace="w", own=note)
                hold = await ledger.reserve(
                    "w",
                    "m",
                    10,
                    b"h",
                    None,
                    "chat",
                    "m",
                    {},
                    None,
                    memory=memory,
                    attribution=Attribution(connection_id=connection),
                )
                return hold, memory

            async def succeed(hold: Any, memory: ConnectionMemory) -> None:
                if settle == "settle":
                    await ledger.settle(hold, Usage(1), Ending("succeeded"), memory=memory)
                else:
                    await ledger.settle_unknown(hold, Ending("succeeded"), memory=memory)

            if held == "the old note's":
                # The note names y. A conversation that opens alike moves the opening to x.
                await succeed(*await reserve(y))
                await succeed(*await reserve(x, None))
                first = await reserve(x)
                await reserve(y)  # still running
            else:
                first = await reserve(x)
                await reserve(y)  # still running
            deleting: list[asyncio.Task[Any]] = []
            finalize = ledger._finalize_pending_safe

            async def delete_meanwhile(*args: Any, **more: Any) -> bool:
                """Between writing the opening's row and whatever follows."""
                done = await finalize(*args, **more)
                delete = pool.execute("DELETE FROM core.connections WHERE id = $1", y)
                deleting.append(asyncio.ensure_future(delete))
                await asyncio.sleep(0.4)
                return done

            monkeypatch.setattr(ledger, "_finalize_pending_safe", delete_meanwhile)
            await succeed(*first)
            await deleting[0]
        finally:
            await pool.close()
