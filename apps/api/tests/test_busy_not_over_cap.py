"""A cheap model waiting out a rate limit is "busy", even when the others are over the cap."""

import uuid
from pathlib import Path
from typing import Any

import httpx
import pytest

from heimdall_api.routing import AUTO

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
CHEAP, DEAR = "maker/cheap", "maker/dear"


@pytest.mark.parametrize(
    "cap, status, code",
    [("1", 429, "PROVIDER_BUSY"), ("0.000001", 402, "BUDGET_EXCEEDED")],
)
async def test_resting_model_is_busy_unless_it_could_never_be_afforded(
    cap: str, status: int, code: str, database_url: str, tmp_path: Path
) -> None:
    catalog = custom_catalog(
        make_card(CHEAP, provider="maker", input_price=1, output_price=2),
        make_card(DEAR, provider="maker", input_price=1, output_price=1000),
    )
    async with running_app(
        database_url, tmp_path, pool_file=False, catalog=catalog, env={"HEIMDALL_CAP_USD": cap}
    ) as world:
        cheap = await world.connect(
            "openai",
            KEYS["openai"],
            label="OpenAI",
            offers=[e2e_offer("openai", model=CHEAP, maker="maker", usd_in="1", usd_out="2")],
        )
        await world.connect(
            "opencode-zen",
            "sk-opencode-zen-e2e-secret-0005",
            label="Zen",
            offers=[
                e2e_offer("opencode-zen", model=DEAR, maker="maker", usd_in="1", usd_out="1000")
            ],
        )

        def respond(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json=reply_for(request.url.path))

        world.upstream.respond = respond
        service = world.app.state.connection_service
        # Someone else's wait must neither change the answer nor set how long this one is.
        service.rest_connection(uuid.uuid4(), for_s=7, rate_limited=True)
        service.rest_connection(cheap.id, for_s=600, rate_limited=True)

        found: Any = await world.client.post(
            "/v1/chat/completions", json={**chat_body(AUTO), "max_tokens": 16000}
        )
        assert (found.status_code, found.json()["error"]["code"]) == (status, code), found.text
        if status == 429:
            assert 590 <= int(found.headers["retry-after"]) <= 600
        assert not world.upstream.requests
