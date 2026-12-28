"""Local regressions from the integration review. All upstream traffic uses MockTransport."""

import json
from pathlib import Path

import httpx
import pytest

from heimdall_api.formats import bridge
from heimdall_api.sse import data_of

from . import test_integration_e2e as fixture
from .conftest import POOL
from .test_bridge_messages import MODEL, chat_only, streamed
from .test_integration_e2e import KEYS, database_url, running_app

__all__ = ["database_url"]


@pytest.mark.parametrize("limit", ["workspace", "key"])
async def test_translated_hold_covers_the_actual_text(
    database_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, limit: str
) -> None:
    name = "google/gemini-3-test"
    monkeypatch.setattr(fixture, "POOL", json.loads(json.dumps(POOL).replace(MODEL, name)))
    async with running_app(database_url, tmp_path) as world:
        offer = chat_only().model_copy(update={"id": name, "maker": "google"})
        await world.connect("openrouter", KEYS["openrouter"], offers=[offer])
        if limit == "key":
            await world.pool.execute(
                "UPDATE core.api_keys SET limit_nanos=500000 WHERE workspace_id=$1", world.workspace
            )
        else:
            await world.pool.execute(
                "UPDATE core.workspaces SET cap_nanos=500000 WHERE id=$1", world.workspace
            )
        for image in (False, True):
            parts = [{"type": "output_text", "text": "ok"}]
            if image:
                parts.append(
                    {"type": "input_image", "image_url": "data:image/png;base64," + "A" * 10160}
                )
            items = [
                {"role": "user", "content": "hi"},
                {"role": "assistant", "content": parts},
                {"role": "user", "content": " hello" * 1000},
            ]
            reply = await world.client.post(
                "/v1/responses", json={"model": name, "input": items, "max_output_tokens": 20}
            )
            assert reply.status_code == 402
            assert not world.upstream.requests


async def test_failover_retranslates_original_input(database_url: str, tmp_path: Path) -> None:
    async with running_app(database_url, tmp_path) as world:
        for provider, price in [("openrouter", "1"), ("google-ai-studio", "2")]:
            await world.connect(
                provider, KEYS["openrouter"], offers=[chat_only(provider, usd_in=price)]
            )

        def respond(request: httpx.Request) -> httpx.Response:
            if len(world.upstream.requests) == 1:
                return httpx.Response(503, json={"error": {"message": "busy"}})
            return httpx.Response(200, json=fixture.reply_for(request.url.path))

        world.upstream.respond = respond
        body = {
            "model": MODEL,
            "input": "important",
            "instructions": "keep",
            "tools": [{"type": "function", "name": "f", "parameters": {"type": "object"}}],
        }
        reply = await world.client.post("/v1/responses", json=body)
        assert reply.status_code == 200
        first, second = world.upstream.bodies
        assert (
            second["messages"]
            == first["messages"]
            == [{"role": "system", "content": "keep"}, {"role": "user", "content": "important"}]
        )
        assert (
            second["tools"]
            == first["tools"]
            == [{"type": "function", "function": {"name": "f", "parameters": {"type": "object"}}}]
        )


@pytest.mark.parametrize("source", ["messages", "responses"])
def test_interleaved_calls_match_their_ids(source: str) -> None:
    events = bridge.events(bridge.Bridge(source, ()))
    for call_id, fragment in (("a", '{"x":'), ("b", '{"y":'), ("a", "1}"), ("b", "2}")):
        part = {"id": call_id, "function": {"name": call_id, "arguments": fragment}}
        chunk: dict[str, object] = {"choices": [{"delta": {"tool_calls": [part]}}]}
        events.feed(b"data: " + json.dumps(chunk).encode() + b"\n\n")
    data = [json.loads(data_of(event) or b"{}") for event in events.feed(b"data: [DONE]\n\n")]
    if source == "messages":
        got = [e["delta"]["partial_json"] for e in data if e["type"] == "content_block_delta"]
    else:
        got = [item["arguments"] for item in data[-1]["response"]["output"]]
    assert got == ['{"x":1}', '{"y":2}']


