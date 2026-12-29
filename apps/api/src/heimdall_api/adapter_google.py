"""Google AI Studio (Gemini API) over its OpenAI-compatible Chat Completions endpoint."""

import asyncio
import json
import uuid
from typing import Any, Protocol, cast

import httpx

from .connections import auth_headers, provider_of
from .formats.base import Format
from .ledger import Usage
from .provider import ProviderRefused, ProviderUncertain, Upstream, payment_status, read_all

PROVIDER = "google-ai-studio"
DEFAULT_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai"
_CHAT_PATH = "/chat/completions"

# Gemini API error reference:
# https://ai.google.dev/gemini-api/docs/api-errors?generate-content=true#error-schema
# Errors are {"error": {"code": <http status>, "message": <text>, "status": <gRPC name>}}.
# These HTTP statuses mean the provider rejected the call before a model could bill for it.
REFUSED = {400, 401, 402, 403, 404, 413, 422, 429, 503}


class Route(Protocol):
    provider: str
    base_url: str
    api_key: str
    session: str | None
    connection_id: uuid.UUID | None


def _error_parts(content: bytes) -> tuple[str | None, str | None]:
    """Google's gRPC status name and human-readable message, when it wrote the error."""
    try:
        error = json.loads(content)["error"]
    except (ValueError, KeyError, TypeError, RecursionError):
        return None, None
    if not isinstance(error, dict):
        return None, None
    status = error.get("status")
    message = error.get("message")
    return (
        status[:100] if isinstance(status, str) else None,
        message[:500] if isinstance(message, str) else None,
    )


def _without_openrouter_fields(body: bytes) -> bytes:
    """Gemini's OpenAI-compatible endpoint does not accept OpenRouter's routing fields."""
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


class GoogleAdapter:
    def __init__(
        self,
        client: httpx.AsyncClient,
        base_url: str,
        api_key: str,
        idle_timeout_s: float,
        *,
        headers: dict[str, str] | None = None,
    ) -> None:
        self._client = client
        self._base = (base_url or DEFAULT_BASE_URL).rstrip("/")
        self._headers = (
            auth_headers(provider_of(PROVIDER), api_key) if headers is None else dict(headers)
        )
        self._idle = idle_timeout_s

    async def open(
        self, fmt: Format, body: bytes, *, stream: bool, sent: asyncio.Event | None = None
    ) -> Upstream:
        if fmt.name != "chat":
            raise ValueError(f"Google AI Studio does not support the {fmt.name} format")
        started = sent or asyncio.Event()

        async def watch(step: str, _: dict[str, Any]) -> None:
            if step.endswith("send_request_headers.started"):
                started.set()

        payload = _without_openrouter_fields(body)
        # Without streaming nothing arrives until the end, so only the overall limit applies.
        timeout = httpx.Timeout(self._idle if stream else None, connect=10, pool=30)
        request = self._client.build_request(
            "POST",
            self._base + _CHAT_PATH,
            content=payload,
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
        status_name, message = _error_parts(content)
        certainly_unbilled = status in REFUSED and not (
            status == 503 and status_name not in (None, "UNAVAILABLE")
        )
        if certainly_unbilled:
            status = payment_status(status, content)
            reason = None if status == 402 else message
            raise ProviderRefused(status, reason, headers=reply_headers, body=content or None)
        raise ProviderUncertain(None)

    async def look_up(self, generation_id: str) -> Usage | None:
        return None


def make_adapter(client: httpx.AsyncClient, route: object, idle_timeout_s: float) -> GoogleAdapter:
    found = cast(Route, route)
    return GoogleAdapter(
        client,
        found.base_url,
        found.api_key,
        idle_timeout_s,
        headers=auth_headers(provider_of(found.provider), found.api_key),
    )
