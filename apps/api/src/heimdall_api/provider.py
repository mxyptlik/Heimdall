"""OpenRouter calls. Every failure says whether the call could have been billed."""

import json
import re
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

import httpx

from .formats import Format, cost_nanos
from .ledger import Usage
from .money import NANOS
from .pool import Model

# Refused before any model ran, so nothing was generated or billed.
REFUSED = {400, 401, 402, 403, 404, 413, 422, 429}
# The caller can act on these, so they see the provider's own explanation.
_EXPLAINED = {400, 413, 422}
_GENERATION = re.compile(r"gen-[0-9A-Za-z-]{1,120}")
MAX_REPLY_BYTES = 64 * 1024 * 1024


class ProviderRefused(Exception):
    """Certainly not billed."""

    def __init__(self, status: int | None, reason: str | None = None) -> None:
        super().__init__("provider refused the call")
        self.status = status
        self.reason = reason


class ProviderUncertain(Exception):
    """May have been billed."""


@dataclass(frozen=True)
class Upstream:
    """An accepted call whose reply is still arriving."""

    reply: httpx.Response
    generation_id: str | None


def _price(nanos: int) -> float:
    return float(Decimal(nanos) / NANOS)


def reason_given(content: bytes) -> str | None:
    try:
        message = json.loads(content)["error"]["message"]
    except (ValueError, KeyError, TypeError):
        return None
    return message[:500] if isinstance(message, str) else None


def host_rules(model: Model, *, allow_data_collection: bool) -> dict[str, Any]:
    """Refuse any host dearer than the hold allows for, or that keeps customers' data."""
    return {
        "max_price": {
            "prompt": _price(model.prices[0].input),
            "completion": _price(model.prices[0].output),
            "request": 0,
        },
        "data_collection": "allow" if allow_data_collection else "deny",
    }


class OpenRouter:
    def __init__(
        self, client: httpx.AsyncClient, base_url: str, key: str, idle_timeout_s: float
    ) -> None:
        self._client = client
        self._base = base_url
        self._headers = {"Authorization": f"Bearer {key}"}
        self._idle = idle_timeout_s

    async def open(self, fmt: Format, body: bytes, *, stream: bool) -> Upstream:
        """Send a call and wait until the provider accepts or refuses it."""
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
        )
        try:
            reply = await self._client.send(request, stream=True)
        except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout) as exc:
            raise ProviderRefused(None) from exc
        except httpx.HTTPError as exc:
            raise ProviderUncertain from exc
        if reply.status_code == 200:
            found = reply.headers.get("x-generation-id", "")
            return Upstream(reply, found if _GENERATION.fullmatch(found) else None)
        try:
            content = await read_all(reply) if reply.status_code in _EXPLAINED else b""
        except ProviderUncertain:
            content = b""
        finally:
            await reply.aclose()
        if reply.status_code in REFUSED:
            raise ProviderRefused(reply.status_code, reason_given(content))
        raise ProviderUncertain

    async def look_up(self, generation_id: str) -> Usage | None:
        """Ask what a finished call really cost. None means not known yet."""
        try:
            reply = await self._client.get(
                f"{self._base}/generation",
                params={"id": generation_id},
                headers=self._headers,
                timeout=20,
            )
            data = json.loads(reply.content, parse_float=Decimal)["data"]
            cost = cost_nanos(data["total_cost"])
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            return None
        if reply.status_code != 200 or cost is None:
            return None

        def count(name: str) -> int | None:
            value = data.get(name)
            return value if type(value) is int and 0 <= value < 2**62 else None

        model = data.get("model")
        return Usage(
            cost_nanos=cost,
            served_model=model[:300].replace("\x00", "") if isinstance(model, str) else None,
            input_tokens=count("native_tokens_prompt"),
            output_tokens=count("native_tokens_completion"),
            cache_read_tokens=count("native_tokens_cached"),
        )


async def read_all(reply: httpx.Response) -> bytes:
    content = bytearray()
    try:
        async for chunk in reply.aiter_bytes():
            content += chunk
            if len(content) > MAX_REPLY_BYTES:
                raise ProviderUncertain
    except httpx.HTTPError as exc:
        raise ProviderUncertain from exc
    return bytes(content)
