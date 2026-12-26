import asyncio
import json
import re
import uuid
from collections.abc import Callable, Coroutine
from dataclasses import dataclass
from typing import Any

import httpx
import pytest

from heimdall_api.adapter_opencode_zen import OpenCodeZenAdapter, make_adapter
from heimdall_api.formats.base import Format
from heimdall_api.formats.chat import Chat
from heimdall_api.formats.messages import Messages
from heimdall_api.formats.responses import Responses
from heimdall_api.provider import ProviderRefused, ProviderUncertain

BASE = "https://opencode.ai/inference/openai/v1"
Handler = Callable[[httpx.Request], Coroutine[Any, Any, httpx.Response]]


@dataclass(frozen=True)
class Route:
    provider: str = "opencode-zen"
    base_url: str = BASE
    api_key: str = "sk-test"
    session: str | None = None
    connection_id: uuid.UUID | None = None


def client_for(handler: Handler) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


async def announce(request: httpx.Request) -> None:
    trace = request.extensions["trace"]
    await trace("httpcore.connection.send_request_headers.started", {})


async def test_chat_success_preserves_body_and_headers() -> None:
    seen: list[httpx.Request] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, content=b'{"id":"chat-1","choices":[]}')

    raw = b' { "model": "kimi-k3", "messages": [{"role": "user", "content": "hi"}] } '
    async with client_for(handler) as client:
        adapter = make_adapter(client, Route(), 5.0)
        upstream = await adapter.open(Chat(), raw, stream=False)
        assert len(seen) == 1
        request = seen[0]
        assert request.method == "POST"
        assert str(request.url) == f"{BASE}/chat/completions"
        assert request.headers["authorization"] == "Bearer sk-test"
        assert re.fullmatch(r"heimdall-[0-9a-f]{32}", request.headers["x-opencode-session"])
        assert request.headers["content-type"] == "application/json"
        assert request.content == raw
        assert upstream.generation_id is None
        assert upstream.reply.status_code == 200
        assert await upstream.reply.aread() == b'{"id":"chat-1","choices":[]}'
        await upstream.reply.aclose()


async def test_stream_request_uses_supplied_session() -> None:
    seen: list[httpx.Request] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, content=b'data: {"choices":[]}\n\ndata: [DONE]\n\n')

    raw = b'{"model":"kimi-k3","messages":[],"stream":true}'
    async with client_for(handler) as client:
        adapter = make_adapter(client, Route(session="session-abc"), 5.0)
        upstream = await adapter.open(Chat(), raw, stream=True)
        assert seen[0].headers["x-opencode-session"] == "session-abc"
        assert seen[0].content == raw
        assert await upstream.reply.aread() == b'data: {"choices":[]}\n\ndata: [DONE]\n\n'
        await upstream.reply.aclose()


async def test_empty_session_generates_a_header() -> None:
    seen: list[httpx.Request] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, content=b"{}")

    async with client_for(handler) as client:
        adapter = make_adapter(client, Route(session=""), 5.0)
        upstream = await adapter.open(Chat(), b"{}", stream=False)
        assert re.fullmatch(r"heimdall-[0-9a-f]{32}", seen[0].headers["x-opencode-session"])
        await upstream.reply.aclose()


@pytest.mark.parametrize("fmt", [Messages(), Responses()])
async def test_unsupported_formats_raise_value_error(fmt: Format) -> None:
    called = False

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal called
        called = True
        return httpx.Response(200, content=b"{}")

    async with client_for(handler) as client:
        adapter = make_adapter(client, Route(), 5.0)
        with pytest.raises(ValueError):
            await adapter.open(fmt, b"{}", stream=False)
        assert not called


async def test_openrouter_only_fields_are_removed() -> None:
    seen: list[httpx.Request] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, content=b"{}")

    raw = json.dumps(
        {
            "model": "kimi-k3",
            "messages": [{"role": "user", "content": "hi"}],
            "provider": {"max_price": {"request": 0}},
            "plugins": [{"id": "file-parser"}],
        }
    ).encode()
    async with client_for(handler) as client:
        adapter = make_adapter(client, Route(), 5.0)
        upstream = await adapter.open(Chat(), raw, stream=False)
        assert json.loads(seen[0].content) == {
            "model": "kimi-k3",
            "messages": [{"role": "user", "content": "hi"}],
        }
        assert b"provider" not in seen[0].content
        assert b"plugins" not in seen[0].content
        await upstream.reply.aclose()


async def test_free_usage_limit_is_refused_with_reason() -> None:
    replies: list[httpx.Response] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        reply = httpx.Response(
            429,
            content=json.dumps(
                {
                    "type": "error",
                    "error": {
                        "type": "FreeUsageLimitError",
                        "message": "Free usage limit reached. Try again later.",
                    },
                }
            ).encode(),
        )
        replies.append(reply)
        return reply

    async with client_for(handler) as client:
        adapter = make_adapter(client, Route(), 5.0)
        with pytest.raises(ProviderRefused) as refused:
            await adapter.open(Chat(), b"{}", stream=False)
        assert refused.value.status == 429
        assert refused.value.reason == "Free usage limit reached. Try again later."
        assert refused.value.privacy is False
        assert replies[0].is_closed


