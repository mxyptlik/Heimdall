"""Google AI Studio adapter over the OpenAI-compatible Chat Completions endpoint."""

import asyncio
import inspect
import json
import uuid
from collections.abc import AsyncIterator, Callable, Coroutine
from dataclasses import dataclass
from typing import Any

import httpx
import pytest

from heimdall_api.adapter_google import (
    PROVIDER,
    GoogleAdapter,
    make_adapter,
)
from heimdall_api.formats.chat import Chat
from heimdall_api.formats.messages import Messages
from heimdall_api.provider import ProviderRefused, ProviderUncertain

BASE = "https://generativelanguage.googleapis.com/v1beta/openai"
KEY = "test-google-key-not-real-123"
Handler = Callable[[httpx.Request], Coroutine[Any, Any, httpx.Response]]


class ByteStream(httpx.AsyncByteStream):
    def __init__(self, chunks: list[bytes]) -> None:
        self._chunks = chunks
        self.closed = False

    async def __aiter__(self) -> AsyncIterator[bytes]:
        for chunk in self._chunks:
            yield chunk

    async def aclose(self) -> None:
        self.closed = True


@dataclass(frozen=True)
class FakeRoute:
    provider: str = PROVIDER
    base_url: str = BASE
    api_key: str = KEY
    session: str | None = None
    connection_id: uuid.UUID | None = None


def client_for(handler: Handler) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


async def fire_sent(request: httpx.Request) -> None:
    trace = request.extensions.get("trace")
    if callable(trace):
        result = trace("send_request_headers.started", {})
        if inspect.isawaitable(result):
            await result


async def test_chat_json_request_auth_headers_and_unconsumed_reply() -> None:
    seen: list[httpx.Request] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        await fire_sent(request)
        return httpx.Response(
            200,
            stream=ByteStream(
                [
                    b'{"id":"chatcmpl-1","object":"chat.completion",'
                    b'"model":"gemini-2.5-flash","choices":[]}'
                ]
            ),
        )

    body = b'{ "model": "gemini-2.5-flash", "messages": [{"role": "user", "content": "hi"}] }'
    sent = asyncio.Event()
    async with client_for(handler) as client:
        adapter = make_adapter(client, FakeRoute(), 30.0)
        assert isinstance(adapter, GoogleAdapter)
        upstream = await adapter.open(Chat(), body, stream=False, sent=sent)
        assert sent.is_set()
        assert upstream.generation_id is None
        assert upstream.reply.status_code == 200
        assert not upstream.reply.is_stream_consumed
        payload = await upstream.reply.aread()
        await upstream.reply.aclose()
        assert json.loads(payload)["model"] == "gemini-2.5-flash"

    assert len(seen) == 1
    request = seen[0]
    assert request.method == "POST"
    assert request.url == httpx.URL(BASE + "/chat/completions")
    assert "x-goog-api-key" not in request.headers
    assert request.headers["authorization"] == f"Bearer {KEY}"
    assert request.headers["content-type"] == "application/json"
    assert request.headers["accept-encoding"] == "identity"
    assert request.content == body


async def test_stream_request_and_reply() -> None:
    seen: list[httpx.Request] = []
    streamed = b'data: {"choices":[{"delta":{"content":"hi"}}]}\n\ndata: [DONE]\n\n'

    async def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        await fire_sent(request)
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            stream=ByteStream([streamed[:20], streamed[20:]]),
        )

    body = b'{"model":"gemini-2.5-flash","messages":[{"role":"user","content":"hi"}],"stream":true}'
    sent = asyncio.Event()
    async with client_for(handler) as client:
        adapter = make_adapter(client, FakeRoute(), 30.0)
        upstream = await adapter.open(Chat(), body, stream=True, sent=sent)
        assert sent.is_set()
        assert upstream.generation_id is None
        assert upstream.reply.status_code == 200
        assert not upstream.reply.is_stream_consumed
        chunks = [chunk async for chunk in upstream.reply.aiter_bytes()]
        await upstream.reply.aclose()
        assert b"".join(chunks) == streamed

    assert seen[0].content == body
    assert json.loads(seen[0].content)["stream"] is True


async def test_unsupported_format_is_refused_locally() -> None:
    calls = 0

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, json={})

    async with client_for(handler) as client:
        adapter = make_adapter(client, FakeRoute(), 30.0)
        with pytest.raises(ValueError, match="messages"):
            await adapter.open(Messages(), b"{}", stream=False)
    assert calls == 0


async def test_openrouter_fields_are_stripped_and_other_bodies_are_untouched() -> None:
    seen: list[bytes] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.content)
        await fire_sent(request)
        return httpx.Response(200, json={"choices": []})

    with_fields = (
        b'{"model":"gemini-2.5-flash",'
        b'"messages":[{"role":"user","content":"hi"}],'
        b'"provider":{"order":["google"]},'
        b'"plugins":[{"id":"file-parser"}],'
        b'"temperature":0.2}'
    )
    untouched = b'{ "model": "gemini-2.5-flash", "messages": [] }'
    async with client_for(handler) as client:
        adapter = make_adapter(client, FakeRoute(), 30.0)
        first = await adapter.open(Chat(), with_fields, stream=False)
        await first.reply.aclose()
        second = await adapter.open(Chat(), untouched, stream=False)
        await second.reply.aclose()

    cleaned = json.loads(seen[0])
    assert cleaned == {
        "model": "gemini-2.5-flash",
        "messages": [{"role": "user", "content": "hi"}],
        "temperature": 0.2,
    }
    assert seen[1] == untouched


