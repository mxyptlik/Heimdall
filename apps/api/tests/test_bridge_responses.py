"""Codex's Responses format served by a model that only speaks Chat."""

import json
from pathlib import Path
from typing import Any

import httpx
import openai
import pytest

from .test_bridge_messages import CLIENTS, MODEL, calls, connected, streamed, whole
from .test_integration_e2e import (
    API_KEY,
    Client,
    database_url,  # noqa: F401 - pytest fixture
    receipt_for,
    running_app,
)

__all__ = ["database_url"]
PATCH = "*** Begin Patch\n*** Add File: a\n+hi\n*** End Patch\n"
TOOLS: Any = [
    {"type": "function", "name": "run", "parameters": {"type": "object"}, "strict": False},
    {"type": "custom", "name": "apply_patch", "description": "Edit files."},
    {"type": "web_search"},
]
MADE = calls(("c1", "run", '{"cmd": "ls"}'), ("c2", "apply_patch", json.dumps({"input": PATCH})))


def codex(world: Client) -> openai.AsyncOpenAI:
    http = httpx.AsyncClient(transport=world.client._transport)
    return openai.AsyncOpenAI(
        base_url="http://heimdall/v1", api_key=API_KEY, max_retries=0, http_client=http
    )


async def test_the_official_client_gets_a_reply_and_its_history_goes_back(
    database_url: str,  # noqa: F811
    tmp_path: Path,
) -> None:
    async with running_app(database_url, tmp_path) as world:
        await connected(world)
        world.upstream.respond = lambda _: whole(
            {"content": "hello", "tool_calls": MADE}, "tool_calls"
        )
        client = codex(world)
        first: Any = [{"role": "user", "content": "hi"}]
        raw = await client.responses.with_raw_response.create(
            model=MODEL, instructions="be brief", input=first, tools=TOOLS, store=False
        )
        reply: Any = raw.parse()
        assert [o.type for o in reply.output] == ["message", "function_call", "custom_tool_call"]
        assert reply.output_text == "hello" and reply.status == "completed"
        assert reply.output[2].input == PATCH
        assert (reply.usage.input_tokens, reply.usage.output_tokens) == (9, 3)
        found, _ = await receipt_for(world, raw.http_response)
        assert found["attempts"][0]["cost"] == "0.000015000"
        assert "web_search" in json.dumps(found)

        history: Any = [
            *first,
            *[o.model_dump(exclude_none=True) for o in reply.output],
            {"type": "function_call_output", "call_id": "c1", "output": "a.txt"},
            {"type": "custom_tool_call_output", "call_id": "c2", "output": "Done"},
        ]
        await client.responses.create(model=MODEL, input=history, tools=TOOLS)
        sent = world.upstream.bodies[-1]["messages"]
        assert [m["role"] for m in sent] == ["user", "assistant", "tool", "tool"]
        assert sent[1]["content"] == "hello"
        assert [c["id"] for c in sent[1]["tool_calls"]] == ["c1", "c2"]
        assert json.loads(sent[1]["tool_calls"][1]["function"]["arguments"]) == {"input": PATCH}


async def test_the_official_client_reads_a_translated_stream_in_order(
    database_url: str,  # noqa: F811
    tmp_path: Path,
) -> None:
    async with running_app(database_url, tmp_path) as world:
        await connected(world)
        world.upstream.respond = lambda _: streamed(
            {"content": "hel"},
            {"content": "lo"},
            {"tool_calls": [MADE[0]]},
            {"tool_calls": [MADE[1]]},
            finish="tool_calls",
        )
        events: list[Any] = []
        stream = await codex(world).responses.create(
            model=MODEL, input="hi", tools=TOOLS, stream=True
        )
        async for event in stream:
            events.append(event)
        kinds = [e.type for e in events]
        assert kinds[0] == "response.created" and kinds[-1] == "response.completed"
        assert [e.sequence_number for e in events] == list(range(len(events)))
        assert kinds.index("response.output_item.added") < kinds.index("response.output_text.delta")
        assert "response.function_call_arguments.done" in kinds
        assert "response.custom_tool_call_input.done" in kinds
        done = events[-1].response
        assert [o.type for o in done.output] == ["message", "function_call", "custom_tool_call"]
        assert done.output[2].input == PATCH and done.usage.total_tokens == 12
        usage = (await world.client.get("/v1/usage")).json()
        assert usage["spent"] == "0.000015000"


@pytest.mark.parametrize(
    "extra, why",
    [
        ({"previous_response_id": "resp_1"}, "send the whole conversation"),
        ({"input": [{"type": "function_call_output", "call_id": "x", "output": "1"}]}, "whole"),
        ({"tool_choice": {"type": "web_search"}, "tools": TOOLS}, "not supported"),
    ],
)
async def test_what_cannot_be_served_is_refused_clearly(
    database_url: str,  # noqa: F811
    tmp_path: Path,
    extra: dict[str, Any],
    why: str,
) -> None:
    async with running_app(database_url, tmp_path) as world:
        await connected(world)
        body = {"model": MODEL, "input": "hi", **extra}
        reply = await world.client.post("/v1/responses", json=body)
        assert reply.status_code in (400, 503), reply.text
        assert why in reply.json()["error"]["message"]
        assert not world.upstream.requests


@pytest.mark.parametrize("name", ["codex-0.180.0-auto", "codex-0.180.0-gpt-5.5"])
async def test_what_codex_really_sends_is_translated(
    database_url: str,  # noqa: F811
    tmp_path: Path,
    name: str,
) -> None:
    turns = json.loads((CLIENTS / f"{name}.json").read_text())
    async with running_app(database_url, tmp_path) as world:
        await connected(world)
        world.upstream.respond = lambda _: streamed({"content": "done"})
        for turn in turns:
            body = {**turn["body"], "model": MODEL}
            reply = await world.client.post("/v1/responses", json=body, headers=turn["headers"])
            assert reply.status_code == 200, reply.text
            assert "response.completed" in reply.text
        sent = world.upstream.bodies[-1]
        results = [m["tool_call_id"] for m in sent["messages"] if m["role"] == "tool"]
        assert results and results[0] == "call_1"
        assert {t["type"] for t in sent["tools"]} == {"function"}
        assert not {"store", "include", "reasoning", "prompt_cache_key"} & set(sent) - {"reasoning"}


@pytest.mark.parametrize("name", ["codex-0.180.0-auto", "codex-0.180.0-gpt-5.5"])
async def test_the_receipt_names_every_codex_tool_that_is_dropped(
    database_url: str,  # noqa: F811
    tmp_path: Path,
    name: str,
) -> None:
    turn = json.loads((CLIENTS / f"{name}.json").read_text())[0]
    async with running_app(database_url, tmp_path) as world:
        await connected(world)
        world.upstream.respond = lambda _: streamed({"content": "done"})
        body = {**turn["body"], "model": MODEL}
        reply = await world.client.post("/v1/responses", json=body, headers=turn["headers"])
        found, _ = await receipt_for(world, reply)
        said = json.dumps(found)
        kept = {t["function"]["name"] for t in world.upstream.bodies[-1]["tools"]}
        dropped = [t for t in turn["body"]["tools"] if t.get("name") not in kept]
        assert dropped
        for tool in dropped:
            assert f"tools.{tool['type']}" in said
            for named in [tool, *tool.get("tools", [])]:
                assert named.get("name", "") in said
