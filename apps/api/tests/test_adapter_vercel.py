"""Vercel AI Gateway adapter: auth, paths, body cleanup and error classification."""

import asyncio
import json
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass
from typing import Any, cast

import httpx
import pytest

from heimdall_api.adapter_vercel import (
    DEFAULT_BASE_URL,
    VercelAdapter,
    make_adapter,
    reason_given,
)
from heimdall_api.formats.chat import Chat
from heimdall_api.formats.messages import Messages
from heimdall_api.formats.responses import Responses
from heimdall_api.ledger import Usage
from heimdall_api.provider import ProviderRefused, ProviderUncertain, Upstream

BASE = "https://ai-gateway.vercel.sh/v1"
KEY = "vercel-test-key"
REQUEST_ID = "iad1::1234567890-abcdef"


class TrackedStream(httpx.AsyncByteStream):
    def __init__(self, *chunks: bytes) -> None:
        self.chunks = chunks
        self.closed = False

    async def __aiter__(self) -> AsyncIterator[bytes]:
        for chunk in self.chunks:
            yield chunk

    async def aclose(self) -> None:
        self.closed = True


@dataclass(frozen=True)
class Route:
    provider: str = "vercel"
    base_url: str = BASE
    api_key: str = KEY
    session: str | None = None
    connection_id: uuid.UUID | None = None


def announced(request: httpx.Request) -> Callable[[str], Awaitable[None]]:
    trace = cast(Callable[[str, dict[str, Any]], Awaitable[None]], request.extensions["trace"])

    async def call(step: str) -> None:
        await trace(step, {})

    return call


async def test_chat_request_sends_bearer_auth_and_keeps_reply_unconsumed() -> None:
    seen: list[httpx.Request] = []
    body = b'{"model":"anthropic/claude-opus-5","messages":[{"role":"user","content":"hi"}]}'

    payload = json.dumps(
        {
            "id": "gen_01ARZ3NDEKTSV4RRFFQ69G5FAV",
            "object": "chat.completion",
            "model": "anthropic/claude-opus-5",
            "choices": [],
        }
    ).encode()
    stream = TrackedStream(payload)

    async def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        await announced(request)("http11.send_request_headers.started")
        return httpx.Response(200, headers={"x-vercel-id": REQUEST_ID}, stream=stream)

    sent = asyncio.Event()
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        made = make_adapter(client, Route(), 5.0)
        assert isinstance(made, VercelAdapter)
        upstream = await made.open(Chat(), body, stream=False, sent=sent)
        assert isinstance(upstream, Upstream)
        assert sent.is_set()
        assert upstream.generation_id == REQUEST_ID
        assert not upstream.reply.is_stream_consumed
        assert not stream.closed
        reply = await upstream.reply.aread()
        await upstream.reply.aclose()
    assert stream.closed

    request = seen[0]
    assert request.method == "POST"
    assert str(request.url) == f"{BASE}/chat/completions"
    assert request.headers["authorization"] == f"Bearer {KEY}"
    assert request.headers["content-type"] == "application/json"
    assert request.headers["accept-encoding"] == "identity"
    assert request.content == body
    assert json.loads(reply)["id"] == "gen_01ARZ3NDEKTSV4RRFFQ69G5FAV"


async def test_chat_stream_request_preserves_body_and_reply() -> None:
    seen: list[httpx.Request] = []
    body = b'{"model":"anthropic/claude-opus-5","messages":[],"stream":true}'
    chunks = b'data: {"id":"gen_01ARZ3NDEKTSV4RRFFQ69G5FAV"}\n\n'

    stream = TrackedStream(chunks)

    async def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        await announced(request)("http11.send_request_headers.started")
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            stream=stream,
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        made = make_adapter(client, Route(), 5.0)
        upstream = await made.open(Chat(), body, stream=True)
        assert not upstream.reply.is_stream_consumed
        assert not stream.closed
        assert await upstream.reply.aread() == chunks
        await upstream.reply.aclose()
    assert stream.closed

    assert seen[0].content == body
    assert json.loads(seen[0].content)["stream"] is True


