"""Translation errors must not abandon the provider stream or its reported cost."""

import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from heimdall_api.formats.chat import Chat

from .test_bridge_messages import MODEL, chat_only
from .test_integration_e2e import KEYS, database_url, running_app

__all__ = ["database_url"]

BAD_CALLS: dict[str, dict[str, Any]] = {
    "arguments_object": {"index": 0, "id": "a", "function": {"name": "go", "arguments": {"x": 1}}},
    "unhashable_index": {"index": [], "function": {"name": "ping"}},
    "non_object_function": {"index": 0, "id": "a", "function": ["bad"]},
}


def _usage() -> dict[str, Any]:
    return {"prompt_tokens": 10, "completion_tokens": 2, "total_tokens": 12, "cost": 0.0001}


def _stream(events: list[dict[str, Any]]) -> httpx.Response:
    raw = "".join(f"data: {json.dumps(event)}\n\n" for event in events)
    raw += "data: [DONE]\n\n"
    return httpx.Response(200, content=raw.encode(), headers={"content-type": "text/event-stream"})


def _body(source: str, stream: bool) -> dict[str, Any]:
    if source == "responses":
        return {"model": MODEL, "max_output_tokens": 20, "input": "hi", "stream": stream}
    return {
        "model": MODEL,
        "max_tokens": 20,
        "messages": [{"role": "user", "content": "hi"}],
        "stream": stream,
    }


def _chat_chunk(delta: dict[str, Any], finish: str | None = None, **extra: Any) -> dict[str, Any]:
    return {
        "id": "x",
        "object": "chat.completion.chunk",
        "model": MODEL,
        "choices": [{"index": 0, "delta": delta, "finish_reason": finish}],
        **extra,
    }


async def _one_row(world: Any) -> Any:
    row = await world.pool.fetchrow(
        "SELECT r.state, r.error_code, a.state AS attempt_state, a.cost_nanos"
        " FROM core.requests r JOIN core.attempts a ON a.request_id = r.id"
        " WHERE r.workspace_id = $1",
        world.workspace,
    )
    assert row is not None
    return row


@pytest.mark.parametrize("bad", list(BAD_CALLS))
@pytest.mark.parametrize("source", ["messages", "responses"])
async def test_translation_failure_keeps_usage_and_closes_stream(
    database_url: str, tmp_path: Path, source: str, bad: str
) -> None:
    async with running_app(database_url, tmp_path) as world:
        await world.connect("openrouter", KEYS["openrouter"], offers=[chat_only()])
        events = [
            _chat_chunk({"role": "assistant", "content": "hello"}),
            _chat_chunk({"tool_calls": [BAD_CALLS[bad]]}),
            _chat_chunk({"content": "after"}),
            {
                "id": "x",
                "object": "chat.completion.chunk",
                "model": MODEL,
                "choices": [],
                "usage": _usage(),
            },
        ]
        world.upstream.respond = lambda _: _stream(events)
        res = await world.client.post("/v1/" + source, json=_body(source, True))
        assert res.status_code == 200, res.text
        assert "PROVIDER_FAILED" in res.text
        expected = "event: response.failed" if source == "responses" else "event: error"
        assert res.text.count(expected) == 1
        assert "hello" in res.text
        assert "after" not in res.text
        assert "response.completed" not in res.text
        assert "message_stop" not in res.text
        assert "data: [DONE]" not in res.text
        row = await _one_row(world)
        assert (row["state"], row["error_code"]) == ("unknown", "PROVIDER_FAILED")
        assert (row["attempt_state"], row["cost_nanos"]) == ("settled", 100_000)
        assert world.app.state.connection_service.resting_connections() == frozenset()


@pytest.mark.parametrize("bad", ["arguments_object", "non_object_function"])
@pytest.mark.parametrize("source", ["messages", "responses"])
async def test_whole_translation_failure_still_settles_reported_cost(
    database_url: str, tmp_path: Path, source: str, bad: str
) -> None:
    async with running_app(database_url, tmp_path) as world:
        await world.connect("openrouter", KEYS["openrouter"], offers=[chat_only()])
        world.upstream.respond = lambda _: httpx.Response(
            200,
            json={
                "id": "x",
                "object": "chat.completion",
                "model": MODEL,
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "tool_calls": [BAD_CALLS[bad]]},
                        "finish_reason": "tool_calls",
                    }
                ],
                "usage": _usage(),
            },
        )
        res = await world.client.post("/v1/" + source, json=_body(source, False))
        assert res.status_code == 502, res.text
        assert res.json()["error"]["code"] == "PROVIDER_FAILED"
        row = await _one_row(world)
        assert (row["state"], row["error_code"]) == ("unknown", "PROVIDER_FAILED")
        assert (row["attempt_state"], row["cost_nanos"]) == ("settled", 100_000)
        assert world.app.state.connection_service.resting_connections() == frozenset()


@pytest.mark.parametrize("kind", ["decimal", "unexpected"])
@pytest.mark.parametrize("source", ["messages", "responses"])
async def test_read_event_failure_hides_raw_event_and_keeps_usage(
    database_url: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    source: str,
    kind: str,
) -> None:
    async with running_app(database_url, tmp_path) as world:
        await world.connect("openrouter", KEYS["openrouter"], offers=[chat_only()])
        if kind == "decimal":
            first = (
                b'data: {"id":"x","object":"chat.completion.chunk","model":"x",'
                b'"choices":[{"index":0,"delta":{"content":"raw"},"finish_reason":null}],'
                b'"extra":1e999999999999999999999999}\n\n'
            )
        else:
            original = Chat.read_event
            state = {"raised": False}

            def forced(self: Chat, data: bytes, outcome: Any) -> None:
                if b'"raw"' in data and not state["raised"]:
                    state["raised"] = True
                    raise RuntimeError("forced")
                original(self, data, outcome)

            monkeypatch.setattr(Chat, "read_event", forced)
            first = (
                b'data: {"id":"x","object":"chat.completion.chunk","model":"x",'
                b'"choices":[{"index":0,"delta":{"content":"raw"},"finish_reason":null}]}\n\n'
            )
        rest = (
            b'data: {"choices":[],"usage":{"prompt_tokens":10,"completion_tokens":2,'
            b'"total_tokens":12,"cost":0.0001}}\n\ndata: [DONE]\n\n'
        )
        world.upstream.respond = lambda _: httpx.Response(
            200, content=first + rest, headers={"content-type": "text/event-stream"}
        )
        res = await world.client.post("/v1/" + source, json=_body(source, True))
        assert res.status_code == 200, res.text
        assert "raw" not in res.text
        assert "PROVIDER_FAILED" in res.text
        expected = "event: response.failed" if source == "responses" else "event: error"
        assert res.text.count(expected) == 1
        row = await _one_row(world)
        assert (row["state"], row["error_code"]) == ("unknown", "PROVIDER_FAILED")
        assert (row["attempt_state"], row["cost_nanos"]) == ("settled", 100_000)
        assert world.app.state.connection_service.resting_connections() == frozenset()
