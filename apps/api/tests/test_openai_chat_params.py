"""OpenAI's own chat API gets its own names for the limit and effort; no one else does."""

import json
import uuid
from dataclasses import dataclass
from typing import Any

import httpx
import pytest

from heimdall_api.adapters import ADAPTER_FACTORIES, adapter_for, route_for
from heimdall_api.formats.chat import Chat
from heimdall_api.formats.responses import Responses


async def sent(provider: str, body: bytes, fmt: Any = None) -> bytes:
    seen: list[bytes] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.content)
        return httpx.Response(200, json={"ok": True})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        route = route_for(provider, "sk-test-not-real", connection_id=uuid.uuid4())
        found = await adapter_for(client, route, 5.0).open(fmt or Chat(), body, stream=False)
        await found.reply.aclose()
    return seen[0]


def encoded(**fields: Any) -> bytes:
    body = {"model": "m", "messages": [{"role": "user", "content": "hi"}], **fields}
    return json.dumps(body, separators=(",", ":")).encode()


@dataclass(frozen=True)
class Case:
    given: dict[str, Any]
    expected: dict[str, Any]


@pytest.mark.parametrize(
    "case",
    [
        Case({"max_tokens": 77}, {"max_completion_tokens": 77}),
        Case(
            {"max_tokens": 77, "reasoning": {"effort": "high"}, "provider": {"sort": "price"}},
            {"max_completion_tokens": 77, "reasoning_effort": "high"},
        ),
        Case(
            {"reasoning_effort": "low", "reasoning": {"effort": "high"}},
            {"reasoning_effort": "low"},
        ),
        Case({"reasoning_effort": "low"}, {"reasoning_effort": "low"}),
        Case({"reasoning": {"enabled": False}}, {"reasoning": {"enabled": False}}),
    ],
)
async def test_openai_chat_names(case: Case) -> None:
    got = json.loads(await sent("openai", encoded(**case.given)))
    assert got == json.loads(encoded(**case.expected))


@pytest.mark.parametrize("provider", sorted(set(ADAPTER_FACTORIES) - {"openai", "anthropic"}))
async def test_other_providers_keep_their_names(provider: str) -> None:
    body = encoded(max_tokens=77, reasoning={"effort": "high"})
    got = await sent(provider, body)
    assert got == body


async def test_openai_responses_is_unchanged() -> None:
    body = b'{"model":"m","input":"hi","max_output_tokens":77,"reasoning":{"effort":"high"}}'
    assert await sent("openai", body, Responses()) == body
