"""Each connection's own model list: separation, key handling, limits and the last good list.

Providers are a mock transport. No request leaves the machine.
"""

import asyncio
import json
import logging
import threading
import uuid
from collections.abc import AsyncIterator, Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest

from heimdall_api import db
from heimdall_api import workspace_lists as wl
from heimdall_api.connections import Connection, ConnectionStore

from .conftest import new_database
from .test_migrations import MIGRATIONS, _apply_through

KEY_A = "sk-test-workspace-a-000001"
KEY_B = "sk-test-workspace-b-000002"
Handler = Callable[[httpx.Request], httpx.Response]


class World:
    def __init__(self, pool: db.Database) -> None:
        self.pool = pool
        self.store = ConnectionStore(pool, "test-secret")
        self.now = datetime(2026, 12, 26, tzinfo=UTC)
        self.seen: list[httpx.Request] = []
        self.handler: Handler = lambda request: models("gpt-a")
        self.refresher = wl.WorkspaceListRefresher(
            pool,
            self.store,
            clock=lambda: self.now,
            random_fraction=lambda: 0.5,
            new_client=lambda: httpx.AsyncClient(transport=httpx.MockTransport(self._answer)),
        )

    def _answer(self, request: httpx.Request) -> httpx.Response:
        self.seen.append(request)
        return self.handler(request)

    async def connect(
        self, workspace: str, provider: str = "openai", key: str = KEY_A
    ) -> Connection:
        await self.pool.execute(
            "INSERT INTO core.workspaces (id, cap_nanos) VALUES ($1, 0) ON CONFLICT DO NOTHING",
            workspace,
        )
        return await self.store.create(workspace, provider, "", key)

    async def tick(self, after: timedelta = timedelta(hours=7)) -> int:
        self.now += after
        return await self.refresher.run_due()

    async def ids(self, connection: Connection, workspace: str | None = None) -> list[str] | None:
        found = await self.refresher.lists.offers_for(
            workspace or connection.workspace, connection.id, self.now
        )
        return None if found is None else [offer.id for offer in found]

    async def row(self, connection: Connection) -> Any:
        return await self.pool.fetchrow(
            "SELECT * FROM core.connection_model_lists WHERE connection_id = $1", connection.id
        )


def models(*ids: str) -> httpx.Response:
    return httpx.Response(200, json={"data": [{"id": item} for item in ids]})


@pytest.fixture
async def world() -> AsyncIterator[World]:
    async with new_database() as database:
        pool = await db.connect(database.url)
        try:
            await db.migrate(pool)
            yield World(pool)
        finally:
            await pool.close()


async def test_each_workspace_sees_only_its_own_list_and_key(world: World) -> None:
    a = await world.connect("ws-a", key=KEY_A)
    b = await world.connect("ws-b", key=KEY_B)
    world.handler = lambda request: (
        models("ft:secret-a")
        if request.headers["authorization"] == f"Bearer {KEY_A}"
        else models("gpt-b")
    )
    assert await world.tick() == 2
    assert await world.ids(a) == ["ft:secret-a"]
    assert await world.ids(b) == ["gpt-b"]
    assert await world.ids(a, "ws-b") is None
    assert await world.ids(b, "ws-a") is None
    assert await world.pool.fetchval("SELECT count(*) FROM core.offers") == 0
    assert await world.pool.fetchval("SELECT count(*) FROM core.offer_changes") == 0


async def test_headers_and_pages_for_anthropic_and_google(world: World) -> None:
    a = await world.connect("ws-a", "anthropic", KEY_A)
    g = await world.connect("ws-a", "google-ai-studio", KEY_B)

    def answer(request: httpx.Request) -> httpx.Response:
        query = request.url.params
        if request.url.host == "api.anthropic.com":
            first = "after_id" not in query
            name = "one" if first else "two"
            return httpx.Response(
                200,
                json={
                    "data": [{"id": name, "display_name": name}],
                    "has_more": first,
                    "last_id": "a&b=https://evil",
                },
            )
        page: dict[str, Any] = {"models": [{"name": "models/gemini-x"}]}
        if "pageToken" in query:
            page = {"models": [{"name": "models/gemini-y"}]}
        else:
            page["nextPageToken"] = "next"
        return httpx.Response(200, json=page)

    world.handler = answer
    assert await world.tick() == 2
    assert await world.ids(a) == ["one", "two"]
    assert await world.ids(g) == ["gemini-x", "gemini-y"]
    for request in world.seen:
        if request.url.host == "api.anthropic.com":
            assert request.headers["x-api-key"] == KEY_A
        else:
            assert request.url.host == "generativelanguage.googleapis.com"
            assert request.headers["x-goog-api-key"] == KEY_B
            assert "authorization" not in request.headers
    assert world.seen[1].url.params["after_id"] == "a&b=https://evil"


