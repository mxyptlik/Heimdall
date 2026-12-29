"""Turning one model off on one connection, through the real app and request path."""

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import pytest

from heimdall_api.connection_policy import ConnectionTarget
from heimdall_api.errors import ApiError
from heimdall_api.preferences import Preferences

from .test_integration_e2e import (
    KEYS,
    MODEL,
    Client,
    card,
    chat_body,
    custom_catalog,
    database_url,
    offer,
    receipt_for,
    reply_for,
    running_app,
)
from .test_offer_catalog import make_card

__all__ = ["database_url"]

CHAT = "/v1/chat/completions"


async def switch(world: Client, connection: uuid.UUID, model: str, off: bool = True) -> None:
    await world.app.state.connections.set_model_off(world.workspace, connection, model, off)


def paths(world: Client) -> list[str]:
    return [request.url.path.split("/")[1] for request in world.upstream.requests]


def refused(reply: httpx.Response) -> str:
    assert reply.status_code == 503, reply.text
    error: dict[str, Any] = reply.json()["error"]
    assert error["code"] == "NO_SUITABLE_CONNECTION"
    return str(error["message"])


async def test_off_on_one_connection_others_serve_and_turning_on_restores(
    database_url: str, tmp_path: Path
) -> None:
    catalog = custom_catalog(
        card("maker/a", input_price=1, output_price=2),
        card("maker/b", input_price=100, output_price=200),
    )
    async with running_app(database_url, tmp_path, pool_file=False, catalog=catalog) as world:
        cheap = await world.connect(
            "openrouter",
            KEYS["openrouter"],
            offers=[
                offer("openrouter", model="maker/a", maker="maker", usd_in="1"),
                offer("openrouter", model="maker/b", maker="maker", usd_in="50"),
            ],
        )
        other = await world.connect(
            "openai",
            KEYS["openai"],
            offers=[offer("openai", model="maker/a", maker="maker", usd_in="3")],
        )
        await switch(world, cheap.id, "maker/a")
        await switch(world, cheap.id, "maker/a")  # repeating changes nothing
        (stored,) = [
            c for c in await world.app.state.connections.every(world.workspace) if c.id == cheap.id
        ]
        assert stored.models_off == {"maker/a"}

        reply = await world.client.post(CHAT, json=chat_body("maker/a"))
        assert reply.status_code == 200, reply.text
        assert paths(world) == ["openai"]
        # The connection still serves its other model.
        reply = await world.client.post(CHAT, json=chat_body("maker/b"))
        assert reply.status_code == 200, reply.text
        assert paths(world)[-1] == "openrouter"

        # Naming the connection does not bring the model back.
        sent = len(world.upstream.requests)
        named = await world.client.post(
            CHAT, json=chat_body("maker/a"), headers={"Heimdall-Connection": str(cheap.id)}
        )
        assert "turned off on: openrouter" in refused(named)
        assert len(world.upstream.requests) == sent

        # No connection left: a named request is refused and automatic choice skips the model.
        await switch(world, other.id, "maker/a")
        reply = await world.client.post(CHAT, json=chat_body("maker/a"))
        assert "turned off on: openai, openrouter" in refused(reply)
        assert len(world.upstream.requests) == sent
        reply = await world.client.post(CHAT, json=chat_body("auto"))
        found, _ = await receipt_for(world, reply)
        assert found["decision"]["model"] == "maker/b"

        await switch(world, cheap.id, "maker/a", off=False)
        reply = await world.client.post(CHAT, json=chat_body("maker/a"))
        assert reply.status_code == 200, reply.text
        assert paths(world)[-1] == "openrouter"


async def test_off_connection_is_never_a_fallback(database_url: str, tmp_path: Path) -> None:
    async with running_app(database_url, tmp_path) as world:
        plan = await world.connect(
            "opencode-go", KEYS["opencode-go"], offers=[offer("opencode-go")]
        )
        next_best = await world.connect(
            "openai", KEYS["openai"], offers=[offer("openai", usd_in="2")]
        )
        last = await world.connect(
            "openrouter", KEYS["openrouter"], offers=[offer("openrouter", usd_in="9")]
        )

        def refuse_plan(request: httpx.Request) -> httpx.Response:
            if request.url.path.startswith("/opencode-go/"):
                return httpx.Response(402, json={"error": {"message": "plan limit"}})
            return httpx.Response(200, json=reply_for(request.url.path))

        async def fresh_plan() -> None:
            await world.plan(
                plan.id, remaining=Decimal(50), renews_at=datetime.now(UTC) + timedelta(hours=2)
            )
            world.app.state.connection_service._cooling.clear()
            world.upstream.requests.clear()

        world.upstream.respond = refuse_plan
        await switch(world, next_best.id, MODEL)
        await fresh_plan()
        reply = await world.client.post(CHAT, json=chat_body())
        assert reply.status_code == 200, reply.text
        assert paths(world) == ["opencode-go", "openrouter"]

        await switch(world, last.id, MODEL)
        await fresh_plan()
        reply = await world.client.post(CHAT, json=chat_body())
        assert reply.status_code >= 400, reply.text
        assert paths(world) == ["opencode-go"]


