"""Build step 2: live streaming, cancelling and tool calls in all three formats."""

import asyncio
import json
from collections.abc import Sequence
from typing import Any

import anthropic
import httpx
import openai
import pytest

from .conftest import CHAT, CUT, HOLD, KEY, MODEL, Database, Gateway, Start, Upstream

Json = dict[str, Any]
ZERO = "0.000000000"
FORMATS = ["chat", "messages", "responses"]


def sse(data: Json | str, *, named: bool = False) -> bytes:
    text = data if isinstance(data, str) else json.dumps(data)
    name = f"event: {data['type']}\n" if named and isinstance(data, dict) else ""
    return f"{name}data: {text}\n\n".encode()


def chat_chunk(delta: Json, finish: str | None = None, **extra: Any) -> bytes:
    choice = {"index": 0, "delta": delta, "finish_reason": finish}
    base = {"id": "gen-1", "object": "chat.completion.chunk", "created": 1, "model": MODEL}
    return sse({**base, "choices": [choice], **extra})


def chat_end(finish: str = "stop", cost: float | None = 0.0001) -> list[bytes]:
    usage: Json = {"prompt_tokens": 9, "completion_tokens": 3, "total_tokens": 12}
    if cost is not None:
        usage |= {"cost": cost}
    return [chat_chunk({}, finish), chat_chunk({}, finish, usage=usage), sse("[DONE]")]


def messages_stream(blocks: list[tuple[Json, list[Json]]], stop: str) -> list[bytes]:
    start: Json = {
        "id": "msg_1",
        "type": "message",
        "role": "assistant",
        "model": MODEL,
        "content": [],
        "stop_reason": None,
        "stop_sequence": None,
        "usage": {"input_tokens": 9, "output_tokens": 1, "cache_read_input_tokens": 4},
    }
    events: list[Json] = [{"type": "message_start", "message": start}]
    for index, (block, deltas) in enumerate(blocks):
        events.append({"type": "content_block_start", "index": index, "content_block": block})
        events += [{"type": "content_block_delta", "index": index, "delta": d} for d in deltas]
        events.append({"type": "content_block_stop", "index": index})
    end = {"stop_reason": stop, "stop_sequence": None}
    usage = {"output_tokens": 3, "cost": 0.0001}
    events.append({"type": "message_delta", "delta": end, "usage": usage})
    events.append({"type": "message_stop"})
    return [sse(e, named=True) for e in events]


def responses_reply(output: list[Json], status: str) -> Json:
    reply: Json = {
        "id": "resp_1",
        "object": "response",
        "created_at": 1,
        "model": MODEL,
        "status": status,
        "output": output,
        "parallel_tool_calls": True,
        "tool_choice": "auto",
        "tools": [],
    }
    if status == "completed":
        reply["usage"] = {
            "input_tokens": 9,
            "input_tokens_details": {"cached_tokens": 4},
            "output_tokens": 3,
            "output_tokens_details": {"reasoning_tokens": 0},
            "total_tokens": 12,
            "cost": 0.0001,
        }
    return reply


def responses_stream(middle: list[Json], output: list[Json]) -> list[bytes]:
    events: list[Json] = [
        {"type": "response.created", "response": responses_reply([], "in_progress")},
        *middle,
        {"type": "response.completed", "response": responses_reply(output, "completed")},
    ]
    return [sse({**e, "sequence_number": n}, named=True) for n, e in enumerate(events)]


def text_stream(fmt: str) -> list[bytes]:
    if fmt == "chat":
        first = chat_chunk({"role": "assistant", "content": "hello"})
        return [b": OPENROUTER PROCESSING\n\n", first, *chat_end()]
    if fmt == "messages":
        part = {"type": "text_delta", "text": "hello"}
        return messages_stream([({"type": "text", "text": ""}, [part])], "end_turn")
    base: Json = {"item_id": "m1", "output_index": 0, "content_index": 0}
    text: Json = {"type": "output_text", "text": "hello", "annotations": []}
    done: Json = {"id": "m1", "type": "message", "role": "assistant", "status": "completed"}
    delta: Json = {"type": "response.output_text.delta", **base, "delta": "hello", "logprobs": []}
    return responses_stream([delta], [{**done, "content": [text]}])