@pytest.mark.parametrize("source", ["messages", "responses"])
@pytest.mark.parametrize("bad", ["object", "empty", "invalid_json"])
async def test_unusable_reply_closes_hold(
    database_url: str, tmp_path: Path, source: str, bad: str
) -> None:
    async with running_app(database_url, tmp_path) as world:
        await world.connect("openrouter", KEYS["openrouter"], offers=[chat_only()])
        arguments = {"x": 1} if bad == "object" else '{"x":'
        calls = (
            []
            if bad == "empty"
            else [{"id": "a", "function": {"name": "go", "arguments": arguments}}]
        )
        choice = {
            "message": {"role": "assistant", "tool_calls": calls},
            "finish_reason": "tool_calls" if calls else "stop",
        }
        world.upstream.respond = lambda _: httpx.Response(
            200,
            json={
                "id": "x",
                "model": MODEL,
                "choices": [choice],
                "usage": {"prompt_tokens": 10, "completion_tokens": 2},
            },
        )
        body = (
            {"input": "hi"}
            if source == "responses"
            else {"messages": [{"role": "user", "content": "hi"}], "max_tokens": 20}
        )
        try:
            res = await world.client.post("/v1/" + source, json={"model": MODEL, **body})
        finally:
            assert not await world.pool.fetchval(
                "SELECT EXISTS(SELECT FROM core.attempts WHERE workspace_id=$1 AND state='held')",
                world.workspace,
            )
        assert res.status_code == 502
        assert res.json()["error"]["code"] == "PROVIDER_FAILED"
        assert not await world.pool.fetchval(
            "SELECT EXISTS(SELECT FROM core.requests WHERE workspace_id=$1 AND state='succeeded')",
            world.workspace,
        )


@pytest.mark.parametrize("source", ["messages", "responses"])
@pytest.mark.parametrize("case", ["cut", "error", "malformed", "empty", "invalid_json"])
async def test_stream_needs_a_delivered_answer(
    database_url: str, tmp_path: Path, source: str, case: str
) -> None:
    async with running_app(database_url, tmp_path) as world:
        await world.connect("openrouter", KEYS["openrouter"], offers=[chat_only()])
        arguments: object = (
            {"x": 1} if case == "malformed" else '{"x":' if case == "invalid_json" else "{}"
        )
        tool = {"index": 0, "id": "a", "function": {"name": "go", "arguments": arguments}}
        chunk: dict[str, object] = {
            "id": "x",
            "model": MODEL,
            "choices": [
                {"index": 0, "delta": {"tool_calls": [tool]}, "finish_reason": "tool_calls"}
            ],
        }
        events: list[dict[str, object]] = [] if case == "empty" else [chunk]
        if case == "error":
            events.append({"type": "error", "message": "busy"})
        events.append({"choices": [], "usage": {"prompt_tokens": 10, "completion_tokens": 2}})
        stream = "".join("data: " + json.dumps(event) + "\n\n" for event in events)
        if case != "cut":
            stream += "data: [DONE]\n\n"
        world.upstream.respond = lambda _: httpx.Response(
            200, content=stream.encode(), headers={"content-type": "text/event-stream"}
        )
        body = (
            {"input": "hi"}
            if source == "responses"
            else {"messages": [{"role": "user", "content": "hi"}], "max_tokens": 20}
        )
        res = await world.client.post(
            "/v1/" + source, json={"model": MODEL, **body, "stream": True}
        )
        receipt, _ = await fixture.receipt_for(world, res)
        assert receipt["state"] == "unknown"
        assert receipt["attempts"][0]["state"] != "held"
        error = "event: response.failed" if source == "responses" else "event: error"
        assert res.text.count(error) == 1
        assert "response.completed" not in res.text and "message_stop" not in res.text


