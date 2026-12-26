"""Compressed replies from providers are decoded with a cap."""

import gzip
import json
import tracemalloc
import zlib
from collections.abc import AsyncIterator

import httpx
import pytest

from heimdall_api import provider
from heimdall_api.bounded import TooLarge, decoded, fetch
from heimdall_api.provider import ProviderUncertain, read_all


class Body(httpx.AsyncByteStream):
    def __init__(self, data: bytes) -> None:
        self.data = data

    async def __aiter__(self) -> AsyncIterator[bytes]:
        for at in range(0, len(self.data), 1000):
            yield self.data[at : at + 1000]


def reply(data: bytes, coding: str | None = "gzip") -> httpx.Response:
    headers = {"content-encoding": coding} if coding else {}
    return httpx.Response(200, headers=headers, stream=Body(data))


BOMB = gzip.compress(b"a" * (200 * 1024 * 1024), 9)
TEXT = b'data: {"n": 1}\n\n' * 20_000


async def test_a_whole_reply_bomb_is_refused_without_holding_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(provider, "MAX_REPLY_BYTES", 1024 * 1024)
    tracemalloc.start()
    try:
        with pytest.raises(ProviderUncertain):
            await read_all(reply(BOMB))
        assert tracemalloc.get_traced_memory()[1] < 8 * 1024 * 1024
    finally:
        tracemalloc.stop()


async def test_a_streamed_bomb_comes_in_small_pieces_and_stops() -> None:
    largest = total = 0
    with pytest.raises(TooLarge):
        async for piece in decoded(reply(BOMB), None, compressed_max=1024 * 1024):
            largest = max(largest, len(piece))
            total += len(piece)
    assert largest <= 64 * 1024
    assert total <= 1024 * 1024


@pytest.mark.parametrize(
    ("data", "coding"),
    [(TEXT, None), (gzip.compress(TEXT), "gzip"), (zlib.compress(TEXT), "deflate")],
)
async def test_normal_replies_are_unchanged(data: bytes, coding: str | None) -> None:
    assert await read_all(reply(data, coding)) == TEXT
    pieces = [p async for p in decoded(reply(data, coding), None, compressed_max=len(TEXT))]
    assert b"".join(pieces) == TEXT


async def test_a_plain_stream_has_no_total_limit() -> None:
    pieces = [p async for p in decoded(reply(TEXT, None), None, compressed_max=10)]
    assert b"".join(pieces) == TEXT


@pytest.mark.parametrize("coding", ["gzip", None])
async def test_fetch_gives_no_body_when_too_large(coding: str | None) -> None:
    body = json.dumps({"data": "a" * 5000}).encode()
    sent = gzip.compress(body) if coding else body
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda request: reply(sent, coding))
    ) as client:
        assert (await fetch(client, "GET", "https://x.test/", 100))[1] is None
        assert (await fetch(client, "GET", "https://x.test/", 10_000))[1] == body


@pytest.mark.parametrize("coding", ["none", "utf-8", "UTF-8", "identity, none", "binary"])
async def test_a_plain_body_with_an_odd_encoding_name_is_read_as_it_is(coding: str) -> None:
    assert await read_all(reply(TEXT, coding)) == TEXT
