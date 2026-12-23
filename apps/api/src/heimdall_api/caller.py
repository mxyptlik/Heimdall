"""Who is calling and in which conversation, read only from open standards.

Everything here is optional and none of it is trusted: it groups a workspace's own requests and
appears on their receipts. No agent is known by name.
"""

import re
from collections.abc import Mapping
from urllib.parse import unquote

# W3C Baggage allows 8192 bytes in total.
MAX_BAGGAGE = 8192
MAX_VALUE = 200
_TRACE = re.compile(r"[0-9a-f]{2}-(?!0{32})([0-9a-f]{32})-(?!0{16})[0-9a-f]{16}-[0-9a-f]{2}(-.*)?")
_PRODUCT = re.compile(r"[\w!#$%&'*+.^`|~-]{1,60}(/[\w!#$%&'*+.^`|~-]{1,40})?")


def baggage(header: str) -> dict[str, str]:
    """The W3C `baggage` header as names and values. Anything malformed is skipped."""
    found: dict[str, str] = {}
    if len(header) > MAX_BAGGAGE:
        return found
    for member in header.split(","):
        name, equals, value = member.split(";")[0].partition("=")
        text = _clean(unquote(value.strip()))
        if equals and name.strip() and text:
            found.setdefault(name.strip(), text)
    return found


def _clean(value: str) -> str:
    return "".join(c for c in value if c.isprintable())[:MAX_VALUE].strip()


def conversation(headers: Mapping[str, str]) -> str | None:
    """The caller's name for this conversation, if a header gives one."""
    carried = baggage(headers.get("baggage", ""))
    for name in ("heimdall-session", "x-session-id"):
        if value := _clean(headers.get(name, "")):
            return value
    return carried.get("gen_ai.conversation.id") or carried.get("session.id")


def describe(headers: Mapping[str, str]) -> dict[str, str]:
    """What the request says about its sender, for the receipt."""
    carried = baggage(headers.get("baggage", ""))
    trace = _TRACE.fullmatch(headers.get("traceparent", "").strip())
    product = _PRODUCT.match(headers.get("user-agent", ""))
    known = {
        "agent": carried.get("gen_ai.agent.name"),
        "client": product.group(0) if product else None,
        "trace_id": trace.group(1) if trace else None,
    }
    return {name: value for name, value in known.items() if value}