@pytest.mark.parametrize(
    ("status", "status_name", "message"),
    (
        (400, "INVALID_ARGUMENT", "API key not valid. Please pass a valid API key."),
        (401, "UNAUTHENTICATED", "Request had invalid authentication credentials."),
        (402, "RESOURCE_EXHAUSTED", "Prepay credit balance is depleted."),
        (403, "PERMISSION_DENIED", "The caller does not have permission."),
        (404, "NOT_FOUND", "The requested model was not found."),
        (413, "INVALID_ARGUMENT", "Request is too large."),
        (422, "INVALID_ARGUMENT", "The request could not be processed."),
        (429, "RESOURCE_EXHAUSTED", "You exceeded your current quota."),
        (503, "UNAVAILABLE", "The service is temporarily unavailable."),
    ),
)
async def test_certainly_unbilled_errors_are_refusals(
    status: int, status_name: str, message: str
) -> None:
    replies: list[httpx.Response] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        await fire_sent(request)
        reply = httpx.Response(
            status,
            stream=ByteStream(
                [
                    json.dumps(
                        {
                            "error": {
                                "code": status,
                                "message": message,
                                "status": status_name,
                                "details": [{"@type": "type.googleapis.com/google.rpc.ErrorInfo"}],
                            }
                        }
                    ).encode()
                ]
            ),
        )
        replies.append(reply)
        return reply

    async with client_for(handler) as client:
        adapter = make_adapter(client, FakeRoute(), 30.0)
        with pytest.raises(ProviderRefused) as caught:
            await adapter.open(Chat(), b'{"model":"m","messages":[]}', stream=False)

    exc = caught.value
    assert exc.status == status
    assert exc.reason == (None if status == 402 else message)
    assert exc.privacy is False
    assert replies[0].is_closed


@pytest.mark.parametrize(
    ("status", "status_name"),
    (
        (500, "INTERNAL"),
        (502, "BAD_GATEWAY"),
        (503, "INTERNAL"),
        (504, "DEADLINE_EXCEEDED"),
    ),
)
async def test_ambiguous_server_errors_are_uncertain(status: int, status_name: str) -> None:
    replies: list[httpx.Response] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        await fire_sent(request)
        reply = httpx.Response(
            status,
            stream=ByteStream(
                [
                    json.dumps(
                        {
                            "error": {
                                "code": status,
                                "message": "The service had a problem.",
                                "status": status_name,
                            }
                        }
                    ).encode()
                ]
            ),
        )
        replies.append(reply)
        return reply

    async with client_for(handler) as client:
        adapter = make_adapter(client, FakeRoute(), 30.0)
        with pytest.raises(ProviderUncertain) as caught:
            await adapter.open(Chat(), b'{"model":"m","messages":[]}', stream=False)

    assert caught.value.generation_id is None
    assert replies[0].is_closed


async def test_error_reason_parsing_tolerates_missing_status_and_limits_length() -> None:
    long_message = "x" * 700
    replies: list[httpx.Response] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        await fire_sent(request)
        reply = httpx.Response(
            400,
            stream=ByteStream(
                [json.dumps({"error": {"code": 400, "message": long_message}}).encode()]
            ),
        )
        replies.append(reply)
        return reply

    async with client_for(handler) as client:
        adapter = make_adapter(client, FakeRoute(), 30.0)
        with pytest.raises(ProviderRefused) as caught:
            await adapter.open(Chat(), b'{"model":"m","messages":[]}', stream=False)

    assert caught.value.status == 400
    assert caught.value.reason == "x" * 500
    assert replies[0].is_closed


async def test_non_json_error_still_uses_the_http_status() -> None:
    replies: list[httpx.Response] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        await fire_sent(request)
        reply = httpx.Response(429, stream=ByteStream([b"Too Many Requests"]))
        replies.append(reply)
        return reply

    async with client_for(handler) as client:
        adapter = make_adapter(client, FakeRoute(), 30.0)
        with pytest.raises(ProviderRefused) as caught:
            await adapter.open(Chat(), b'{"model":"m","messages":[]}', stream=False)

    assert caught.value.status == 429
    assert caught.value.reason is None
    assert replies[0].is_closed


async def test_connect_error_is_a_refusal_before_sending() -> None:
    sent = asyncio.Event()

    async def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no route")

    async with client_for(handler) as client:
        adapter = make_adapter(client, FakeRoute(), 30.0)
        with pytest.raises(ProviderRefused) as caught:
            await adapter.open(Chat(), b'{"model":"m","messages":[]}', stream=False, sent=sent)

    assert caught.value.status is None
    assert not sent.is_set()


async def test_http_error_before_sent_is_a_refusal() -> None:
    sent = asyncio.Event()

    async def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadError("connection lost")

    async with client_for(handler) as client:
        adapter = make_adapter(client, FakeRoute(), 30.0)
        with pytest.raises(ProviderRefused) as caught:
            await adapter.open(Chat(), b'{"model":"m","messages":[]}', stream=False, sent=sent)

    assert caught.value.status is None
    assert not sent.is_set()


async def test_http_error_after_sent_is_uncertain() -> None:
    sent = asyncio.Event()

    async def handler(request: httpx.Request) -> httpx.Response:
        await fire_sent(request)
        raise httpx.ReadError("connection lost")

    async with client_for(handler) as client:
        adapter = make_adapter(client, FakeRoute(), 30.0)
        with pytest.raises(ProviderUncertain) as caught:
            await adapter.open(Chat(), b'{"model":"m","messages":[]}', stream=False, sent=sent)

    assert caught.value.generation_id is None
    assert sent.is_set()


async def test_look_up_returns_none_without_asking_google() -> None:
    calls = 0

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, json={})

    async with client_for(handler) as client:
        adapter = make_adapter(client, FakeRoute(), 30.0)
        assert await adapter.look_up("any-generation-id") is None
    assert calls == 0
