"""OpenCode Go: OpenAI-compatible chat with a session header per conversation."""

import asyncio
import json
import re
import uuid
from typing import Any, Protocol, cast

import httpx

from .formats.base import Format
from .ledger import Usage
from .provider import ProviderRefused, ProviderUncertain, Upstream, read_all

DEFAULT_BASE_URL = "https://opencode.ai/inference/go/openai/v1"
# Request errors are rejected before a model runs. 408 and 5xx may be mid-call.
REFUSED_STATUSES = frozenset({400, 401, 402, 403, 404, 405, 409, 410, 413, 415, 422, 429})
PLAN_LIMIT_STATUSES = frozenset({402, 403, 429})
_PLAN_WORDS = re.compile(r"limit|quota|plan", re.IGNORECASE)
_EMPTY_REASONS = {
    402: "plan limit or quota exceeded",
    403: "plan limit or subscription required",
    429: "rate limit or plan quota reached",
}


class _Route(Protocol):
    base_url: str
    api_key: str
    session: str | None


def _without_openrouter_fields(body: bytes) -> bytes:
    """Drop routing fields that only OpenRouter understands, else keep the bytes as sent."""
    try:
        data = json.loads(body)
    except (ValueError, TypeError, RecursionError):
        return body
    if not isinstance(data, dict):
        return body
    if "provider" in data or "plugins" in data:
        data.pop("provider", None)
        data.pop("plugins", None)
        return json.dumps(data, separators=(",", ":")).encode()
    return body


def _text(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    cleaned = value.replace("\x00", "")[:500].strip()
    return cleaned or None


def _error_reason(content: bytes, status: int) -> str | None:
    try:
        data = json.loads(content)
    except (ValueError, TypeError, RecursionError):
        data = None
    reason: str | None = None
    if isinstance(data, dict):
        error = data.get("error")
        if isinstance(error, dict):
            reason = (
                _text(error.get("message")) or _text(error.get("type")) or _text(error.get("code"))
            )
        elif isinstance(error, str):
            reason = _text(error)
        if reason is None:
            reason = _text(data.get("message")) or _text(data.get("type"))
    if reason is None:
        return _EMPTY_REASONS.get(status)
    if status in PLAN_LIMIT_STATUSES and not _PLAN_WORDS.search(reason):
        return f"plan limit: {reason}"
    return reason


class OpenCodeGoAdapter:
    def __init__(
        self,
        client: httpx.AsyncClient,
        base_url: str,
        api_key: str,
        session: str | None,
        idle_timeout_s: float,
    ) -> None:
        self._client = client
        self._base = (base_url or DEFAULT_BASE_URL).rstrip("/")
        self._authorization = f"Bearer {api_key}"
        self._session = session or None
        self._idle = idle_timeout_s

    async def open(
        self, fmt: Format, body: bytes, *, stream: bool, sent: asyncio.Event | None = None
    ) -> Upstream:
        if fmt.name != "chat":
            raise ValueError(f"OpenCode Go only serves chat completions, not {fmt.name}")
        started = sent or asyncio.Event()

        async def watch(step: str, _: dict[str, Any]) -> None:
            if step.endswith("send_request_headers.started"):
                started.set()

        session = self._session or f"heimdall-{uuid.uuid4().hex}"
        timeout = httpx.Timeout(self._idle if stream else None, connect=10, pool=30)
        request = self._client.build_request(
            "POST",
            self._base + fmt.path,
            content=_without_openrouter_fields(body),
            headers={
                "Authorization": self._authorization,
                "x-opencode-session": session,
                "Content-Type": "application/json",
                "Accept-Encoding": "identity",
            },
            timeout=timeout,
            extensions={"trace": watch},
        )
        try:
            reply = await self._client.send(request, stream=True)
        except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout) as exc:
            raise ProviderRefused(None) from exc
        except httpx.HTTPError as exc:
            raise (ProviderUncertain(None) if started.is_set() else ProviderRefused(None)) from exc
        status = reply.status_code
        if status == 200:
            return Upstream(reply, None)
        reply_headers = dict(reply.headers)
        try:
            content = await read_all(reply)
        except ProviderUncertain:
            content = b""
        finally:
            await reply.aclose()
        if status in REFUSED_STATUSES:
            raise ProviderRefused(
                status, reason=_error_reason(content, status), headers=reply_headers
            )
        raise ProviderUncertain(None)

    async def look_up(self, generation_id: str) -> Usage | None:
        return None


def make_adapter(
    client: httpx.AsyncClient, route: object, idle_timeout_s: float
) -> OpenCodeGoAdapter:
    found = cast(_Route, route)
    return OpenCodeGoAdapter(
        client,
        found.base_url,
        found.api_key,
        found.session,
        idle_timeout_s,
    )
