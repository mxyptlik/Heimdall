"""One HTTP adapter for every provider connection, chosen by a provider-to-factory registry."""

import asyncio
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Protocol

import httpx

from . import (
    adapter_anthropic,
    adapter_google,
    adapter_openai,
    adapter_opencode_go,
    adapter_opencode_zen,
    adapter_openrouter,
    adapter_vercel,
)
from .connections import provider_of
from .errors import ApiError
from .formats.base import Format
from .ledger import Usage
from .provider import Upstream


class Adapter(Protocol):
    """The request sender interface shared by every provider adapter."""

    async def open(
        self, fmt: Format, body: bytes, *, stream: bool, sent: asyncio.Event | None = None
    ) -> Upstream: ...

    async def look_up(self, generation_id: str) -> Usage | None: ...


@dataclass(frozen=True)
class Route:
    """Where one chosen model is sent, and the provider key that pays for it."""

    connection_id: uuid.UUID | None
    provider: str
    base_url: str
    api_key: str = field(repr=False)
    session: str | None = None


# Providers whose adapter can ask what a finished call cost. The others always answer None.
LOOKUP_PROVIDERS = frozenset({"openrouter", "vercel"})

AdapterFactory = Callable[[httpx.AsyncClient, Route, float], Adapter]


ADAPTER_FACTORIES: dict[str, AdapterFactory] = {
    "openrouter": adapter_openrouter.make_adapter,
    "openai": adapter_openai.make_adapter,
    "anthropic": adapter_anthropic.make_adapter,
    "google-ai-studio": adapter_google.make_adapter,
    "opencode-go": adapter_opencode_go.make_adapter,
    "opencode-zen": adapter_opencode_zen.make_adapter,
    "vercel": adapter_vercel.make_adapter,
}


def route_for(
    provider_name: str,
    api_key: str,
    *,
    connection_id: uuid.UUID | None = None,
    base_url: str | None = None,
    session: str | None = None,
) -> Route:
    provider = provider_of(provider_name)
    return Route(
        connection_id=connection_id,
        provider=provider.id,
        base_url=provider.base_url if base_url is None else base_url,
        api_key=api_key,
        session=session,
    )


def adapter_for(client: httpx.AsyncClient, route: Route, idle_timeout_s: float) -> Adapter:
    """Build the request sender for one routed call, never falling back to another provider."""
    provider = provider_of(route.provider)
    factory = ADAPTER_FACTORIES.get(provider.id)
    if factory is None:
        raise ApiError(
            500,
            "ADAPTER_UNAVAILABLE",
            "No adapter is available for that provider.",
        )
    return factory(client, route, idle_timeout_s)
