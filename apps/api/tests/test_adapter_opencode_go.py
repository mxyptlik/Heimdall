"""OpenCode Go adapter: session header, chat-only transport and refusal classes."""

import asyncio
import json
import re
from collections.abc import AsyncIterator, Awaitable, Callable, Coroutine
from decimal import Decimal
from typing import cast

import httpx
import pytest

from heimdall_api.adapter_opencode_go import OpenCodeGoAdapter, make_adapter
from heimdall_api.formats.base import Outcome
from heimdall_api.formats.chat import Chat
from heimdall_api.formats.messages import Messages
from heimdall_api.provider import ProviderRefused, ProviderUncertain

BASE = "https://opencode.ai/inference/go/openai/v1"
KEY = "test-opencode-key-not-real-0001"
BODY = b'{"model":"kimi-k3","messages":[{"role":"user","content":"hi"}]}'
REPLY = (
    b'{"id":"chatcmpl-1","object":"chat.completion","model":"kimi-k3",'
    b'"choices":[{"index":0,"message":{"role":"assistant","content":"hi"},'
    b'"finish_reason":"stop"}],"usage":{"prompt_tokens":1200,"completion_tokens":300,'
    b'"total_tokens":1500,"cost":0,"opencode":{"billing_source":"go",'
    b'"list_cost":0.00412,"allowance":0.00412}}}'
)

type Handler = Callable[[httpx.Request], Coroutine[None, None, httpx.Response]]
type Trace = Callable[[str, dict[str, object]], Awaitable[None]]


class TrackedStream(httpx.AsyncByteStream):
    def __init__(self, content: bytes) -> None:
        self.content = content
        self.closed = False

    async def __aiter__(self) -> AsyncIterator[bytes]:
        yield self.content

    async def aclose(self) -> None:
        self.closed = True


def tracked_response(status: int, content: bytes) -> tuple[httpx.Response, TrackedStream]:
    stream = TrackedStream(content)
    return httpx.Response(status, stream=stream), stream


class Route:
    def __init__(
        self,
        *,
        session: str | None = None,
        base_url: str = BASE,
        api_key: str = KEY,
    ) -> None:
        self.provider = "opencode-go"
        self.base_url = base_url
        self.api_key = api_key
        self.session = session
        self.connection_id = None


def client_for(handler: Handler) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def adapter_for(handler: Handler, *, session: str | None = None) -> OpenCodeGoAdapter:
    return make_adapter(client_for(handler), Route(session=session), 30.0)


async def fire_sent(request: httpx.Request) -> None:
    trace = request.extensions["trace"]
    assert callable(trace)
    await cast(Trace, trace)("http11.send_request_headers.started", {})


async def test_success_json_request_and_usage_shape_are_preserved() -> None:
    seen: list[httpx.Request] = []
    streams: list[TrackedStream] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        reply, stream = tracked_response(200, REPLY)
        streams.append(stream)
        return reply

    adapter = adapter_for(handler)
    upstream = await adapter.open(Chat(), BODY, stream=False)
    assert len(seen) == 1
    request = seen[0]
    assert request.method == "POST"
    assert str(request.url) == f"{BASE}/chat/completions"
    assert request.headers["authorization"] == f"Bearer {KEY}"
    assert re.fullmatch(r"heimdall-[0-9a-f]{32}", request.headers["x-opencode-session"])
    assert request.content == BODY
    assert upstream.generation_id is None
    assert not upstream.reply.is_stream_consumed
    assert not streams[0].closed
    received = await upstream.reply.aread()
    await upstream.reply.aclose()
    assert received == REPLY
    assert streams[0].closed

    fmt = Chat()
    outcome = Outcome()
    fmt.read(json.loads(received, parse_float=Decimal), outcome)
    usage = fmt.usage(outcome)
    assert usage is not None
    assert usage.cost_nanos == 0
    assert usage.input_tokens == 1200
    assert usage.output_tokens == 300
    assert outcome.usage["opencode"] == {
        "billing_source": "go",
        "list_cost": Decimal("0.00412"),
        "allowance": Decimal("0.00412"),
    }


