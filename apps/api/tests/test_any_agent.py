"""Any agent can connect: images, files, fields we have never heard of, and standard ids.

The clients here are the official ones, unmodified. Nothing in them knows about Heimdall.
"""

import base64
import json
from typing import Any

import anthropic
import openai
import pytest

from heimdall_api.caller import baggage, conversation, describe
from heimdall_api.pool import load_pool

from .conftest import KEY, MODEL, Database, Gateway, Start, Upstream
from .test_step2 import FORMATS, ask, text_stream

Json = dict[str, Any]
STRONG = "test/strong"
PIXELS = base64.b64encode(b"\x89PNG" + b"x" * 300_000).decode()
PICTURE = f"data:image/png;base64,{PIXELS}"
PAPER = "data:application/pdf;base64,JVBERi0="


def content(fmt: str, kind: str) -> list[Json]:
    text = {"type": "input_text" if fmt == "responses" else "text", "text": "what is this?"}
    blocks: dict[tuple[str, str], Json] = {
        ("chat", "image"): {"type": "image_url", "image_url": {"url": PICTURE}},
        ("chat", "file"): {"type": "file", "file": {"filename": "a.pdf", "file_data": PAPER}},
        ("messages", "image"): {
            "type": "image",
            "source": {"type": "base64", "media_type": "image/png", "data": PIXELS},
        },
        ("messages", "file"): {
            "type": "document",
            "source": {"type": "base64", "media_type": "application/pdf", "data": "JVBERi0="},
        },
        ("responses", "image"): {"type": "input_image", "image_url": PICTURE, "detail": "auto"},
        ("responses", "file"): {"type": "input_file", "filename": "a.pdf", "file_data": PAPER},
    }
    return [text, blocks[fmt, kind]]


def holding(fmt: str, blocks: list[Json], **extra: Any) -> tuple[str, Json]:
    turn = [{"role": "user", "content": blocks}]
    name = "input" if fmt == "responses" else "messages"
    return ask(fmt, **{"model": "auto", name: turn, **extra})


async def receipt(gateway: Gateway, headers: Any) -> Json:
    found = await gateway.client.get(f"/v1/requests/{headers['heimdall-request-id']}")
    return dict(found.json())


# --- Images and files ---------------------------------------------------------------------


async def test_official_clients_can_send_images(start: Start, upstream: Upstream) -> None:
    upstream.script = lambda path, _: text_stream(path.removeprefix("/").split("/")[0])
    gateway = await start()
    base = str(gateway.client.base_url)
    gpt = openai.AsyncOpenAI(base_url=f"{base}/v1", api_key=KEY, max_retries=0)
    claude = anthropic.AsyncAnthropic(base_url=base, api_key=KEY, max_retries=0)

    chat: list[Any] = [{"role": "user", "content": content("chat", "image")}]
    said = ""
    async for chunk in await gpt.chat.completions.create(model="auto", messages=chat, stream=True):
        said += chunk.choices[0].delta.content or ""
    messages: list[Any] = [{"role": "user", "content": content("messages", "image")}]
    async with claude.messages.stream(model="auto", max_tokens=100, messages=messages) as reply:
        said += await reply.get_final_text()
    given: list[Any] = [{"role": "user", "content": content("responses", "image")}]
    async for event in await gpt.responses.create(model="auto", input=given, stream=True):
        if event.type == "response.output_text.delta":
            said += event.delta
    assert said == "hello" * 3

    # The cheapest models here cannot see, and the pictures arrive untouched.
    assert [c["model"] for c in upstream.calls] == [STRONG] * 3
    assert all(PIXELS.encode() in body for body in upstream.bodies)
    assert [m.id async for m in gpt.models.list()] == [m.id async for m in claude.models.list()]
    await gpt.close()
    await claude.close()


