"""Claude Code's Messages format served by a model that only speaks Chat."""

import json
from pathlib import Path
from typing import Any

import anthropic
import httpx

from heimdall_api.connections import BY_ID
from heimdall_api.formats.bridge import to_chat
from heimdall_api.offer import Door, Limits, Offer

from .test_integration_e2e import (
    API_KEY,
    KEYS,
    Client,
    database_url,  # noqa: F401 - pytest fixture
    offer,
    receipt_for,
    running_app,
)

__all__ = ["database_url"]
MODEL = "test/strong"  # the one in the test pool that reads pictures and files
CLIENTS = Path(__file__).parent / "data" / "clients"
TOOL: Any = {"name": "Read", "description": "Read a file", "input_schema": {"type": "object"}}


def chat_only(provider: str = "openrouter", **change: Any) -> Offer:
    door = Door(format="chat_completions", base_url=BY_ID[provider].base_url)
    roomy = Limits(context=200_000, input=100_000, output=64_000)
    change_to = {"doors": (door,), "limits": roomy, "reads": frozenset({"text", "image", "file"})}
    return offer(provider, model=MODEL, **change).model_copy(update=change_to)


def claude(world: Client) -> anthropic.AsyncAnthropic:
    http = httpx.AsyncClient(transport=world.client._transport)
    return anthropic.AsyncAnthropic(
        base_url="http://heimdall", api_key=API_KEY, max_retries=0, http_client=http
    )


def calls(*made: tuple[str, str, str]) -> list[dict[str, Any]]:
    return [
        {"index": n, "id": i, "type": "function", "function": {"name": name, "arguments": args}}
        for n, (i, name, args) in enumerate(made)
    ]


USAGE = {"prompt_tokens": 9, "completion_tokens": 3, "total_tokens": 12}


def whole(message: dict[str, Any], finish: str) -> httpx.Response:
    choice = {"index": 0, "message": {"role": "assistant", **message}, "finish_reason": finish}
    body = {"id": "g1", "object": "chat.completion", "model": MODEL, "choices": [choice]}
    return httpx.Response(200, json={**body, "usage": USAGE})


def streamed(*deltas: dict[str, Any], finish: str = "stop") -> httpx.Response:
    base = {"id": "g1", "object": "chat.completion.chunk", "model": MODEL}
    chunks: list[dict[str, Any]] = [
        {**base, "choices": [{"index": 0, "delta": d, "finish_reason": None}]} for d in deltas
    ]
    chunks.append({**base, "choices": [{"index": 0, "delta": {}, "finish_reason": finish}]})
    chunks.append({**base, "choices": [], "usage": USAGE})
    text = "".join(f"data: {json.dumps(c)}\n\n" for c in chunks) + "data: [DONE]\n\n"
    return httpx.Response(200, content=text.encode(), headers={"content-type": "text/event-stream"})


async def connected(world: Client) -> None:
    await world.connect("openrouter", KEYS["openrouter"], offers=[chat_only()])


async def test_the_official_client_gets_a_reply_from_a_chat_only_model(
    database_url: str,  # noqa: F811
    tmp_path: Path,
) -> None:
    async with running_app(database_url, tmp_path) as world:
        await connected(world)
        world.upstream.respond = lambda _: whole(
            {"content": "hello", "tool_calls": calls(("c1", "Read", '{"a": 1}'))}, "tool_calls"
        )
        raw = await claude(world).messages.with_raw_response.create(
            model=MODEL,
            max_tokens=50,
            system=[{"type": "text", "text": "be brief", "cache_control": {"type": "ephemeral"}}],
            tools=[TOOL],
            tool_choice={"type": "any", "disable_parallel_tool_use": True},
            messages=[{"role": "user", "content": "hi"}],
        )
        reply: Any = raw.parse()
        assert [b.type for b in reply.content] == ["text", "tool_use"]
        assert reply.content[1].input == {"a": 1}
        assert reply.stop_reason == "tool_use"
        assert (reply.usage.input_tokens, reply.usage.output_tokens) == (9, 3)
        (sent,) = world.upstream.bodies
        assert world.upstream.requests[0].url.path == "/openrouter/chat/completions"
        assert sent["messages"] == [
            {"role": "system", "content": "be brief"},
            {"role": "user", "content": "hi"},
        ]
        assert sent["tool_choice"] == "required" and sent["parallel_tool_calls"] is False
        assert sent["tools"][0]["function"]["parameters"] == {"type": "object"}
        found, _ = await receipt_for(world, raw.http_response)
        (attempt,) = found["attempts"]
        assert attempt["cost"] == "0.000015000"
        assert "cache_control" in json.dumps(found)


