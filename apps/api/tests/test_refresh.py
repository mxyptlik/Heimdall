"""Keeping offers up to date: one reading, the change log, and the rules around them."""

import asyncio
from collections.abc import AsyncIterator, Callable, Sequence
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import httpx
import pytest

from heimdall_api import db
from heimdall_api.offer import Limits, Offer, Price
from heimdall_api.offer_store import OfferStore, RefreshResult
from heimdall_api.refresh import (
    MAX_BYTES,
    TIMEOUT_S,
    FetchError,
    Reading,
    Refresher,
    download,
)
from heimdall_api.sources import BY_CONNECTION
from heimdall_api.sources._common import Reading as SourceReading

from .conftest import new_database

DECIMAL_REPLY = (
    b'{"object":"list","data":[{"id":"a","input_price":4.2e-08,"free":0,'
    b'"pricing":[{"prompt_tokens_threshold":0,"input_price":0.0000015}]},'
    b'{"id":"b","input_price":-1,"pricing":[]}]}'
)
ROUTER_REPLY = (
    b'{"data":[{"id":"vendor/one","name":"One","pricing":{"prompt":"0.0000015"}},'
    b'{"id":"vendor/alias","name":"Alias","pricing":{"prompt":"-1"}},'
    b'{"id":"vendor/free","name":"Free","pricing":{"prompt":"0"}}]}'
)


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 12, 24, 12, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now

    def advance(self, delta: timedelta) -> None:
        self.now += delta


class FakeSource:
    connection: str
    url: str
    calls: int
    answer: Callable[[object, datetime], Reading]

    def __init__(self, connection: str = "test", url: str = "https://offers.test/models") -> None:
        self.connection, self.url, self.calls = connection, url, 0
        self.answer = lambda reply, at: Reading(())

    def read(self, reply: object, read_at: datetime) -> Reading:
        self.calls += 1
        return self.answer(reply, read_at)


class Chunks(httpx.AsyncByteStream):
    def __init__(self, size: int, count: int) -> None:
        self._size, self._count = size, count

    async def __aiter__(self) -> AsyncIterator[bytes]:
        for _ in range(self._count):
            yield b" " * self._size

    async def aclose(self) -> None:
        return None


class Blocked(httpx.AsyncByteStream):
    """Sets `started` when the body is read, then waits until the test lets it finish."""

    def __init__(self, started: asyncio.Event, release: asyncio.Event) -> None:
        self._started, self._release = started, release

    async def __aiter__(self) -> AsyncIterator[bytes]:
        self._started.set()
        await self._release.wait()
        yield b'{"data": []}'

    async def aclose(self) -> None:
        return None


class Sleepy(httpx.AsyncByteStream):
    def __init__(self, seconds: float) -> None:
        self._seconds = seconds

    async def __aiter__(self) -> AsyncIterator[bytes]:
        await asyncio.sleep(self._seconds)
        yield b"{}"

    async def aclose(self) -> None:
        return None


def make_offer(
    model_id: str,
    read_at: datetime,
    *,
    connection: str = "test",
    name: str | None = None,
    **changes: Any,
) -> Offer:
    return Offer(
        connection=connection,
        id=model_id,
        name=name or model_id.title(),
        kind=changes.pop("kind", "chat"),
        read_at=read_at,
        **changes,
    )


def listed(offers: Callable[[datetime], Sequence[Offer]]) -> Callable[[object, datetime], Reading]:
    def read(reply: object, at: datetime) -> Reading:
        return Reading(tuple(offers(at)))

    return read


def client_for(handler: Callable[[httpx.Request], httpx.Response]) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def empty_reply(request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, json={"data": []})


async def refresh(
    pool: db.Database,
    source: FakeSource,
    clock: Clock,
    *,
    handler: Callable[[httpx.Request], httpx.Response] = empty_reply,
    random_fraction: Callable[[], float] = lambda: 0.5,
) -> RefreshResult:
    async with client_for(handler) as client:
        refresher = Refresher(pool, [source], client, clock=clock, random_fraction=random_fraction)
        return await refresher.refresh(source.connection)


@pytest.fixture(scope="module")
async def pool() -> AsyncIterator[db.Database]:
    async with new_database() as found:
        pool = await db.connect(found.url)
        await db.migrate(pool)
        yield pool
        await pool.close()


