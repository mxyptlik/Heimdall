"""OpenRouter serving adapter: auth, formats, refusals, uncertainty and cost lookup."""

import asyncio
import json
from collections.abc import AsyncIterator, Awaitable, Callable
from types import SimpleNamespace
from typing import Any, cast

import httpx
import pytest

from heimdall_api.adapter_openrouter import OpenRouterAdapter, make_adapter
from heimdall_api.formats.base import Format
from heimdall_api.formats.chat import Chat
from heimdall_api.formats.messages import Messages
from heimdall_api.formats.responses import Responses
from heimdall_api.ledger import Usage
from heimdall_api.provider import ProviderRefused, ProviderUncertain

BASE = "https://openrouter.ai/api/v1"
KEY = "test-key-not-real"
Handler = Callable[[httpx.Request], Any]


class TrackedStream(httpx.AsyncByteStream):
    """An HTTP body that records whether it was read and whether it was closed."""

    def __init__(self, content: bytes) -> None:
        self.content = content
        self.was_read = False
        self.was_closed = False

    async def __aiter__(self) -> AsyncIterator[bytes]:
        self.was_read = True
        yield self.content

    async def aclose(self) -> None:
        self.was_closed = True


def route(**changes: object) -> object:
    values: dict[str, object] = {
        "provider": "openrouter",
        "base_url": BASE,
        "api_key": KEY,
        "session": None,
        "connection_id": None,
    }
    values.update(changes)
    return SimpleNamespace(**values)


def client_for(handler: Handler) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def trace_of(request: httpx.Request) -> Callable[[str, dict[str, Any]], Awaitable[None]]:
    return cast(Callable[[str, dict[str, Any]], Awaitable[None]], request.extensions["trace"])


@pytest.mark.parametrize("fmt", [Chat(), Messages(), Responses()], ids=lambda f: f.name)
@pytest.mark.parametrize("stream", [False, True])
async def test_open_sends_the_request_and_keeps_the_reply_unconsumed(
    fmt: Format, stream: bool
) -> None:
    seen: list[httpx.Request] = []
    reply_body = TrackedStream(b'{"ok":true}')

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, stream=reply_body, headers={"x-generation-id": "gen-abc-123"})

    body = b'{"model":"maker/model","provider":{"order":["a"]},"plugins":[{"id":"x"}]}'
    async with client_for(handler) as client:
        adapter = make_adapter(client, route(), 7.5)
        assert isinstance(adapter, OpenRouterAdapter)
        upstream = await adapter.open(fmt, body, stream=stream)
        assert reply_body.was_read is False
        assert reply_body.was_closed is False
        assert upstream.generation_id == "gen-abc-123"
        assert upstream.reply.status_code == 200
        assert await upstream.reply.aread() == b'{"ok":true}'
        await upstream.reply.aclose()

    request = seen[0]
    assert request.method == "POST"
    assert str(request.url) == f"{BASE}{fmt.path}"
    assert request.headers["authorization"] == f"Bearer {KEY}"
    assert request.headers["content-type"] == "application/json"
    assert request.headers["accept-encoding"] == "identity"
    assert request.content == body
    assert request.extensions["timeout"]["read"] == (7.5 if stream else None)
    assert reply_body.was_read is True


@pytest.mark.parametrize(
    ("base_url", "expected"),
    [
        ("", BASE),
        (BASE, BASE),
        ("https://proxy.example/v1", "https://proxy.example/v1"),
        ("https://proxy.example/v1/", "https://proxy.example/v1"),
    ],
)
async def test_the_base_url_comes_from_the_route_or_the_default(
    base_url: str, expected: str
) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, content=b"{}")

    async with client_for(handler) as client:
        upstream = await make_adapter(client, route(base_url=base_url), 5.0).open(
            Chat(), b"{}", stream=False
        )
        await upstream.reply.aclose()

    assert str(seen[0].url) == f"{expected}/chat/completions"


