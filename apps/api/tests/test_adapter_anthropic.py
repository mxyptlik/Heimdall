"""The Anthropic adapter: auth, Messages path, body cleanup, errors, ids and cleanup."""

import asyncio
import json
import uuid
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass

import httpx
import pytest

from heimdall_api.adapter_anthropic import AnthropicAdapter, make_adapter
from heimdall_api.formats.chat import Chat
from heimdall_api.formats.messages import Messages
from heimdall_api.provider import ProviderRefused, ProviderUncertain

BODY = {
    "model": "claude-test",
    "max_tokens": 16,
    "messages": [{"role": "user", "content": "hi"}],
}
Handler = Callable[[httpx.Request], httpx.Response]


@dataclass(frozen=True)
class FakeRoute:
    provider: str = "anthropic"
    base_url: str = "https://api.anthropic.com/v1"
    api_key: str = "test-key"
    session: str | None = None
    connection_id: uuid.UUID | None = None


def make_client(handler: Handler) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def error_reply(status: int, kind: str, message: str, *, request_id: str) -> httpx.Response:
    return httpx.Response(
        status,
        json={
            "type": "error",
            "error": {"type": kind, "message": message},
            "request_id": request_id,
        },
        headers={"request-id": request_id},
    )


class TrackingStream(httpx.AsyncByteStream):
    def __init__(self, content: bytes) -> None:
        self._content = content
        self.read = False
        self.closed = False

    async def __aiter__(self) -> AsyncIterator[bytes]:
        self.read = True
        yield self._content

    async def aclose(self) -> None:
        self.closed = True


async def test_factory_returns_the_adapter() -> None:
    async with make_client(lambda request: httpx.Response(200)) as client:
        assert isinstance(make_adapter(client, FakeRoute(), 30.0), AnthropicAdapter)


@pytest.mark.parametrize("stream", [False, True])
async def test_a_messages_call_is_sent_and_returned_unread(stream: bool) -> None:
    seen: list[httpx.Request] = []
    content = b'{"id":"msg_1","type":"message"}'

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            200,
            stream=TrackingStream(content),
            headers={"request-id": "req_abc-123"},
        )

    body = {**BODY, "stream": stream}
    async with make_client(handler) as client:
        adapter = make_adapter(client, FakeRoute(), 30.0)
        upstream = await adapter.open(Messages(), json.dumps(body).encode(), stream=stream)
        try:
            assert upstream.generation_id == "req_abc-123"
            assert upstream.reply.status_code == 200
            assert not upstream.reply.is_stream_consumed
            assert json.loads(await upstream.reply.aread()) == {
                "id": "msg_1",
                "type": "message",
            }
        finally:
            await upstream.reply.aclose()
    request = seen[0]
    assert request.method == "POST"
    assert str(request.url) == "https://api.anthropic.com/v1/messages"
    assert request.headers["x-api-key"] == "test-key"
    assert request.headers["anthropic-version"] == "2023-06-01"
    assert request.headers["content-type"] == "application/json"
    assert "authorization" not in request.headers
    assert json.loads(request.content) == body


async def test_route_base_url_is_used() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={})

    async with make_client(handler) as client:
        adapter = make_adapter(client, FakeRoute(base_url="https://example.test/custom/"), 30.0)
        upstream = await adapter.open(Messages(), json.dumps(BODY).encode(), stream=False)
        await upstream.reply.aclose()
    assert str(seen[0].url) == "https://example.test/custom/messages"


async def test_default_base_url_is_used_when_route_has_none() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={})

    async with make_client(handler) as client:
        adapter = make_adapter(client, FakeRoute(base_url=""), 30.0)
        upstream = await adapter.open(Messages(), json.dumps(BODY).encode(), stream=False)
        await upstream.reply.aclose()
    assert str(seen[0].url) == "https://api.anthropic.com/v1/messages"


