"""Follow-ups from the first review: translated stream errors and null fields."""

import json
from pathlib import Path

import httpx
import pytest

from heimdall_api.formats.chat import Chat
from heimdall_api.formats.messages import Messages
from heimdall_api.formats.responses import Responses
from heimdall_api.provider_fields import fit_provider

from . import test_integration_e2e as fixture
from .test_bridge_messages import MODEL, chat_only
from .test_integration_e2e import KEYS, database_url, running_app

__all__ = ["database_url"]


@pytest.mark.parametrize("source", ["messages", "responses"])
async def test_translated_stream_keeps_error_after_malformed_event(
    database_url: str, tmp_path: Path, source: str
) -> None:
    async with running_app(database_url, tmp_path) as world:
        await world.connect("openrouter", KEYS["openrouter"], offers=[chat_only()])
        first = {
            "id": "x",
            "object": "chat.completion.chunk",
            "model": MODEL,
            "choices": [{"index": 0, "delta": {"content": "hi"}, "finish_reason": None}],
        }
        raw = f"data: {json.dumps(first)}\n\ndata: notjson\n\n"
        world.upstream.respond = lambda _: httpx.Response(
            200, content=raw.encode(), headers={"content-type": "text/event-stream"}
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
        expected = "event: response.failed" if source == "responses" else "event: error"
        assert res.text.count(expected) == 1
        assert res.text.rstrip().splitlines()[-2] == expected
        assert "response.completed" not in res.text and "message_stop" not in res.text


async def test_native_messages_omits_null_optional_fields(
    database_url: str, tmp_path: Path
) -> None:
    async with running_app(database_url, tmp_path) as world:
        await world.connect(
            "anthropic", KEYS["anthropic"], offers=[fixture.offer("anthropic", model=MODEL)]
        )
        nulls = (
            "system",
            "temperature",
            "top_k",
            "stop_sequences",
            "tools",
            "tool_choice",
            "thinking",
            "output_config",
            "context_management",
            "metadata",
            "cache_control",
            "service_tier",
        )
        body = {
            "model": MODEL,
            "messages": [{"role": "user", "content": "hi"}],
            "max_tokens": 50,
            "top_p": 0.5,
            **{name: None for name in nulls},
        }
        reply = await world.client.post("/v1/messages", json=body)
        assert reply.status_code == 200, reply.text
        assert [request.url.path for request in world.upstream.requests] == ["/anthropic/messages"]
        sent = world.upstream.bodies[0]
        assert sent["top_p"] == 0.5
        assert all(name not in sent for name in nulls)
        assert all(value is not None for value in sent.values())


async def test_native_responses_omits_null_optional_fields(
    database_url: str, tmp_path: Path
) -> None:
    async with running_app(database_url, tmp_path) as world:
        await world.connect("openai", KEYS["openai"], offers=[fixture.offer("openai", model=MODEL)])
        nulls = (
            "instructions",
            "temperature",
            "top_k",
            "top_logprobs",
            "frequency_penalty",
            "presence_penalty",
            "tools",
            "tool_choice",
            "parallel_tool_calls",
            "reasoning",
            "text",
            "include",
            "truncation",
            "metadata",
            "prompt_cache_key",
            "safety_identifier",
            "service_tier",
            "user",
            "session_id",
            "cache_control",
        )
        body = {
            "model": MODEL,
            "input": "hi",
            "max_output_tokens": 50,
            "top_p": 0.5,
            **{name: None for name in nulls},
        }
        reply = await world.client.post("/v1/responses", json=body)
        assert reply.status_code == 200, reply.text
        assert [request.url.path for request in world.upstream.requests] == ["/openai/responses"]
        sent = world.upstream.bodies[0]
        assert sent["top_p"] == 0.5
        assert all(name not in sent for name in nulls)
        assert all(value is not None for value in sent.values())


@pytest.mark.parametrize(
    ("provider", "fmt"),
    [("anthropic", Messages()), ("openai", Responses()), ("openai", Chat())],
)
def test_fit_provider_omits_top_level_nulls_for_native_providers(
    provider: str, fmt: object
) -> None:
    sent = {"model": "m", "top_p": 0.5, "tools": None, "metadata": None, "reasoning": None}
    fit_provider(provider, fmt, sent)  # type: ignore[arg-type]
    assert sent == {"model": "m", "top_p": 0.5}


def test_check_omits_top_level_nulls_but_keeps_nested_ones() -> None:
    chat = {
        "model": "m",
        "messages": [
            {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "id": "c1",
                        "type": "function",
                        "function": {"name": "f", "arguments": "{}"},
                    }
                ],
            },
            {"role": "user", "content": "hi"},
        ],
        "temperature": None,
        "tools": None,
    }
    Chat().check(chat)
    assert "temperature" not in chat and "tools" not in chat
    assert chat["messages"][0]["content"] is None

    messages = {
        "model": "m",
        "messages": [{"role": "user", "content": "hi"}],
        "max_tokens": 10,
        "system": None,
        "metadata": None,
        "tools": None,
    }
    Messages().check(messages)
    assert set(messages) == {"model", "messages", "max_tokens"}

    responses = {
        "model": "m",
        "input": "hi",
        "instructions": None,
        "reasoning": None,
        "text": None,
        "tools": None,
    }
    Responses().check(responses)
    assert set(responses) == {"model", "input"}