async def test_supplied_session_is_used_and_generated_sessions_are_not_shared() -> None:
    sessions: list[str] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        sessions.append(request.headers["x-opencode-session"])
        return httpx.Response(200, content=REPLY)

    supplied = adapter_for(handler, session="conversation-42")
    first = await supplied.open(Chat(), BODY, stream=False)
    await first.reply.aread()
    await first.reply.aclose()
    generated = adapter_for(handler)
    second = await generated.open(Chat(), BODY, stream=False)
    await second.reply.aread()
    await second.reply.aclose()
    third = await generated.open(Chat(), BODY, stream=False)
    await third.reply.aread()
    await third.reply.aclose()
    assert sessions[0] == "conversation-42"
    assert re.fullmatch(r"heimdall-[0-9a-f]{32}", sessions[1])
    assert re.fullmatch(r"heimdall-[0-9a-f]{32}", sessions[2])
    assert sessions[1] != sessions[2]


async def test_stream_request_is_preserved_and_reply_is_left_unconsumed() -> None:
    seen: list[httpx.Request] = []
    streams: list[TrackedStream] = []
    stream_body = b'{"model":"kimi-k3","messages":[{"role":"user","content":"hi"}],"stream":true}'
    sse = (
        b'data: {"id":"1","object":"chat.completion.chunk","choices":[{"index":0,'
        b'"delta":{"content":"hi"},"finish_reason":null}]}\n\n'
        b'data: {"id":"1","object":"chat.completion.chunk","choices":[{"index":0,'
        b'"delta":{},"finish_reason":"stop"}]}\n\ndata: [DONE]\n\n'
    )

    async def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        reply, stream = tracked_response(200, sse)
        streams.append(stream)
        return reply

    adapter = adapter_for(handler)
    upstream = await adapter.open(Chat(), stream_body, stream=True)
    assert seen[0].content == stream_body
    assert seen[0].headers["authorization"] == f"Bearer {KEY}"
    assert re.fullmatch(r"heimdall-[0-9a-f]{32}", seen[0].headers["x-opencode-session"])
    assert not upstream.reply.is_stream_consumed
    assert not streams[0].closed
    assert await upstream.reply.aread() == sse
    await upstream.reply.aclose()
    assert streams[0].closed


async def test_body_cleanup_removes_only_openrouter_fields() -> None:
    seen: list[httpx.Request] = []
    with_fields = (
        b'{"model":"kimi-k3","messages":[{"role":"user","content":"hi"}],'
        b'"provider":{"order":["x"]},"plugins":[{"id":"file-parser"}]}'
    )
    expected = b'{"model":"kimi-k3","messages":[{"role":"user","content":"hi"}]}'
    plain = b'{ "model" : "kimi-k3", "messages" : [{"role":"user","content":"hi"}] }'

    async def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, content=REPLY)

    adapter = adapter_for(handler)
    first = await adapter.open(Chat(), with_fields, stream=False)
    await first.reply.aread()
    await first.reply.aclose()
    second = await adapter.open(Chat(), plain, stream=False)
    await second.reply.aread()
    await second.reply.aclose()
    assert seen[0].content == expected
    assert seen[1].content == plain


async def test_unsupported_format_raises_value_error_without_sending() -> None:
    sent: list[httpx.Request] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return httpx.Response(200, content=REPLY)

    adapter = adapter_for(handler)
    with pytest.raises(ValueError):
        await adapter.open(Messages(), BODY, stream=False)
    assert sent == []


async def test_missing_session_id_error_is_refused_with_reason() -> None:
    answer = json.dumps(
        {
            "type": "error",
            "error": {
                "type": "MissingSessionID",
                "message": "Request is missing x-opencode-session header",
            },
        }
    ).encode()
    streams: list[TrackedStream] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        reply, stream = tracked_response(400, answer)
        streams.append(stream)
        return reply

    adapter = adapter_for(handler)
    with pytest.raises(ProviderRefused) as caught:
        await adapter.open(Chat(), BODY, stream=False)
    assert caught.value.status == 400
    assert caught.value.reason == "Request is missing x-opencode-session header"
    assert caught.value.privacy is False
    assert streams[0].closed


