"""A refusal rests no more than it speaks about: one model, one connection, one workspace."""

import uuid
from pathlib import Path
from typing import Any, cast

import httpx
import pytest

from heimdall_api.calls import Call, Calls, Plan
from heimdall_api.formats.chat import Chat
from heimdall_api.ledger import Hold, Ledger
from heimdall_api.live import LiveRouter
from heimdall_api.provider import OpenRouter, ProviderRefused
from heimdall_api.routing import AUTO

from .test_connection_serving import MODEL, asking, cid, spawn
from .test_integration_e2e import (
    KEYS,
    chat_body,
    custom_catalog,
    database_url,
    reply_for,
    running_app,
)
from .test_integration_e2e import offer as e2e_offer
from .test_model_unavailable import one_google_and_openai
from .test_offer_catalog import make_card
from .test_workspace_cooldown import Recorded

__all__ = ["database_url"]
FIRST, SECOND = "maker/first", "maker/second"
ZEN_KEY = "sk-opencode-zen-e2e-secret-0005"


def cards() -> Any:
    return custom_catalog(
        make_card(FIRST, provider="maker", input_price=1, output_price=2),
        make_card(SECOND, provider="maker", input_price=1, output_price=3),
    )


@pytest.mark.parametrize("status, other_served", [(403, True), (404, True), (401, False)])
async def test_a_refused_model_leaves_the_connection_serving_its_others(
    status: int, other_served: bool, database_url: str, tmp_path: Path
) -> None:
    async with running_app(database_url, tmp_path, pool_file=False, catalog=cards()) as world:
        await world.connect(
            "openai",
            KEYS["openai"],
            label="OpenAI",
            offers=[
                e2e_offer("openai", model=FIRST, maker="maker"),
                e2e_offer("openai", model=SECOND, maker="maker"),
            ],
        )

        def respond(request: httpx.Request) -> httpx.Response:
            if b"first" in request.content:
                return httpx.Response(status, json={"detail": "No"})
            return httpx.Response(200, json=reply_for(request.url.path))

        world.upstream.respond = respond
        refused = await world.client.post("/v1/chat/completions", json=chat_body(FIRST))
        assert refused.status_code >= 400
        served = await world.client.post("/v1/chat/completions", json=chat_body(SECOND))
        assert (served.status_code == 200) is other_served, served.text


@pytest.mark.parametrize(
    "status, whose",
    [(403, "ws-a"), (404, "ws-a"), (401, None), (429, None), (500, None), (503, None)],
)
async def test_only_provider_wide_refusals_of_the_shared_key_rest_for_everyone(
    status: int, whose: str | None
) -> None:
    router = Recorded()
    calls = Calls(cast(Ledger, None), cast(OpenRouter, None), router, 5.0, spawn)
    plan = Plan(FIRST, None, b"{}", 1, {"data_collection": "allow"}, None)
    call = Call(Chat(), Hold(uuid.uuid4(), uuid.uuid4()), plan, (), False, workspace="ws-a")
    await calls._fall_back(call, ProviderRefused(status))
    assert router.rested == [(FIRST, whose)]


@pytest.mark.parametrize("status", [403, 404, 429])
@pytest.mark.parametrize("asked", [AUTO, FIRST])
@pytest.mark.parametrize(
    "cap, answer, code",
    [("1", 429, "PROVIDER_BUSY"), ("0.000001", 402, "BUDGET_EXCEEDED")],
)
async def test_too_dear_elsewhere_means_wait_while_the_cheap_connection_rests(
    status: int,
    asked: str,
    cap: str,
    answer: int,
    code: str,
    database_url: str,
    tmp_path: Path,
) -> None:
    async with running_app(
        database_url,
        tmp_path,
        pool_file=False,
        catalog=custom_catalog(make_card(FIRST, provider="maker", input_price=1, output_price=2)),
        env={"HEIMDALL_CAP_USD": cap},
    ) as world:
        cheap = await world.connect(
            "openai",
            KEYS["openai"],
            label="OpenAI",
            offers=[e2e_offer("openai", model=FIRST, maker="maker")],
        )
        await world.connect(
            "opencode-zen",
            ZEN_KEY,
            label="Zen",
            offers=[e2e_offer("opencode-zen", model=FIRST, maker="maker", usd_out="1000")],
        )
        service = world.app.state.connection_service
        if status == 429:
            service.rest_connection(cheap.id, for_s=20, rate_limited=True)
        else:
            service.rest_model(cheap.id, FIRST)
        world.upstream.respond = lambda r: httpx.Response(200, json=reply_for(r.url.path))

        found = await world.client.post(
            "/v1/chat/completions", json={**chat_body(asked), "max_tokens": 16000}
        )
        assert (found.status_code, found.json()["error"]["code"]) == (answer, code), found.text
        if answer == 429:
            assert 1 <= int(found.headers["retry-after"]) <= 30
        assert not world.upstream.requests