@pytest.mark.parametrize(
    ("handler", "code"),
    [
        (lambda r: httpx.Response(401, text=KEY_A), "key_refused"),
        (lambda r: httpx.Response(503), "unreachable"),
        (lambda r: httpx.Response(404), "bad_reply"),
        (lambda r: httpx.Response(200, text="{" + KEY_A), "bad_reply"),
        (lambda r: httpx.Response(200, json={"error": KEY_A}), "bad_reply"),
        (lambda r: httpx.Response(302, headers={"location": "https://evil.test/"}), "bad_reply"),
        (
            lambda r: httpx.Response(302, headers={"location": "http://api.openai.com/"}),
            "bad_reply",
        ),
        (lambda r: httpx.Response(200, content=b" " * (4 * 1024 * 1024 + 1)), "too_large"),
        (lambda r: models(*[f"m{n}" for n in range(2001)]), "too_large"),
        (lambda r: models("same", "same"), "bad_reply"),
        (lambda r: models("nul\x00name"), "bad_reply"),
    ],
)
async def test_a_failed_reading_keeps_the_last_good_list(
    world: World, caplog: pytest.LogCaptureFixture, handler: Handler, code: str
) -> None:
    a = await world.connect("ws-a")
    await world.tick()
    world.handler = handler
    with caplog.at_level(logging.DEBUG):
        await world.tick()
    row = await world.row(a)
    assert (row["error_code"], row["failures"], row["lease_token"]) == (code, 1, None)
    assert await world.ids(a) == ["gpt-a"]
    assert len(world.seen) == 2  # a refused redirect gets no second request
    assert KEY_A not in caplog.text
    assert KEY_A not in str(dict(row))


async def test_a_transport_error_naming_the_key_is_not_logged(
    world: World, caplog: pytest.LogCaptureFixture
) -> None:
    a = await world.connect("ws-a")

    def broken(error: Exception) -> Handler:
        def answer(request: httpx.Request) -> httpx.Response:
            raise error

        return answer

    for error, code in (
        (httpx.ConnectError(KEY_A), "unreachable"),
        (RuntimeError(KEY_A), "bad_reply"),
    ):
        world.handler = broken(error)
        await world.tick()
        assert (await world.row(a))["error_code"] == code
    assert KEY_A not in caplog.text
    assert await world.ids(a) is None


@pytest.mark.parametrize("cursor", ["same", "x" * 1001, "endless"])
async def test_bad_paging_is_refused(world: World, cursor: str) -> None:
    a = await world.connect("ws-a", "google-ai-studio")

    def answer(request: httpx.Request) -> httpx.Response:
        token = f"t{len(world.seen)}" if cursor == "endless" else cursor
        return httpx.Response(200, json={"models": [], "nextPageToken": token})

    world.handler = answer
    await world.tick()
    assert (await world.row(a))["offers"] is None
    assert (await world.row(a))["error_code"] == (
        "too_large" if cursor == "endless" else "bad_reply"
    )
    assert len(world.seen) <= 10


async def test_google_400_means_the_key_was_refused(world: World) -> None:
    g = await world.connect("ws-a", "google-ai-studio")
    world.handler = lambda r: httpx.Response(400)
    await world.tick()
    assert (await world.row(g))["error_code"] == "key_refused"


async def test_an_entry_echoing_the_key_is_dropped(world: World) -> None:
    a = await world.connect("ws-a")
    world.handler = lambda r: models("gpt-a", f"leak-{KEY_A}")
    await world.tick()
    assert await world.ids(a) == ["gpt-a"]
    assert KEY_A not in (await world.row(a))["offers"]