@pytest.fixture(autouse=True)
async def clean(pool: db.Database) -> None:
    await pool.execute(
        "TRUNCATE core.offer_changes, core.offers, core.offer_readings RESTART IDENTITY"
    )


# --- One reading and the change log ------------------------------------------------------


async def test_first_reading_is_silent(pool: db.Database) -> None:
    clock, source = Clock(), FakeSource()
    source.answer = listed(lambda at: [make_offer(name, at) for name in ("a", "b", "c")])
    result = await refresh(pool, source, clock)
    assert result.ok and result.offers == 3
    assert (result.new, result.changed, result.gone, result.back) == (0, 0, 0, 0)
    store = OfferStore(pool)
    assert await store.changes() == []
    assert len(await store.present("test")) == 3
    [state] = await store.readings()
    assert (state.last_try, state.last_success, state.last_error) == (clock.now, clock.now, None)
    assert (state.offer_count, state.failures) == (3, 0)
    assert state.next_due == clock.now + timedelta(hours=1)
    rows = await pool.fetch("SELECT content_hash, first_seen, last_seen FROM core.offers")
    assert all(len(row["content_hash"]) == 32 for row in rows)
    assert all(row["first_seen"] == row["last_seen"] == clock.now for row in rows)


async def test_a_new_offer_is_logged_after_the_first_reading(pool: db.Database) -> None:
    clock, source = Clock(), FakeSource()
    source.answer = listed(lambda at: [make_offer("a", at)])
    await refresh(pool, source, clock)
    clock.advance(timedelta(hours=1))
    source.answer = listed(lambda at: [make_offer("a", at), make_offer("b", at)])
    result = await refresh(pool, source, clock)
    assert result.ok and (result.new, result.changed) == (1, 0)
    store = OfferStore(pool)
    changes = await store.changes("test")
    assert [(c.offer_id, c.what, c.fields) for c in changes] == [("b", "new", {})]
    assert {offer.id for offer in await store.present("test")} == {"a", "b"}
    state = await store.state("test")
    assert state is not None and state.offer_count == 2


async def test_changed_offer_logs_exactly_its_changed_fields(pool: db.Database) -> None:
    clock, source = Clock(), FakeSource()

    def one(at: datetime, name: str, context: int, reads: set[str]) -> Reading:
        offer = make_offer(
            "a",
            at,
            name=name,
            limits=Limits(context=context),
            reads=frozenset(reads),
            sources={"a": "x", "b": "y"},
        )
        return Reading((offer,))

    source.answer = lambda reply, at: one(at, "A", 1000, {"text"})
    await refresh(pool, source, clock)
    before = await pool.fetchrow("SELECT content_hash FROM core.offers WHERE id = 'a'")
    clock.advance(timedelta(hours=1))
    source.answer = lambda reply, at: one(at, "A2", 2000, {"image", "text"})
    result = await refresh(pool, source, clock)
    assert result.ok and result.changed == 1
    store = OfferStore(pool)
    [change] = await store.changes("test")
    assert change.what == "changed"
    assert change.fields == {
        "limits.context": {"old": 1000, "new": 2000},
        "name": {"old": "A", "new": "A2"},
        "reads": {"old": ["text"], "new": ["image", "text"]},
    }
    after = await pool.fetchrow(
        "SELECT content_hash, first_seen, last_seen FROM core.offers WHERE id = 'a'"
    )
    assert before is not None and after is not None
    assert after["content_hash"] != before["content_hash"]
    assert after["first_seen"] == clock.now - timedelta(hours=1)
    assert after["last_seen"] == clock.now
    stored = await store.one("test", "a")
    assert stored is not None and stored.name == "A2"
    assert stored.limits.context == 2000
    assert stored.reads == frozenset({"image", "text"})


