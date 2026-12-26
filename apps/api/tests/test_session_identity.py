"""Conversations that open alike part as soon as their first answers differ."""

from pathlib import Path
from typing import Any

from .test_integration_e2e import (
    KEYS,
    chat_body,
    database_url,  # noqa: F401 - fixture
    offer,
    receipt_for,
    running_app,
)


def turns(reply: str, *, tool: bool = False) -> list[dict[str, Any]]:
    """A conversation after its first answer. With `tool`, it is in the middle of a tool call."""
    found: list[dict[str, Any]] = [
        {"role": "user", "content": "hi"},
        {"role": "assistant", "content": reply},
        {"role": "user", "content": "look"},
    ]
    if tool:
        call = {"id": "c1", "type": "function", "function": {"name": "f", "arguments": "{}"}}
        found += [
            {"role": "assistant", "content": None, "tool_calls": [call]},
            {"role": "tool", "tool_call_id": "c1", "content": "found"},
        ]
    return found


async def test_conversations_that_open_alike_keep_their_own_connection(
    database_url: str,  # noqa: F811
    tmp_path: Path,
) -> None:
    async with running_app(database_url, tmp_path) as world:
        dear = await world.connect(
            "openai", KEYS["openai"], offers=[offer("openai", usd_in="5", usd_out="10")]
        )
        cheap = await world.connect("vercel", "sk-vercel-e2e-secret-0005", offers=[offer("vercel")])

        async def served(messages: list[dict[str, Any]], named: object = None) -> str:
            response = await world.client.post(
                "/v1/chat/completions",
                json=chat_body(messages=messages),
                headers={} if named is None else {"Heimdall-Connection": str(named)},
            )
            assert response.status_code == 200, response.text
            found, _ = await receipt_for(world, response)
            return str(found["attempts"][-1]["connection_id"])

        opening = [{"role": "user", "content": "hi"}]
        await served(opening)
        await served(opening)
        assert await served(turns("first answer"), dear.id) == str(dear.id)
        assert await served(turns("second answer"), cheap.id) == str(cheap.id)
        assert await served(turns("first answer", tool=True)) == str(dear.id)
        assert await served(turns("second answer", tool=True)) == str(cheap.id)


async def test_a_conversation_keeps_its_provider_session_after_parting(
    database_url: str,  # noqa: F811
    tmp_path: Path,
) -> None:
    async with running_app(database_url, tmp_path) as world:
        await world.connect("opencode-go", KEYS["opencode-go"], offers=[offer("opencode-go")])
        sent = []
        opening = [{"role": "user", "content": "hi"}]
        for messages in (opening, turns("hello"), turns("hello", tool=True)):
            response = await world.client.post(
                "/v1/chat/completions", json=chat_body(messages=messages)
            )
            assert response.status_code == 200, response.text
            sent.append(world.upstream.requests[-1].headers["x-opencode-session"])
        assert len(set(sent)) == 1
