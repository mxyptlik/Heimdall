"""The daily download of the score file, with a stand-in for the publisher."""

import asyncio
import json
from collections.abc import Callable
from datetime import date
from pathlib import Path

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


def reply(data: bytes) -> Callable[[httpx.Request], httpx.Response]:
    return lambda _: httpx.Response(200, content=data)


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
        off.fetcher.load()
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
    assert list(stand.path.parent.iterdir()) == [stand.path]

    after_restart = Stand(stand.path)
    after_restart.fetcher.load()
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
        else httpx.Response(200, content=body())
    )
    assert await stand.fetcher.fetch()


async def test_too_slow(tmp_path: Path) -> None:
    async def slow(_: httpx.Request) -> httpx.Response:
        await asyncio.sleep(5)
        return httpx.Response(200, content=body())

    client = httpx.AsyncClient(transport=httpx.MockTransport(slow))
    fetcher = ScoreFetch(URL, tmp_path / "s", client, timeout_s=0.01)
    assert not await fetcher.fetch()


async def test_a_broken_stored_file_is_refused_and_replaced(stand: Stand) -> None:
    stand.path.parent.mkdir()
    stand.path.write_bytes(b"{broken")
    stand.fetcher.load()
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
