"""What a provider said when it refused, safe to show the caller and to log.

Every provider's words go through `said_by`. Nothing else may quote them.
"""

import json
import re
from collections.abc import Iterator
from typing import Any, Protocol

from .provider import ProviderRefused

MOST_REASON = 300
_MOST_READ = 2000
_ECHO = 24
"""A run of the request's own words this long means the message repeats them."""
# Each pattern starts at a fixed word boundary or reads a bounded run, so it stays linear.
_CHUNK = re.compile(r"[A-Za-z0-9_-]+")
_UUID = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")
_PREFIXED = re.compile(
    r"(?:sk|pk|rk|vck|org|proj|team|acct|account|user|usr|cus|key|req|sk-or)[-_](?=.{0,200}[0-9A-Z])"
    r"|AIza"
)
_QUOTED = re.compile(r"'([^'\n]{4,300})'|\"([^\"\n]{4,300})\"|`([^`\n]{4,300})`")
_PROMPT_FIELDS = ("messages", "input", "system", "instructions", "prompt", "tools")


class _Sent(Protocol):
    @property
    def payload(self) -> bytes: ...

    @property
    def route(self) -> Any: ...


def message_in(body: bytes | None) -> str | None:
    """The error message in a provider's reply, from the shapes the providers write."""
    try:
        data = json.loads(body or b"")
        if isinstance(data, list):  # Google's OpenAI-style address wraps it in a list.
            data = data[0]
        error = data.get("error", data)
        found = error if isinstance(error, str) else error.get("message") or data.get("message")
    except (ValueError, KeyError, IndexError, TypeError, AttributeError, RecursionError):
        return None
    return found if isinstance(found, str) else None


def _strings(value: object) -> Iterator[str]:
    left = [value]
    while left:
        item = left.pop()
        if isinstance(item, str):
            yield item
        elif isinstance(item, dict):
            left.extend(item.values())
        elif isinstance(item, list):
            left.extend(item)


def _prompt(payload: bytes) -> str:
    try:
        data = json.loads(payload)
        return "\n".join(_strings([data.get(name) for name in _PROMPT_FIELDS]))
    except (ValueError, TypeError, AttributeError, RecursionError):
        return ""


def _without_echo(text: str, payload: bytes) -> str | None:
    prompt = _prompt(payload)
    if not prompt:
        return text
    text = _QUOTED.sub(lambda m: "…" if m[0][1:-1] in prompt else m[0], text)
    starts = range(0, max(len(text) - _ECHO + 1, 0), _ECHO // 3)
    return None if any(text[at : at + _ECHO] in prompt for at in starts) else text


def _identifier(chunk: str) -> bool:
    if _PREFIXED.match(chunk) or _UUID.fullmatch(chunk):
        return True
    return any(
        (len(part) >= 9 and part.isdigit())
        or (len(part) >= 32)
        or (len(part) >= 16 and not part.isalpha() and not part.isdigit())
        for part in re.split(r"[-_]", chunk)
    )


def _word(word: str) -> str:
    bare = word.strip("()[]{}<>,;:.!?'\"`")
    if "://" in bare or bare.lower().startswith("www."):
        return "[link]"
    host, slash, _ = bare.partition("/")
    if slash and "." in host and host.rsplit(".", 1)[1].isalpha():
        return "[link]"
    if "@" in bare:
        return "[address]"
    if "**" in bare:
        return "[id]"
    return _CHUNK.sub(lambda m: "[id]" if _identifier(m[0]) else m[0], word)


def said_by(exc: ProviderRefused, sent: _Sent) -> str | None:
    """The provider's reason without keys, ids, addresses, links or the request's own words."""
    text = exc.reason or message_in(exc.body)
    if not text:
        return None
    text = text[:_MOST_READ]
    key = getattr(sent.route, "api_key", "")
    if key:
        text = text.replace(key, "[key]")
    kept = _without_echo(text, sent.payload)
    if kept is None:
        return None
    cleaned = " ".join(
        _word(word) for word in "".join(c if c.isprintable() else " " for c in kept).split()
    )
    if len(cleaned) > MOST_REASON:
        cleaned = cleaned[:MOST_REASON].rsplit(" ", 1)[0] + "…"
    return cleaned or None
