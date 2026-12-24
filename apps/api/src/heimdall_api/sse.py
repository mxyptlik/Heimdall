"""Split a server-sent event stream into whole events without altering them."""

import re

_END = re.compile(rb"\r?\n\r?\n|\r\r")
MAX_EVENT_BYTES = 32 * 1024 * 1024


class EventTooLarge(Exception):
    pass


class Splitter:
    def __init__(self) -> None:
        self._buffer = bytearray()
        self._searched = 0

    def feed(self, chunk: bytes) -> list[bytes]:
        self._buffer += chunk
        events = []
        start = 0
        search = self._searched
        while match := _END.search(self._buffer, search):
            events.append(bytes(self._buffer[start : match.end()]))
            start = search = match.end()
        del self._buffer[:start]
        # A separator may be split across chunks, so look again at the last few bytes.
        self._searched = max(0, len(self._buffer) - 3)
        if len(self._buffer) > MAX_EVENT_BYTES:
            raise EventTooLarge
        return events

    def rest(self) -> list[bytes]:
        """What is left when the stream ends: an event whose closing blank line never came."""
        left = bytes(self._buffer)
        self._buffer.clear()
        return [left] if left.strip() else []


def data_of(event: bytes) -> bytes | None:
    """The event's data, or None for a comment such as a keep-alive."""
    lines = [
        line[5:].removeprefix(b" ") for line in event.splitlines() if line.startswith(b"data:")
    ]
    return b"\n".join(lines) if lines else None
