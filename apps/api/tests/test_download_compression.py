"""Compressed replies are decoded with a cap on the output, and other encodings are refused."""

import gzip
import tracemalloc
import zlib
from collections.abc import AsyncIterator

import httpx
import pytest

from heimdall_api.refresh import FetchError, download

URL = "https://lists.test/models"
JSON = b'{"data": [1, 2]}'


class Body(httpx.AsyncByteStream):
    def __init__(self, data: bytes, step: int = 65536) -> None:
        self.data, self.step = data, step

    async def __aiter__(self) -> AsyncIterator[bytes]:
        for at in range(0, len(self.data), self.step):
            yield self.data[at : at + self.step]


def client(data: bytes, coding: str | None, step: int = 65536) -> httpx.AsyncClient:
    headers = {} if coding is None else {"content-encoding": coding}

    def answer(request: httpx.Request) -> httpx.Response:
        assert request.headers["accept-encoding"] == "gzip, deflate"
        return httpx.Response(200, headers=headers, stream=Body(data, step))

    return httpx.AsyncClient(transport=httpx.MockTransport(answer))


def _raw_deflate(data: bytes) -> bytes:
    packer = zlib.compressobj(wbits=-zlib.MAX_WBITS)
    return packer.compress(data) + packer.flush()


@pytest.mark.parametrize(
    ("data", "coding"),
    [
        (JSON, None),
        (JSON, "identity"),
        (gzip.compress(JSON), "gzip"),
        (gzip.compress(JSON), "X-Gzip"),
        (zlib.compress(JSON), "deflate"),
        (_raw_deflate(JSON), "deflate"),
    ],
)
@pytest.mark.parametrize("step", [1, 65536])
async def test_a_supported_reply_is_read(data: bytes, coding: str | None, step: int) -> None:
    assert await download(client(data, coding, step), URL) == {"data": [1, 2]}


@pytest.mark.parametrize("coding", ["br", "zstd", "compress", "gzip, gzip", "gzip, br"])
async def test_an_encoding_that_cannot_be_bounded_is_refused(coding: str) -> None:
    with pytest.raises(FetchError, match="not supported"):
        await download(client(gzip.compress(JSON), coding), URL)


async def test_a_gzip_bomb_is_refused_without_holding_it() -> None:
    packer = zlib.compressobj(9, zlib.DEFLATED, 16 + zlib.MAX_WBITS)
    packed = b"".join(packer.compress(b" " * (1 << 20)) for _ in range(256)) + packer.flush()
    tracemalloc.start()
    try:
        with pytest.raises(FetchError, match="larger than 1 MB"):
            await download(client(packed, "gzip"), URL, max_bytes=1 << 20)
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert peak < 8 << 20


@pytest.mark.parametrize("extra", [0, 1])
async def test_the_limit_is_on_the_decoded_size(extra: int) -> None:
    text = b'"' + b"a" * (998 + extra) + b'"'
    reading = download(client(gzip.compress(text), "gzip"), URL, max_bytes=1000)
    if extra:
        with pytest.raises(FetchError, match="larger than"):
            await reading
    else:
        assert await reading == "a" * 998


async def test_compressed_data_that_yields_nothing_is_stopped() -> None:
    header = b"\x1f\x8b\x08\x00\x00\x00\x00\x00\x00\xff"
    empty_blocks = b"\x00\x00\x00\xff\xff" * 30_000
    with pytest.raises(FetchError, match="larger than"):
        await download(client(header + empty_blocks, "gzip"), URL, max_bytes=1000)


@pytest.mark.parametrize(
    ("data", "words"), [(gzip.compress(JSON)[:-5], "ended early"), (b"not gzip", "damaged")]
)
async def test_a_broken_compressed_reply_is_refused(data: bytes, words: str) -> None:
    with pytest.raises(FetchError, match=words):
        await download(client(data, "gzip"), URL)