def ask(fmt: str, **extra: Any) -> tuple[str, Json]:
    if fmt == "chat":
        return "/v1/chat/completions", {**CHAT, "stream": True, **extra}
    if fmt == "messages":
        return "/v1/messages", {**CHAT, "stream": True, **extra}
    body = {"model": MODEL, "max_output_tokens": 1000, "input": "hi", "stream": True}
    return "/v1/responses", {**body, **extra}


@pytest.mark.parametrize("fmt", FORMATS)
async def test_text_arrives_before_the_model_finishes(
    start: Start, upstream: Upstream, database: Database, fmt: str
) -> None:
    events = text_stream(fmt)
    middle = next(i for i, e in enumerate(events) if b"hello" in e) + 1
    seen = asyncio.Event()  # the provider will not go on until the caller has the text
    upstream.script = lambda *_: [*events[:middle], seen, *events[middle:]]
    gateway = await start()
    path, body = ask(fmt)
    got = b""
    async with gateway.client.stream("POST", path, json=body, timeout=10) as reply:
        assert reply.headers["content-type"].startswith("text/event-stream")
        async for chunk in reply.aiter_bytes():
            got += chunk
            if b"hello" in got:
                seen.set()
    assert got == b"".join(events)  # passed on byte for byte
    await gateway.settled("0.000100000")
    (row,) = await database.rows("SELECT * FROM core.attempts")
    assert (row["state"], row["cost_source"]) == ("settled", "response")
    assert (row["input_tokens"], row["output_tokens"]) == (13 if fmt == "messages" else 9, 3)
    assert row["cache_read_tokens"] == (None if fmt == "chat" else 4)


@pytest.mark.parametrize("fmt", FORMATS)
async def test_cancelling_stops_the_provider_and_finds_the_real_cost(
    start: Start, upstream: Upstream, database: Database, fmt: str
) -> None:
    events = text_stream(fmt)
    middle = next(i for i, e in enumerate(events) if b"hello" in e) + 1
    upstream.script = lambda *_: [*events[:middle], asyncio.Event()]  # then silent for ever
    upstream.headers = {"x-generation-id": "gen-abc"}
    gateway = await start()
    path, body = ask(fmt)
    async with gateway.client.stream("POST", path, json=body) as reply:
        async for chunk in reply.aiter_bytes():
            if b"hello" in chunk:
                break
    await asyncio.wait_for(upstream.abandoned.wait(), 3)
    while (await gateway.usage())["held"] != ZERO:
        await asyncio.sleep(0.05)
    (row,) = await database.rows("SELECT state FROM core.requests")
    assert row["state"] == "cancelled"
    upstream.lookups["gen-abc"] = {"total_cost": 0.00005, "native_tokens_completion": 2}
    await gateway.settled("0.000050000", 25)


async def test_cancelling_before_any_answer_stops_the_provider(
    start: Start, upstream: Upstream
) -> None:
    upstream.delay = 30
    gateway = await start()
    path, body = ask("chat")
    with pytest.raises(httpx.ReadTimeout):
        await gateway.client.post(path, json=body, timeout=1)
    await asyncio.wait_for(upstream.abandoned.wait(), 3)
    await gateway.settled(HOLD_STREAM)


HOLD_STREAM = f"0.{int(HOLD[2:]) + len(',"stream":true') * 1000:09d}"


async def test_an_early_zero_bill_is_not_believed(start: Start, upstream: Upstream) -> None:
    upstream.script = lambda *_: [chat_chunk({"content": "hello"}), CUT]
    upstream.headers = {"x-generation-id": "gen-abc"}
    upstream.lookups["gen-abc"] = {"total_cost": 0}
    gateway = await start()
    path, body = ask("chat")
    await gateway.client.post(path, json=body)
    while not upstream.looked_up:
        await asyncio.sleep(0.05)
    await asyncio.sleep(0.5)
    assert (await gateway.usage())["spent"] == HOLD_STREAM


