"""OpenAI serving adapter: request shape, error classification and generation ids."""

import asyncio
import json
import uuid
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from typing import Any

import httpx
import pytest

from heimdall_api.adapter_openai import OpenAIAdapter, make_adapter
from heimdall_api.formats.chat import Chat
from heimdall_api.formats.messages import Messages
from heimdall_api.formats.responses import Responses
from heimdall_api.provider import ProviderRefused, ProviderUncertain, Upstream

Handler = Callable[[httpx.Request], Any]


@dataclass(frozen=True)
class Route:
    provider: str = "openai"
    base_url: str = "https://api.openai.com/v1"
    api_key: str = "sk-test-not-real"
    session: str | None = None
    connection_id: uuid.UUID | None = None


class TrackingStream(httpx.AsyncByteStream):
    def __init__(self, content: bytes) -> None:
        self._content = content
        self.was_read = False
        self.closed = False

    def __aiter__(self) -> AsyncIterator[bytes]:
        self.was_read = True

        async def chunks() -> AsyncIterator[bytes]:
            yield self._content

        return chunks()

    async def aclose(self) -> None:
        self.closed = True


def build(handler: Handler, route: Route | None = None) -> tuple[OpenAIAdapter, httpx.AsyncClient]:
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return make_adapter(client, route or Route(), 5.0), client


async def test_chat_json_request() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            200,
            headers={"x-request-id": "req_abc-123"},
            json={"id": "chatcmpl-1", "object": "chat.completion"},
        )

    adapter, client = build(handler)
    try:
        body = b'{"model":"gpt-5"}'
        found = await adapter.open(Chat(), body, stream=False)
        assert isinstance(found, Upstream)
        assert found.generation_id == "req_abc-123"
        assert found.reply.status_code == 200
        assert json.loads(await found.reply.aread()) == {
            "id": "chatcmpl-1",
            "object": "chat.completion",
        }
        await found.reply.aclose()
    finally:
        await client.aclose()
    assert len(seen) == 1
    assert seen[0].method == "POST"
    assert str(seen[0].url) == "https://api.openai.com/v1/chat/completions"
    assert seen[0].headers["authorization"] == "Bearer sk-test-not-real"
    assert seen[0].headers["content-type"] == "application/json"
    assert seen[0].headers["accept-encoding"] == "identity"
    assert seen[0].content == body


async def test_responses_stream_reply_is_left_unconsumed() -> None:
    seen: list[httpx.Request] = []
    stream_body = TrackingStream(b'data: {"type":"response.completed"}\n\n')

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, stream=stream_body)

    adapter, client = build(handler)
    try:
        body = b'{"model":"gpt-5","input":"hi","stream":true}'
        found = await adapter.open(Responses(), body, stream=True)
        assert found.generation_id is None
        assert not found.reply.is_stream_consumed
        assert not stream_body.was_read
        assert await found.reply.aread() == b'data: {"type":"response.completed"}\n\n'
        await found.reply.aclose()
    finally:
        await client.aclose()
    assert str(seen[0].url) == "https://api.openai.com/v1/responses"
    assert seen[0].content == body
    assert stream_body.closed


async def test_custom_base_url_is_used() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"ok": True})

    adapter, client = build(handler, Route(base_url="https://example.test/openai/v1"))
    try:
        found = await adapter.open(Chat(), b'{"model":"gpt-5"}', stream=False)
        await found.reply.aclose()
    finally:
        await client.aclose()
    assert str(seen[0].url) == "https://example.test/openai/v1/chat/completions"


async def test_openrouter_only_fields_are_stripped() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"ok": True})

    adapter, client = build(handler)
    try:
        body = json.dumps(
            {
                "model": "gpt-5",
                "messages": [{"role": "user", "content": "hi"}],
                "provider": {"max_price": {"prompt": 1.0}},
                "plugins": [{"id": "file-parser"}],
            }
        ).encode()
        found = await adapter.open(Chat(), body, stream=False)
        await found.reply.aclose()
    finally:
        await client.aclose()
    assert seen[0].content == (b'{"model":"gpt-5","messages":[{"role":"user","content":"hi"}]}')


@pytest.mark.parametrize(
    "body",
    [
        b'{ "model" : "gpt-5" }',
        b"not json at all",
        b'[{"provider":"kept because this is a list"}]',
    ],
)
async def test_body_without_openrouter_fields_is_unchanged(body: bytes) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"ok": True})

    adapter, client = build(handler)
    try:
        found = await adapter.open(Chat(), body, stream=False)
        await found.reply.aclose()
    finally:
        await client.aclose()
    assert seen[0].content == body


@pytest.mark.parametrize(
    ("header", "expected"),
    [
        ("req_123-abc.def:ghi", "req_123-abc.def:ghi"),
        ("a" * 120, "a" * 120),
        ("a" * 121, None),
        ("bad/id", None),
        ("has space", None),
        ("", None),
        (None, None),
    ],
)
async def test_request_id_capture(header: str | None, expected: str | None) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        headers = {} if header is None else {"x-request-id": header}
        return httpx.Response(200, headers=headers, json={"ok": True})

    adapter, client = build(handler)
    try:
        found = await adapter.open(Chat(), b'{"model":"gpt-5"}', stream=False)
        assert found.generation_id == expected
        await found.reply.aclose()
    finally:
        await client.aclose()


async def test_look_up_returns_none_without_calling_openai() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("look_up must not call OpenAI")

    adapter, client = build(handler)
    try:
        assert await adapter.look_up("req_123") is None
    finally:
        await client.aclose()