@pytest.mark.parametrize(
    ("header", "expected"),
    [
        ("gen-abc-123", "gen-abc-123"),
        ("gen-" + "a" * 120, "gen-" + "a" * 120),
        ("gen-" + "a" * 121, None),
        ("gen-", None),
        ("gen-a_b", None),
        ("gen-a b", None),
        ("prefix-gen-abc", None),
        ("gen-abc ", None),
    ],
)
async def test_the_generation_id_must_match_openrouters_shape(
    header: str, expected: str | None
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"{}", headers={"x-generation-id": header})

    async with client_for(handler) as client:
        upstream = await make_adapter(client, route(), 5.0).open(Chat(), b"{}", stream=False)
        await upstream.reply.aclose()

    assert upstream.generation_id == expected


@pytest.mark.parametrize("status", [400, 401, 402, 403, 404, 413, 422, 429, 503])
async def test_refused_statuses_are_certain_and_bodies_are_cleaned_up(status: int) -> None:
    content = json.dumps({"error": {"code": status, "message": "no"}}).encode()
    reply_body = TrackedStream(content)

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, stream=reply_body)

    async with client_for(handler) as client:
        with pytest.raises(ProviderRefused) as caught:
            await make_adapter(client, route(), 5.0).open(Chat(), b"{}", stream=False)

    refused = caught.value
    assert refused.status == status
    assert refused.privacy is False
    assert refused.reason == ("no" if status in {400, 413, 422} else None)
    assert reply_body.was_read is (status in {400, 401, 402, 403, 404, 413, 422, 429})
    assert reply_body.was_closed is True


@pytest.mark.parametrize(
    ("content", "expected"),
    [
        (b'{"error":{"code":400,"message":"bad model"}}', "bad model"),
        (b'{"error":{"code":400,"message":"' + b"x" * 600 + b'"}}', "x" * 500),
        (b'{"error":{"code":400,"message":123}}', None),
        (b'{"error":["wrong"]}', None),
        (b"not json", None),
        (b"[1,2]", None),
    ],
)
async def test_a_400_reason_is_parsed_and_capped(content: bytes, expected: str | None) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, content=content)

    async with client_for(handler) as client:
        with pytest.raises(ProviderRefused) as caught:
            await make_adapter(client, route(), 5.0).open(Chat(), b"{}", stream=False)

    assert caught.value.status == 400
    assert caught.value.reason == expected


@pytest.mark.parametrize(
    ("message", "privacy"),
    [
        (
            "No endpoints found matching your data policy (Free model training).",
            True,
        ),
        ("No endpoints found matching your Data Policy", True),
        ("Model not found", False),
        ("No endpoints found matching our database policy", False),
        ("", False),
    ],
)
async def test_a_404_is_a_privacy_refusal_only_when_openrouter_says_data_policy(
    message: str, privacy: bool
) -> None:
    content = json.dumps({"error": {"code": 404, "message": message}}).encode()

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, content=content)

    async with client_for(handler) as client:
        with pytest.raises(ProviderRefused) as caught:
            await make_adapter(client, route(), 5.0).open(Chat(), b"{}", stream=False)

    assert caught.value.status == 404
    assert caught.value.reason is None
    assert caught.value.privacy is privacy


@pytest.mark.parametrize(
    ("content", "generation_id", "refused", "expected_generation"),
    [
        (b'{"error":{"code":502,"message":"bad gateway"}}', None, True, None),
        (b'{"error":{"code":502,"message":"bad gateway"}}', "gen-abc", False, "gen-abc"),
        (b'{"error":{"code":500,"message":"oops"}}', None, False, None),
        (b'{"error":{"message":"oops"}}', None, False, None),
        (b'{"error":{"code":"502"}}', None, False, None),
        (b"[]", None, False, None),
        (b"not json", None, False, None),
    ],
)
async def test_502_is_refused_only_for_openrouters_own_error_without_a_generation_id(
    content: bytes,
    generation_id: str | None,
    refused: bool,
    expected_generation: str | None,
) -> None:
    headers = {"x-generation-id": generation_id} if generation_id else {}
    reply_body = TrackedStream(content)

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(502, stream=reply_body, headers=headers)

    async with client_for(handler) as client:
        adapter = make_adapter(client, route(), 5.0)
        if refused:
            with pytest.raises(ProviderRefused) as refused_error:
                await adapter.open(Chat(), b"{}", stream=False)
            assert (refused_error.value.status, refused_error.value.reason) == (502, None)
        else:
            with pytest.raises(ProviderUncertain) as uncertain:
                await adapter.open(Chat(), b"{}", stream=False)
            assert uncertain.value.generation_id == expected_generation

    assert reply_body.was_read is True
    assert reply_body.was_closed is True


