"""What a provider said when it refused, only when it is plainly safe to repeat.

It fails closed: at any doubt the whole reason is dropped and our own sentence stands.
Every provider's words go through `said_by`. Nothing else may quote them.
"""

import json
import re
import unicodedata
from typing import Any, Protocol
from urllib.parse import unquote

from .provider import ProviderRefused

MOST_REASON = 300
MOST_BODY = 16 * 1024
MOST_PAYLOAD = 256 * 1024
"""A larger request is not searched for echoes, so no reason is repeated for it."""
_WINDOW = 8
_ADAPTER_CUT = 500
"""Adapters cut a reason here, which could leave half of something private."""
_ESCAPED = re.compile(r"\\u([0-9a-fA-F]{4})")
_SPACES = re.compile(r"\\[ntr]")
# Every pattern reads a bounded run from each start, so it stays linear.
_PRIVATE = re.compile(
    r"@|://|www\.|\\|%|[(\[{<] ?at ?[)\]}>]|[a-z0-9-]\.[a-z]{2}|\d{4}|eyj|aiza|bearer"
    r"|project|tenant|consumer|organi[sz]ation|\borg\b|\bteam"
    r"|\b(?:sk|pk|rk|vck|key|acct|wrk|req|usr|cus)[-_:]"
)


class _Sent(Protocol):
    @property
    def payload(self) -> bytes: ...

    @property
    def route(self) -> Any: ...


def message_in(body: bytes | None) -> str | None:
    """The error message in a provider's reply. A large reply is not read."""
    if not body or len(body) > MOST_BODY:
        return None
    try:
        data = json.loads(body)
        if isinstance(data, list):  # Google's OpenAI-style address wraps it in a list.
            data = data[0]
        error = data.get("error", data)
        found = error if isinstance(error, str) else error.get("message") or data.get("message")
    except (ValueError, KeyError, IndexError, TypeError, AttributeError, RecursionError):
        return None
    return found if isinstance(found, str) else None


def _decoded(text: str) -> str:
    """Percent and unicode escapes read, one kind of each letter, single spaces."""
    text = unquote(unquote(text))
    text = _ESCAPED.sub(lambda m: chr(int(m[1], 16)), text)
    text = unicodedata.normalize("NFKC", _SPACES.sub(" ", text))
    return " ".join("".join(c if c.isprintable() else " " for c in text).split())


def _bare(text: str) -> str:
    """Only letters and digits, so that spacing and punctuation cannot hide a repeat."""
    return "".join(filter(str.isalnum, text.casefold()))


def _sent_strings(data: dict[str, Any]) -> tuple[list[str], str]:
    """Every string of the request but the model's name, and that name."""
    model = data.pop("model", "")
    found: list[str] = []
    left: list[tuple[str, object]] = list(data.items())
    while left:
        name, item = left.pop()
        if isinstance(item, str):
            if name not in ("role", "type"):
                found.append(item)
        elif isinstance(item, dict):
            found.extend(item)  # Names in a schema or a tool are the caller's words too.
            left.extend(item.items())
        elif isinstance(item, list):
            left.extend((name, each) for each in item)
        elif item is not None and not isinstance(item, bool):
            found.append(str(item))
    return found, model if isinstance(model, str) else ""


def _echoes(text: str, strings: list[str]) -> bool:
    said = _bare(text)
    sent = [_bare(_decoded(each)) for each in strings]
    whole = "\0".join(sent)
    if any(len(each) >= 4 and each in said for each in sent):
        return True
    if any(run in whole for run in re.findall(r"\d{3,}", text)):
        return True
    if any(_bare(quoted) in whole for quoted in re.findall(r"['\"`]([^'\"`]{3,80})['\"`]", text)):
        return True
    return any(said[at : at + _WINDOW] in whole for at in range(len(said) - _WINDOW + 1))


def _identifies(word: str) -> bool:
    """Whether a word could name an account, a key or a place."""
    word = word.strip("()[]{}<>,;:.!?'\"`")
    mixed = any(c.isdigit() for c in word) and any(c.isalpha() for c in word)
    return (
        len(word) >= 20
        or any(c in word for c in "_=+/*|")
        or (mixed and len(word) >= 8)
        or ("-" in word and len(word) >= 10)
        or sum(c.isdigit() for c in word) >= 6
    )


def _safe(text: str, sent: _Sent) -> str | None:
    if len(sent.payload) > MOST_PAYLOAD:
        return None
    try:
        strings, model = _sent_strings(json.loads(sent.payload))
    except (ValueError, TypeError, AttributeError, RecursionError):
        return None
    text = _decoded(text)
    if not text or len(text) > MOST_REASON:
        return None
    # The model the caller named is not private, though it may look like an identifier.
    rest = text
    for name in (f"models/{model}", model, model.rsplit("/", 1)[-1]):
        if len(name) >= 3:
            rest = rest.replace(name, " ")
    key = _bare(getattr(sent.route, "api_key", ""))
    said = _bare(text)
    if key and any(key[at : at + 6] in said for at in range(max(len(key) - 5, 1))):
        return None
    if _PRIVATE.search(rest.casefold()) or any(_identifies(word) for word in rest.split()):
        return None
    return None if _echoes(rest, strings) else text


def said_by(exc: ProviderRefused, sent: _Sent) -> str | None:
    """The provider's reason if nothing in it can be private. Worked out once per refusal."""
    if not hasattr(exc, "said"):
        text = message_in(exc.body)
        if text is None and exc.reason and len(exc.reason) < _ADAPTER_CUT:
            text = exc.reason
        short = text is not None and len(text) <= 2 * MOST_REASON
        exc.said = _safe(text, sent) if text is not None and short else None
    return exc.said