async def test_hash_leaves_out_read_at_and_ignores_order(pool: db.Database) -> None:
    clock, source = Clock(), FakeSource()

    def one(at: datetime, reads: set[str], sources: dict[str, str]) -> Reading:
        offer = make_offer("a", at, reads=frozenset(reads), sources=sources)
        return Reading((offer,))

    source.answer = lambda reply, at: one(at, {"text", "image"}, {"a": "x", "b": "y"})
    await refresh(pool, source, clock)
    before = await pool.fetchrow("SELECT content_hash FROM core.offers WHERE id = 'a'")
    clock.advance(timedelta(hours=1))
    source.answer = lambda reply, at: one(at, {"image", "text"}, {"b": "y", "a": "x"})
    result = await refresh(pool, source, clock)
    assert result.ok and (result.changed, result.new, result.gone, result.back) == (0, 0, 0, 0)
    store = OfferStore(pool)
    assert await store.changes("test") == []
    after = await pool.fetchrow("SELECT content_hash, last_seen FROM core.offers WHERE id = 'a'")
    assert before is not None and after is not None
    assert after["content_hash"] == before["content_hash"]
    assert after["last_seen"] == clock.now


async def test_an_offer_is_gone_after_two_missing_readings(pool: db.Database) -> None:
    clock, source = Clock(), FakeSource()
    source.answer = listed(lambda at: [make_offer(name, at) for name in ("a", "b", "c", "d")])
    await refresh(pool, source, clock)
    store = OfferStore(pool)
    clock.advance(timedelta(hours=1))
    source.answer = listed(lambda at: [make_offer(name, at) for name in ("a", "b", "c")])
    first_miss = await refresh(pool, source, clock)
    assert first_miss.ok and first_miss.gone == 0
    assert {o.id for o in await store.present("test")} == {"a", "b", "c", "d"}
    row = await pool.fetchrow("SELECT missed, gone_at FROM core.offers WHERE id = 'd'")
    assert row is not None and (row["missed"], row["gone_at"]) == (1, None)
    clock.advance(timedelta(hours=1))
    second_miss = await refresh(pool, source, clock)
    assert second_miss.ok and second_miss.gone == 1
    assert {o.id for o in await store.present("test")} == {"a", "b", "c"}
    row = await pool.fetchrow("SELECT missed, gone_at FROM core.offers WHERE id = 'd'")
    assert row is not None and row["missed"] == 2 and row["gone_at"] == clock.now
    [change] = await store.changes("test")
    assert (change.offer_id, change.what, change.fields) == ("d", "gone", {})
    assert await store.one("test", "d") is not None


async def test_a_gone_offer_is_back_when_seen_again(pool: db.Database) -> None:
    clock, source = Clock(), FakeSource()
    source.answer = listed(lambda at: [make_offer(name, at) for name in ("a", "b")])
    await refresh(pool, source, clock)
    for _ in range(2):
        clock.advance(timedelta(hours=1))
        source.answer = listed(lambda at: [make_offer("a", at)])
        await refresh(pool, source, clock)
    store = OfferStore(pool)
    assert {o.id for o in await store.present("test")} == {"a"}
    clock.advance(timedelta(hours=1))
    source.answer = listed(lambda at: [make_offer("a", at), make_offer("b", at)])
    result = await refresh(pool, source, clock)
    assert result.ok and (result.back, result.changed, result.gone) == (1, 0, 0)
    assert {o.id for o in await store.present("test")} == {"a", "b"}
    row = await pool.fetchrow("SELECT missed, gone_at FROM core.offers WHERE id = 'b'")
    assert row is not None and (row["missed"], row["gone_at"]) == (0, None)
    changes = await store.changes("test")
    assert [(c.offer_id, c.what) for c in changes] == [("b", "back"), ("b", "gone")]


# --- Broken lists and failed readings -----------------------------------------------------