@pytest.mark.parametrize(
    ("status", "generation_id", "expected_generation"),
    [
        (500, None, None),
        (500, "gen-abc", "gen-abc"),
        (503, "gen-abc", "gen-abc"),
    ],
)
async def test_ambiguous_5xx_replies_are_uncertain(
    status: int, generation_id: str | None, expected_generation: str | None
) -> None:
    headers = {"x-generation-id": generation_id} if generation_id else {}
    content = b'{"error":{"code":500,"message":"oops"}}'
    reply_body = TrackedStream(content)

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, stream=reply_body, headers=headers)

    async with client_for(handler) as client:
        with pytest.raises(ProviderUncertain) as caught:
            await make_adapter(client, route(), 5.0).open(Chat(), b"{}", stream=False)

    assert caught.value.generation_id == expected_generation
    assert reply_body.was_read is False
    assert reply_body.was_closed is True


@pytest.mark.parametrize("status", [402, 429])
async def test_402_and_429_are_refused_and_read_for_limit_metadata(status: int) -> None:
    reply_body = TrackedStream(b'{"error":{"code":' + str(status).encode() + b"}}")

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, stream=reply_body)

    async with client_for(handler) as client:
        with pytest.raises(ProviderRefused) as caught:
            await make_adapter(client, route(), 5.0).open(Chat(), b"{}", stream=False)

    assert (caught.value.status, caught.value.reason, caught.value.privacy) == (
        status,
        None,
        False,
    )
    assert reply_body.was_read is True
    assert reply_body.was_closed is True
    assert caught.value.body == b'{"error":{"code":' + str(status).encode() + b"}}"


@pytest.mark.parametrize(
    "failure",
    [
        httpx.ConnectError("down"),
        httpx.ConnectTimeout("slow"),
        httpx.PoolTimeout("busy"),
    ],
)
async def test_connect_failures_before_sending_are_refused(failure: Exception) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise failure

    event = asyncio.Event()
    async with client_for(handler) as client:
        with pytest.raises(ProviderRefused) as caught:
            await make_adapter(client, route(), 5.0).open(Chat(), b"{}", stream=False, sent=event)

    assert caught.value.status is None
    assert event.is_set() is False


@pytest.mark.parametrize(
    "failure",
    [
        httpx.ReadError("lost"),
        httpx.ReadTimeout("slow"),
        httpx.RemoteProtocolError("broken"),
    ],
)
async def test_other_http_errors_are_refused_before_sending_and_uncertain_after(
    failure: Exception,
) -> None:
    def before(request: httpx.Request) -> httpx.Response:
        raise failure

    event = asyncio.Event()
    async with client_for(before) as client:
        with pytest.raises(ProviderRefused) as refused:
            await make_adapter(client, route(), 5.0).open(Chat(), b"{}", stream=False, sent=event)
    assert refused.value.status is None
    assert event.is_set() is False

    async def after(request: httpx.Request) -> httpx.Response:
        await trace_of(request)("send_request_headers.started", {})
        assert event.is_set()
        raise failure

    async with client_for(after) as client:
        with pytest.raises(ProviderUncertain) as uncertain:
            await make_adapter(client, route(), 5.0).open(Chat(), b"{}", stream=False, sent=event)
    assert uncertain.value.generation_id is None