@pytest.mark.parametrize("fmt", FORMATS)
async def test_a_dropped_provider_is_reported_and_the_server_lives(
    start: Start, upstream: Upstream, fmt: str
) -> None:
    events = text_stream(fmt)
    middle = next(i for i, e in enumerate(events) if b"hello" in e) + 1
    upstream.script = lambda *_: [*events[:middle], b"data: {half an ev", CUT]
    gateway = await start()
    path, body = ask(fmt)
    replies = await asyncio.gather(*(gateway.client.post(path, json=body) for _ in range(5)))
    for reply in replies:
        assert reply.content.startswith(b"".join(events[:middle]))
        last = reply.content[len(b"".join(events[:middle])) :]
        assert b"PROVIDER_FAILED" in last and b"half an ev" not in last
        data = json.loads(last.split(b"data: ", 1)[1])
        assert (data.get("error") or data["response"]["error"])["billed"] == "maybe"
    upstream.script = lambda *_: events
    assert (await gateway.client.post(path, json=body)).content == b"".join(events)
    assert gateway.process.poll() is None


async def test_provider_error_inside_a_stream(
    start: Start, upstream: Upstream, database: Database
) -> None:
    broken = chat_chunk({"content": ""}, "error", error={"code": 502, "message": "lost"})
    upstream.script = lambda *_: [chat_chunk({"content": "hel"}), broken]
    gateway = await start()
    path, body = ask("chat")
    reply = await gateway.client.post(path, json=body)
    assert reply.content.endswith(broken)  # the provider's own error, once
    await gateway.settled(HOLD_STREAM)
    (row,) = await database.rows("SELECT state FROM core.requests")
    assert row["state"] == "unknown"


async def test_a_stream_can_be_replayed(start: Start, upstream: Upstream) -> None:
    upstream.script = lambda *_: text_stream("messages")
    gateway = await start()
    path, body = ask("messages")
    first, again = [
        await gateway.client.post(path, json=body, headers={"Idempotency-Key": "k"})
        for _ in range(2)
    ]
    assert again.content == first.content == b"".join(text_stream("messages"))
    assert again.headers["content-type"] == first.headers["content-type"]
    assert (again.headers["idempotency-replayed"], len(upstream.calls)) == ("true", 1)
    other = await gateway.client.post(
        "/v1/chat/completions", json=body, headers={"Idempotency-Key": "k"}
    )
    assert other.status_code == 422


# --- Tool conversations, driven by the official client libraries ---------------------------

ARGS = ['{"path": ', '"a.py", "n": 1}']


def chat_tools(_: str, request: Json) -> Sequence[bytes | str | asyncio.Event]:
    """Two tool turns then text. The call id appears once, as real providers send it."""
    turn = sum(m["role"] == "tool" for m in request["messages"])
    if turn == 2:
        return [chat_chunk({"role": "assistant", "content": "done"}), *chat_end()]
    call = {"index": 0, "id": f"call_{turn}", "type": "function"}
    first: Json = {**call, "function": {"name": "read", "arguments": ""}}
    parts: list[Json] = [{"tool_calls": [{"index": 0, "function": {"arguments": a}}]} for a in ARGS]
    return [
        chat_chunk(d) for d in [{"role": "assistant", "tool_calls": [first]}, *parts]
    ] + chat_end("tool_calls")