async def test_openai_compatible_error_reason_is_refused() -> None:
    answer = b'{"error":{"message":"Invalid API key","type":"authentication_error"}}'

    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, content=answer)

    adapter = adapter_for(handler)
    with pytest.raises(ProviderRefused) as caught:
        await adapter.open(Chat(), BODY, stream=False)
    assert caught.value.status == 401
    assert caught.value.reason == "Invalid API key"
    assert caught.value.privacy is False


@pytest.mark.parametrize(
    ("status", "answer", "expected"),
    [
        (
            402,
            b'{"error":{"message":"Monthly quota exceeded"}}',
            "Monthly quota exceeded",
        ),
        (
            402,
            b'{"error":{"message":"Monthly allowance exhausted"}}',
            "Monthly allowance exhausted",
        ),
        (
            403,
            json.dumps(
                {
                    "type": "error",
                    "error": {
                        "type": "EntitlementError",
                        "message": "OpenCode Go subscription required.",
                    },
                }
            ).encode(),
            "OpenCode Go subscription required.",
        ),
        (
            429,
            b'{"error":{"message":"Too many requests"}}',
            "Too many requests",
        ),
        (
            403,
            b'{"error":{"message":"Forbidden"}}',
            "Forbidden",
        ),
        (429, b"", "rate limit or plan quota reached"),
    ],
)
async def test_plan_limit_errors_are_refused_and_marked(
    status: int, answer: bytes, expected: str
) -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, content=answer)

    adapter = adapter_for(handler)
    with pytest.raises(ProviderRefused) as caught:
        await adapter.open(Chat(), BODY, stream=False)
    assert caught.value.status == status
    assert caught.value.reason == expected
    assert not caught.value.reason.lower().startswith("plan limit:")
    assert caught.value.privacy is False
    assert caught.value.body == (answer or None)


@pytest.mark.parametrize("status", [408, 500, 502, 503, 504])
async def test_server_errors_and_timeouts_are_uncertain(status: int) -> None:
    streams: list[TrackedStream] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        reply, stream = tracked_response(status, b'{"error":{"message":"provider failure"}}')
        streams.append(stream)
        return reply

    adapter = adapter_for(handler)
    with pytest.raises(ProviderUncertain) as caught:
        await adapter.open(Chat(), BODY, stream=False)
    assert caught.value.generation_id is None
    assert streams[0].closed


async def test_sent_event_is_set_by_trace_extension() -> None:
    sent = asyncio.Event()

    async def handler(request: httpx.Request) -> httpx.Response:
        assert not sent.is_set()
        await fire_sent(request)
        assert sent.is_set()
        return httpx.Response(200, content=REPLY)

    adapter = adapter_for(handler)
    upstream = await adapter.open(Chat(), BODY, stream=False, sent=sent)
    assert sent.is_set()
    await upstream.reply.aread()
    await upstream.reply.aclose()


@pytest.mark.parametrize("kind", [httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout])
async def test_connect_errors_are_refused(kind: type[httpx.HTTPError]) -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        raise kind("cannot connect")

    adapter = adapter_for(handler)
    with pytest.raises(ProviderRefused) as caught:
        await adapter.open(Chat(), BODY, stream=False)
    assert caught.value.status is None


async def test_http_error_before_sent_is_refused() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadError("connection reset")

    adapter = adapter_for(handler)
    with pytest.raises(ProviderRefused) as caught:
        await adapter.open(Chat(), BODY, stream=False)
    assert caught.value.status is None


async def test_http_error_after_sent_is_uncertain() -> None:
    sent = asyncio.Event()

    async def handler(request: httpx.Request) -> httpx.Response:
        await fire_sent(request)
        raise httpx.ReadError("connection reset")

    adapter = adapter_for(handler)
    with pytest.raises(ProviderUncertain) as caught:
        await adapter.open(Chat(), BODY, stream=False, sent=sent)
    assert sent.is_set()
    assert caught.value.generation_id is None


async def test_look_up_returns_none_without_calling_provider() -> None:
    calls: list[httpx.Request] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, content=REPLY)

    adapter = adapter_for(handler)
    assert await adapter.look_up("any-generation-id") is None
    assert calls == []
