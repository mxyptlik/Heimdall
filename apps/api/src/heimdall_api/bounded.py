"""Read a provider's reply without letting a compressed one fill memory.

httpx's own decoding has no output limit, so the raw bytes are decoded here.
"""

import zlib
from collections.abc import AsyncIterable, AsyncIterator
from typing import Any

import httpx

ACCEPTED = "gzip, deflate"  # Only what can be decoded with a cap on its output.
_STEP = 64 * 1024
_COMPRESSIONS = {"gzip", "x-gzip", "deflate", "br", "zstd", "compress", "x-compress"}


class Unreadable(ValueError):
    """The body cannot be decoded."""


class TooLarge(Unreadable):
    """The body is larger than the limit."""


async def decoded(
    reply: httpx.Response,
    max_bytes: int | None,
    *,
    compressed_max: int | None = None,
    strict: bool = False,
) -> AsyncIterator[bytes]:
    """The decoded body in pieces, as it arrives.

    `max_bytes` limits any body. `compressed_max` limits only a compressed one, for streams,
    which otherwise have no total limit. `strict` refuses a compressed body that ends early.
    """
    named = reply.headers.get("content-encoding", "").lower().split(",")
    # Providers also send names such as "none" or "utf-8" on a plain body: those change nothing.
    codings = [word.strip() for word in named if word.strip() in _COMPRESSIONS]
    if len(codings) > 1 or (codings and codings[0] not in ("gzip", "x-gzip", "deflate")):
        raise Unreadable("The reply is compressed in a way that is not supported.")
    coding = codings[0] if codings else None
    limit = max_bytes if max_bytes is not None or coding is None else compressed_max
    # A reply made in memory (a stand-in) counts as read already; its stream still holds it.
    source = reply.stream if reply.is_stream_consumed else reply.aiter_raw()
    if not isinstance(source, AsyncIterable):
        raise Unreadable("The reply could not be read.")
    decoder = None
    received = total = 0
    async for chunk in source:
        if not chunk:
            continue
        # Compressed data that yields nothing must end too. Headers and framing add a little.
        received += len(chunk)
        if limit is not None and received > limit + _STEP:
            raise TooLarge
        if coding is None:
            total += len(chunk)
            if limit is not None and total > limit:
                raise TooLarge
            yield chunk
            continue
        if decoder is None:
            decoder = zlib.decompressobj(_window(coding, chunk))
        while True:
            # One byte over the room left is enough to know the reply is too large.
            room = _STEP if limit is None else min(_STEP, limit - total + 1)
            try:
                piece = decoder.decompress(chunk, room)
            except zlib.error as exc:
                raise Unreadable("The compressed reply is damaged.") from exc
            total += len(piece)
            if limit is not None and total > limit:
                raise TooLarge
            if piece:
                yield piece
            chunk = decoder.unconsumed_tail
            if decoder.eof or (not chunk and len(piece) < room):
                break
        if decoder.eof:
            break
    if strict and decoder is not None and not decoder.eof:
        raise Unreadable("The compressed reply ended early.")


def _window(coding: str, first: bytes) -> int:
    """zlib's window setting. "deflate" is sent both with and without the zlib header."""
    if coding != "deflate":
        return 16 + zlib.MAX_WBITS
    wrapped = first[0] & 0x0F == 8 and (len(first) < 2 or (first[0] * 256 + first[1]) % 31 == 0)
    return zlib.MAX_WBITS if wrapped else -zlib.MAX_WBITS


async def fetch(
    client: httpx.AsyncClient, method: str, url: str, max_bytes: int, **options: Any
) -> tuple[httpx.Response, bytes | None]:
    """A whole exchange. The body is None if it is too large or cannot be decoded."""
    headers = httpx.Headers(options.pop("headers", None))
    headers["Accept-Encoding"] = ACCEPTED
    request = client.build_request(method, url, headers=headers, **options)
    reply = await client.send(request, stream=True)
    try:
        content = bytearray()
        try:
            async for piece in decoded(reply, max_bytes):
                content += piece
        except Unreadable:
            return reply, None
        return reply, bytes(content)
    finally:
        await reply.aclose()