async def test_stream_header_disconnect_settles(
    database_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from starlette.types import Message, Receive, Scope, Send

    from heimdall_api.calls import _Relay

    original = _Relay.__call__

    async def disconnected(self: _Relay, scope: Scope, receive: Receive, send: Send) -> None:
        async def broken(message: Message) -> None:
            raise RuntimeError

        await original(self, scope, receive, broken)

    monkeypatch.setattr(_Relay, "__call__", disconnected)
    async with running_app(database_url, tmp_path) as world:
        await world.connect("openrouter", KEYS["openrouter"], offers=[chat_only()])
        world.upstream.respond = lambda _: streamed({"content": "hello"})
        with pytest.raises(RuntimeError):
            await world.client.post(
                "/v1/responses", json={"model": MODEL, "input": "hi", "stream": True}
            )
        assert len(world.upstream.requests) == 1
        assert not await world.pool.fetchval(
            "SELECT EXISTS(SELECT FROM core.attempts WHERE workspace_id=$1 AND state='held')",
            world.workspace,
        )


@pytest.mark.parametrize("source", ["messages", "responses"])
@pytest.mark.parametrize("stream", [True, False])
async def test_google_output_matches_receipt(
    database_url: str, tmp_path: Path, source: str, stream: bool
) -> None:
    async with running_app(database_url, tmp_path) as world:
        await world.connect(
            "google-ai-studio", KEYS["openrouter"], offers=[chat_only("google-ai-studio")]
        )
        usage = {"prompt_tokens": 10, "completion_tokens": 2, "total_tokens": 20}
        reply = {
            "id": "x",
            "model": "gemini-test",
            "choices": [{"message": {"content": "ok"}, "finish_reason": "stop"}],
            "usage": usage,
        }
        if stream:
            first = {
                "id": "x",
                "model": "gemini-test",
                "object": "chat.completion.chunk",
                "choices": [{"delta": {"content": "ok"}, "finish_reason": "stop"}],
            }
            chunks = [first, {"choices": [], "usage": usage}]
            raw = "".join("data: " + json.dumps(c) + "\n\n" for c in chunks) + "data: [DONE]\n\n"
            world.upstream.respond = lambda _: httpx.Response(
                200, content=raw.encode(), headers={"content-type": "text/event-stream"}
            )
        else:
            world.upstream.respond = lambda _: httpx.Response(200, json=reply)
        body = (
            {"input": "hi"}
            if source == "responses"
            else {"messages": [{"role": "user", "content": "hi"}], "max_tokens": 20}
        )
        res = await world.client.post(
            "/v1/" + source, json={"model": MODEL, **body, "stream": stream}
        )
        receipt, _ = await fixture.receipt_for(world, res)
        if stream:
            final = next(
                json.loads(line[6:])
                for line in res.text.splitlines()
                if line.startswith("data: ")
                and ("response.completed" in line or "message_delta" in line)
            )
            shown = final.get("response", final)["usage"]
        else:
            shown = res.json()["usage"]
        assert shown["output_tokens"] == receipt["attempts"][0]["output_tokens"] == 10
        if source == "responses":
            assert shown["total_tokens"] == 20


@pytest.mark.parametrize("tool", [True, False])
@pytest.mark.parametrize("pdf", [True, False])
def test_document_keeps_title_and_context(tool: bool, pdf: bool) -> None:
    source = (
        {"type": "base64", "media_type": "application/pdf", "data": "YWJj"}
        if pdf
        else {"type": "text", "media_type": "text/plain", "data": "123"}
    )
    doc = {"type": "document", "source": source, "title": "length", "context": "units are cm"}
    block = {"type": "tool_result", "tool_use_id": "a", "content": [doc]} if tool else doc
    body = {"model": MODEL, "messages": [{"role": "user", "content": [block]}]}
    chat, _, _ = bridge.to_chat("messages", body, None)
    sent = json.dumps(chat["messages"])
    assert "length" in sent and "units are cm" in sent
    assert source["data"] in sent


@pytest.mark.parametrize("stream", [True, False])
def test_response_reports_requested_tool_settings(stream: bool) -> None:
    settings = {
        "tools": [{"type": "function", "name": "f", "parameters": {"type": "object"}}],
        "tool_choice": "required",
        "parallel_tool_calls": False,
    }
    _, translation, _ = bridge.to_chat(
        "responses", {"model": MODEL, "input": "hi", **settings}, None
    )
    if stream:
        events = bridge.events(translation)
        start = events.feed(b'data: {"choices":[{"delta":{"content":"ok"}}]}\n\n')
        end = events.feed(b"data: [DONE]\n\n")
        replies = [
            json.loads(data_of(event) or b"{}")["response"]
            for event in (start[0], start[1], end[-1])
        ]
    else:
        replies = [
            json.loads(bridge.whole(translation, b'{"choices":[{"message":{"content":"ok"}}]}'))
        ]
    for reply in replies:
        assert {k: reply[k] for k in settings} == settings


async def test_native_messages_null_output_config(database_url: str, tmp_path: Path) -> None:
    async with running_app(database_url, tmp_path) as world:
        await world.connect("anthropic", KEYS["openrouter"], offers=[fixture.offer("anthropic")])
        body = {
            "model": fixture.MODEL,
            "messages": [{"role": "user", "content": "hi"}],
            "thinking": {"type": "disabled"},
            "output_config": None,
            "max_tokens": 50,
        }
        reply = await world.client.post("/v1/messages", json=body)
        assert reply.status_code == 200
        assert [request.url.path for request in world.upstream.requests] == ["/anthropic/messages"]
        assert world.upstream.bodies[0]["thinking"] == {"type": "disabled"}
        assert "output_config" not in world.upstream.bodies[0]