@pytest.mark.parametrize("fmt", FORMATS)
async def test_an_image_is_held_at_its_published_most(
    fmt: str, start: Start, upstream: Upstream
) -> None:
    upstream.script = lambda *_: text_stream(fmt)
    gateway = await start()
    path, body = holding(fmt, content(fmt, "image"))
    reply = await gateway.client.post(path, json=body)
    assert reply.status_code == 200, reply.text
    held = float((await receipt(gateway, reply.headers))["attempts"][0]["held"])
    # 1,500 tokens for the image, 2,048 spare and some text at $3 per million, plus the answer.
    # Counting the picture by its length would hold 400,000 tokens, more than the model can take.
    answer = 1000 * 6e-6
    assert 3548 * 3e-6 + answer < held < 4600 * 3e-6 + answer


@pytest.mark.parametrize("fmt", FORMATS)
async def test_a_file_is_held_at_the_whole_context_and_never_converted_for_a_fee(
    fmt: str, start: Start, upstream: Upstream
) -> None:
    upstream.script = lambda *_: text_stream(fmt)
    gateway = await start()
    path, body = holding(fmt, content(fmt, "file"))
    reply = await gateway.client.post(path, json=body)
    assert reply.status_code == 200, reply.text
    shown = await receipt(gateway, reply.headers)
    assert float(shown["attempts"][0]["held"]) == pytest.approx(100_000 * 3e-6 + 1000 * 6e-6)
    assert upstream.calls[0]["model"] == STRONG
    native = [{"id": "file-parser", "pdf": {"engine": "native"}}]
    assert upstream.calls[0].get("plugins") == (None if fmt == "messages" else native)


async def test_images_inside_tool_results_count(start: Start, upstream: Upstream) -> None:
    upstream.script = lambda *_: text_stream("messages")
    gateway = await start()
    use = {"type": "tool_use", "id": "t1", "name": "look", "input": {}}
    seen = {"type": "tool_result", "tool_use_id": "t1", "content": content("messages", "image")}
    turns = [
        {"role": "user", "content": "look"},
        {"role": "assistant", "content": [use]},
        {"role": "user", "content": [seen]},
    ]
    path, body = ask("messages", model="auto", messages=turns)
    reply = await gateway.client.post(path, json=body)
    assert reply.status_code == 200, reply.text
    assert upstream.calls[0]["model"] == STRONG
    assert (await receipt(gateway, reply.headers))["decision"]["features"]["images"] == 1


async def test_a_model_that_cannot_see_is_never_sent_a_picture(
    start: Start, upstream: Upstream
) -> None:
    gateway = await start()
    path, body = holding("chat", content("chat", "image"), model=MODEL)
    named = await gateway.client.post(path, json=body)
    assert (named.status_code, named.json()["error"]["code"]) == (400, "MODEL_CANNOT_READ_THIS")
    bad: list[tuple[str, Json]] = [
        ("chat", {"type": "image_url", "image_url": {"url": "data:text/plain;base64,aGk="}}),
        ("chat", {"type": "image_url", "image_url": {"url": "file:///etc/passwd"}}),
        ("chat", {"type": "file", "file": {"file_id": "file-1"}}),
        ("messages", {"type": "image", "source": {"type": "file", "file_id": "f1"}}),
        ("messages", {"type": "image"}),
        ("responses", {"type": "input_image", "file_id": "file-1"}),
    ]
    for fmt, block in bad:
        path, body = holding(fmt, [block])
        reply = await gateway.client.post(path, json=body)
        assert reply.status_code == 400, (fmt, block, reply.text)
    assert upstream.calls == []


def test_the_shipped_pool_says_what_each_model_reads() -> None:
    models = load_pool().models.values()
    assert all("image" in m.reads for m in models)
    unpublished = [m for m in models if m.image_tokens is None]
    assert unpublished and all(
        m.most_tokens(10, 1, files=False) == m.context_tokens for m in unpublished
    )


# --- Fields we have never heard of --------------------------------------------------------


