"""OpenRouter calls. Every failure says whether the call could have been billed."""

import asyncio
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

import httpx

from .bounded import Unreadable, decoded, fetch
from .formats import Format, clean_text, cost_nanos
from .ledger import Usage
from .money import NANOS
from .pool import Model

# Refused before any model ran, so nothing was generated or billed.
# OpenRouter answers with an error status only if the model never started:
# https://openrouter.ai/docs/api_reference/errors-and-debugging
REFUSED = {400, 401, 402, 403, 404, 413, 422, 429, 503}
# The caller can act on these, so they see the provider's own explanation.
_EXPLAINED = {400, 413, 422}
# How OpenRouter says that no host of a model fits the privacy rule.
_PRIVACY = re.compile(r"\bdata policy\b", re.IGNORECASE)
_GENERATION = re.compile(r"gen-[0-9A-Za-z-]{1,120}")
MAX_REPLY_BYTES = 64 * 1024 * 1024


# Error types and codes by which a provider says the account has no money left.
_NO_CREDIT = frozenset(
    {
        "billing_error",
        "credit_balance_exhausted",
        "credits_exhausted",
        "creditserror",
        "insufficient_balance",
        "insufficient_credits",
        "insufficient_funds",
        "insufficient_quota",
        "payment_required",
    }
)


def payment_status(status: int, body: bytes) -> int:
    """402 when the error's type or code says that money ran out, else the status as sent.

    Only those two fields count: a message may repeat the caller's own words.
    """
    if status not in (400, 401, 403):
        return status
    try:
        data = json.loads(body)
        if isinstance(data, list):  # Google's OpenAI-style address wraps it in a list.
            data = data[0]
        error = data["error"]
        said = (error.get("type"), error.get("code"))
    except (ValueError, KeyError, IndexError, TypeError, AttributeError, RecursionError):
        return status
    known = any(isinstance(word, str) and word.lower() in _NO_CREDIT for word in said)
    return 402 if known else status


class ProviderRefused(Exception):
    """Certainly not billed."""

    said: str | None
    """The reason once checked for repeating; set by `refusal.said_by`, absent until then."""

    def __init__(
        self,
        status: int | None,
        reason: str | None = None,
        *,
        privacy: bool = False,
        headers: Mapping[str, str] | None = None,
        body: bytes | None = None,
    ) -> None:
        super().__init__("provider refused the call")
        self.status = status
        self.reason = reason
        self.privacy = privacy
        """Whether the privacy rule left the model without a host."""
        self.headers = {str(name).lower(): str(value) for name, value in (headers or {}).items()}
        """Provider response headers, for limit-observation metadata such as Retry-After."""
        self.body = body
        """The provider's error body for limit classification only. Never logged or stored raw."""


class ProviderUncertain(Exception):
    """May have been billed. With an id, the real cost can be asked for later."""

    def __init__(self, generation_id: str | None = None) -> None:
        super().__init__("the provider's answer is unclear")
        self.generation_id = generation_id


@dataclass(frozen=True)
class Upstream:
    """An accepted call whose reply is still arriving."""

    reply: httpx.Response
    generation_id: str | None


def _price(nanos: int) -> float:
    return float(Decimal(nanos) / NANOS)


def _own_error(content: bytes, status: int) -> bool:
    """Whether OpenRouter itself wrote this error, rather than something in front of it."""
    try:
        return bool(json.loads(content)["error"]["code"] == status)
    except (ValueError, KeyError, TypeError, RecursionError):
        return False


def reason_given(content: bytes) -> str | None:
    try:
        message = json.loads(content)["error"]["message"]
    except (ValueError, KeyError, TypeError, RecursionError):
        return None
    return message[:500] if isinstance(message, str) else None


def data_rule(no_training: bool) -> str:
    """OpenRouter's name for the customer's choice about hosts that store or train on prompts."""
    return "deny" if no_training else "allow"


def host_rules(model: Model, *, no_training: bool) -> dict[str, Any]:
    """Refuse any host dearer than the hold allows for, or that the customer does not want."""
    return {
        "max_price": {
            "prompt": _price(model.prices[0].input),
            "completion": _price(model.prices[0].output),
            "request": 0,
        },
        "data_collection": data_rule(no_training),
    }


class OpenRouter:
    def __init__(
        self,
        client: httpx.AsyncClient,
        base_url: str,
        key: str,
        idle_timeout_s: float,
        *,
        headers: dict[str, str] | None = None,
        extra_headers: dict[str, str] | None = None,
        look_up_cost: bool = True,
        clean_body: bool = False,
    ) -> None:
        self._client = client
        self._base = base_url
        self._headers = {"Authorization": f"Bearer {key}"} if headers is None else dict(headers)
        if extra_headers:
            self._headers.update(extra_headers)
        self._idle = idle_timeout_s
        self._look_up_cost = look_up_cost
        self._clean_body = clean_body

    async def open(
        self, fmt: Format, body: bytes, *, stream: bool, sent: asyncio.Event | None = None
    ) -> Upstream:
        """Send a call and wait until the provider accepts or refuses it.

        `sent` is set just before the first byte goes out. Until then nothing can be billed.
        """
        started = sent or asyncio.Event()

        async def watch(step: str, _: dict[str, Any]) -> None:
            if step.endswith("send_request_headers.started"):
                started.set()

        if self._clean_body:
            payload = _without_openrouter_rules(body)
        else:
            payload = body
        # Without streaming nothing arrives until the end, so only the overall limit applies.
        timeout = httpx.Timeout(self._idle if stream else None, connect=10, pool=30)
        request = self._client.build_request(
            "POST",
            self._base + fmt.path,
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
        found = reply.headers.get("x-generation-id", "")
        generation = found if _GENERATION.fullmatch(found) else None
        status = reply.status_code
        if status == 200:
            return Upstream(reply, generation)
        reply_headers = dict(reply.headers)
        try:
            content = await read_all(reply) if status in {*REFUSED, 502} else b""
        except ProviderUncertain:
            content = b""
        finally:
            await reply.aclose()
        never_ran = status in REFUSED or (status == 502 and _own_error(content, status))
        if never_ran and (status < 500 or generation is None):
            reason = reason_given(content)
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
        if not self._look_up_cost:
            return None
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
        except (httpx.HTTPError, ValueError, KeyError, TypeError, RecursionError):
            return None
        if reply.status_code != 200 or cost is None:
            return None

        def count(name: str) -> int | None:
            value = data.get(name)
            return value if type(value) is int and 0 <= value < 2**62 else None

        model = data.get("model")
        return Usage(
            cost_nanos=cost,
            served_model=clean_text(model),
            input_tokens=count("native_tokens_prompt"),
            output_tokens=count("native_tokens_completion"),
            cache_read_tokens=count("native_tokens_cached"),
        )


def _without_openrouter_rules(body: bytes) -> bytes:
    """OpenRouter-only routing fields are not understood by other providers."""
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


async def read_all(reply: httpx.Response) -> bytes:
    content = bytearray()
    try:
        async for chunk in decoded(reply, MAX_REPLY_BYTES):
            content += chunk
    except (httpx.HTTPError, Unreadable) as exc:
        raise ProviderUncertain from exc
    return bytes(content)
