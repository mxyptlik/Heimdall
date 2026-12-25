"""One HTTP adapter for every provider connection, with each provider's auth and wires."""

import uuid
from dataclasses import dataclass, field

import httpx

from .connections import Provider, auth_headers, provider_of
from .provider import OpenRouter


@dataclass(frozen=True)
class Route:
    """Where one chosen model is sent, and the provider key that pays for it."""

    connection_id: uuid.UUID | None
    provider: str
    base_url: str
    api_key: str = field(repr=False)
    session: str | None = None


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


def adapter_for(client: httpx.AsyncClient, route: Route, idle_timeout_s: float) -> OpenRouter:
    """Build the request sender for one routed call."""
    provider: Provider = provider_of(route.provider)
    extra: dict[str, str] = {}
    if provider.id in ("opencode-go", "opencode-zen"):
        # OpenCode's gateway expects a session id; a fresh one per call is valid.
        extra["x-opencode-session"] = route.session or f"heimdall-{uuid.uuid4().hex}"
    headers = auth_headers(provider, route.api_key)
    return OpenRouter(
        client,
        route.base_url,
        route.api_key,
        idle_timeout_s,
        headers=headers,
        extra_headers=extra or None,
        look_up_cost=provider.id == "openrouter",
        clean_body=provider.id != "openrouter",
    )