async def test_a_broken_list_is_refused_until_seen_three_times(pool: db.Database) -> None:
    clock, source = Clock(), FakeSource()
    source.answer = listed(lambda at: [make_offer(name, at) for name in ("a", "b", "c", "d")])
    await refresh(pool, source, clock)
    store = OfferStore(pool)
    source.answer = listed(lambda at: [make_offer("a", at)])
    refused: list[RefreshResult] = []
    for _ in range(2):
        clock.advance(timedelta(hours=1))
        refused.append(await refresh(pool, source, clock))
    clock.advance(timedelta(hours=1))
    third = await refresh(pool, source, clock)
    assert third.ok and third.gone == 0
    state = await store.state("test")
    assert state is not None and state.offer_count == 4
    missed = await pool.fetch("SELECT id, missed, gone_at FROM core.offers ORDER BY id")
    assert [(r["id"], r["missed"], r["gone_at"]) for r in missed] == [
        ("a", 0, None),
        ("b", 1, None),
        ("c", 1, None),
        ("d", 1, None),
    ]
    clock.advance(timedelta(hours=1))
    fourth = await refresh(pool, source, clock)
    assert all(not r.ok and "lost more than half" in (r.error or "") for r in refused)
    assert await pool.fetchval("SELECT count(*) FROM core.offer_changes") == 3
    assert fourth.ok and fourth.gone == 3
    assert {o.id for o in await store.present("test")} == {"a"}


