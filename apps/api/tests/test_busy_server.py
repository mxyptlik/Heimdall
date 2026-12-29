"""Past its limit the server says it is busy and when to retry. It never says 500, and a call
it refuses is never sent, held or charged."""

import asyncio
import json
import socket
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, NoReturn

import asyncpg
import httpx
import pytest

from heimdall_api import db
from heimdall_api.app import create_app
from heimdall_api.calls import Call, Calls
from heimdall_api.config import load_settings
from heimdall_api.db import DB_ERRORS
from heimdall_api.errors import ApiError
from heimdall_api.formats.chat import Chat
from heimdall_api.ledger import Hold, Ledger

from .conftest import CHAT, POOL, new_database
from .test_connection_serving import (
    MODEL,
    SECRET_ONE,
    FakeConnectionStore,
    FakeOfferStore,
    FakePlanStore,
    NoRest,
    asking,
    cid,
    connection,
    make_service,
    make_workspace,
    offer,
    plan_for,
    price_lines,
    spawn,
)

API_KEY = "k" * 32
BUSY: list[BaseException] = [
    TimeoutError(),  # no free database connection, or a statement ran out of time
    asyncpg.TooManyConnectionsError("too many"),
    ConnectionResetError(),
]


def fails(exc: BaseException) -> Any:
    async def fail(*_: object, **__: object) -> NoReturn:
        raise exc

    return fail


@asynccontextmanager
async def serving(tmp_path: Path) -> AsyncIterator[tuple[Any, httpx.AsyncClient]]:
    pool_file = tmp_path / "pool.json"
    pool_file.write_text(json.dumps(POOL))
    async with new_database() as database:
        app = create_app(
            load_settings(
                {
                    "HEIMDALL_DATABASE_URL": database.url,
                    "HEIMDALL_API_KEY": API_KEY,
                    "OPENROUTER_API_KEY": "stand-in",
                    "HEIMDALL_PROVIDER_URL": "http://127.0.0.1:9",  # nothing may be sent
                    "HEIMDALL_WORKSPACE_ID": "ws-busy",
                    "HEIMDALL_CAP_USD": "1",
                    "HEIMDALL_POOL_FILE": str(pool_file),
                    "HEIMDALL_OFFER_INTERVAL_S": "0",
                    "HEIMDALL_CONNECTION_SECRET": "s" * 32,
                }
            )
        )
        async with app.router.lifespan_context(app):
            client = httpx.AsyncClient(
                # As served: an unexpected error becomes a reply, not an exception here.
                transport=httpx.ASGITransport(app=app, raise_app_exceptions=False),
                base_url="http://server",
                headers={"Authorization": f"Bearer {API_KEY}"},
            )
            async with client:
                yield app, client


def assert_busy(reply: httpx.Response, code: str) -> None:
    assert (reply.status_code, reply.json()["error"]["code"]) == (503, code), reply.text
    assert int(reply.headers["retry-after"]) > 0
    assert "x-should-retry" not in reply.headers  # nothing was billed, so a retry is safe