@pytest.mark.parametrize(
    ("provider", "body"),
    [
        ("anthropic", {"data": [{"id": "claude-x"}, {"id": "claude-y"}]}),
        ("openai", {"data": [1, 2, 3]}),
        ("openai", {"data": [{"id": "gpt-a"}, 2, 3]}),
        ("openai", {"data": [{"id": "text-embedding-3-small"}]}),
        ("google-ai-studio", {"models": [{"displayName": "no name"}]}),
    ],
)
async def test_an_unreadable_reply_never_replaces_the_list(
    world: World, provider: str, body: dict[str, Any]
) -> None:
    a = await world.connect("ws-a", provider)
    good: dict[str, Any] = {
        "anthropic": {"data": [{"id": "m1", "display_name": "M1"}]},
        "openai": {"data": [{"id": "m1"}]},
        "google-ai-studio": {"models": [{"name": "models/m1"}]},
    }[provider]
    world.handler = lambda r: httpx.Response(200, json=good)
    await world.tick()
    world.handler = lambda r: httpx.Response(200, json=body)
    for _ in range(4):
        await world.tick()
    row = await world.row(a)
    assert (row["error_code"], row["short_streak"], row["failures"]) == ("bad_reply", 0, 4)
    assert await world.ids(a) == ["m1"]


async def test_embeddings_left_out_do_not_make_a_list_unreadable(world: World) -> None:
    a = await world.connect("ws-a")
    world.handler = lambda r: models("gpt-a", "text-embedding-1", "text-embedding-2")
    await world.tick()
    assert await world.ids(a) == ["gpt-a"]


@pytest.mark.parametrize(("provider", "field"), [("openai", "owned_by"), ("anthropic", "line")])
@pytest.mark.parametrize("key", ["SK-Test-MixedCase-000001", "sk-Ant+Long/" + "AbCd" * 30])
async def test_a_key_echoed_in_another_case_is_not_stored(
    world: World, provider: str, field: str, key: str
) -> None:
    a = await world.connect("ws-a", provider, key)
    clean = [{"id": name, "display_name": name} for name in ("m1", "m2")]
    leak = {"id": "leak", "display_name": "leak", field: key}
    world.handler = lambda r: httpx.Response(200, json={"data": [*clean, leak]})
    await world.tick()
    assert await world.ids(a) == ["m1", "m2"]
    assert key[:12].lower() not in (await world.row(a))["offers"].lower()


async def test_one_bad_key_does_not_stop_the_others(world: World) -> None:
    a = await world.connect("ws-a")
    b = await world.connect("ws-b", key=KEY_B)
    await world.pool.execute(
        "UPDATE core.connections SET credential = 'garbage' WHERE id = $1", a.id
    )
    assert await world.tick() == 2
    assert (await world.row(a))["error_code"] == "key_unreadable"
    assert await world.ids(b) == ["gpt-a"]


async def test_schedule_backoff_leases_and_seven_days(world: World) -> None:
    a = await world.connect("ws-a")
    assert await world.tick() == 1
    assert (await world.row(a))["next_due"] == world.now + timedelta(hours=1)
    assert await world.tick(timedelta(minutes=59)) == 0
    world.handler = lambda r: httpx.Response(500)
    waits = []
    for _ in range(5):
        assert await world.tick() == 1
        row = await world.row(a)
        waits.append((row["next_due"] - row["last_try"]) / timedelta(hours=1))
    assert waits == [1, 2, 4, 6, 6]
    good = (await world.row(a))["last_success"]
    world.now = good + timedelta(days=7, seconds=-1)
    assert await world.ids(a) == ["gpt-a"]
    world.now = good + timedelta(days=7)
    assert await world.ids(a) is None
    await world.pool.execute(
        "UPDATE core.connection_model_lists SET lease_until = $1, lease_token = $2",
        world.now + timedelta(days=1),
        uuid.uuid4(),
    )
    assert await world.tick(timedelta(hours=7)) == 0


