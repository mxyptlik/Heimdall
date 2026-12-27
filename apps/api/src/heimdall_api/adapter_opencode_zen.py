import asyncio
import json
import re
import uuid
from typing import Any, Protocol, cast

import httpx

from .connections import opencode_call
from .formats.base import Format
from .ledger import Usage
from .provider import ProviderRefused, ProviderUncertain, Upstream, payment_status, read_all

DEFAULT_BASE_URL = "https://opencode.ai/inference/openai/v1"
_REFUSED = frozenset({400, 401, 402, 403, 404, 405, 410, 413, 415, 422, 429})
_GENERATION = re.compile(r"gen-[0-9A-Za-z-]{1,120}")


class _Route(Protocol):
    base_url: str
    api_key: str
    session: str | None


class OpenCodeZenAdapter:
    def __init__(
        self,
        client: httpx.AsyncClient,
        base_url: str,
        api_key: str,
        idle_timeout_s: float,
        *,
        session: str | None = None,
    ) -> None:
        self._client = client
        self._base = (base_url or DEFAULT_BASE_URL).rstrip("/")
        self._headers = {
            "Authorization": f"Bearer {api_key}",
            "x-opencode-session": session if session else f"heimdall-{uuid.uuid4().hex}",
        }
        self._idle = idle_timeout_s

    async def open(
        self, fmt: Format, body: bytes, *, stream: bool, sent: asyncio.Event | None = None
    ) -> Upstream:
        url, extra = opencode_call(self._base, fmt.name, fmt.path)
        started = sent or asyncio.Event()

        async def watch(step: str, _: dict[str, Any]) -> None:
            if step.endswith("send_request_headers.started"):
                started.set()

        timeout = httpx.Timeout(self._idle if stream else None, connect=10, pool=30)
        request = self._client.build_request(
            "POST",
            url,
            content=_without_openrouter_rules(body),
            headers={
                **self._headers,
                **extra,
                "Content-Type": "application/json",
                "Accept-Encoding": "identity",
            },
            timeout=timeout,
            extensions={"trace": watch},
        )
        try:
            reply = await self._client.send(request, stream=True)
        except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout) as exc:
            if started.is_set():
                raise ProviderUncertain(None) from exc
            raise ProviderRefused(None) from exc
        except httpx.HTTPError as exc:
            raise (ProviderUncertain(None) if started.is_set() else ProviderRefused(None)) from exc
        found = reply.headers.get("x-generation-id", "")
        generation = found if _GENERATION.fullmatch(found) else None
        status = reply.status_code
        if status == 200:
            return Upstream(reply, generation)
        reply_headers = dict(reply.headers)
        try:
            content = await read_all(reply)
        except ProviderUncertain:
            content = b""
        finally:
            await reply.aclose()
        if status in _REFUSED:
            status = payment_status(status, content)
            reason = None if status == 402 else _reason(content)
            raise ProviderRefused(status, reason, headers=reply_headers, body=content or None)
        raise ProviderUncertain(generation)

    async def look_up(self, generation_id: str) -> Usage | None:
        return None


def make_adapter(
    client: httpx.AsyncClient, route: object, idle_timeout_s: float
) -> OpenCodeZenAdapter:
    found = cast(_Route, route)
    return OpenCodeZenAdapter(
        client,
        found.base_url,
        found.api_key,
        idle_timeout_s,
        session=found.session,
    )


def _reason(content: bytes) -> str | None:
    try:
        data = json.loads(content)
    except (ValueError, TypeError, RecursionError):
        return None
    if not isinstance(data, dict):
        return None
    error = data.get("error")
    if isinstance(error, dict):
        message = error.get("message")
        if isinstance(message, str) and message.strip():
            return _safe(message)
        kind = error.get("type")
        if isinstance(kind, str) and kind.strip():
            return _safe(kind)
    elif isinstance(error, str) and error.strip():
        return _safe(error)
    return None


def _safe(text: str) -> str:
    return text.replace("\x00", "")[:500]


def _without_openrouter_rules(body: bytes) -> bytes:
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
