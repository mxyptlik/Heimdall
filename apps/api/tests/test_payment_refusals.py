"""A provider's "no money" refusal is never reported as the caller's bad request."""

import json
import uuid
from pathlib import Path
from typing import Any, cast

import httpx
import pytest

from heimdall_api.adapters import adapter_for, route_for
from heimdall_api.calls import Call, Calls, Plan
from heimdall_api.formats.chat import Chat
from heimdall_api.ledger import Hold, Ledger
from heimdall_api.provider import OpenRouter, ProviderRefused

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
from .test_workspace_cooldown import Recorded

__all__ = ["database_url"]
PROVIDERS = ["opencode-go", "opencode-zen", "vercel", "google-ai-studio"]
SAID = "Insufficient balance. Manage your billing here."
MODEL_ID = "maker/first"


def error(**fields: Any) -> bytes:
    return json.dumps({"type": "error", "error": fields}).encode()


PAYMENT = [
    (402, error(message=SAID)),
    (402, error(type="CreditsError", message=SAID)),
    (402, json.dumps({"error": SAID}).encode()),
    (402, json.dumps({"message": SAID}).encode()),
    (402, b"no money"),
    (402, b""),
    (400, error(type="CreditsError", message=SAID)),
    (400, error(code="insufficient_credits", message=SAID)),
    (401, error(type="CreditsError", message=SAID)),
    (403, error(type="insufficient_funds", message=SAID)),
]
# The provider's text may echo the caller's words, so it never decides.
BAD_REQUESTS = [
    error(type="invalid_request_error", message="insufficient_credits CreditsError"),
    error(message=SAID),
    json.dumps({"error": "insufficient_credits"}).encode(),
]


async def refusal(provider: str, status: int, content: bytes, stream: bool) -> ProviderRefused:
    transport = httpx.MockTransport(lambda _: httpx.Response(status, content=content))
    async with httpx.AsyncClient(transport=transport) as client:
        adapter = adapter_for(client, route_for(provider, "sk-test-key-0001"), 5.0)
        with pytest.raises(ProviderRefused) as caught:
            await adapter.open(Chat(), b"{}", stream=stream)
    return caught.value


@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize("status, content", PAYMENT)
@pytest.mark.parametrize("provider", PROVIDERS)
async def test_every_payment_error_is_a_402_without_a_reason(
    provider: str, status: int, content: bytes, stream: bool
) -> None:
    exc = await refusal(provider, status, content, stream)
    assert (exc.status, exc.reason) == (402, None)


@pytest.mark.parametrize("content", BAD_REQUESTS)
@pytest.mark.parametrize("provider", PROVIDERS)
async def test_a_bad_request_is_not_relabelled_by_its_text(provider: str, content: bytes) -> None:
    exc = await refusal(provider, 400, content, False)
    assert exc.status == 400
    if provider != "google-ai-studio" or b'"message"' in content:
        assert exc.reason


@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize(
    "status, content, answer, code",
    [
        (402, error(message=SAID), 502, "PROVIDER_REFUSED"),
        (401, error(type="CreditsError", message=SAID), 502, "PROVIDER_REFUSED"),
        (400, error(code="insufficient_credits", message=SAID), 502, "PROVIDER_REFUSED"),
        (400, BAD_REQUESTS[0], 400, "PROVIDER_REJECTED"),
    ],
)
@pytest.mark.parametrize("provider", ["opencode-go", "opencode-zen"])
@pytest.mark.parametrize("other", [False, True])
async def test_the_caller_and_failover_see_a_payment_error_as_402(
    other: bool,
    provider: str,
    status: int,
    content: bytes,
    answer: int,
    code: str,
    stream: bool,
    database_url: str,
    tmp_path: Path,
) -> None:
    catalog = custom_catalog(make_card(MODEL_ID, provider="maker", input_price=1, output_price=2))
    async with running_app(database_url, tmp_path, pool_file=False, catalog=catalog) as world:
        await world.connect(
            provider,
            "sk-opencode-e2e-secret-0005",
            label="OpenCode",
            offers=[e2e_offer(provider, model=MODEL_ID, maker="maker")],
        )
        if other:
            await world.connect(
                "openai",
                KEYS["openai"],
                label="OpenAI",
                offers=[e2e_offer("openai", model=MODEL_ID, maker="maker", usd_out="1000")],
            )

        def respond(request: httpx.Request) -> httpx.Response:
            if request.url.path.startswith("/opencode"):
                return httpx.Response(status, content=content)
            if stream:
                return httpx.Response(429, json={"error": {"message": "busy"}})
            return httpx.Response(200, json=reply_for(request.url.path))

        world.upstream.respond = respond
        found = await world.client.post(
            "/v1/chat/completions", json={**chat_body(MODEL_ID), "stream": stream}
        )
        paths = [r.url.path for r in world.upstream.requests]
        assert paths[0].startswith("/opencode"), paths
        if other:  # Any refusal moves on to another connection, a bad request too.
            assert len(paths) == 2, found.text
            expected = (429, "PROVIDER_BUSY") if stream else (200, None)
        else:
            assert len(paths) == 1, found.text
            expected = (answer, code)
        said = found.json().get("error", {}).get("code")
        assert (found.status_code, said) == expected, found.text


@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize(
    "status, content",
    [(402, error(message=SAID)), (401, error(type="CreditsError", message=SAID))],
)
@pytest.mark.parametrize("broke", [1, 3])
async def test_a_payment_error_still_reaches_a_backup_model(
    broke: int, status: int, content: bytes, stream: bool, database_url: str, tmp_path: Path
) -> None:
    mine = [f"maker/zen-{n}" for n in range(broke)]
    cards = [make_card(m, provider="maker", input_price=1, output_price=2) for m in mine]
    cards.append(make_card("maker/other", provider="maker", input_price=1, output_price=9))
    catalog = custom_catalog(*cards)
    async with running_app(database_url, tmp_path, pool_file=False, catalog=catalog) as world:
        await world.connect(
            "opencode-zen",
            "sk-opencode-e2e-secret-0005",
            label="Zen",
            offers=[e2e_offer("opencode-zen", model=m, maker="maker") for m in mine],
        )
        await world.connect(
            "openai",
            KEYS["openai"],
            label="OpenAI",
            offers=[e2e_offer("openai", model="maker/other", maker="maker", usd_out="9")],
        )

        def respond(request: httpx.Request) -> httpx.Response:
            if request.url.path.startswith("/opencode"):
                return httpx.Response(status, content=content)
            if stream:
                return httpx.Response(429, json={"error": {"message": "busy"}})
            return httpx.Response(200, json=reply_for(request.url.path))

        world.upstream.respond = respond
        found = await world.client.post(
            "/v1/chat/completions", json={**chat_body("auto"), "stream": stream}
        )
        paths = [r.url.path for r in world.upstream.requests]
        assert paths[0].startswith("/opencode"), paths
        assert paths[-1].startswith("/openai"), (paths, found.text)
        assert found.status_code == (429 if stream else 200), found.text


async def test_the_shared_keys_402_rests_nothing_and_tries_no_backup() -> None:
    router = Recorded()
    calls = Calls(cast(Ledger, None), cast(OpenRouter, None), router, 5.0, spawn)
    plan = Plan(MODEL_ID, None, b"{}", 1, {}, None)
    call = Call(Chat(), Hold(uuid.uuid4(), uuid.uuid4()), plan, (), False, workspace="ws")
    assert await calls._fall_back(call, ProviderRefused(402)) is None
    assert router.rested == []