@pytest.mark.parametrize("fmt", FORMATS)
async def test_unknown_fields_are_left_out_and_named(
    fmt: str, start: Start, upstream: Upstream
) -> None:
    upstream.script = lambda *_: text_stream(fmt)
    gateway = await start()
    extra = {"brand_new": {"a": 1}, "store": True, "service_tier": "priority", "bad\r\nname": 1}
    path, body = ask(fmt, **extra)
    reply = await gateway.client.post(path, json=body)
    assert reply.status_code == 200, reply.text
    left_out = ["bad__name", "brand_new", "service_tier", "store"]
    assert reply.headers["heimdall-ignored"] == ", ".join(left_out)
    assert (await receipt(gateway, reply.headers))["decision"]["ignored_fields"] == left_out
    assert not set(extra) & set(upstream.calls[0])


async def test_the_providers_own_tools_are_left_out_only_if_others_remain(
    start: Start, upstream: Upstream
) -> None:
    upstream.script = lambda *_: text_stream("responses")
    gateway = await start()
    mine = {"type": "function", "name": "read", "parameters": {}, "brand_new": 1}
    search = {"type": "web_search"}
    path, body = ask("responses", tools=[mine, search])
    reply = await gateway.client.post(path, json=body)
    assert reply.headers["heimdall-ignored"] == "tools.brand_new, tools.web_search"
    assert [t["type"] for t in upstream.calls[0]["tools"]] == ["function"]
    # Here leaving it out would change what was asked for.
    allowed = {"type": "allowed_tools", "mode": "auto", "tools": [search]}
    for extra in ({"tools": [search]}, {"tools": [mine, search], "tool_choice": search}):
        assert (await gateway.client.post(path, json={**body, **extra})).status_code == 400
    listed = {**body, "tools": [mine, search], "tool_choice": allowed}
    assert (await gateway.client.post(path, json=listed)).status_code == 400
    assert len(upstream.calls) == 1


async def test_paid_compaction_is_left_out(start: Start, upstream: Upstream) -> None:
    upstream.script = lambda *_: text_stream("messages")
    gateway = await start()
    edits = [{"type": "compact_20260112"}, {"type": "clear_tool_uses_20250919"}]
    path, body = ask("messages", context_management={"edits": edits})
    assert (await gateway.client.post(path, json=body)).status_code == 200
    assert upstream.calls[0]["context_management"] == {"edits": edits[1:]}


# --- Standard ids -------------------------------------------------------------------------

TRACE = "4bf92f3577b34da6a3ce929d0e0e4736"


async def test_a_conversation_can_be_named_by_the_open_standard(
    start: Start, upstream: Upstream, database: Database
) -> None:
    upstream.script = lambda *_: text_stream("chat")
    gateway = await start()
    turns = [
        {"role": "user", "content": "go"},
        {"role": "assistant", "content": "ok"},
        {"role": "user", "content": "more"},
    ]
    seen = []
    for name in ("one", "one", "two"):
        headers = {
            "baggage": f"other=1,gen_ai.conversation.id={name};p=1,gen_ai.agent.name=Night%20Owl",
            "traceparent": f"00-{TRACE}-00f067aa0ba902b7-01",
            "user-agent": "some-agent/2.1 (secret details)",
        }
        path, body = ask("chat", model="auto", messages=turns)
        reply = await gateway.client.post(path, json=body, headers=headers)
        decision = (await receipt(gateway, reply.headers))["decision"]
        seen.append(decision["session"])
    assert seen == ["new", "stayed", "new"]
    known = {"agent": "Night Owl", "client": "some-agent/2.1", "trace_id": TRACE}
    assert decision["caller"] == known
    assert "baggage" not in json.dumps(upstream.calls)


def test_malformed_ids_are_ignored() -> None:
    assert baggage("a, =b, c=, d=1;x=2, d=3, e=%00%0A") == {"d": "1"}
    assert baggage("a=" + "x" * 9000) == {}
    assert conversation({"heimdall-session": " ", "baggage": "session.id=s1"}) == "s1"
    zeros = f"00-{'0' * 32}-00f067aa0ba902b7-01"
    assert describe({"traceparent": zeros, "user-agent": "(odd)"}) == {}