async def test_the_sent_event_is_set_only_by_the_send_headers_step() -> None:
    event = asyncio.Event()
    states: list[bool] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        trace = trace_of(request)
        await trace("connection.connect_tcp.started", {})
        states.append(event.is_set())
        await trace("send_request_headers.started", {})
        states.append(event.is_set())
        return httpx.Response(200, content=b"{}")

    async with client_for(handler) as client:
        upstream = await make_adapter(client, route(), 5.0).open(
            Chat(), b"{}", stream=False, sent=event
        )
        await upstream.reply.aclose()

    assert states == [False, True]
    assert event.is_set() is True


async def test_look_up_returns_exact_usage() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        content = (
            b'{"data":{"total_cost":1.13,"native_tokens_prompt":11,'
            b'"native_tokens_completion":7,"native_tokens_cached":3,'
            b'"model":"openai/gpt\\u0000x"}}'
        )
        return httpx.Response(200, content=content)

    async with client_for(handler) as client:
        found = await make_adapter(client, route(), 5.0).look_up("gen-abc-123")

    assert found == Usage(
        cost_nanos=1_130_000_000,
        served_model="openai/gptx",
        input_tokens=11,
        output_tokens=7,
        cache_read_tokens=3,
    )
    request = seen[0]
    assert request.method == "GET"
    assert str(request.url) == f"{BASE}/generation?id=gen-abc-123"
    assert request.headers["authorization"] == f"Bearer {KEY}"
    assert request.extensions["timeout"]["read"] == 20


async def test_look_up_rounds_a_fractional_nano_up() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b'{"data":{"total_cost":0.0000000001}}')

    async with client_for(handler) as client:
        found = await make_adapter(client, route(), 5.0).look_up("gen-x")

    assert found == Usage(cost_nanos=1)


async def test_look_up_keeps_only_valid_token_counts_and_model_text() -> None:
    content = (
        b'{"data":{"total_cost":0.000019992,"native_tokens_prompt":-1,'
        b'"native_tokens_completion":true,"native_tokens_cached":2,"model":12}}'
    )

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=content)

    async with client_for(handler) as client:
        found = await make_adapter(client, route(), 5.0).look_up("gen-x")

    assert found == Usage(
        cost_nanos=19_992,
        served_model=None,
        input_tokens=None,
        output_tokens=None,
        cache_read_tokens=2,
    )


@pytest.mark.parametrize(
    ("status", "content"),
    [
        (404, b'{"data":{"total_cost":1}}'),
        (200, b"not json"),
        (200, b'{"data":{}}'),
        (200, b'{"data":{"total_cost":-1}}'),
        (200, b'{"data":{"total_cost":"1.00"}}'),
        (200, b'{"data":{"total_cost":null}}'),
        (200, b'{"data":[]}'),
    ],
)
async def test_look_up_returns_none_on_a_bad_reply(status: int, content: bytes) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, content=content)

    async with client_for(handler) as client:
        assert await make_adapter(client, route(), 5.0).look_up("gen-x") is None


async def test_look_up_returns_none_on_a_transport_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down")

    async with client_for(handler) as client:
        assert await make_adapter(client, route(), 5.0).look_up("gen-x") is None


async def test_the_api_key_is_never_logged_or_returned(
    caplog: pytest.LogCaptureFixture,
) -> None:
    def refusal(request: httpx.Request) -> httpx.Response:
        return httpx.Response(402, content=b'{"error":{"code":402,"message":"no credits"}}')

    def unclear(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, content=b'{"error":{"code":500,"message":"oops"}}')

    def lookup_error(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, content=b"not json")

    with caplog.at_level("DEBUG"):
        for handler, expected in ((refusal, ProviderRefused), (unclear, ProviderUncertain)):
            async with client_for(handler) as client:
                with pytest.raises(expected) as caught:
                    await make_adapter(client, route(), 5.0).open(Chat(), b"{}", stream=False)
                assert KEY not in str(caught.value)
                assert KEY not in repr(caught.value)
        async with client_for(lookup_error) as client:
            assert await make_adapter(client, route(), 5.0).look_up("gen-x") is None

    assert KEY not in caplog.text
