"""Vercel AI Gateway calls. Every failure says whether the call could have been billed."""

import asyncio
import json
import re
from decimal import Decimal
from typing import Any

import httpx

from .bounded import fetch
from .formats.base import Format, clean_text, cost_nanos
from .ledger import Usage
from .provider import (
    MAX_REPLY_BYTES,
    ProviderRefused,
    ProviderUncertain,
    Upstream,
    payment_status,
    read_all,
)

DEFAULT_BASE_URL = "https://ai-gateway.vercel.sh/v1"

# Statuses that mean Vercel AI Gateway rejected the call before any model ran.
# From https://vercel.com/docs/ai-gateway/sdks-and-apis/openai-chat-completions and
# https://vercel.com/docs/ai-gateway/sdks-and-apis/rest-api#error-responses:
# 400 invalid request, 401 authentication failed, 402 no credit or budget reached,
# 403 forbidden, 404 model or endpoint not found, 429 rate limit exceeded, and
# 503 a backing service is unavailable. 413 and 422 are standard pre-billing
# request validation errors. 500 and other gateway errors stay uncertain.
REFUSED = {400, 401, 402, 403, 404, 413, 422, 429, 503}

_PATHS = {"chat": "/chat/completions", "responses": "/responses"}
# The documented Vercel request id response header:
# https://vercel.com/docs/headers/response-headers#x-vercel-id
_REQUEST_ID = re.compile(r"[A-Za-z0-9._:-]{1,200}")
MAX_REASON = 500


def _path(fmt: Format) -> str:
    try:
        return _PATHS[fmt.name]
    except KeyError as exc:
        raise ValueError(f"Vercel AI Gateway does not support {fmt.name!r}") from exc


def _without_openrouter_rules(body: bytes) -> bytes:
    """OpenRouter-only routing fields are not understood by Vercel AI Gateway."""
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


def reason_given(content: bytes) -> str | None:
    """The error message in Vercel AI Gateway's reply, when it sent one."""
    try:
        data = json.loads(content)
    except (ValueError, TypeError, RecursionError):
        return None
    if not isinstance(data, dict):
        return None
    error = data.get("error")
    message: Any = None
    if isinstance(error, dict):
        message = error.get("message")
    elif isinstance(error, str):
        message = error
    if message is None:
        message = data.get("message")
    if not isinstance(message, str):
        return None
    return message[:MAX_REASON]


def _request_id(value: str) -> str | None:
    return value if _REQUEST_ID.fullmatch(value) else None


class VercelAdapter:
    def __init__(
        self,
        client: httpx.AsyncClient,
        base_url: str,
        api_key: str,
        idle_timeout_s: float,
    ) -> None:
        self._client = client
        self._base = (base_url or DEFAULT_BASE_URL).rstrip("/")
        self._headers = {"Authorization": f"Bearer {api_key}"}
        self._idle = idle_timeout_s

    async def open(
        self, fmt: Format, body: bytes, *, stream: bool, sent: asyncio.Event | None = None
    ) -> Upstream:
        """Send a call and wait until Vercel AI Gateway accepts or refuses it.

        `sent` is set just before the first byte goes out. Until then nothing can be billed.
        """
        path = _path(fmt)
        started = sent or asyncio.Event()

        async def watch(step: str, _: dict[str, Any]) -> None:
            if step.endswith("send_request_headers.started"):
                started.set()

        payload = _without_openrouter_rules(body)
        # Without streaming nothing arrives until the end, so only the overall limit applies.
        timeout = httpx.Timeout(self._idle if stream else None, connect=10, pool=30)
        request = self._client.build_request(
            "POST",
            self._base + path,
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
        request_id = _request_id(reply.headers.get("x-vercel-id", "").strip())
        status = reply.status_code
        if status == 200:
            return Upstream(reply, request_id)
        reply_headers = dict(reply.headers)
        try:
            content = await read_all(reply)
        except ProviderUncertain:
            content = b""
        finally:
            await reply.aclose()
        if status in REFUSED:
            status = payment_status(status, content)
            raise ProviderRefused(
                status,
                None if status == 402 else reason_given(content),
                headers=reply_headers,
                body=content or None,
            )
        raise ProviderUncertain(request_id)

    async def look_up(self, generation_id: str) -> Usage | None:
        """Ask what a finished generation really cost. None means not known yet."""
        try:
            reply, content = await fetch(
                self._client,
                "GET",
                f"{self._base}/generation",
                MAX_REPLY_BYTES,
                params={"id": generation_id},
                headers=self._headers,
                timeout=20,
            )
        except httpx.HTTPError:
            return None
        if reply.status_code != 200:
            return None
        try:
            payload = json.loads(content or b"", parse_float=Decimal)
        except (ValueError, TypeError, RecursionError):
            return None
        if not isinstance(payload, dict):
            return None
        data = payload.get("data")
        if not isinstance(data, dict):
            return None
        cost = cost_nanos(data.get("total_cost"))
        if cost is None:
            return None

        def count(name: str) -> int | None:
            value = data.get(name)
            return value if type(value) is int and 0 <= value < 2**62 else None

        input_tokens = count("native_tokens_prompt")
        if input_tokens is None:
            input_tokens = count("tokens_prompt")
        output_tokens = count("native_tokens_completion")
        if output_tokens is None:
            output_tokens = count("tokens_completion")
        return Usage(
            cost_nanos=cost,
            served_model=clean_text(data.get("model")),
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cache_read_tokens=count("native_tokens_cached"),
            cache_write_tokens=count("native_tokens_cache_creation"),
        )


def make_adapter(client: httpx.AsyncClient, route: object, idle_timeout_s: float) -> VercelAdapter:
    """Build the Vercel AI Gateway request sender for one routed call."""
    base_url = getattr(route, "base_url", DEFAULT_BASE_URL)
    api_key = getattr(route, "api_key", "")
    return VercelAdapter(
        client,
        str(base_url or DEFAULT_BASE_URL),
        str(api_key),
        idle_timeout_s,
    )