async def test_openrouter_only_body_fields_are_removed() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={})

    body = {
        **BODY,
        "provider": {"allow_fallbacks": False},
        "plugins": [{"id": "file-parser"}],
    }
    async with make_client(handler) as client:
        adapter = make_adapter(client, FakeRoute(), 30.0)
        upstream = await adapter.open(Messages(), json.dumps(body).encode(), stream=False)
        await upstream.reply.aclose()
    assert json.loads(seen[0].content) == BODY


@pytest.mark.parametrize("raw", [b'{ "model" : "claude-test" }', b"not json"])
async def test_body_bytes_are_untouched_without_openrouter_fields(raw: bytes) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={})

    async with make_client(handler) as client:
        adapter = make_adapter(client, FakeRoute(), 30.0)
        upstream = await adapter.open(Messages(), raw, stream=False)
        await upstream.reply.aclose()
    assert seen[0].content == raw


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("req_abc-123.4:5", "req_abc-123.4:5"),
        ("a" * 120, "a" * 120),
        ("a" * 121, None),
        ("req with space", None),
        (None, None),
    ],
)
async def test_request_id_is_kept_only_when_safe(value: str | None, expected: str | None) -> None:
    headers = {} if value is None else {"request-id": value}

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={}, headers=headers)

    async with make_client(handler) as client:
        adapter = make_adapter(client, FakeRoute(), 30.0)
        upstream = await adapter.open(Messages(), json.dumps(BODY).encode(), stream=False)
        try:
            assert upstream.generation_id == expected
        finally:
            await upstream.reply.aclose()


async def test_only_messages_format_is_supported() -> None:
    called: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        called.append(request)
        return httpx.Response(200, json={})

    async with make_client(handler) as client:
        adapter = make_adapter(client, FakeRoute(), 30.0)
        with pytest.raises(ValueError):
            await adapter.open(Chat(), json.dumps(BODY).encode(), stream=False)
    assert called == []


@pytest.mark.parametrize(
    ("status", "kind"),
    [
        (400, "invalid_request_error"),
        (401, "authentication_error"),
        (402, "billing_error"),
        (403, "permission_error"),
        (404, "not_found_error"),
        (409, "conflict_error"),
        (413, "request_too_large"),
        (422, "unprocessable_entity"),
        (429, "rate_limit_error"),
        (529, "overloaded_error"),
    ],
)
async def test_certain_rejections_are_refused(status: int, kind: str) -> None:
    message = "The provider rejected this request."

    def handler(request: httpx.Request) -> httpx.Response:
        return error_reply(status, kind, message, request_id="req_error")

    async with make_client(handler) as client:
        adapter = make_adapter(client, FakeRoute(), 30.0)
        with pytest.raises(ProviderRefused) as caught:
            await adapter.open(Messages(), json.dumps(BODY).encode(), stream=False)
    assert caught.value.status == status
    assert caught.value.reason == (message if status in {400, 413, 422} else None)
    assert caught.value.privacy is False


@pytest.mark.parametrize("status", [500, 502, 503, 504])
async def test_ambiguous_statuses_are_uncertain(status: int) -> None:
    kind = "overloaded_error" if status == 503 else "api_error"

    def handler(request: httpx.Request) -> httpx.Response:
        return error_reply(status, kind, "Try again later.", request_id="req_maybe")

    async with make_client(handler) as client:
        adapter = make_adapter(client, FakeRoute(), 30.0)
        with pytest.raises(ProviderUncertain) as caught:
            await adapter.open(Messages(), json.dumps(BODY).encode(), stream=False)
    assert caught.value.generation_id == "req_maybe"


async def test_explained_error_reason_is_read_and_capped() -> None:
    message = "x" * 600

    def handler(request: httpx.Request) -> httpx.Response:
        return error_reply(400, "invalid_request_error", message, request_id="req_bad")

    async with make_client(handler) as client:
        adapter = make_adapter(client, FakeRoute(), 30.0)
        with pytest.raises(ProviderRefused) as caught:
            await adapter.open(Messages(), json.dumps(BODY).encode(), stream=False)
    assert caught.value.status == 400
    assert caught.value.reason == "x" * 500