async def test_a_model_resting_on_one_connection_is_served_on_another(
    database_url: str, tmp_path: Path
) -> None:
    async with running_app(database_url, tmp_path, pool_file=False, catalog=cards()) as world:
        cheap = await world.connect(
            "openai",
            KEYS["openai"],
            label="OpenAI",
            offers=[e2e_offer("openai", model=FIRST, maker="maker")],
        )
        await world.connect(
            "opencode-zen",
            ZEN_KEY,
            label="Zen",
            offers=[e2e_offer("opencode-zen", model=FIRST, maker="maker", usd_out="5")],
        )
        world.app.state.connection_service.rest_model(cheap.id, FIRST)
        world.upstream.respond = lambda r: httpx.Response(200, json=reply_for(r.url.path))
        found = await world.client.post("/v1/chat/completions", json=chat_body(FIRST))
        assert found.status_code == 200, found.text
        assert [r.url.path.split("/")[1] for r in world.upstream.requests] == ["opencode-zen"]


@pytest.mark.parametrize("status", [403, 404])
@pytest.mark.parametrize("asked", [AUTO, FIRST])
async def test_a_model_resting_on_its_only_connection_means_wait(
    status: int, asked: str, database_url: str, tmp_path: Path
) -> None:
    catalog = custom_catalog(make_card(FIRST, provider="maker", input_price=1, output_price=2))
    async with running_app(database_url, tmp_path, pool_file=False, catalog=catalog) as world:
        await world.connect(
            "openai",
            KEYS["openai"],
            label="OpenAI",
            offers=[e2e_offer("openai", model=FIRST, maker="maker")],
        )
        world.upstream.respond = lambda r: httpx.Response(status, json={"detail": "No"})
        await world.client.post("/v1/chat/completions", json=chat_body(asked))
        assert len(world.upstream.requests) == 1
        found = await world.client.post("/v1/chat/completions", json=chat_body(asked))
        assert found.status_code == 429, found.text
        assert found.json()["error"]["code"] == "PROVIDER_BUSY"
        assert 1 <= int(found.headers["retry-after"]) <= 30
        assert len(world.upstream.requests) == 1


async def test_another_workspaces_rest_does_not_build_the_catalog_twice() -> None:
    service = one_google_and_openai()
    built: list[bool] = []
    real = service._offer_catalog

    def counting(*args: Any, **kwargs: Any) -> Any:
        built.append(True)
        return real(*args, **kwargs)

    service._offer_catalog = counting  # type: ignore[method-assign]
    service.rest_model(cid(3), MODEL)
    await service.catalog_for("ws", format_name="chat", ask=asking())
    assert len(built) == 1


def test_rests_that_are_over_are_forgotten() -> None:
    now = [0.0]
    router = LiveRouter(cards(), clock=lambda: now[0])
    for number in range(5):
        router.rest(FIRST, workspace=f"ws-{number}")
        router.rest(FIRST, workspace=f"ws-{number}", not_private=True)
    now[0] = 10**6
    router.rest(SECOND, workspace="last")
    assert list(router._own) == ["last"]
    assert not router._own_not_private


@pytest.mark.parametrize("status", [403, 429])
@pytest.mark.parametrize("asked", [AUTO, FIRST])
@pytest.mark.parametrize("cap, answer", [("1", 429), ("0.000001", 402)])
async def test_a_resting_only_connection_says_over_the_cap_when_it_could_never_fit(
    status: int, asked: str, cap: str, answer: int, database_url: str, tmp_path: Path
) -> None:
    catalog = custom_catalog(make_card(FIRST, provider="maker", input_price=1, output_price=2))
    async with running_app(
        database_url, tmp_path, pool_file=False, catalog=catalog, env={"HEIMDALL_CAP_USD": cap}
    ) as world:
        only = await world.connect(
            "openai",
            KEYS["openai"],
            label="OpenAI",
            offers=[e2e_offer("openai", model=FIRST, maker="maker")],
        )
        service = world.app.state.connection_service
        if status == 429:
            service.rest_connection(only.id, for_s=20, rate_limited=True)
        else:
            service.rest_model(only.id, FIRST)
        found = await world.client.post("/v1/chat/completions", json=chat_body(asked))
        assert found.status_code == answer, found.text
        assert not world.upstream.requests