async def test_responses_uses_responses_path() -> None:
    seen: list[httpx.Request] = []
    body = b'{"model":"openai/gpt-6-astra","input":"hi"}'

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"id": "gen_01ARZ3NDEKTSV4RRFFQ69G5FAV"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        made = make_adapter(client, Route(), 5.0)
        upstream = await made.open(Responses(), body, stream=False)
        await upstream.reply.aread()
        await upstream.reply.aclose()

    assert str(seen[0].url) == f"{BASE}/responses"
    assert seen[0].content == body


async def test_unsupported_format_raises_value_error() -> None:
    called = False

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal called
        called = True
        return httpx.Response(200)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        made = make_adapter(client, Route(), 5.0)
        with pytest.raises(ValueError):
            await made.open(Messages(), b"{}", stream=False)
    assert called is False


async def test_openrouter_only_fields_are_removed() -> None:
    seen: list[bytes] = []
    body = (
        b'{"model":"anthropic/claude-opus-5","messages":[],"temperature":0.5,'
        b'"provider":{"sort":"cost"},"plugins":[{"id":"x"}],"session_id":"s-1"}'
    )

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.content)
        return httpx.Response(200, json={"id": "gen_1"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        made = make_adapter(client, Route(), 5.0)
        upstream = await made.open(Chat(), body, stream=False)
        await upstream.reply.aread()
        await upstream.reply.aclose()

    assert json.loads(seen[0]) == {
        "model": "anthropic/claude-opus-5",
        "messages": [],
        "temperature": 0.5,
        "session_id": "s-1",
    }


async def test_body_without_openrouter_fields_is_byte_for_byte_preserved() -> None:
    seen: list[bytes] = []
    body = b'{ "model": "anthropic/claude-opus-5",  "messages": [] }\n'

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.content)
        return httpx.Response(200, json={"id": "gen_1"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        made = make_adapter(client, Route(), 5.0)
        upstream = await made.open(Chat(), body, stream=False)
        await upstream.reply.aread()
        await upstream.reply.aclose()

    assert seen == [body]


async def test_body_that_is_not_a_json_object_is_preserved() -> None:
    seen: list[bytes] = []
    body = b"not json at all"

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.content)
        return httpx.Response(200, json={"id": "gen_1"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        made = make_adapter(client, Route(), 5.0)
        upstream = await made.open(Chat(), body, stream=False)
        await upstream.reply.aread()
        await upstream.reply.aclose()

    assert seen == [body]


async def test_route_base_url_is_used_and_default_applies_when_empty() -> None:
    urls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        urls.append(str(request.url))
        return httpx.Response(200, json={"id": "gen_1"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        custom = make_adapter(client, Route(base_url="http://gateway.test/v1"), 5.0)
        upstream = await custom.open(Chat(), b"{}", stream=False)
        await upstream.reply.aread()
        await upstream.reply.aclose()
        default = make_adapter(client, Route(base_url=""), 5.0)
        upstream = await default.open(Chat(), b"{}", stream=False)
        await upstream.reply.aread()
        await upstream.reply.aclose()

    assert urls == [
        "http://gateway.test/v1/chat/completions",
        f"{DEFAULT_BASE_URL}/chat/completions",
    ]


@pytest.mark.parametrize("status", [400, 401, 402, 403, 404, 413, 422, 429, 503])
async def test_certainly_unbilled_statuses_are_refused_with_reason(status: int) -> None:
    streams: list[TrackedStream] = []

    def handler(request: httpx.Request) -> httpx.Response:
        stream = TrackedStream(
            b'{"error":{"message":"request was rejected","type":"invalid_request_error"}}'
        )
        streams.append(stream)
        return httpx.Response(status, headers={"x-vercel-id": REQUEST_ID}, stream=stream)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        made = make_adapter(client, Route(), 5.0)
        with pytest.raises(ProviderRefused) as refused:
            await made.open(Chat(), b"{}", stream=False)
    assert refused.value.status == status
    assert refused.value.reason == (None if status == 402 else "request was rejected")
    assert refused.value.privacy is False
    assert streams[0].closed


@pytest.mark.parametrize("status", [500, 502, 504])
async def test_ambiguous_5xx_is_uncertain(status: int) -> None:
    streams: list[TrackedStream] = []

    def handler(request: httpx.Request) -> httpx.Response:
        stream = TrackedStream(b'{"error":{"message":"server error"}}')
        streams.append(stream)
        return httpx.Response(status, headers={"x-vercel-id": REQUEST_ID}, stream=stream)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        made = make_adapter(client, Route(), 5.0)
        with pytest.raises(ProviderUncertain) as unclear:
            await made.open(Chat(), b"{}", stream=False)
    assert unclear.value.generation_id == REQUEST_ID
    assert streams[0].closed


async def test_http_200_captures_x_vercel_id_only_when_safe() -> None:
    values = iter([REQUEST_ID, "bad id with spaces", ""])

    def handler(request: httpx.Request) -> httpx.Response:
        value = next(values)
        headers = {"x-vercel-id": value} if value else {}
        return httpx.Response(200, headers=headers, json={"id": "gen_1"})

    found: list[str | None] = []
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        made = make_adapter(client, Route(), 5.0)
        for _ in range(3):
            upstream = await made.open(Chat(), b"{}", stream=False)
            found.append(upstream.generation_id)
            await upstream.reply.aread()
            await upstream.reply.aclose()

    assert found == [REQUEST_ID, None, None]


@pytest.mark.parametrize(
    "spec",
    [
        {"kind": "connect_error"},
        {"kind": "connect_timeout"},
        {"kind": "pool_timeout"},
        {"kind": "read_timeout", "sent": False},
        {"kind": "remote_protocol_error", "sent": False},
    ],
)
async def test_http_errors_before_sent_are_refused(spec: dict[str, Any]) -> None:
    errors: dict[str, type[httpx.HTTPError]] = {
        "connect_error": httpx.ConnectError,
        "connect_timeout": httpx.ConnectTimeout,
        "pool_timeout": httpx.PoolTimeout,
        "read_timeout": httpx.ReadTimeout,
        "remote_protocol_error": httpx.RemoteProtocolError,
    }

    async def handler(request: httpx.Request) -> httpx.Response:
        if spec.get("sent"):
            await announced(request)("http11.send_request_headers.started")
        raise errors[str(spec["kind"])]("transport failed")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        made = make_adapter(client, Route(), 5.0)
        with pytest.raises(ProviderRefused) as refused:
            await made.open(Chat(), b"{}", stream=False)
    assert refused.value.status is None
    assert refused.value.reason is None


@pytest.mark.parametrize("kind", ["read_timeout", "remote_protocol_error", "read_error"])
async def test_http_errors_after_sent_are_uncertain(kind: str) -> None:
    errors: dict[str, type[httpx.HTTPError]] = {
        "read_timeout": httpx.ReadTimeout,
        "remote_protocol_error": httpx.RemoteProtocolError,
        "read_error": httpx.ReadError,
    }

    async def handler(request: httpx.Request) -> httpx.Response:
        await announced(request)("http11.send_request_headers.started")
        raise errors[kind]("transport failed after sending")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        made = make_adapter(client, Route(), 5.0)
        with pytest.raises(ProviderUncertain) as unclear:
            await made.open(Chat(), b"{}", stream=False)
    assert unclear.value.generation_id is None


async def test_sent_is_set_only_on_send_request_headers_started() -> None:
    steps: list[bool] = []
    sent = asyncio.Event()

    async def handler(request: httpx.Request) -> httpx.Response:
        announce = announced(request)
        steps.append(sent.is_set())
        await announce("http11.send_request_body.started")
        steps.append(sent.is_set())
        await announce("http11.send_request_headers.started")
        steps.append(sent.is_set())
        return httpx.Response(200, json={"id": "gen_1"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        made = make_adapter(client, Route(), 5.0)
        upstream = await made.open(Chat(), b"{}", stream=False, sent=sent)
        await upstream.reply.aread()
        await upstream.reply.aclose()

    assert steps == [False, False, True]
    assert sent.is_set()


@pytest.mark.parametrize(
    "content, expected",
    [
        (
            b'{"error":{"message":"Invalid request: missing required parameter '
            b'\'model\'","type":"invalid_request_error"}}',
            "Invalid request: missing required parameter 'model'",
        ),
        (
            b'{"error":{"message":"Rate limit exceeded","type":"rate_limit_exceeded"}}',
            "Rate limit exceeded",
        ),
        (b'{"error":"plain provider message"}', "plain provider message"),
        (b'{"message":"top level message"}', "top level message"),
        (b'{"error":{"code":"invalid_request_error"}}', None),
        (b'{"error":{}}', None),
        (b"not json", None),
        (b"", None),
        (b"[" * 10000, None),
    ],
)
def test_error_reason_parsing(content: bytes, expected: str | None) -> None:
    assert reason_given(content) == expected


def test_reason_is_bounded_to_a_safe_length() -> None:
    message = "x" * 1000
    content = json.dumps({"error": {"message": message}}).encode()
    found = reason_given(content)
    assert found == "x" * 500


async def test_look_up_parses_cost_and_tokens_exactly() -> None:
    seen: list[httpx.Request] = []
    generation_id = "gen_01ARZ3NDEKTSV4RRFFQ69G5FAV"

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            200,
            json={
                "data": {
                    "id": generation_id,
                    "total_cost": 0.00123,
                    "market_cost": 0.0011,
                    "surcharge_cost": 0.00013,
                    "gateway_cost": 0.00123,
                    "upstream_inference_cost": 0,
                    "usage": 0.00123,
                    "model": "anthropic/claude-opus-5",
                    "provider_name": "anthropic",
                    "tokens_prompt": 100,
                    "tokens_completion": 50,
                    "native_tokens_prompt": 101,
                    "native_tokens_completion": 51,
                    "native_tokens_reasoning": 5,
                    "native_tokens_cached": 7,
                    "native_tokens_cache_creation": 3,
                }
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        made = make_adapter(client, Route(), 5.0)
        found = await made.look_up(generation_id)

    assert found == Usage(
        cost_nanos=1_230_000,
        served_model="anthropic/claude-opus-5",
        input_tokens=101,
        output_tokens=51,
        cache_read_tokens=7,
        cache_write_tokens=3,
    )
    request = seen[0]
    assert request.method == "GET"
    assert str(request.url) == f"{BASE}/generation?id={generation_id}"
    assert request.headers["authorization"] == f"Bearer {KEY}"


async def test_look_up_keeps_sub_nano_cost_exact() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"data": {"total_cost": 0.000000001}})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        made = make_adapter(client, Route(), 5.0)
        found = await made.look_up("gen_1")
    assert found == Usage(cost_nanos=1)


@pytest.mark.parametrize(
    "reply",
    [
        httpx.Response(
            404,
            json={
                "error": {
                    "message": "Usage event not found",
                    "type": "not_found_error",
                }
            },
        ),
        httpx.Response(200, json={"data": {"model": "anthropic/claude-opus-5"}}),
        httpx.Response(200, json={"error": {"message": "Usage event not found"}}),
        httpx.Response(200, content=b"not json"),
        httpx.Response(200, json={"data": {"total_cost": -1}}),
        httpx.Response(200, json={"data": {"total_cost": "0.00123"}}),
        httpx.Response(200, json={"data": {"total_cost": None}}),
        httpx.Response(500, json={"error": {"message": "server error"}}),
    ],
)
async def test_look_up_returns_none_for_unusable_replies(reply: httpx.Response) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return reply

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        made = make_adapter(client, Route(), 5.0)
        assert await made.look_up("gen_1") is None


async def test_look_up_returns_none_on_transport_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        made = make_adapter(client, Route(), 5.0)
        assert await made.look_up("gen_1") is None


async def test_look_up_falls_back_to_general_token_fields() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "data": {
                    "total_cost": 0.0001,
                    "tokens_prompt": 12,
                    "tokens_completion": 4,
                }
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        made = make_adapter(client, Route(), 5.0)
        found = await made.look_up("gen_1")
    assert found == Usage(cost_nanos=100_000, input_tokens=12, output_tokens=4)
