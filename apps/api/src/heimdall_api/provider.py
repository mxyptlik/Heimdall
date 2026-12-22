"""OpenRouter calls. Every failure says whether the call could have been billed."""

import json
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

import httpx

from .config import Model
from .ledger import Usage
from .money import NANOS, usd_to_nanos

# Refused before any model ran, so nothing was generated or billed.
_REFUSED = {400, 401, 402, 403, 404, 413, 422, 429}


class ProviderRefused(Exception):
    """Certainly not billed."""

    def __init__(self, status: int | None) -> None:
        super().__init__("provider refused the call")
        self.status = status


class ProviderUncertain(Exception):
    """May have been billed."""


@dataclass(frozen=True)
class Completion:
    body: bytes
    usage: Usage | None
    """None when the provider did not report a usable cost."""


def _price(nanos: int) -> float:
    return float(Decimal(nanos) / NANOS)


def _count(value: Any) -> int | None:
    return value if type(value) is int and 0 <= value < 2**63 else None


def _text(value: Any) -> str | None:
    # PostgreSQL text cannot hold a NUL character.
    return value[:300].replace("\x00", "") if isinstance(value, str) else None


def read_usage(data: dict[str, Any]) -> Usage | None:
    usage = data.get("usage")
    if not isinstance(usage, dict) or type(usage.get("cost")) not in (int, Decimal):
        return None
    try:
        cost = usd_to_nanos(usage["cost"], round_up=True)
    except ValueError:
        return None
    return Usage(
        cost_nanos=cost,
        served_model=_text(data.get("model")),
        provider_request_id=_text(data.get("id")),
        input_tokens=_count(usage.get("prompt_tokens")),
        output_tokens=_count(usage.get("completion_tokens")),
    )


class OpenRouter:
    def __init__(self, client: httpx.AsyncClient, base_url: str, key: str) -> None:
        self._client = client
        self._url = f"{base_url}/chat/completions"
        self._headers = {"Authorization": f"Bearer {key}"}

    async def complete(self, model: Model, payload: dict[str, Any]) -> Completion:
        body = {
            **payload,
            "model": model.id,
            "stream": False,
            "usage": {"include": True},
            # Refuse any host dearer than the prices the hold was based on.
            "provider": {
                "max_price": {
                    "prompt": _price(model.input_nanos_per_million),
                    "completion": _price(model.output_nanos_per_million),
                }
            },
        }
        try:
            reply = await self._client.post(self._url, json=body, headers=self._headers)
        except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout) as exc:
            raise ProviderRefused(None) from exc
        except httpx.HTTPError as exc:
            raise ProviderUncertain from exc
        if reply.status_code in _REFUSED:
            raise ProviderRefused(reply.status_code)
        if reply.status_code != 200:
            raise ProviderUncertain
        try:
            data = json.loads(reply.content, parse_float=Decimal)
        except ValueError as exc:
            raise ProviderUncertain from exc
        if not isinstance(data, dict) or not data.get("choices"):
            raise ProviderUncertain
        return Completion(reply.content, read_usage(data))