async def test_a_database_too_busy_to_answer_gives_a_busy_reply(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with serving(tmp_path) as (app, client):
        for busy in BUSY:
            with monkeypatch.context() as patch:  # read outside the ledger's own handling
                patch.setattr(app.state.connections, "every", fails(busy))
                assert_busy(
                    await client.post("/v1/chat/completions", json=CHAT), "DATABASE_UNAVAILABLE"
                )
        balance = await app.state.ledger.balance("ws-busy")
        assert (balance.held_nanos, balance.spent_nanos) == (0, 0)


async def test_a_full_pool_gives_a_busy_reply_at_the_key_check(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with serving(tmp_path) as (app, client):
        real = db.Database.acquire
        pool = app.state.ledger.pool
        monkeypatch.setattr(db.Database, "acquire", lambda self, **_: real(self, timeout=0.05))
        held = [await real(pool, timeout=5) for _ in range(10)]  # every connection there is
        try:
            assert_busy(await client.post("/v1/chat/completions", json=CHAT), "LEDGER_UNAVAILABLE")
            assert_busy(await client.get("/v1/models"), "LEDGER_UNAVAILABLE")
            assert_busy(await client.get("/v1/usage"), "LEDGER_UNAVAILABLE")
        finally:
            for conn in held:
                await pool._pool.release(conn)


@pytest.mark.parametrize("stream", [False, True])
async def test_a_busy_database_during_failover_releases_the_hold(
    monkeypatch: pytest.MonkeyPatch, stream: bool
) -> None:
    async with new_database() as database:
        pool = await db.connect(database.url)
        await db.migrate(pool)
        try:
            workspace = await make_workspace(pool)
            first = connection("openai", id=cid(1), workspace=workspace, position=0)
            service = make_service(
                FakeConnectionStore([first], {cid(1): SECRET_ONE}),
                FakeOfferStore({"openai": [offer("openai", prices=price_lines("1", "2"))]}),
                FakePlanStore(),
            )
            served = await service.resolve(workspace, model=MODEL, format_name="chat", ask=asking())
            assert served is not None
            plan = plan_for(served)
            ledger = Ledger(pool, 60)
            hold = Hold(uuid.uuid4(), uuid.uuid4())
            await ledger.reserve(
                workspace,
                plan.model,
                plan.held_nanos,
                b"body",
                None,
                "chat",
                "auto",
                plan.decision,
                plan.session,
                hold=hold,
                attribution=plan.attribution,
            )
            monkeypatch.setattr(service, "failover", fails(TimeoutError()))
            busy = lambda _: httpx.Response(429, json={"error": {"message": "busy"}})  # noqa: E731
            async with httpx.AsyncClient(transport=httpx.MockTransport(busy)) as client:
                calls = Calls(
                    ledger,
                    None,  # type: ignore[arg-type]
                    NoRest(),
                    5.0,
                    spawn,
                    client=client,
                    idle_timeout_s=5.0,
                    connections=service,
                )
                call = Call(fmt=Chat(), hold=hold, plan=plan, backups=(), keep_reply=True)
                with pytest.raises(ApiError) as refused:
                    if stream:
                        await calls._open_stream(call, spawn(_never()))
                    else:
                        await calls.whole(call)
            assert (refused.value.status, refused.value.billed) == (503, "no")
            assert refused.value.retry_after
            balance = await ledger.balance(workspace)
            assert (balance.held_nanos, balance.spent_nanos) == (0, 0)
        finally:
            await pool.close()


async def _never() -> None:
    await asyncio.Event().wait()


@pytest.mark.parametrize(
    "lost",
    [
        OSError("Multiple exceptions: [Errno 111] a, [Errno 111] b"),
        socket.gaierror(-3, "Temporary failure in name resolution"),
        asyncpg.InterfaceError("pool is closing"),
    ],
)
async def test_every_lost_database_connection_is_a_busy_reply(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, lost: Exception
) -> None:
    async with serving(tmp_path) as (app, client):
        monkeypatch.setattr(app.state.connections, "every", fails(lost))
        assert_busy(await client.post("/v1/chat/completions", json=CHAT), "DATABASE_UNAVAILABLE")
        balance = await app.state.ledger.balance("ws-busy")
        assert (balance.held_nanos, balance.spent_nanos) == (0, 0)


async def test_an_unreachable_database_is_a_connection_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(asyncpg, "connect", fails(OSError("Multiple exceptions: a, b")))
    with pytest.raises(ConnectionError):
        await db.connect("postgresql://nobody@127.0.0.1:1/none")


def test_only_an_unusable_database_counts_as_busy() -> None:
    errors = asyncpg.exceptions
    for busy in (
        errors.ConnectionDoesNotExistError,
        errors.CannotConnectNowError,
        errors.AdminShutdownError,
        errors.TooManyConnectionsError,
        errors.QueryCanceledError,
        errors.LockNotAvailableError,
        errors.DeadlockDetectedError,
        errors.SerializationError,
    ):
        assert issubclass(busy, DB_ERRORS), busy
    for bug in (
        errors.UndefinedColumnError,
        errors.PostgresSyntaxError,
        errors.UniqueViolationError,
        errors.RaiseError,
    ):
        assert not issubclass(bug, DB_ERRORS), bug
