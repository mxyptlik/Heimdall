"""The daily download of the score file, with a stand-in for the publisher."""

import asyncio
import fcntl
import gzip
import json
import os
import threading
from collections.abc import AsyncIterator, Callable
from datetime import date
from pathlib import Path
from typing import Any

import httpx
import pytest

from heimdall_api import score_fetch
from heimdall_api.score_fetch import ScoreFetch, check_url
from heimdall_api.score_file import MAX_BYTES, ScoreFile

URL = "https://scores.example/scores.json"
TODAY = date(2026, 12, 26)


def body(day: str = "2026-12-26", value: float = 1.0) -> bytes:
    score = {"model_id": "a/b", "area": "coding", "source": "s", "effort": None, "value": value}
    return json.dumps({"version": 1, "date": day, "scores": [score]}).encode()


class Body(httpx.AsyncByteStream):
    """Unread, as from a real server."""

    def __init__(self, data: bytes) -> None:
        self.data = data
        self.read = False

    async def __aiter__(self) -> AsyncIterator[bytes]:
        self.read = True
        yield self.data


def reply(data: bytes) -> Callable[[httpx.Request], httpx.Response]:
    return lambda _: httpx.Response(200, stream=Body(data))


class Stand:
    def __init__(self, path: Path, url: str | None = URL) -> None:
        self.answer: Callable[[httpx.Request], httpx.Response] = reply(body())
        self.asked: list[str] = []
        self.got: list[ScoreFile] = []
        self.path = path
        self.client = httpx.AsyncClient(transport=httpx.MockTransport(self._handle))
        self.fetcher = ScoreFetch(url, path, self.client, self.got.append, lambda: TODAY)

    def _handle(self, request: httpx.Request) -> httpx.Response:
        self.asked.append(str(request.url))
        return self.answer(request)


@pytest.fixture
def stand(tmp_path: Path) -> Stand:
    return Stand(tmp_path / "kept" / "scores.json")


async def test_off_without_an_address(tmp_path: Path) -> None:
    path = tmp_path / "scores.json"
    path.write_bytes(body())
    for url in (None, ""):
        off = Stand(path, url)
        await off.fetcher.load()
        await asyncio.wait_for(off.fetcher.keep(), 1)
        assert not await off.fetcher.fetch()
        assert off.asked == [] and off.got == []


@pytest.mark.parametrize(
    "url",
    [
        "http://scores.example/x",
        "file:///etc/passwd",
        "https://",
        "https://u:p@scores.example/x",
        "https://scores.example:no/x",
        "https://scores.example:0/x",
    ],
)
def test_bad_addresses(url: str) -> None:
    with pytest.raises(ValueError, match="score file address"):
        check_url(url)


async def test_takes_a_good_file_and_keeps_it(stand: Stand) -> None:
    assert await stand.fetcher.fetch()
    assert await stand.fetcher.fetch()  # The same again is not a change.
    assert stand.path.read_bytes() == body()
    assert [s.date for s in stand.got] == [TODAY]
    assert sorted(p.name for p in stand.path.parent.iterdir()) == [
        "scores.json",
        "scores.json.lock",
    ]

    after_restart = Stand(stand.path)
    await after_restart.fetcher.load()
    assert after_restart.got == stand.got and after_restart.asked == []


def offline(request: httpx.Request) -> httpx.Response:
    raise httpx.ConnectError("no network", request=request)


@pytest.mark.parametrize(
    "answer",
    [
        offline,
        lambda _: httpx.Response(404),
        lambda _: httpx.Response(500),
        reply(b""),
        reply(b"<html>"),
        reply(body("2026-12-27")),  # From the future.
        reply(body("2026-12-01")),  # Older than the one held.
        reply(body() + b" " * MAX_BYTES),
    ],
)
async def test_the_last_good_one_stays(
    stand: Stand, answer: Callable[[httpx.Request], httpx.Response]
) -> None:
    await stand.fetcher.fetch()
    stand.answer = answer
    assert not await stand.fetcher.fetch()
    assert stand.path.read_bytes() == body()
    assert stand.fetcher.current == stand.got[0] and len(stand.got) == 1


@pytest.mark.parametrize(
    "where",
    [
        "https://other.example/x",
        "https://127.0.0.1/x",
        "https://169.254.169.254/x",
        "http://scores.example/x",
        "https://scores.example:8443/x",
        "https://scores.example:0/x",
    ],
)
async def test_redirects_elsewhere_are_not_followed(stand: Stand, where: str) -> None:
    stand.answer = lambda _: httpx.Response(302, headers={"location": where})
    assert not await stand.fetcher.fetch()
    assert stand.asked == [URL] and not stand.path.exists()


async def test_a_redirect_on_the_same_host_is_followed(stand: Stand) -> None:
    stand.answer = lambda r: (
        httpx.Response(302, headers={"location": "/new"})
        if r.url.path != "/new"
        else httpx.Response(200, stream=Body(body()))
    )
    assert await stand.fetcher.fetch()


async def test_too_slow(tmp_path: Path) -> None:
    async def slow(_: httpx.Request) -> httpx.Response:
        await asyncio.sleep(5)
        return httpx.Response(200, stream=Body(body()))

    client = httpx.AsyncClient(transport=httpx.MockTransport(slow))
    fetcher = ScoreFetch(URL, tmp_path / "s", client, timeout_s=0.01)
    assert not await fetcher.fetch()


