"""OpenRouter serving adapter: bearer auth, all three formats and exact cost lookup."""

import asyncio
import json
import re
from decimal import Decimal
from typing import Any

import httpx

from .bounded import fetch
from .formats.base import Format, clean_text, cost_nanos, count
from .ledger import Usage
from .provider import MAX_REPLY_BYTES, ProviderRefused, ProviderUncertain, Upstream, read_all

DEFAULT_BASE_URL = "https://openrouter.ai/api/v1"
# Refused before any model ran, so nothing was generated or billed.
REFUSED = {400, 401, 402, 403, 404, 413, 422, 429, 503}
# The caller can act on these, so they see the provider's own explanation.
_EXPLAINED = {400, 413, 422}
# Bodies read for explanations and for limit metadata such as metadata.resets_at.
_READ = {*_EXPLAINED, 401, 402, 403, 404, 429, 502}
# How OpenRouter says that no host of a model fits the privacy rule.
_PRIVACY = re.compile(r"\bdata policy\b", re.IGNORECASE)
_GENERATION = re.compile(r"gen-[0-9A-Za-z-]{1,120}")


def _own_error(content: bytes, status: int) -> bool:
    """Whether OpenRouter itself wrote this error, rather than something in front of it."""
    try:
        return bool(json.loads(content)["error"]["code"] == status)
    except (ValueError, KeyError, TypeError, RecursionError):
        return False


def _reason_given(content: bytes) -> str | None:
    try:
        message = json.loads(content)["error"]["message"]
    except (ValueError, KeyError, TypeError, RecursionError):
        return None
    return message[:500] if isinstance(message, str) else None


class OpenRouterAdapter:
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
        """Send a call and wait until OpenRouter accepts or refuses it.

        `sent` is set just before the first byte goes out. Until then nothing can be billed.
        """
        started = sent or asyncio.Event()

        async def watch(step: str, _: dict[str, Any]) -> None:
            if step.endswith("send_request_headers.started"):
                started.set()

        # Without streaming nothing arrives until the end, so only the overall limit applies.
        timeout = httpx.Timeout(self._idle if stream else None, connect=10, pool=30)
        request = self._client.build_request(
            "POST",
            self._base + fmt.path,
            content=body,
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
        found = reply.headers.get("x-generation-id", "")
        generation = found if _GENERATION.fullmatch(found) else None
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
        never_ran = status in REFUSED or (status == 502 and _own_error(content, status))
        if never_ran and (status < 500 or generation is None):
            reason = _reason_given(content)
            if status == 404:
                raise ProviderRefused(
                    404,
                    privacy=bool(_PRIVACY.search(reason or "")),
                    headers=reply_headers,
                    body=content or None,
                )
            raise ProviderRefused(
                status,
                reason if status in _EXPLAINED else None,
                headers=reply_headers,
                body=content or None,
            )
        raise ProviderUncertain(generation)

    async def look_up(self, generation_id: str) -> Usage | None:
        """Ask what a finished call really cost. None means not known yet."""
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
            data = json.loads(content or b"", parse_float=Decimal)["data"]
            cost = cost_nanos(data["total_cost"])
        except (httpx.HTTPError, ValueError, ArithmeticError, KeyError, TypeError, RecursionError):
            return None
        if reply.status_code != 200 or cost is None:
            return None
        return Usage(
            cost_nanos=cost,
            served_model=clean_text(data.get("model")),
            input_tokens=count(data.get("native_tokens_prompt")),
            output_tokens=count(data.get("native_tokens_completion")),
            cache_read_tokens=count(data.get("native_tokens_cached")),
        )


def make_adapter(
    client: httpx.AsyncClient, route: object, idle_timeout_s: float
) -> OpenRouterAdapter:
    base_url = getattr(route, "base_url", None)
    api_key = getattr(route, "api_key", None)
    return OpenRouterAdapter(
        client,
        base_url if isinstance(base_url, str) and base_url else DEFAULT_BASE_URL,
        api_key if isinstance(api_key, str) else "",
        idle_timeout_s,
    )
