"""Anthropic Messages adapter: direct calls to Anthropic's API with safe error classification."""

import asyncio
import json
import re
import uuid
from typing import Any, Protocol, cast

import httpx

from .connections import auth_headers, provider_of
from .formats.base import Format
from .ledger import Usage
from .provider import ProviderRefused, ProviderUncertain, Upstream, read_all

DEFAULT_BASE_URL = "https://api.anthropic.com/v1"
# Anthropic's own errors are explained for statuses the caller can fix.
# https://platform.claude.com/docs/en/api/errors
_EXPLAINED = {400, 413, 422}
# Bodies read for explanations and for limit classification.
_READ = {*_EXPLAINED, 401, 402, 403, 404, 429}
# Rejected before any model ran. 500, 502, 503 and 504 stay uncertain.
_REFUSED = {400, 401, 402, 403, 404, 409, 413, 422, 429, 529}
_REQUEST_ID = re.compile(r"[0-9A-Za-z_.:-]{1,120}")


class _Route(Protocol):
    provider: str
    base_url: str
    api_key: str
    session: str | None
    connection_id: uuid.UUID | None


def _without_openrouter_fields(body: bytes) -> bytes:
    """Drop OpenRouter-only routing fields, leaving already-clean bytes untouched."""
    try:
        data = json.loads(body)
    except (ValueError, TypeError, RecursionError):
        return body
    if not isinstance(data, dict):
        return body
    if "provider" not in data and "plugins" not in data:
        return body
    data.pop("provider", None)
    data.pop("plugins", None)
    return json.dumps(data, separators=(",", ":")).encode()


def _reason_given(content: bytes) -> str | None:
    """The provider's own explanation, capped, when it wrote an Anthropic error object."""
    try:
        data: Any = json.loads(content)
    except (ValueError, TypeError, RecursionError):
        return None
    if not isinstance(data, dict):
        return None
    error = data.get("error")
    if not isinstance(error, dict):
        return None
    message = error.get("message")
    return message[:500] if isinstance(message, str) else None


class AnthropicAdapter:
    def __init__(
        self,
        client: httpx.AsyncClient,
        base_url: str,
        api_key: str,
        idle_timeout_s: float,
    ) -> None:
        self._client = client
        self._base = (base_url or DEFAULT_BASE_URL).rstrip("/")
        self._headers = auth_headers(provider_of("anthropic"), api_key)
        self._idle = idle_timeout_s

    async def open(
        self, fmt: Format, body: bytes, *, stream: bool, sent: asyncio.Event | None = None
    ) -> Upstream:
        if fmt.name != "messages":
            raise ValueError("Anthropic only supports the messages format")
        started = sent or asyncio.Event()

        async def watch(step: str, _: dict[str, Any]) -> None:
            if step.endswith("send_request_headers.started"):
                started.set()

        # Without streaming nothing arrives until the end, so only the overall limit applies.
        timeout = httpx.Timeout(self._idle if stream else None, connect=10, pool=30)
        request = self._client.build_request(
            "POST",
            self._base + "/messages",
            content=_without_openrouter_fields(body),
            headers={
                **self._headers,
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
            raise (ProviderUncertain() if started.is_set() else ProviderRefused(None)) from exc
        found = reply.headers.get("request-id", "")
        generation = found if _REQUEST_ID.fullmatch(found) else None
        status = reply.status_code
        if status == 200:
            return Upstream(reply, generation)
        reply_headers = dict(reply.headers)
        try:
            content = await read_all(reply) if status in _READ else b""
        except ProviderUncertain:
            content = b""
        finally:
            await reply.aclose()
        if status in _REFUSED:
            reason = _reason_given(content) if status in _EXPLAINED else None
            raise ProviderRefused(
                status,
                reason,
                headers=reply_headers,
                body=content or None,
            )
        raise ProviderUncertain(generation)

    async def look_up(self, generation_id: str) -> Usage | None:
        return None


def make_adapter(
    client: httpx.AsyncClient, route: object, idle_timeout_s: float
) -> AnthropicAdapter:
    typed = cast(_Route, route)
    return AnthropicAdapter(client, typed.base_url, typed.api_key, idle_timeout_s)
