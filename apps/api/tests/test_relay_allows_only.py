"""Only a recognised reply or event reaches the caller, whatever a provider sends with a 200."""

import json
from typing import Any

import pytest

from heimdall_api.formats import FORMATS as SPOKEN
from heimdall_api.formats.chat import Chat

from .conftest import Start, Upstream
from .test_cost_fallback import STREAM_EVENTS
from .test_integration_e2e import CHAT_STREAM
from .test_receipt_usage_wiring import stream_reply
from .test_step2 import (
    FORMATS,
    ask,
    chat_tools,
    messages_tools,
    responses_tools,
    text_stream,
)
from .test_stream_error_events import pump

CANARY = "org-Ab12cd34canary"
SAYS = {"message": f"account {CANARY} has no credit", "code": CANARY}


def _data(said: Any, name: str = "") -> bytes:
    head = f"event: {name}\n" if name else ""
    return f"{head}data: {json.dumps(said)}\n\n".encode()


# What is a fine answer in one of the three formats, but with something beside it.
CHUNK = {"object": "chat.completion.chunk", "choices": []}
DELTA = {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "a"}}
TYPED = {"type": "response.output_text.delta", "delta": "a"}
WHOLE: list[Any] = [
    {"error": SAYS},
    SAYS,
    {"detail": CANARY},
    [CANARY],
    CANARY,
    {"object": "chat.completion", "choices": [{"finish_reason": "stop"}], "error": SAYS},
    {"object": "chat.completion", "choices": [{"finish_reason": "stop", "error": SAYS}]},
    {"type": "message", "content": [], "error": SAYS},
    {"type": "error", "error": SAYS},
    {"object": "response", "status": "completed", "error": SAYS},
    {"object": "response", "status": "failed", "note": CANARY},
]
ODD: list[bytes] = [
    f"<html>{CANARY}</html>".encode(),
    f"{CANARY}\n\n".encode(),
    f"event: error\n: {CANARY}\n\n".encode(),
    f"event: error\n\n: {CANARY}\n\n".encode(),
    f"event: {CANARY}\n\n".encode(),
    f": {CANARY}\n\n".encode(),
    f"data: {CANARY}\n\n".encode(),
    f"data: {{{CANARY}".encode(),
    f"{CANARY}: x\ndata: {json.dumps(CHUNK)}\n\n".encode(),
    f"id: {CANARY}\ndata: [DONE]\n\n".encode(),
    _data(CHUNK, CANARY),
    _data(DELTA, CANARY),
    _data(TYPED, CANARY),
    _data({**CHUNK, "error": SAYS}),
    _data({**DELTA, "error": SAYS}),
    _data({**TYPED, "error": SAYS}),
    _data({"type": "response.completed", "response": {"error": SAYS}}),
    _data({"type": "response.failed", "response": {"note": CANARY}}),
    _data({"type": CANARY}),
    _data({"type": "notice", "message": CANARY}),
    *(json.dumps(body).encode() for body in WHOLE),
    *(_data(body) for body in WHOLE),
]


@pytest.mark.parametrize("fmt", FORMATS)
async def test_nothing_unrecognised_reaches_the_caller(
    start: Start, upstream: Upstream, fmt: str
) -> None:
    path, body = ask(fmt)
    gateway = await start()
    leaked = []
    events = text_stream(fmt)
    for odd in ODD:
        for script in ([odd], [events[1], odd, *events[1:]]):
            upstream.script = lambda *_, script=script: script
            reply = await gateway.client.post(path, json=body)
            if CANARY.encode() in reply.content:
                leaked.append(("stream", odd))
    upstream.script = None
    for odd in [*ODD, *(json.dumps(w).encode() for w in WHOLE)]:
        upstream.raw = odd
        reply = await gateway.client.post(path, json={**body, "stream": False})
        if CANARY.encode() in reply.content or reply.status_code == 200:
            leaked.append(("whole", odd))
    assert leaked == []


BY_NAME = {fmt.name: fmt for fmt in SPOKEN}