async def test_a_failed_reading_changes_nothing(pool: db.Database) -> None:
    clock, source = Clock(), FakeSource()
    source.answer = listed(lambda at: [make_offer("a", at), make_offer("b", at)])
    replies: list[httpx.Response | Exception] = [
        httpx.Response(200, content=b"{}"),
        httpx.Response(500, text="down"),
        httpx.Response(200, content=b'{"data": ['),
        httpx.Response(200, content=b"\xff\xfe"),
        httpx.Response(200, content=b'{"data": [NaN]}'),
        httpx.Response(200, content=("[" * 3000 + "]" * 3000).encode()),
        httpx.ConnectError("no route"),
        httpx.Response(200, content=b"{}"),
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        item = replies.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    await refresh(pool, source, clock, handler=handler)
    store = OfferStore(pool)
    before = await pool.fetch(
        "SELECT id, offer::text AS offer, content_hash, first_seen, last_seen, missed,"
        " gone_at FROM core.offers ORDER BY id"
    )
    failures = 0
    for expected in (
        "status 500",
        "not valid JSON",
        "not valid UTF-8",
        "not a finite number",
        "nested too deeply",
        "could not be reached",
    ):
        clock.advance(timedelta(hours=1))
        result = await refresh(pool, source, clock, handler=handler)
        failures += 1
        assert not result.ok and expected in (result.error or "")
        state = await store.state("test")
        assert state is not None
        assert state.last_success == datetime(2026, 12, 24, 12, 0, tzinfo=UTC)
        assert (state.last_error, state.failures, state.offer_count) == (
            result.error,
            failures,
            2,
        )
    source.answer = lambda reply, at: (_ for _ in ()).throw(ValueError("missing name"))
    clock.advance(timedelta(hours=1))
    result = await refresh(pool, source, clock, handler=handler)
    assert not result.ok and "missing name" in (result.error or "")
    state = await store.state("test")
    assert state is not None
    assert (state.failures, state.offer_count) == (failures + 1, 2)
    after = await pool.fetch(
        "SELECT id, offer::text AS offer, content_hash, first_seen, last_seen, missed,"
        " gone_at FROM core.offers ORDER BY id"
    )
    assert [tuple(row) for row in after] == [tuple(row) for row in before]
    assert await pool.fetchval("SELECT count(*) FROM core.offer_changes") == 0


async def test_a_reply_larger_than_32_mb_is_refused(pool: db.Database) -> None:
    assert MAX_BYTES == 32 * 1024 * 1024
    clock, source = Clock(), FakeSource()
    source.answer = listed(lambda at: [make_offer("a", at)])
    chunks = MAX_BYTES // (1024 * 1024) + 1
    result = await refresh(
        pool,
        source,
        clock,
        handler=lambda request: httpx.Response(200, stream=Chunks(1024 * 1024, chunks)),
    )
    assert not result.ok and "larger than 32 MB" in (result.error or "")
    assert await pool.fetchval("SELECT count(*) FROM core.offers") == 0
    assert await pool.fetchval("SELECT count(*) FROM core.offer_changes") == 0
    state = await OfferStore(pool).state("test")
    assert state is not None and state.failures == 1 and state.offer_count == 0


async def test_redirects_to_another_host_are_refused(pool: db.Database) -> None:
    asked: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        asked.append(str(request.url))
        return httpx.Response(302, headers={"location": "https://other.test/models"})

    source = FakeSource()
    source.answer = listed(lambda at: [make_offer("a", at)])
    result = await refresh(pool, source, Clock(), handler=handler)
    assert not result.ok and "another host" in (result.error or "")
    assert asked == ["https://offers.test/models"]
    assert await pool.fetchval("SELECT count(*) FROM core.offers") == 0


async def test_a_redirect_on_the_same_host_is_followed() -> None:
    asked: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        asked.append(str(request.url))
        if str(request.url) == "https://offers.test/models":
            return httpx.Response(301, headers={"location": "/v2/models"})
        return httpx.Response(200, content=b'{"data": [{"id": "a"}]}')

    async with client_for(handler) as client:
        reply = await download(client, "https://offers.test/models")
    assert asked == ["https://offers.test/models", "https://offers.test/v2/models"]
    assert reply == {"data": [{"id": "a"}]}


async def test_only_https_is_fetched() -> None:
    asked: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        asked.append(str(request.url))
        return httpx.Response(200, json={})

    async with client_for(handler) as client:
        with pytest.raises(FetchError, match="https://"):
            await download(client, "http://offers.test/models")
    assert asked == []


async def test_a_slow_reply_times_out() -> None:
    assert TIMEOUT_S == 30.0
    async with client_for(lambda request: httpx.Response(200, stream=Sleepy(0.2))) as client:
        with pytest.raises(FetchError, match="took longer"):
            await download(client, "https://offers.test/models", timeout_s=0.05)


# --- At once, a button, a crash, and no lock during the download --------------------------


async def test_two_refreshers_at_once_make_one_request(pool: db.Database) -> None:
    clock, started, release, requests = Clock(), asyncio.Event(), asyncio.Event(), 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal requests
        requests += 1
        return httpx.Response(200, stream=Blocked(started, release))

    first_source, second_source = FakeSource(), FakeSource()
    first_source.answer = listed(lambda at: [make_offer("a", at)])
    second_source.answer = listed(lambda at: [make_offer("a", at)])
    async with client_for(handler) as client:
        first = Refresher(pool, [first_source], client, clock=clock, random_fraction=lambda: 0.5)
        second = Refresher(pool, [second_source], client, clock=clock, random_fraction=lambda: 0.5)
        one = asyncio.create_task(first.refresh("test"))
        await started.wait()
        two = asyncio.create_task(second.refresh("test"))
        await asyncio.sleep(0.05)
        assert not two.done()
        release.set()
        result_one, result_two = await asyncio.gather(one, two)
    assert requests == 1
    assert first_source.calls + second_source.calls == 1
    assert result_one == result_two
    assert result_one.ok and result_one.offers == 1


async def test_a_second_button_press_within_a_minute_returns_the_last_result(
    pool: db.Database,
) -> None:
    clock, requests = Clock(), 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal requests
        requests += 1
        return httpx.Response(200, json={"data": []})

    source = FakeSource()
    source.answer = listed(lambda at: [make_offer("a", at)])
    first = await refresh(pool, source, clock, handler=handler)
    clock.advance(timedelta(seconds=30))
    second = await refresh(pool, source, clock, handler=handler)
    clock.advance(timedelta(seconds=31))
    third = await refresh(pool, source, clock, handler=handler)
    assert first == second
    assert third.at == first.at + timedelta(seconds=61)
    assert requests == 2 and source.calls == 2


async def test_a_crash_during_a_reading_is_taken_over_later(pool: db.Database) -> None:
    clock, requests = Clock(), 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal requests
        requests += 1
        return httpx.Response(200, json={"data": []})

    source = FakeSource()

    def crash(reply: object, at: datetime) -> Reading:
        raise asyncio.CancelledError

    source.answer = crash
    async with client_for(handler) as client:
        refresher = Refresher(pool, [source], client, clock=clock)
        with pytest.raises(asyncio.CancelledError):
            await refresher.refresh("test")
        held = await pool.fetchrow(
            "SELECT last_try, lease_until, lease_token FROM core.offer_readings"
            " WHERE connection = 'test'"
        )
        assert held is not None
        assert held["last_try"] is None and held["lease_until"] is not None
        assert held["lease_token"] is not None
        assert await refresher.run_due() == []
        assert requests == 1
        source.answer = listed(lambda at: [make_offer("a", at)])
        clock.advance(timedelta(seconds=61))
        result = await refresher.refresh("test")
    assert result.ok and result.offers == 1 and requests == 2
    state = await OfferStore(pool).state("test")
    assert state is not None and state.last_success == clock.now


async def test_the_reading_row_is_not_locked_during_the_download(pool: db.Database) -> None:
    clock, started, release = Clock(), asyncio.Event(), asyncio.Event()
    source = FakeSource()
    source.answer = listed(lambda at: [make_offer("a", at)])
    async with client_for(
        lambda request: httpx.Response(200, stream=Blocked(started, release))
    ) as client:
        refresher = Refresher(pool, [source], client, clock=clock)
        task = asyncio.create_task(refresher.refresh("test"))
        await started.wait()
        async with pool.acquire() as conn, conn.transaction():
            row = await conn.fetchrow(
                "SELECT connection FROM core.offer_readings WHERE connection = $1"
                " FOR UPDATE NOWAIT",
                "test",
            )
        assert row is not None and row["connection"] == "test"
        release.set()
        result = await task
    assert result.ok


# --- When to read again --------------------------------------------------------------------


async def test_failures_wait_longer_up_to_six_hours(pool: db.Database) -> None:
    clock, source, fail = Clock(), FakeSource(), [True]
    source.answer = listed(lambda at: [make_offer("a", at)])
    store = OfferStore(pool)
    waits = [
        timedelta(hours=1),
        timedelta(hours=2),
        timedelta(hours=4),
        timedelta(hours=6),
        timedelta(hours=6),
    ]
    for wait in waits:
        result = await refresh(
            pool,
            source,
            clock,
            handler=lambda request: httpx.Response(500 if fail[0] else 200, json={"data": []}),
            random_fraction=lambda: 0.0,
        )
        assert not result.ok
        state = await store.state("test")
        assert state is not None and state.next_due is not None
        assert state.next_due - state.last_try == wait  # type: ignore[operator]
        clock.now = state.next_due
    fail[0] = False
    result = await refresh(
        pool,
        source,
        clock,
        handler=lambda request: httpx.Response(200, json={"data": []}),
        random_fraction=lambda: 0.0,
    )
    assert result.ok
    state = await store.state("test")
    assert state is not None and state.failures == 0 and state.last_error is None
    assert state.next_due - state.last_try == timedelta(minutes=54)  # type: ignore[operator]


async def test_a_good_reading_is_jittered_by_a_tenth(pool: db.Database) -> None:
    clock, source = Clock(), FakeSource()
    source.answer = listed(lambda at: [make_offer("a", at)])
    await refresh(pool, source, clock, random_fraction=lambda: 0.0)
    state = await OfferStore(pool).state("test")
    assert state is not None and state.next_due == clock.now + timedelta(minutes=54)
    clock.advance(timedelta(hours=1))
    await refresh(pool, source, clock, random_fraction=lambda: 1.0)
    state = await OfferStore(pool).state("test")
    assert state is not None and state.next_due == clock.now + timedelta(minutes=66)


async def test_run_due_reads_only_due_connections(pool: db.Database) -> None:
    clock, requests = Clock(), 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal requests
        requests += 1
        return httpx.Response(200, json={"data": []})

    one = FakeSource("one", "https://one.test/models")
    one.answer = listed(lambda at: [make_offer("a", at, connection="one")])
    two = FakeSource("two", "https://two.test/models")
    two.answer = listed(lambda at: [make_offer("b", at, connection="two")])
    async with client_for(handler) as client:
        refresher = Refresher(pool, [one, two], client, clock=clock, random_fraction=lambda: 0.0)
        first = await refresher.run_due()
        assert [r.connection for r in first] == ["one", "two"] and requests == 2
        clock.advance(timedelta(minutes=30))
        assert await refresher.run_due() == [] and requests == 2
        clock.advance(timedelta(minutes=24))
        later = await pool.fetchval("SELECT now() + interval '1 hour'")
        await pool.execute(
            "UPDATE core.offer_readings SET next_due = $1 WHERE connection = 'two'", later
        )
        due = await refresher.run_due()
    assert [r.connection for r in due] == ["one"] and requests == 3


# --- Reads for the app and storing replies ------------------------------------------------


async def test_store_reads_for_the_app(pool: db.Database) -> None:
    clock, source = Clock(), FakeSource()
    source.answer = listed(lambda at: [make_offer(name, at) for name in ("a", "b", "c")])
    await refresh(pool, source, clock)
    clock.advance(timedelta(hours=1))
    source.answer = listed(
        lambda at: [
            make_offer("a", at, name="A changed"),
            make_offer("b", at),
            make_offer("c", at),
            make_offer("d", at),
        ]
    )
    result = await refresh(pool, source, clock)
    store = OfferStore(pool)
    assert [o.id for o in await store.present("test")] == ["a", "b", "c", "d"]
    found = await store.one("test", "a")
    assert found is not None and found.name == "A changed"
    assert await store.one("test", "missing") is None
    newest = await store.changes(limit=1)
    assert len(newest) == 1 and newest[0].offer_id == "d"
    both = await store.changes("test", limit=10)
    assert [(c.offer_id, c.what) for c in both] == [("d", "new"), ("a", "changed")]
    [state] = await store.readings()
    assert state.connection == "test"
    assert state.offer_count == 4 and state.last_error is None
    assert state.last_result == result


async def test_a_reply_is_parsed_with_exact_decimals() -> None:
    async with client_for(lambda request: httpx.Response(200, content=DECIMAL_REPLY)) as client:
        reply = await download(client, "https://offers.test/models")
    assert isinstance(reply, dict)
    data = reply["data"]
    assert data[0]["input_price"] == Decimal("4.2E-8")
    assert data[0]["pricing"][0]["input_price"] == Decimal("0.0000015")
    assert data[1]["input_price"] == -1
    assert not isinstance(data[0]["input_price"], float)


async def test_the_real_openrouter_source_round_trips_through_the_refresher(
    pool: db.Database,
) -> None:
    assert Reading is SourceReading
    clock = Clock()
    source = BY_CONNECTION["openrouter"]
    reply = {
        "data": [
            {
                "id": "vendor/one",
                "name": "One",
                "pricing": {"prompt": "0.0000015", "completion": "0.000003"},
            }
        ]
    }
    async with client_for(lambda request: httpx.Response(200, json=reply)) as client:
        refresher = Refresher(pool, [source], client, clock=clock, random_fraction=lambda: 0.5)
        result = await refresher.refresh("openrouter")
    assert result.ok and result.offers == 1 and result.new == 0
    [offer] = await OfferStore(pool).present("openrouter")
    assert (offer.connection, offer.id, offer.name) == ("openrouter", "vendor/one", "One")
    assert [(price.what, price.usd) for price in offer.prices] == [
        ("input", Decimal("1.5")),
        ("output", Decimal("3.0")),
    ]


async def test_a_reply_round_trips_through_the_store(pool: db.Database) -> None:
    clock = Clock()
    source = FakeSource("openrouter", "https://openrouter.ai/api/v1/models")

    def read(reply: object, at: datetime) -> Reading:
        assert isinstance(reply, dict)
        data = reply["data"]
        assert isinstance(data, list)
        offers: list[Offer] = []
        for entry in data:
            assert isinstance(entry, dict)
            pricing = entry["pricing"]
            assert isinstance(pricing, dict)
            prompt = pricing["prompt"]
            assert isinstance(prompt, str)
            prices: tuple[Price, ...] = ()
            if prompt != "-1":
                prices = (Price(what="input", usd=Decimal(prompt) * 1_000_000),)
            offers.append(
                make_offer(
                    entry["id"], at, connection="openrouter", name=entry["name"], prices=prices
                )
            )
        return Reading(tuple(offers))

    source.answer = read
    result = await refresh(
        pool,
        source,
        clock,
        handler=lambda request: httpx.Response(200, content=ROUTER_REPLY),
    )
    assert result.ok and result.offers == 3 and result.new == 0
    found = {offer.id: offer for offer in await OfferStore(pool).present("openrouter")}
    assert found["vendor/one"].prices[0].usd == Decimal("1.5")
    assert found["vendor/alias"].prices == ()
    assert found["vendor/free"].prices[0].usd == Decimal("0")