async def test_unsupported_format_raises_value_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("unsupported formats must not be sent")

    adapter, client = build(handler)
    try:
        with pytest.raises(ValueError):
            await adapter.open(Messages(), b'{"model":"gpt-5"}', stream=False)
    finally:
        await client.aclose()


@pytest.mark.parametrize(
    ("status", "reason"),
    [
        (400, "400 problem"),
        (401, None),
        (402, None),
        (403, None),
        (404, None),
        (409, None),
        (413, "413 problem"),
        (422, "422 problem"),
        (429, None),
        (503, None),
    ],
)
async def test_refused_statuses(status: int, reason: str | None) -> None:
    stream = TrackingStream(json.dumps({"error": {"message": f"{status} problem"}}).encode())

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, headers={"x-request-id": "req_refused"}, stream=stream)

    adapter, client = build(handler)
    try:
        with pytest.raises(ProviderRefused) as caught:
            await adapter.open(Chat(), b'{"model":"gpt-5"}', stream=False)
    finally:
        await client.aclose()
    assert caught.value.status == status
    assert caught.value.reason == reason
    assert caught.value.privacy is False
    assert stream.closed
    assert stream.was_read == (status in {400, 401, 402, 403, 404, 413, 422, 429})


@pytest.mark.parametrize(
    ("content", "expected"),
    [
        (b'{"error":{"message":"Bad input"}}', "Bad input"),
        (b'{"error":{"message":""}}', ""),
        (b'{"error":{"message":123}}', None),
        (json.dumps({"error": {"message": "x" * 600}}).encode(), "x" * 500),
        (b'{"error":{}}', None),
        (b"not json", None),
        (b'{"message":"missing error wrapper"}', None),
        (b'[{"error":{"message":"list"}}]', None),
    ],
)
async def test_client_error_reason_parsing(content: bytes, expected: str | None) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, content=content)

    adapter, client = build(handler)
    try:
        with pytest.raises(ProviderRefused) as caught:
            await adapter.open(Chat(), b'{"model":"gpt-5"}', stream=False)
    finally:
        await client.aclose()
    assert caught.value.status == 400
    assert caught.value.reason == expected


@pytest.mark.parametrize("status", [408, 500, 502, 504])
async def test_ambiguous_statuses_are_uncertain(status: int) -> None:
    stream = TrackingStream(b'{"error":{"message":"server error"}}')

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, headers={"x-request-id": "req_maybe"}, stream=stream)

    adapter, client = build(handler)
    try:
        with pytest.raises(ProviderUncertain) as caught:
            await adapter.open(Chat(), b'{"model":"gpt-5"}', stream=False)
    finally:
        await client.aclose()
    assert caught.value.generation_id == "req_maybe"
    assert stream.closed
    assert not stream.was_read


async def test_uncertain_without_safe_request_id_has_no_generation_id() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            500,
            headers={"x-request-id": "bad/id"},
            json={"error": {"message": "oops"}},
        )

    adapter, client = build(handler)
    try:
        with pytest.raises(ProviderUncertain) as caught:
            await adapter.open(Chat(), b'{"model":"gpt-5"}', stream=False)
    finally:
        await client.aclose()
    assert caught.value.generation_id is None


@pytest.mark.parametrize("kind", [httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout])
async def test_connect_failures_are_refused(kind: type[httpx.HTTPError]) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise kind("no connection")

    adapter, client = build(handler)
    sent = asyncio.Event()
    try:
        with pytest.raises(ProviderRefused) as caught:
            await adapter.open(Chat(), b'{"model":"gpt-5"}', stream=False, sent=sent)
    finally:
        await client.aclose()
    assert caught.value.status is None
    assert caught.value.reason is None
    assert not sent.is_set()


async def test_transport_error_before_sent_is_refused() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadError("lost before headers")

    adapter, client = build(handler)
    sent = asyncio.Event()
    try:
        with pytest.raises(ProviderRefused) as caught:
            await adapter.open(Chat(), b'{"model":"gpt-5"}', stream=False, sent=sent)
    finally:
        await client.aclose()
    assert caught.value.status is None
    assert not sent.is_set()


async def test_transport_error_after_sent_is_uncertain() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        trace = request.extensions["trace"]
        if callable(trace):
            await trace("http.send_request_headers.started", {})
        raise httpx.ReadError("lost after headers")

    adapter, client = build(handler)
    sent = asyncio.Event()
    try:
        with pytest.raises(ProviderUncertain) as caught:
            await adapter.open(Chat(), b'{"model":"gpt-5"}', stream=False, sent=sent)
    finally:
        await client.aclose()
    assert caught.value.generation_id is None
    assert sent.is_set()


async def test_sent_event_is_set_on_send_request_headers_started() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        trace = request.extensions["trace"]
        if callable(trace):
            await trace("http.send_request_headers.started", {})
        return httpx.Response(200, json={"ok": True})

    adapter, client = build(handler)
    sent = asyncio.Event()
    try:
        found = await adapter.open(Chat(), b'{"model":"gpt-5"}', stream=False, sent=sent)
        assert sent.is_set()
        await found.reply.aclose()
    finally:
        await client.aclose()


async def test_other_trace_steps_do_not_set_sent() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        trace = request.extensions["trace"]
        if callable(trace):
            await trace("http.send_request_body.started", {})
        return httpx.Response(200, json={"ok": True})

    adapter, client = build(handler)
    sent = asyncio.Event()
    try:
        found = await adapter.open(Chat(), b'{"model":"gpt-5"}', stream=False, sent=sent)
        assert not sent.is_set()
        await found.reply.aclose()
    finally:
        await client.aclose()