async def test_a_broken_stored_file_is_refused_and_replaced(stand: Stand) -> None:
    stand.path.parent.mkdir()
    stand.path.write_bytes(b"{broken")
    await stand.fetcher.load()
    assert stand.fetcher.current is None
    assert await stand.fetcher.fetch()
    assert stand.path.read_bytes() == body()


async def test_used_even_if_it_cannot_be_stored(tmp_path: Path) -> None:
    (tmp_path / "file").write_bytes(b"")
    stand = Stand(tmp_path / "file" / "scores.json")
    assert await stand.fetcher.fetch()
    assert len(stand.got) == 1


async def test_keeps_asking_daily_and_sooner_after_a_failure(
    stand: Stand, monkeypatch: pytest.MonkeyPatch
) -> None:
    waits: list[float] = []

    async def sleep(seconds: float) -> None:
        waits.append(seconds)
        if len(waits) == 2:
            raise asyncio.CancelledError
        stand.answer = offline

    monkeypatch.setattr("heimdall_api.score_fetch.asyncio.sleep", sleep)
    with pytest.raises(asyncio.CancelledError):
        await stand.fetcher.keep()
    assert waits == [score_fetch.EVERY_S, score_fetch.RETRY_S]


async def test_a_compressed_reply_is_refused_unread(stand: Stand) -> None:
    packed = Body(gzip.compress(b" " * 100_000_000))
    asked: list[str] = []

    def answer(request: httpx.Request) -> httpx.Response:
        asked.append(request.headers["accept-encoding"])
        return httpx.Response(200, headers={"content-encoding": "gzip"}, stream=packed)

    stand.answer = answer
    assert not await stand.fetcher.fetch()
    assert asked == ["identity"] and not packed.read


async def test_a_fifo_is_not_waited_for(stand: Stand) -> None:
    stand.path.parent.mkdir()
    os.mkfifo(stand.path)
    await stand.fetcher.load()
    assert stand.fetcher.current is None


async def test_an_unsearchable_directory(stand: Stand, monkeypatch: pytest.MonkeyPatch) -> None:
    def denied(*_: object) -> int:
        raise PermissionError

    monkeypatch.setattr("heimdall_api.score_fetch.os.open", denied)
    await stand.fetcher.load()
    assert stand.fetcher.current is None


async def test_a_newer_stored_file_is_not_replaced(stand: Stand) -> None:
    stand.path.parent.mkdir()
    stand.path.write_bytes(body(value=2.0))
    stand.answer = reply(body("2026-12-01"))
    assert await stand.fetcher.fetch()
    assert stand.path.read_bytes() == body(value=2.0)
    assert stand.fetcher.current is not None and stand.fetcher.current.date == TODAY


@pytest.mark.parametrize("redirected", [False, True])
async def test_a_bad_name_is_not_logged(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, redirected: bool
) -> None:
    bad = "https://xn--hidden-.example/x"
    stand = Stand(tmp_path / "s", URL if redirected else bad)
    stand.answer = lambda _: httpx.Response(302, headers={"location": bad})
    assert not await stand.fetcher.fetch()
    ours = [r.getMessage() for r in caplog.records if r.name == "heimdall"]
    assert ours and not any("hidden" in m for m in ours)


async def test_a_held_lock_is_not_waited_for(stand: Stand, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("heimdall_api.score_fetch.LOCK_WAIT_S", 0.001)
    stand.path.parent.mkdir()
    with (stand.path.parent / "scores.json.lock").open("w") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        assert await asyncio.wait_for(stand.fetcher.fetch(), 5)
    assert len(stand.got) == 1 and not stand.path.exists()


async def test_the_lock_is_private_and_not_a_link(stand: Stand, tmp_path: Path) -> None:
    assert await stand.fetcher.fetch()
    lock = stand.path.parent / "scores.json.lock"
    assert lock.stat().st_mode & 0o777 == 0o600
    lock.unlink()
    lock.symlink_to(tmp_path / "elsewhere")
    assert await stand.fetcher.fetch()
    assert not (tmp_path / "elsewhere").exists()


async def test_a_kept_file_is_loaded_off_the_event_loop(
    stand: Stand, monkeypatch: pytest.MonkeyPatch
) -> None:
    stand.path.parent.mkdir(parents=True)
    stand.path.write_bytes(body())
    release = threading.Event()
    real = score_fetch._read

    def slow(*args: Any) -> ScoreFile:
        assert release.wait(5), "the event loop was blocked"
        return real(*args)

    monkeypatch.setattr(score_fetch, "_read", slow)
    loading = asyncio.create_task(stand.fetcher.load())
    await asyncio.sleep(0)
    release.set()  # Only reached if the loop goes on while the file is read.
    await loading
    assert [s.date for s in stand.got] == [TODAY]


async def test_keeping_takes_the_kept_file_before_it_asks_for_a_new_one(stand: Stand) -> None:
    stand.path.parent.mkdir(parents=True)
    stand.path.write_bytes(body(value=2.0))
    taken_when_asked: list[int] = []

    def answer(_: httpx.Request) -> httpx.Response:
        taken_when_asked.append(len(stand.got))
        return httpx.Response(500)

    stand.answer = answer
    keeping = asyncio.create_task(stand.fetcher.keep())
    async with asyncio.timeout(5):
        while not taken_when_asked:
            await asyncio.sleep(0.01)
    keeping.cancel()
    assert taken_when_asked == [1]