@pytest.mark.parametrize("short", [(), ("m1",)])
async def test_a_short_list_is_believed_the_third_time(
    world: World, short: tuple[str, ...]
) -> None:
    a = await world.connect("ws-a")
    full = ["m1", "m2", "m3"]
    world.handler = lambda r: models(*full)
    await world.tick()
    world.handler = lambda r: models(*short)
    for _ in range(2):
        await world.tick()
        assert await world.ids(a) == full
        assert (await world.row(a))["error_code"] == "bad_reply"
    await world.tick()
    assert await world.ids(a) == list(short)


async def test_disabled_suspended_public_and_deleted_connections(world: World) -> None:
    off = await world.connect("ws-off")
    await world.store.update("ws-off", off.id, enabled=False)
    await world.connect("ws-gone")
    await world.pool.execute("UPDATE core.workspaces SET status = 'suspended' WHERE id = 'ws-gone'")
    await world.connect("ws-pub", "openrouter")
    assert await world.tick() == 0
    assert world.seen == []
    a = await world.connect("ws-a")
    await world.tick()
    await world.store.delete("ws-a", a.id)
    assert await world.row(a) is None


async def test_deleting_a_connection_during_its_reading_leaves_nothing(world: World) -> None:
    a = await world.connect("ws-a")
    original = world.store.secret_for

    async def then_delete(workspace: str, connection_id: uuid.UUID) -> str:
        key = await original(workspace, connection_id)
        await world.store.delete(workspace, connection_id)
        return key

    world.store.secret_for = then_delete  # type: ignore[method-assign]
    assert await world.tick() == 1
    assert await world.row(a) is None


async def test_0031_only_adds_a_table_to_a_populated_database() -> None:
    async with new_database() as database:
        pool = await db.connect(database.url)
        try:
            await _apply_through(pool, "0030_plan_usage_ran_out.sql")
            world = World(pool)
            await world.connect("ws-a")

            async def snapshot() -> str:
                columns = await pool.fetch(
                    "SELECT table_name, column_name, data_type FROM information_schema.columns"
                    " WHERE table_schema = 'core' AND table_name NOT IN"
                    " ('connection_model_lists', 'migrations') ORDER BY 1, 2"
                )
                rows = await pool.fetch("SELECT row_to_json(c)::text FROM core.connections c")
                return json.dumps([[tuple(r) for r in columns], [r[0] for r in rows]])

            before = await snapshot()
            # Only 0031: later migrations may rightly change other tables.
            await pool.execute((MIGRATIONS / "0031_connection_model_lists.sql").read_text("utf-8"))
            assert await snapshot() == before
            assert await pool.fetchval("SELECT count(*) FROM core.connection_model_lists") == 0
        finally:
            await pool.close()


async def test_a_stored_list_is_parsed_once_for_its_content_off_the_loop(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    parsed: list[bool] = []
    real = wl._OFFERS

    class Counting:
        def validate_json(self, data: str) -> Any:
            parsed.append(threading.current_thread() is threading.main_thread())
            return real.validate_json(data)

        def dump_json(self, value: Any) -> bytes:
            return real.dump_json(value)

    monkeypatch.setattr(wl, "_OFFERS", Counting())
    a = await world.connect("ws-a", key=KEY_A)
    b = await world.connect("ws-b", key=KEY_B)
    listed = ["gpt-a"]
    world.handler = lambda request: (
        models("gpt-b") if KEY_B in request.headers["authorization"] else models(*listed)
    )
    await world.tick()
    together = await asyncio.gather(*(world.ids(a) for _ in range(20)))
    assert together == [["gpt-a"]] * 20 and parsed == [False]
    assert await world.ids(a) == ["gpt-a"] and len(parsed) == 1
    listed.append("gpt-c")
    await world.tick()
    assert await world.ids(a) == ["gpt-a", "gpt-c"] and len(parsed) == 2
    assert await world.ids(b) == ["gpt-b"] and len(parsed) == 3
    assert await world.ids(a, "ws-b") is None


async def test_the_parsed_lists_kept_are_bounded(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(wl, "MOST_KEPT_LISTS", 1)
    first, second = await world.connect("ws-a"), await world.connect("ws-b")
    await world.tick()
    for connection in (first, second):
        assert await world.ids(connection) == ["gpt-a"]
    assert len(world.refresher.lists._parsed) == 1
