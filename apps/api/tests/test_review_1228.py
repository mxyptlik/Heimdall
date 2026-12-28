"""Local regressions from the integration review. All upstream traffic uses MockTransport."""

import json
from pathlib import Path

import httpx
import pytest

from heimdall_api.formats import bridge
from heimdall_api.sse import data_of

from . import test_integration_e2e as fixture
from .test_bridge_messages import MODEL, chat_only
from .test_integration_e2e import KEYS, database_url, running_app

__all__ = ["database_url"]


@pytest.mark.parametrize("limit", ["workspace", "key"])
async def test_translated_hold_covers_the_actual_text(
    database_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, limit: str
) -> None:
    name = "google/gemini-3-test"
    monkeypatch.setattr(fixture, "POOL", json.loads(json.dumps(fixture.POOL).replace(MODEL, name)))
    async with running_app(database_url, tmp_path) as world:
        offer = chat_only().model_copy(update={"id": name, "maker": "google"})
        await world.connect("openrouter", KEYS["openrouter"], offers=[offer])
        if limit == "key":
            await world.pool.execute(
                "UPDATE core.api_keys SET limit_nanos=500000 WHERE workspace_id=$1", world.workspace
            )
        else:
            await world.pool.execute(
                "UPDATE core.workspaces SET cap_nanos=500000 WHERE id=$1", world.workspace
            )
        for image in (False, True):
            parts = [{"type": "output_text", "text": "ok"}]
            if image:
                parts.append(
                    {"type": "input_image", "image_url": "data:image/png;base64," + "A" * 10160}
                )
            items = [
                {"role": "user", "content": "hi"},
                {"role": "assistant", "content": parts},
                {"role": "user", "content": " hello" * 1000},
            ]
            reply = await world.client.post(
                "/v1/responses", json={"model": name, "input": items, "max_output_tokens": 20}
            )
            assert reply.status_code == 402
            assert not world.upstream.requests


async def test_failover_retranslates_original_input(database_url: str, tmp_path: Path) -> None:
    async with running_app(database_url, tmp_path) as world:
        for provider, price in [("openrouter", "1"), ("google-ai-studio", "2")]:
            await world.connect(
                provider, KEYS["openrouter"], offers=[chat_only(provider, usd_in=price)]
            )

        def respond(request: httpx.Request) -> httpx.Response:
            if len(world.upstream.requests) == 1:
                return httpx.Response(503, json={"error": {"message": "busy"}})
            return httpx.Response(200, json=fixture.reply_for(request.url.path))

        world.upstream.respond = respond
        body = {
            "model": MODEL,
            "input": "important",
            "instructions": "keep",
            "tools": [{"type": "function", "name": "f", "parameters": {"type": "object"}}],
        }
        reply = await world.client.post("/v1/responses", json=body)
        assert reply.status_code == 200
        first, second = world.upstream.bodies
        assert (
            second["messages"]
            == first["messages"]
            == [{"role": "system", "content": "keep"}, {"role": "user", "content": "important"}]
        )
        assert (
            second["tools"]
            == first["tools"]
            == [{"type": "function", "function": {"name": "f", "parameters": {"type": "object"}}}]
        )


@pytest.mark.parametrize("source", ["messages", "responses"])
def test_interleaved_calls_match_their_ids(source: str) -> None:
    events = bridge.events(bridge.Bridge(source, ()))
    for call_id, fragment in (("a", '{"x":'), ("b", '{"y":'), ("a", "1}"), ("b", "2}")):
        part = {"id": call_id, "function": {"name": call_id, "arguments": fragment}}
        chunk = {"choices": [{"delta": {"tool_calls": [part]}}]}
        events.feed(b"data: " + json.dumps(chunk).encode() + b"\n\n")
    data = [json.loads(data_of(event) or b"{}") for event in events.feed(b"data: [DONE]\n\n")]
    if source == "messages":
        got = [e["delta"]["partial_json"] for e in data if e["type"] == "content_block_delta"]
    else:
        got = [item["arguments"] for item in data[-1]["response"]["output"]]
    assert got == ['{"x":1}', '{"y":2}']


@pytest.mark.parametrize("source", ["messages", "responses"])
@pytest.mark.parametrize("bad", ["object", "empty", "invalid_json"])
async def test_unusable_reply_closes_hold(
    database_url: str, tmp_path: Path, source: str, bad: str
) -> None:
    async with running_app(database_url, tmp_path) as world:
        await world.connect("openrouter", KEYS["openrouter"], offers=[chat_only()])
        arguments = {"x": 1} if bad == "object" else '{"x":'
        calls = (
            []
            if bad == "empty"
            else [{"id": "a", "function": {"name": "go", "arguments": arguments}}]
        )
        choice = {
            "message": {"role": "assistant", "tool_calls": calls},
            "finish_reason": "tool_calls" if calls else "stop",
        }
        world.upstream.respond = lambda _: httpx.Response(
            200,
            json={
                "id": "x",
                "model": MODEL,
                "choices": [choice],
                "usage": {"prompt_tokens": 10, "completion_tokens": 2},
            },
        )
        body = (
            {"input": "hi"}
            if source == "responses"
            else {"messages": [{"role": "user", "content": "hi"}], "max_tokens": 20}
        )
        try:
            res = await world.client.post("/v1/" + source, json={"model": MODEL, **body})
        finally:
            assert not await world.pool.fetchval(
                "SELECT EXISTS(SELECT FROM core.attempts WHERE workspace_id=$1 AND state='held')",
                world.workspace,
            )
        assert res.status_code == 502
        assert res.json()["error"]["code"] == "PROVIDER_FAILED"
        assert not await world.pool.fetchval(
            "SELECT EXISTS(SELECT FROM core.requests WHERE workspace_id=$1 AND state='succeeded')",
            world.workspace,
        )
