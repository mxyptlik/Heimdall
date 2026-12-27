"""OpenAI calls that say whether the call could have been billed."""

import asyncio
import json
import re
import uuid
from typing import Any, Protocol, cast

import httpx

from .formats.base import Format
from .formats.chat import Chat
from .ledger import Usage
from .provider import ProviderRefused, ProviderUncertain, Upstream, read_all

DEFAULT_BASE_URL = "https://api.openai.com/v1"

# Statuses OpenAI only returns before a model starts, so nothing was generated or billed.
# https://platform.openai.com/docs/guides/error-codes
REFUSED = {400, 401, 402, 403, 404, 409, 413, 422, 429, 503}
# The caller can act on these, so they see the provider's own explanation.
_EXPLAINED = {400, 413, 422}
# Bodies read for explanations and for limit classification.
_READ = {*_EXPLAINED, 401, 402, 403, 404, 429}
_REQUEST_ID = re.compile(r"[0-9A-Za-z_.:-]{1,120}")
_FORMATS = {"chat": "/chat/completions", "responses": "/responses"}


class _Route(Protocol):
    provider: str
    base_url: str
    api_key: str
    session: str | None
    connection_id: uuid.UUID | None


class OpenAIAdapter:
    def __init__(self, client: httpx.AsyncClient, route: _Route, idle_timeout_s: float) -> None:
        self._client = client
        self._provider = route.provider
        self._base = (route.base_url or DEFAULT_BASE_URL).rstrip("/")
        self._key = route.api_key
        self._idle = idle_timeout_s

    async def open(
        self, fmt: Format, body: bytes, *, stream: bool, sent: asyncio.Event | None = None
    ) -> Upstream:
        """Send a call and wait until OpenAI accepts or refuses it.

        `sent` is set just before the first byte goes out. Until then nothing can be billed.
        """
        path = _FORMATS.get(fmt.name)
        if path is None:
            raise ValueError(f"OpenAI does not support the {fmt.name!r} format")
        started = sent or asyncio.Event()

        async def watch(step: str, _: dict[str, Any]) -> None:
            if step.endswith("send_request_headers.started"):
                started.set()

        payload = _for_openai(body, chat=fmt.name == "chat" and self._provider == "openai")
        # Without streaming nothing arrives until the end, so only the overall limit applies.
        timeout = httpx.Timeout(self._idle if stream else None, connect=10, pool=30)
        request = self._client.build_request(
            "POST",
            self._base + path,
            content=payload,
            headers={
                "Authorization": f"Bearer {self._key}",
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
        found = reply.headers.get("x-request-id", "")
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
        if status in REFUSED:
            reason = _reason_given(content) if status in _EXPLAINED else None
            raise ProviderRefused(
                status,
                reason=reason,
                headers=reply_headers,
                body=content or None,
            )
        # Ambiguous 5xx and timeouts may have run the model, so they are not called refused.
        raise ProviderUncertain(generation)

    async def look_up(self, generation_id: str) -> Usage | None:
        """OpenAI has no generation cost lookup endpoint."""
        return None


def make_adapter(client: httpx.AsyncClient, route: object, idle_timeout_s: float) -> OpenAIAdapter:
    return OpenAIAdapter(client, cast(_Route, route), idle_timeout_s)


def _reason_given(content: bytes) -> str | None:
    try:
        message = json.loads(content)["error"]["message"]
    except (ValueError, KeyError, TypeError, RecursionError):
        return None
    return message[:500] if isinstance(message, str) else None


def _for_openai(body: bytes, *, chat: bool) -> bytes:
    """Drop OpenRouter-only routing fields, and use OpenAI's own names in chat calls."""
    try:
        data = json.loads(body)
    except (ValueError, TypeError, RecursionError):
        return body
    if not isinstance(data, dict):
        return body
    changed = "provider" in data or "plugins" in data
    data.pop("provider", None)
    data.pop("plugins", None)
    if chat:
        changed = Chat.for_openai(data) or changed
    return json.dumps(data, separators=(",", ":")).encode() if changed else body
