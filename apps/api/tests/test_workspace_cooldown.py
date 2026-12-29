"""A model refused on a workspace's own connection rests for that workspace only."""

import asyncio
import uuid
from typing import Any, cast

import httpx

from heimdall_api.calls import Call, Calls, Plan
from heimdall_api.formats.chat import Chat
from heimdall_api.ledger import Hold, Ledger
from heimdall_api.provider import OpenRouter, ProviderRefused
from heimdall_api.routing import AUTO

from .test_connection_serving import spawn
from .test_integration_e2e import (
    KEYS,
    chat_body,
    custom_catalog,
    database_url,
    reply_for,
    running_app,
)
from .test_integration_e2e import offer as e2e_offer
from .test_offer_catalog import make_card

__all__ = ["database_url"]
FIRST, BACKUP = "maker/first", "maker/backup"


class Recorded:
    def __init__(self) -> None:
        self.rested: list[tuple[str, str | None]] = []

    def rest(self, model: str, *, not_private: bool = False, **more: Any) -> None:
        self.rested.append((model, more.get("workspace")))


async def test_a_connection_refusal_names_the_workspace_and_the_shared_path_does_not() -> None:
    router = Recorded()
    calls = Calls(cast(Ledger, None), cast(OpenRouter, None), router, 5.0, spawn)
    for connection_id in (uuid.uuid4(), None):
        plan = Plan(
            model=FIRST,
            effort=None,
            payload=b"{}",
            held_nanos=1,
            decision={"data_collection": "allow"},
            session=None,
            connection_id=connection_id,
        )
        call = Call(Chat(), Hold(uuid.uuid4(), uuid.uuid4()), plan, (), False, workspace="ws-a")
        await calls._fall_back(call, ProviderRefused(429))
    assert router.rested == [(FIRST, "ws-a"), (FIRST, None)]


async def test_serving_keeps_an_own_connection_cooldown_to_its_workspace(
    database_url: str, tmp_path: Any
) -> None:
    catalog = custom_catalog(
        make_card(FIRST, provider="maker", input_price=1, output_price=2),
        make_card(BACKUP, provider="maker", input_price=20, output_price=40),
    )
    async with running_app(database_url, tmp_path, pool_file=False, catalog=catalog) as world:
        await world.connect(
            "openai",
            KEYS["openai"],
            label="OpenAI",
            offers=[e2e_offer("openai", model=FIRST, maker="maker", usd_in="1", usd_out="2")],
        )
        await world.connect(
            "opencode-zen",
            "sk-opencode-zen-e2e-secret-0005",
            label="Zen",
            offers=[
                e2e_offer("opencode-zen", model=BACKUP, maker="maker", usd_in="5", usd_out="10")
            ],
        )

        def respond(request: httpx.Request) -> httpx.Response:
            if request.url.path.startswith("/openai/"):
                return httpx.Response(429, headers={"retry-after": "120"})
            return httpx.Response(200, json=reply_for(request.url.path))

        world.upstream.respond = respond
        response = await asyncio.wait_for(
            world.client.post("/v1/chat/completions", json=chat_body(AUTO)), 20
        )
        assert response.status_code == 200, response.text
        live = world.app.state.answers._live
        assert FIRST not in live._resting_now(False)
        assert FIRST not in live.for_workspace("someone-else")._resting_now(False)
        assert FIRST in live.for_workspace(world.workspace)._resting_now(False)