@pytest.mark.parametrize(
    "content",
    [
        b"not json",
        b"[]",
        b'{"error":"nope"}',
        b'{"error":{"message":123}}',
    ],
)
async def test_missing_or_malformed_error_reason_is_none(content: bytes) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, content=content)

    async with make_client(handler) as client:
        adapter = make_adapter(client, FakeRoute(), 30.0)
        with pytest.raises(ProviderRefused) as caught:
            await adapter.open(Messages(), json.dumps(BODY).encode(), stream=False)
    assert caught.value.status == 400
    assert caught.value.reason is None


async def test_refused_error_body_is_read_and_closed() -> None:
    stream = TrackingStream(
        b'{"type":"error","error":{"type":"invalid_request_error","message":"bad input"}}'
    )

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, stream=stream)

    async with make_client(handler) as client:
        adapter = make_adapter(client, FakeRoute(), 30.0)
        with pytest.raises(ProviderRefused) as caught:
            await adapter.open(Messages(), json.dumps(BODY).encode(), stream=False)
    assert caught.value.reason == "bad input"
    assert stream.read is True
    assert stream.closed is True


async def test_uncertain_error_body_is_closed_without_reading() -> None:
    stream = TrackingStream(b'{"type":"error","error":{"type":"api_error","message":"lost"}}')

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, stream=stream)

    async with make_client(handler) as client:
        adapter = make_adapter(client, FakeRoute(), 30.0)
        with pytest.raises(ProviderUncertain):
            await adapter.open(Messages(), json.dumps(BODY).encode(), stream=False)
    assert stream.read is False
    assert stream.closed is True


async def test_connect_error_before_sending_is_refused() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down", request=request)

    sent = asyncio.Event()
    async with make_client(handler) as client:
        adapter = make_adapter(client, FakeRoute(), 30.0)
        with pytest.raises(ProviderRefused) as caught:
            await adapter.open(Messages(), json.dumps(BODY).encode(), stream=True, sent=sent)
    assert caught.value.status is None
    assert not sent.is_set()


async def test_http_error_before_sent_is_refused() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadError("broken", request=request)

    sent = asyncio.Event()
    async with make_client(handler) as client:
        adapter = make_adapter(client, FakeRoute(), 30.0)
        with pytest.raises(ProviderRefused) as caught:
            await adapter.open(Messages(), json.dumps(BODY).encode(), stream=True, sent=sent)
    assert caught.value.status is None
    assert not sent.is_set()


async def test_http_error_after_sent_is_uncertain() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        trace = request.extensions["trace"]
        await trace("send_request_headers.started", {})
        raise httpx.ReadTimeout("slow", request=request)

    sent = asyncio.Event()
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        adapter = make_adapter(client, FakeRoute(), 30.0)
        with pytest.raises(ProviderUncertain) as caught:
            await adapter.open(Messages(), json.dumps(BODY).encode(), stream=True, sent=sent)
    assert caught.value.generation_id is None
    assert sent.is_set()


async def test_the_trace_extension_sets_sent() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        trace = request.extensions["trace"]
        await trace("send_request_headers.started", {})
        return httpx.Response(200, json={})

    sent = asyncio.Event()
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        adapter = make_adapter(client, FakeRoute(), 30.0)
        upstream = await adapter.open(Messages(), json.dumps(BODY).encode(), stream=True, sent=sent)
        await upstream.reply.aclose()
    assert sent.is_set()


async def test_look_up_returns_none_without_asking_anyone() -> None:
    called: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        called.append(request)
        return httpx.Response(200)

    async with make_client(handler) as client:
        adapter = make_adapter(client, FakeRoute(), 30.0)
        assert await adapter.look_up("req_123") is None
    assert called == []
