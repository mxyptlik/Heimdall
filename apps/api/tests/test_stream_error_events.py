"""A provider's error event in a stream reaches the caller in our own words only."""

import json
import uuid
from types import SimpleNamespace
from typing import Any, cast

import pytest

from heimdall_api.calls import Call, Calls, Plan
from heimdall_api.formats import Format, Outcome
from heimdall_api.formats.chat import Chat
from heimdall_api.formats.messages import Messages
from heimdall_api.formats.responses import Responses
from heimdall_api.ledger import Hold

PRIVATE = "see https://vercel.com/acme-team/billing for org-Ab12cd34 key sk-live-0123456789"
ERROR = {"message": PRIVATE, "code": "org-Ab12cd34"}


def event(data: object, name: str = "") -> bytes:
    head = f"event: {name}\n" if name else ""
    return f"{head}data: {json.dumps(data)}\n\n".encode()


CASES: list[tuple[Format, bytes]] = [
    (Chat(), event({"error": ERROR})),
    (Chat(), event({"choices": [{"finish_reason": "error", "error": ERROR}]})),
    (Chat(), event(ERROR, "error")),
    (Messages(), event({"type": "error", "error": ERROR}, "error")),
    (Responses(), event({"type": "error", **ERROR}, "error")),
    (Responses(), event({"type": "response.failed", "response": {"error": ERROR}})),
]
NORMAL = b': keep-alive\n\ndata: {"object":"chat.completion.chunk",  "choices":[]}\r\n\r\n'


class Reply:
    def __init__(self, content: bytes) -> None:
        self.content = content
        self.headers: dict[str, str] = {}
        self.is_stream_consumed = False

    async def aiter_raw(self) -> Any:
        yield self.content


async def pump(fmt: Format, content: bytes, connection: uuid.UUID | None) -> tuple[bytes, Outcome]:
    calls = Calls(cast(Any, None), cast(Any, None), cast(Any, None), 5.0, cast(Any, None))
    plan = Plan("maker/m-1", None, b'{"model":"m-1"}', 1, {}, None, connection_id=connection)
    call = Call(fmt, Hold(uuid.uuid4(), uuid.uuid4()), plan, (), False)
    sent: list[bytes] = []

    async def send(message: Any) -> None:
        sent.append(message["body"])

    outcome = Outcome()
    upstream = SimpleNamespace(reply=Reply(content))
    await calls._pump(call, cast(Any, upstream), outcome, bytearray(), send)
    return b"".join(sent), outcome


@pytest.mark.parametrize("connection", [None, uuid.uuid4()])
@pytest.mark.parametrize("fmt, error", CASES)
async def test_an_error_event_carries_nothing_private(
    fmt: Format, error: bytes, connection: uuid.UUID | None
) -> None:
    said, outcome = await pump(fmt, error, connection)
    assert b"acme" not in said and b"Ab12cd34" not in said and b"sk-live" not in said
    assert b"PROVIDER_FAILED" in said


async def test_a_plain_reason_is_kept_for_the_callers_own_connection_only() -> None:
    error = event({"error": {"message": "The model is overloaded."}})
    mine, outcome = await pump(Chat(), error, uuid.uuid4())
    servers, _ = await pump(Chat(), error, None)
    assert outcome.failed
    assert b"The provider said: The model is overloaded." in mine
    assert b"overloaded" not in servers


async def test_other_chunks_pass_byte_for_byte_() -> None:
    said, outcome = await pump(Chat(), NORMAL + b"data: [DONE]\n\n", None)
    expected = NORMAL + b"data: [DONE]\n\n"
    assert said == expected and outcome.finished


@pytest.mark.parametrize("connection", [None, uuid.uuid4()])
async def test_the_providers_text_is_logged_cleaned(
    connection: uuid.UUID | None, caplog: pytest.LogCaptureFixture
) -> None:
    await pump(Chat(), event({"error": {"message": "The model is overloaded."}}), connection)
    await pump(Chat(), event({"error": ERROR}), connection)
    assert "The model is overloaded." in caplog.text
    assert "acme" not in caplog.text and "sk-live" not in caplog.text
