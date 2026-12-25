"""The adapter registry picks the concrete provider adapter for each provider id."""

import re
import uuid

import httpx
import pytest

from heimdall_api.adapter_anthropic import AnthropicAdapter
from heimdall_api.adapter_google import GoogleAdapter
from heimdall_api.adapter_openai import OpenAIAdapter
from heimdall_api.adapter_opencode_go import OpenCodeGoAdapter
from heimdall_api.adapter_opencode_zen import OpenCodeZenAdapter
from heimdall_api.adapter_openrouter import OpenRouterAdapter
from heimdall_api.adapter_vercel import VercelAdapter
from heimdall_api.adapters import ADAPTER_FACTORIES, Route, adapter_for, route_for
from heimdall_api.connections import PROVIDERS, provider_of
from heimdall_api.errors import ApiError
from heimdall_api.formats.base import Format
from heimdall_api.formats.chat import Chat
from heimdall_api.formats.messages import Messages

KEY = "sk-registry-secret-do-not-leak-12345"
BODY = b'{"model":"test/model","messages":[{"role":"user","content":"hi"}]}'
CUSTOM_BASE = "https://custom.example.test/v1"

CASES: tuple[tuple[str, type[object], Format, str], ...] = (
    ("openrouter", OpenRouterAdapter, Chat(), "/chat/completions"),
    ("openai", OpenAIAdapter, Chat(), "/chat/completions"),
    ("anthropic", AnthropicAdapter, Messages(), "/messages"),
    ("google-ai-studio", GoogleAdapter, Chat(), "/chat/completions"),
    ("opencode-go", OpenCodeGoAdapter, Chat(), "/chat/completions"),
    ("opencode-zen", OpenCodeZenAdapter, Chat(), "/chat/completions"),
    ("vercel", VercelAdapter, Chat(), "/chat/completions"),
)
CASE_BY_PROVIDER = {provider: (kind, fmt, path) for provider, kind, fmt, path in CASES}


def test_registry_has_exactly_one_factory_for_every_known_provider() -> None:
    assert set(ADAPTER_FACTORIES) == {provider.id for provider in PROVIDERS}
    assert set(CASE_BY_PROVIDER) == set(ADAPTER_FACTORIES)


@pytest.mark.parametrize(("provider", "kind", "fmt", "path"), CASES)
async def test_adapter_for_builds_each_concrete_provider_adapter(
    provider: str, kind: type[object], fmt: Format, path: str
) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, content=b"{}")

    route = route_for(
        provider,
        KEY,
        connection_id=uuid.uuid4(),
        session="session-registry-test",
    )
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        adapter = adapter_for(client, route, 5.0)
        assert isinstance(adapter, kind)
        upstream = await adapter.open(fmt, BODY, stream=False)
        await upstream.reply.aclose()

    assert len(seen) == 1
    request = seen[0]
    provider_meta = provider_of(provider)
    assert str(request.url) == provider_meta.base_url + path
    assert request.method == "POST"
    assert request.content == BODY
    if provider == "anthropic":
        assert "authorization" not in request.headers
        assert request.headers["x-api-key"] == KEY
        assert request.headers["anthropic-version"] == "2023-06-01"
    elif provider == "google-ai-studio":
        assert request.headers["authorization"] == f"Bearer {KEY}"
        assert request.headers["x-goog-api-key"] == KEY
    else:
        assert request.headers["authorization"] == f"Bearer {KEY}"
        assert "x-goog-api-key" not in request.headers
    if provider in {"opencode-go", "opencode-zen"}:
        assert request.headers["x-opencode-session"] == "session-registry-test"
    else:
        assert "x-opencode-session" not in request.headers


@pytest.mark.parametrize("provider", [provider.id for provider in PROVIDERS])
async def test_custom_base_url_is_passed_through_every_adapter(provider: str) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, content=b"{}")

    kind, fmt, path = CASE_BY_PROVIDER[provider]
    route = route_for(provider, KEY, base_url=CUSTOM_BASE)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        adapter = adapter_for(client, route, 5.0)
        assert isinstance(adapter, kind)
        upstream = await adapter.open(fmt, BODY, stream=False)
        await upstream.reply.aclose()

    assert str(seen[0].url) == CUSTOM_BASE + path


@pytest.mark.parametrize("provider", ["opencode-go", "opencode-zen"])
async def test_opencode_supplied_session_reaches_the_request(provider: str) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, content=b"{}")

    route = route_for(provider, KEY, session="conversation-42")
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        adapter = adapter_for(client, route, 5.0)
        upstream = await adapter.open(Chat(), BODY, stream=False)
        await upstream.reply.aclose()

    assert seen[0].headers["x-opencode-session"] == "conversation-42"


@pytest.mark.parametrize("provider", ["opencode-go", "opencode-zen"])
async def test_opencode_generates_a_session_when_none_is_given(provider: str) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, content=b"{}")

    route = route_for(provider, KEY)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        adapter = adapter_for(client, route, 5.0)
        upstream = await adapter.open(Chat(), BODY, stream=False)
        await upstream.reply.aclose()

    assert re.fullmatch(r"heimdall-[0-9a-f]{32}", seen[0].headers["x-opencode-session"])


def test_route_for_uses_provider_metadata_and_passes_fields_through() -> None:
    connection_id = uuid.uuid4()
    for provider in PROVIDERS:
        route = route_for(
            provider.id,
            KEY,
            connection_id=connection_id,
            session="session-1",
        )
        expected = provider_of(provider.id)
        assert route.provider == expected.id
        assert route.base_url == expected.base_url
        assert route.api_key == KEY
        assert route.connection_id == connection_id
        assert route.session == "session-1"
    custom = route_for("openai", KEY, base_url=CUSTOM_BASE)
    assert custom.base_url == CUSTOM_BASE


@pytest.mark.parametrize("provider", ["unknown", "", "OpenRouter", "openai-extra"])
def test_route_for_rejects_unsupported_provider(provider: str) -> None:
    with pytest.raises(ApiError) as caught:
        route_for(provider, KEY)
    assert caught.value.status == 400
    assert caught.value.code == "INVALID_REQUEST"
    assert KEY not in str(caught.value)
    assert KEY not in repr(caught.value)


async def test_adapter_for_rejects_unsupported_provider_without_falling_back() -> None:
    called: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        called.append(request)
        return httpx.Response(200, content=b"{}")

    route = Route(
        connection_id=None,
        provider="unknown",
        base_url="https://openrouter.ai/api/v1",
        api_key=KEY,
    )
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(ApiError) as caught:
            adapter_for(client, route, 5.0)

    assert caught.value.status == 400
    assert caught.value.code == "INVALID_REQUEST"
    assert "not supported" in caught.value.message
    assert KEY not in str(caught.value)
    assert KEY not in repr(caught.value)
    assert called == []


def test_route_repr_hides_the_api_key() -> None:
    route = Route(
        connection_id=uuid.uuid4(),
        provider="openrouter",
        base_url="https://openrouter.ai/api/v1",
        api_key=KEY,
        session="session-1",
    )
    shown = repr(route)
    assert KEY not in shown
    assert "api_key" not in shown
    assert "openrouter" in shown
    assert route.api_key == KEY


def test_route_for_repr_hides_the_api_key() -> None:
    route = route_for("openai", KEY)
    assert KEY not in repr(route)
    assert "api_key" not in repr(route)