async def test_the_official_client_reads_a_translated_stream(
    database_url: str,  # noqa: F811
    tmp_path: Path,
) -> None:
    async with running_app(database_url, tmp_path) as world:
        await connected(world)
        two = calls(("c1", "Read", ""), ("c2", "Read", ""))
        parts = [{"index": n, "function": {"arguments": f'{{"n": {n}}}'}} for n in (0, 1)]
        world.upstream.respond = lambda _: streamed(
            {"content": "hel"},
            {"content": "lo"},
            {"tool_calls": [two[0]]},
            {"tool_calls": [two[1]]},
            {"tool_calls": [parts[1]]},
            {"tool_calls": [parts[0]]},
            finish="tool_calls",
        )
        kinds: list[str] = []
        async with claude(world).messages.stream(
            model=MODEL, max_tokens=50, tools=[TOOL], messages=[{"role": "user", "content": "hi"}]
        ) as stream:
            async for event in stream:
                kinds.append(event.type)
            reply: Any = await stream.get_final_message()
            headers = stream.response.headers
        assert [b.type for b in reply.content] == ["text", "tool_use", "tool_use"]
        assert [b.input for b in reply.content[1:]] == [{"n": 0}, {"n": 1}]
        assert reply.stop_reason == "tool_use" and reply.usage.output_tokens == 3
        order = [k for k in kinds if k.startswith(("message_", "content_block_"))]
        assert order[0] == "message_start" and order[-2:] == ["message_delta", "message_stop"]
        assert order.count("content_block_start") == order.count("content_block_stop") == 3
        assert world.upstream.bodies[0]["stream_options"] == {"include_usage": True}
        shown = await world.client.get(f"/v1/requests/{headers['heimdall-request-id']}")
        (attempt,) = shown.json()["attempts"]
        assert (attempt["state"], attempt["cost"]) == ("settled", "0.000015000")


async def test_what_chat_cannot_carry_rules_the_model_out_with_a_reason(
    database_url: str,  # noqa: F811
    tmp_path: Path,
) -> None:
    async with running_app(database_url, tmp_path) as world:
        await connected(world)
        block = {"type": "document", "source": {"type": "url", "url": "https://a.example/x.pdf"}}
        reply = await world.client.post(
            "/v1/messages",
            json={
                "model": MODEL,
                "max_tokens": 10,
                "messages": [{"role": "user", "content": [block]}],
            },
        )
        assert reply.status_code == 503, reply.text
        assert "web address" in reply.json()["error"]["message"]
        assert not world.upstream.requests


async def test_a_native_model_is_preferred_and_goes_through_untouched(
    database_url: str,  # noqa: F811
    tmp_path: Path,
) -> None:
    async with running_app(database_url, tmp_path) as world:
        await world.connect("openai", KEYS["openai"], offers=[chat_only("openai")])
        await world.connect(
            "anthropic", KEYS["anthropic"], offers=[offer("anthropic", model=MODEL)]
        )
        body = {
            "model": MODEL,
            "max_tokens": 10,
            "messages": [{"role": "user", "content": "hi"}],
        }
        reply = await world.client.post("/v1/messages", json=body)
        assert reply.status_code == 200, reply.text
        assert world.upstream.requests[0].url.path == "/anthropic/messages"
        assert world.upstream.bodies[0]["messages"] == body["messages"]


async def test_what_claude_code_really_sends_is_translated(
    database_url: str,  # noqa: F811
    tmp_path: Path,
) -> None:
    turns = json.loads((CLIENTS / "claude-code-2.1.358.json").read_text())
    async with running_app(database_url, tmp_path) as world:
        await connected(world)
        world.upstream.respond = lambda _: streamed({"content": "done"})
        for turn in turns:
            body = {**turn["body"], "model": MODEL}
            reply = await world.client.post(
                "/v1/messages?beta=true", json=body, headers=turn["headers"]
            )
            assert reply.status_code == 200, reply.text
            assert "message_stop" in reply.text
        sent = world.upstream.bodies[-1]
        results = [m for m in sent["messages"] if m["role"] == "tool"]
        assert {m["tool_call_id"] for m in results} == {"toolu_01", "toolu_02"}
        assert sent["messages"][-1]["role"] == "user"  # the picture a tool returned
        assert sent["messages"][-1]["content"][-1]["type"] == "image_url"
        assert "cache_control" not in json.dumps(sent) and "thinking" not in sent


def test_google_gets_the_signature_it_documents_for_history_from_elsewhere() -> None:
    used = [{"type": "tool_use", "id": f"t{n}", "name": "Read", "input": {}} for n in (1, 2)]
    body = {"model": "m", "messages": [{"role": "assistant", "content": used}]}
    chat, bridge, _ = to_chat("messages", body, "google-ai-studio")
    first, second = chat["messages"][0]["tool_calls"]
    assert first["extra_content"]["google"]["thought_signature"]
    assert "extra_content" not in second and "thought_signature" in bridge.left_out
    other, _, _ = to_chat("messages", body, "openrouter")
    assert "extra_content" not in json.dumps(other)
