"""What is checked before a request is understood: its size, its speed and how finely it is cut.

Reading JSON keeps everyone else waiting, so a request that would take long is refused first.
"""

import asyncio
import json
import re
from collections.abc import Collection
from contextlib import suppress

from starlette.datastructures import MutableHeaders
from starlette.requests import Request
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from .errors import ApiError
from .formats import FORMATS

# Room for several images. The largest official limit for one request in this form is similar.
MAX_BODY_BYTES = 32 * 1024 * 1024
SMALL_BODY_BYTES = 128 * 1024
"""For everything but model requests."""
DISCARDED_BYTES = 16 * 1024 * 1024
DISCARD_S = 5
IDLE_S = 30
"""How long a caller may pause while sending."""
TOTAL_S = 600
MOST_PARTS = 300_000
"""Lists, objects and commas outside text. Long agent conversations have some tens of thousands."""
# The closing quote may be missing: a text that never ends is then passed over once, not searched
# again from every quote inside it.
_STRING = re.compile(rb'"[^"\\]*(?:\\.[^"\\]*)*"?', re.DOTALL)


async def read_body(request: Request, most: int = MAX_BODY_BYTES) -> bytes:
    chunks = bytearray()
    clock = asyncio.get_running_loop().time
    end = clock() + TOTAL_S
    try:
        async with asyncio.timeout(IDLE_S) as limit:
            async for chunk in request.stream():
                chunks += chunk
                if len(chunks) > most:
                    size = f"{most // 1024**2} MB" if most >= 1024**2 else f"{most // 1024} KB"
                    message = f"The request is larger than {size}."
                    raise ApiError(413, "REQUEST_TOO_LARGE", message)
                limit.reschedule(min(clock() + IDLE_S, end))
    except TimeoutError as exc:
        raise ApiError(408, "REQUEST_TOO_SLOW", "The request took too long to arrive.") from exc
    return bytes(chunks)


def refuse_too_many_parts(raw: bytes) -> None:
    def parts(text: bytes) -> int:
        return sum(text.count(mark) for mark in (b"{", b"[", b","))

    # Inside a text a quote mark is written \", so each of these belongs to a real string.
    strings = sum(raw.count(mark) for mark in (b',"', b', "', b'{"', b'["')) // 2
    # Counting is quick. Only a suspicious request is worth the slower look outside its text.
    if strings > MOST_PARTS or (
        parts(raw) > MOST_PARTS and parts(_STRING.sub(b"", raw)) > MOST_PARTS
    ):
        message = "The request has too many separate items. Send fewer, larger ones."
        raise ApiError(413, "REQUEST_TOO_LARGE", message)


class Guard:
    """Keeps small requests small, before anyone is asked for a key, and marks every reply."""

    def __init__(self, app: ASGIApp, large: Collection[str]) -> None:
        self._app = app
        self._large = frozenset(large)
        """Paths that take model requests and read their own bodies."""

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return

        async def marked(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers.setdefault("Cache-Control", "no-store")
                headers.setdefault("X-Content-Type-Options", "nosniff")
            await send(message)

        if scope["method"] in ("GET", "HEAD") or scope["path"] in self._large:
            await self._app(scope, receive, marked)
            return
        complete = False

        async def listen() -> Message:
            nonlocal complete
            message = await receive()
            complete = message["type"] != "http.request" or not message.get("more_body")
            return message

        try:
            body = await read_body(Request(scope, listen), SMALL_BODY_BYTES)
        except ApiError as exc:
            if not complete:
                await _discard(receive)
            await _refuse(exc, marked)
            return
        given = False

        async def again() -> Message:
            nonlocal given
            if given:
                return await receive()
            given = True
            return {"type": "http.request", "body": body, "more_body": False}

        await self._app(scope, again, marked)


async def _discard(receive: Receive) -> None:
    """Read a little more and forget it. A caller still sending may never see an early answer."""
    left = DISCARDED_BYTES
    with suppress(TimeoutError):
        async with asyncio.timeout(DISCARD_S):
            while left > 0:
                message = await receive()
                left -= len(message.get("body", b""))
                if message["type"] != "http.request" or not message.get("more_body"):
                    return


async def _refuse(exc: ApiError, send: Send) -> None:
    body = json.dumps(FORMATS[0].error_body(exc.code, exc.message, exc.billed, exc.status))
    headers = [(b"content-type", b"application/json"), (b"connection", b"close")]
    await send({"type": "http.response.start", "status": exc.status, "headers": headers})
    await send({"type": "http.response.body", "body": body.encode()})