async def test_three_step_tools_with_the_openai_chat_client(
    start: Start, upstream: Upstream
) -> None:
    upstream.script = chat_tools
    gateway = await start()
    client = openai.AsyncOpenAI(api_key=KEY, base_url=f"{gateway.client.base_url}/v1/")
    tool: Any = {"type": "function", "function": {"name": "read", "parameters": {}, "strict": True}}
    messages: list[Any] = [{"role": "user", "content": "go"}]
    for turn in range(3):
        async with client.chat.completions.stream(
            model=MODEL, messages=messages, tools=[tool]
        ) as stream:
            final = await stream.get_final_completion()
        message = final.choices[0].message
        assert upstream.calls[-1]["messages"] == messages
        if turn == 2:
            assert message.content == "done"
            break
        assert message.tool_calls is not None
        (call,) = message.tool_calls
        assert (call.id, call.function.arguments) == (f"call_{turn}", "".join(ARGS))
        messages.append(message.model_dump(exclude_none=True, exclude={"parsed": True}))
        messages[-1]["tool_calls"][0]["function"].pop("parsed_arguments", None)
        messages.append({"role": "tool", "tool_call_id": call.id, "content": f"r{turn}"})
    assert len(upstream.calls) == 3
    await client.close()


def messages_tools(_: str, request: Json) -> Sequence[bytes | str | asyncio.Event]:
    results = [
        b
        for m in request["messages"]
        if isinstance(m["content"], list)
        for b in m["content"]
        if b["type"] == "tool_result"
    ]
    if len(results) == 2:
        return [*text_stream("messages")]
    think = {"type": "thinking", "thinking": "", "signature": ""}
    signed = {"type": "signature_delta", "signature": f"sig{len(results)}=="}
    use = {"type": "tool_use", "id": f"toolu_{len(results)}", "name": "read", "input": {}}
    parts = [{"type": "input_json_delta", "partial_json": a} for a in ARGS]
    return [*messages_stream([(think, [signed]), (use, parts)], "tool_use")]


async def test_three_step_tools_with_the_anthropic_client(start: Start, upstream: Upstream) -> None:
    upstream.script = messages_tools
    gateway = await start()
    client = anthropic.AsyncAnthropic(api_key=KEY, base_url=str(gateway.client.base_url))
    cache: Any = {"type": "ephemeral"}
    tool: Any = {"name": "read", "input_schema": {"type": "object"}, "cache_control": cache}
    messages: list[Any] = [{"role": "user", "content": "go"}]
    for turn in range(3):
        async with client.messages.stream(
            model=MODEL, max_tokens=1000, messages=messages, tools=[tool]
        ) as stream:
            final = await stream.get_final_message()
        assert upstream.calls[-1]["messages"] == messages
        assert upstream.calls[-1]["tools"] == [tool]
        if turn == 2:
            break
        thinking, use = final.content
        assert thinking.type == "thinking" and thinking.signature == f"sig{turn}=="
        assert use.type == "tool_use" and use.id == f"toolu_{turn}"
        assert use.input == {"path": "a.py", "n": 1}
        kept = [b.model_dump(exclude_none=True) for b in final.content]
        messages.append({"role": "assistant", "content": kept})
        result = {"type": "tool_result", "tool_use_id": use.id, "content": f"r{turn}"}
        messages.append({"role": "user", "content": [result]})
    assert len(upstream.calls) == 3
    await client.close()


def responses_tools(_: str, request: Json) -> Sequence[bytes | str | asyncio.Event]:
    turn = sum(i.get("type") == "function_call_output" for i in request["input"])
    if turn == 2:
        return [*text_stream("responses")]
    think = {"id": f"rs_{turn}", "type": "reasoning", "summary": [], "encrypted_content": "e=="}
    item = {"id": f"fc_{turn}", "type": "function_call", "call_id": f"call_{turn}", "name": "read"}
    done = {**item, "arguments": "".join(ARGS), "status": "completed"}
    middle: list[Json] = [
        {"type": "response.output_item.added", "output_index": 0, "item": {**item, "arguments": ""}}
    ]
    where = {"item_id": item["id"], "output_index": 0}
    for part in ARGS:
        middle.append({"type": "response.function_call_arguments.delta", **where, "delta": part})
    middle.append({"type": "response.output_item.done", "output_index": 0, "item": done})
    return [*responses_stream(middle, [think, done])]