async def test_off_overrides_a_sticky_conversation_and_a_policy_target(
    database_url: str, tmp_path: Path
) -> None:
    async with running_app(database_url, tmp_path) as world:
        stuck = await world.connect("openai", KEYS["openai"], offers=[offer("openai")])
        await world.connect("openrouter", KEYS["openrouter"], offers=[offer("openrouter")])
        headers = {"Heimdall-Session": "sticky-off"}
        first = await world.client.post(
            CHAT,
            json=chat_body("auto"),
            headers={**headers, "Heimdall-Connection": str(stuck.id)},
        )
        assert first.status_code == 200, first.text

        await switch(world, stuck.id, MODEL)
        world.upstream.requests.clear()
        messages = [
            {"role": "user", "content": "hi"},
            {"role": "assistant", "content": "hello"},
            {"role": "user", "content": "again"},
        ]
        for model in ("auto", MODEL):
            reply = await world.client.post(CHAT, json=chat_body(model, messages), headers=headers)
            assert reply.status_code == 200, reply.text
        assert paths(world) == ["openrouter", "openrouter"]

        await world.app.state.preferences.save(
            world.workspace,
            Preferences(
                connection_mode="only", connection_targets=(ConnectionTarget("provider", "openai"),)
            ),
        )
        world.upstream.requests.clear()
        for model in ("auto", MODEL):
            reply = await world.client.post(CHAT, json=chat_body(model), headers=headers)
            refused(reply)
        assert world.upstream.requests == []


async def test_an_alias_cannot_get_round_the_switch(database_url: str, tmp_path: Path) -> None:
    catalog = custom_catalog(
        make_card("openai/gpt-5", provider="openai", input_price=1, output_price=2)
    )
    async with running_app(database_url, tmp_path, pool_file=False, catalog=catalog) as world:
        only = await world.connect(
            "openai",
            KEYS["openai"],
            offers=[offer("openai", model="openai/gpt-5", maker="openai")],
        )
        await switch(world, only.id, "openai/gpt-5")
        for name in ("gpt-5", "openai/gpt-5", "auto"):
            refused(await world.client.post(CHAT, json=chat_body(name)))
        # The only connection has it off, so the server's own OpenRouter key is not used.
        assert world.upstream.requests == []


async def test_deleting_the_connection_removes_its_switches(
    database_url: str, tmp_path: Path
) -> None:
    async with running_app(database_url, tmp_path) as world:
        first = await world.connect("openai", KEYS["openai"], offers=[offer("openai")])
        await world.connect("openrouter", KEYS["openrouter"], offers=[offer("openrouter")])
        await switch(world, first.id, MODEL)
        await world.app.state.connections.delete(world.workspace, first.id)
        again = await world.connect("openai", KEYS["openai"])
        assert again.models_off == frozenset()
        reply = await world.client.post(
            CHAT, json=chat_body(), headers={"Heimdall-Connection": str(again.id)}
        )
        assert reply.status_code == 200, reply.text
        assert paths(world) == ["openai"]


async def test_another_workspace_neither_sees_nor_affects_it(
    database_url: str, tmp_path: Path
) -> None:
    async with running_app(database_url, tmp_path) as world:
        ours = await world.connect("openai", KEYS["openai"], offers=[offer("openai")])
        other = f"ws-other-{uuid.uuid4().hex[:8]}"
        await world.pool.execute(
            "INSERT INTO core.workspaces (id, cap_nanos) VALUES ($1, $2)", other, 10**12
        )
        store = world.app.state.connections
        theirs = await store.create(other, "openai", "Theirs", KEYS["openai"], None)
        await store.set_model_off(other, theirs.id, MODEL, True)
        with pytest.raises(ApiError) as caught:
            await store.set_model_off(other, ours.id, MODEL, True)
        assert caught.value.status == 404
        assert [c.models_off for c in await store.every(world.workspace)] == [frozenset()]
        reply = await world.client.post(CHAT, json=chat_body())
        assert reply.status_code == 200, reply.text
        assert paths(world) == ["openai"]