@pytest.mark.parametrize(
    ("error", "reason"),
    [
        (
            {"type": "MissingSessionID", "message": "Missing x-opencode-session header."},
            "Missing x-opencode-session header.",
        ),
        ({"type": "MissingSessionID"}, "MissingSessionID"),
    ],
)
async def test_missing_session_id_is_refused_with_reason(
    error: dict[str, Any], reason: str
) -> None:
    replies: list[httpx.Response] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        reply = httpx.Response(400, content=json.dumps({"type": "error", "error": error}).encode())
        replies.append(reply)
        return reply

    async with client_for(handler) as client:
        adapter = make_adapter(client, Route(), 5.0)
        with pytest.raises(ProviderRefused) as refused:
            await adapter.open(Chat(), b"{}", stream=False)
        assert refused.value.status == 400
        assert refused.value.reason == reason
        assert refused.value.privacy is False
        assert replies[0].is_closed


@pytest.mark.parametrize("status", [400, 401, 402, 403, 404, 410, 413, 422, 429])
async def test_client_errors_are_refused(status: int) -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            status,
            content=json.dumps(
                {
                    "type": "error",
                    "error": {"type": "RequestError", "message": "not allowed"},
                }
            ).encode(),
        )

    async with client_for(handler) as client:
        adapter = make_adapter(client, Route(), 5.0)
        with pytest.raises(ProviderRefused) as refused:
            await adapter.open(Chat(), b"{}", stream=False)
        assert refused.value.status == status
        assert refused.value.reason == (None if status == 402 else "not allowed")
        assert refused.value.privacy is False


@pytest.mark.parametrize("status", [408, 500, 502, 503, 504])
async def test_ambiguous_statuses_are_uncertain(status: int) -> None:
    replies: list[httpx.Response] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        reply = httpx.Response(
            status,
            content=json.dumps(
                {
                    "type": "error",
                    "error": {
                        "type": "FreeUsageLimitError",
                        "message": "Free usage limit reached.",
                    },
                }
            ).encode(),
        )
        replies.append(reply)
        return reply

    async with client_for(handler) as client:
        adapter = make_adapter(client, Route(), 5.0)
        with pytest.raises(ProviderUncertain) as uncertain:
            await adapter.open(Chat(), b"{}", stream=False)
        assert uncertain.value.generation_id is None
        assert replies[0].is_closed


async def test_500_is_uncertain() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            500, content=b'{"type":"error","error":{"type":"FreeUsageLimitError"}}'
        )

    async with client_for(handler) as client:
        adapter = make_adapter(client, Route(), 5.0)
        with pytest.raises(ProviderUncertain) as uncertain:
            await adapter.open(Chat(), b"{}", stream=False)
        assert uncertain.value.generation_id is None


async def test_error_without_recognized_shape_has_no_reason() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, content=b"not json")

    async with client_for(handler) as client:
        adapter = make_adapter(client, Route(), 5.0)
        with pytest.raises(ProviderRefused) as refused:
            await adapter.open(Chat(), b"{}", stream=False)
        assert refused.value.status == 400
        assert refused.value.reason is None


@pytest.mark.parametrize(
    "error",
    [
        httpx.ConnectError("down"),
        httpx.ConnectTimeout("slow"),
        httpx.PoolTimeout("busy"),
        httpx.ReadTimeout("slow"),
    ],
)
async def test_transport_error_before_sent_is_refused(error: httpx.HTTPError) -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        raise error

    async with client_for(handler) as client:
        adapter = make_adapter(client, Route(), 5.0)
        sent = asyncio.Event()
        with pytest.raises(ProviderRefused) as refused:
            await adapter.open(Chat(), b"{}", stream=False, sent=sent)
        assert refused.value.status is None
        assert not sent.is_set()


@pytest.mark.parametrize(
    "error",
    [
        httpx.ReadTimeout("slow"),
        httpx.ConnectError("down"),
        httpx.ConnectTimeout("slow"),
    ],
)
async def test_transport_error_after_sent_is_uncertain(error: httpx.HTTPError) -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        await announce(request)
        raise error

    async with client_for(handler) as client:
        adapter = make_adapter(client, Route(), 5.0)
        sent = asyncio.Event()
        with pytest.raises(ProviderUncertain) as uncertain:
            await adapter.open(Chat(), b"{}", stream=False, sent=sent)
        assert uncertain.value.generation_id is None
        assert sent.is_set()


async def test_sent_event_is_set_through_trace() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        await announce(request)
        return httpx.Response(200, content=b"{}")

    async with client_for(handler) as client:
        adapter = make_adapter(client, Route(), 5.0)
        sent = asyncio.Event()
        upstream = await adapter.open(Chat(), b"{}", stream=False, sent=sent)
        assert sent.is_set()
        await upstream.reply.aclose()


async def test_look_up_returns_none_without_a_request() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("look_up must not call the provider")

    async with client_for(handler) as client:
        adapter: OpenCodeZenAdapter = make_adapter(client, Route(), 5.0)
        assert await adapter.look_up("anything") is None