async def test_three_step_tools_with_the_openai_responses_client(
    start: Start, upstream: Upstream
) -> None:
    upstream.script = responses_tools
    gateway = await start()
    client = openai.AsyncOpenAI(api_key=KEY, base_url=f"{gateway.client.base_url}/v1/")
    tool: Any = {"type": "function", "name": "read", "parameters": {}, "strict": False}
    items: list[Any] = [{"role": "user", "content": "go"}]
    for turn in range(3):
        stream = await client.responses.create(
            model=MODEL,
            input=items,
            tools=[tool],
            stream=True,
            store=False,
            include=["reasoning.encrypted_content"],
        )
        events = [event async for event in stream]
        assert upstream.calls[-1]["input"] == items
        last = events[-1]
        assert last.type == "response.completed"
        if turn == 2:
            assert last.response.output_text == "hello"
            break
        items += [o.model_dump(exclude_none=True) for o in last.response.output]
        assert items[-1]["call_id"] == f"call_{turn}"
        items.append(
            {"type": "function_call_output", "call_id": f"call_{turn}", "output": f"r{turn}"}
        )
    assert len(upstream.calls) == 3
    await client.close()


async def test_official_clients_do_not_retry_a_possibly_billed_call(
    start: Start, upstream: Upstream
) -> None:
    upstream.status = 500
    gateway = await start()
    chat = openai.AsyncOpenAI(api_key=KEY, base_url=f"{gateway.client.base_url}/v1/")
    claude = anthropic.AsyncAnthropic(api_key=KEY, base_url=str(gateway.client.base_url))
    message: Any = {"role": "user", "content": "go"}
    with pytest.raises(openai.InternalServerError):
        await chat.chat.completions.create(model=MODEL, messages=[message])
    with pytest.raises(anthropic.InternalServerError):
        await claude.messages.create(model=MODEL, max_tokens=9, messages=[message])
    assert len(upstream.calls) == 2
    await chat.close()
    await claude.close()


async def refused(gateway: Gateway, fmt: str, extra: Json) -> str:
    path, body = ask(fmt, **extra)
    reply = await gateway.client.post(path, json=body)
    assert reply.status_code == 400, (fmt, extra, reply.text)
    return str(reply.json()["error"]["message"])


async def test_extras_that_could_cost_more_than_the_hold_are_refused(
    start: Start, upstream: Upstream
) -> None:
    gateway = await start()
    image = [{"type": "image_url", "image_url": {"url": "https://example.test/a.png"}}]
    orphan = [{"role": "tool", "content": "r"}]
    cases: list[tuple[str, Json]] = [
        ("chat", {"models": ["other/model"]}),
        ("chat", {"plugins": [{"id": "web"}]}),
        ("chat", {"provider": {"order": ["x"]}}),
        ("chat", {"service_tier": "priority"}),
        ("chat", {"n": 5}),
        ("chat", {"tools": [{"type": "openrouter:web_search"}]}),
        ("chat", {"messages": [{"role": "user", "content": image}]}),
        ("chat", {"messages": orphan}),
        ("messages", {"speed": "fast"}),
        ("messages", {"tools": [{"type": "web_search_20250305", "name": "web_search"}]}),
        ("messages", {"mcp_servers": []}),
        ("messages", {"context_management": {"edits": [{"type": "compact_20260112"}]}}),
        ("responses", {"previous_response_id": "resp_1"}),
        ("responses", {"background": True}),
        ("responses", {"tools": [{"type": "web_search"}]}),
        ("responses", {"input": [{"type": "item_reference", "id": "x"}]}),
    ]
    for fmt, extra in cases:
        await refused(gateway, fmt, extra)
    assert upstream.calls == []
    assert (await gateway.usage())["spent"] == ZERO


async def test_the_caller_sees_why_the_provider_rejected_it(
    start: Start, upstream: Upstream
) -> None:
    upstream.status, upstream.raw = 400, b'{"error": {"code": 400, "message": "bad tool schema"}}'
    gateway = await start()
    path, body = ask("messages")
    reply = await gateway.client.post(path, json=body)
    assert (reply.status_code, reply.json()["type"]) == (400, "error")
    assert "bad tool schema" in reply.json()["error"]["message"]
    assert (await gateway.usage())["spent"] == ZERO