def _recorded() -> list[tuple[str, bytes]]:
    """Every whole stream the tests play, and what providers add to them."""
    found = [(name, b"".join(text_stream(name))) for name in FORMATS]
    found += [(name, stream_reply(name)) for name in FORMATS]
    for name, tools in zip(FORMATS, (chat_tools, messages_tools, responses_tools), strict=True):
        asked: dict[str, Any] = {"messages": [], "input": []}
        found.append((name, b"".join(s for s in tools("", asked) if isinstance(s, bytes))))
    for path, _, events in STREAM_EVENTS:
        name = "chat" if "chat" in path else path.rsplit("/", 1)[1]
        found.append((name, b"".join(events)))
    extras = [
        b": keep-alive\n\n",
        b": OPENROUTER PROCESSING\r\n\r\n",
        _data({**CHUNK, "prompt_filter_results": [], "x_new": {"a": 1}, "error": None}),
        _data({"choices": [{"index": 0, "delta": {"reasoning_content": "a", "x_new": 1}}]}),
        _data({"choices": [], "usage": {"prompt_tokens": 1}, "cost": "0"}),
        _data({"usage": {"prompt_tokens": 1}}),
    ]
    found.append(("chat", b"".join(extras) + CHAT_STREAM))
    ping = _data({"type": "ping"}, "ping")
    found.append(("messages", ping + stream_reply("messages")))
    new = _data({"type": "response.something_new.delta", "x": 1}, "response.something_new.delta")
    found.append(("responses", new + stream_reply("responses")))
    return found


@pytest.mark.parametrize("name, stream", _recorded())
async def test_a_good_stream_passes_byte_for_byte(name: str, stream: bytes) -> None:
    said, outcome = await pump(BY_NAME[name], stream, None)
    assert said == stream and outcome.finished and not outcome.failed


@pytest.mark.parametrize(
    "name, added",
    [
        ("chat", _data({"object": "chat.completion.chunk", "status": "thinking"})),
        ("chat", b"event: heartbeat\n\n"),
        ("messages", _data({"type": "new_thing", "note": CANARY}, "new_thing")),
        ("responses", _data({"type": "notice", "note": CANARY}, "notice")),
    ],
)
async def test_an_unknown_event_is_left_out_and_the_stream_goes_on(
    name: str, added: bytes, caplog: pytest.LogCaptureFixture
) -> None:
    good = stream_reply(name)
    said, outcome = await pump(BY_NAME[name], added + good, None)
    assert said == good and outcome.finished and not outcome.failed
    assert "left out an event" in caplog.text and CANARY not in caplog.text


@pytest.mark.parametrize(
    "bad",
    [_data({"error": SAYS}), b"event: error\n\n", json.dumps({"detail": CANARY}).encode()],
)
async def test_nothing_follows_an_error(bad: bytes) -> None:
    said, _ = await pump(Chat(), bad + b"\n\n" + CHAT_STREAM, None)
    assert said == Chat().error_event("PROVIDER_FAILED", "The provider failed part-way.")


@pytest.mark.parametrize(
    "name, added",
    [
        ("messages", b"event: heartbeat\ndata: {}\n\n"),
        ("messages", _data({"cost": "0"})),
        ("responses", b"event: heartbeat\ndata: {}\n\n"),
        ("responses", _data({"cost": "0"})),
        ("chat", _data("hb")),
    ],
)
async def test_a_left_out_event_cannot_fail_the_stream(name: str, added: bytes) -> None:
    good = stream_reply(name)
    said, outcome = await pump(BY_NAME[name], added + good, None)
    assert said == good and outcome.finished and not outcome.failed


async def test_usage_in_a_left_out_event_is_kept() -> None:
    added = b"event: other\n" + _data({"usage": {"prompt_tokens": 7}})
    said, outcome = await pump(Chat(), added, None)
    assert outcome.usage == {"prompt_tokens": 7} and b"prompt_tokens" not in said


async def test_a_cost_chunk_after_done_adds_no_error() -> None:
    stream = CHAT_STREAM + _data({"choices": [], "cost": "0"})
    said, outcome = await pump(Chat(), stream, None)
    assert said == stream and outcome.finished and not outcome.failed


@pytest.mark.parametrize("name", ["messages", "responses"])
async def test_done_after_another_formats_stream_is_quiet(
    name: str, caplog: pytest.LogCaptureFixture
) -> None:
    stream = stream_reply(name) + b"data: [DONE]\n\n"
    said, outcome = await pump(BY_NAME[name], stream, None)
    assert said == stream and outcome.finished and not outcome.failed
    assert "ended early" not in caplog.text


@pytest.mark.parametrize("name", FORMATS)
async def test_a_leading_byte_order_mark_is_dropped(name: str) -> None:
    good = stream_reply(name)
    said, outcome = await pump(BY_NAME[name], b"\xef\xbb\xbf" + good, None)
    assert said == good and outcome.finished and not outcome.failed
