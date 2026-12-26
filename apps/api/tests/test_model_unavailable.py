"""One refused model leaves one connection; the connection and other workspaces go on."""

import json
import uuid
from datetime import timedelta
from typing import Any, cast

import httpx
import pytest

from heimdall_api.adapters import adapter_for, route_for
from heimdall_api.calls import Call, Calls, Plan
from heimdall_api.connection_service import MODEL_RETRY_S, ConnectionService
from heimdall_api.errors import ApiError
from heimdall_api.formats.chat import Chat
from heimdall_api.formats.messages import Messages
from heimdall_api.ledger import Hold, Ledger
from heimdall_api.model_unavailable import model_unavailable
from heimdall_api.provider import OpenRouter, ProviderRefused

from .test_connection_serving import (
    MODEL,
    NOW,
    FakeConnectionStore,
    FakeOfferStore,
    FakePlanStore,
    asking,
    cid,
    connection,
    make_service,
    offer,
    spawn,
)

RETIRED = (
    "This model models/gemini-2.5-flash is no longer available to new users. Please update"
    " your code to use a newer model."
)
GOOGLE = [{"error": {"code": 404, "message": RETIRED, "status": "NOT_FOUND"}}]


def body(value: object) -> bytes:
    return json.dumps(value).encode()


@pytest.mark.parametrize(
    "status, said",
    [
        (404, GOOGLE),
        (404, GOOGLE[0]),
        (404, {"error": {"message": "models/gemini-x-1 is not found for API version v1beta"}}),
        (404, {"error": {"code": "model_not_found", "message": "No access."}}),
        (403, {"error": {"code": "model_not_found", "message": "No access."}}),
        (404, {"error": {"message": "The model `gpt-9` does not exist or you do not have it."}}),
        (
            404,
            {"type": "error", "error": {"type": "not_found_error", "message": "model: claude-9"}},
        ),
        (404, {"error": {"code": 404, "message": "No endpoints found for maker/model-1."}}),
        (404, {"error": {"type": "model_not_found", "message": "Model 'a/b-1' not found"}}),
        (401, {"error": {"type": "ModelError", "message": "Model kimi-k9 is not supported"}}),
    ],
)
def test_a_clear_refusal_of_one_model_is_recognised(status: int, said: object) -> None:
    assert model_unavailable(status, body(said))


@pytest.mark.parametrize(
    "status, said",
    [
        (404, b"<html>404 Not Found</html>"),
        (404, b""),
        (404, body({"detail": "Not Found"})),
        (404, body({"error": {"code": 404, "message": "Requested entity was not found."}})),
        (
            404,
            body({"type": "error", "error": {"type": "not_found_error", "message": "Not found"}}),
        ),
        (401, body({"error": {"code": "invalid_api_key", "message": "Incorrect API key."}})),
        (403, body({"error": {"message": "Your account is suspended."}})),
        (404, body({"error": {"message": "No endpoints found that support tool use."}})),
        (400, body({"error": {"message": "Model m-1 is not supported with this format."}})),
        (429, body(GOOGLE)),
        (503, body(GOOGLE)),
    ],
)
def test_other_refusals_are_not_taken_as_a_missing_model(status: int, said: bytes) -> None:
    assert not model_unavailable(status, said)


class RecordingRouter:
    def __init__(self) -> None:
        self.rested: list[str] = []

    def rest(self, model: str, **_: Any) -> None:
        self.rested.append(model)


async def refusal(provider: str, status: int, said: object) -> ProviderRefused:
    """The refusal the provider's real adapter raises for this answer."""
    transport = httpx.MockTransport(lambda _: httpx.Response(status, content=body(said)))
    async with httpx.AsyncClient(transport=transport) as client:
        adapter = adapter_for(client, route_for(provider, "sk-test-key-0001"), 5.0)
        with pytest.raises(ProviderRefused) as refused:
            fmt = Messages() if provider == "anthropic" else Chat()
            await adapter.open(fmt, b'{"model":"m-1"}', stream=False)
    return refused.value


async def refuse(service: ConnectionService, exc: ProviderRefused) -> list[str]:
    router = RecordingRouter()
    calls = Calls(
        cast(Ledger, None), cast(OpenRouter, None), router, 5.0, spawn, connections=service
    )
    plan = Plan(MODEL, None, b"{}", 1, {}, None, connection_id=cid(1))
    call = Call(Chat(), Hold(uuid.uuid4(), uuid.uuid4()), plan, (), False)
    await calls._fall_back(call, exc)
    return router.rested


def one_google_and_openai() -> ConnectionService:
    return make_service(
        FakeConnectionStore(
            [
                connection("google-ai-studio", id=cid(1)),
                connection("google-ai-studio", id=cid(3), workspace="other"),
            ],
            {cid(1): "sk-test-key-0001", cid(3): "sk-test-key-0003"},
        ),
        FakeOfferStore({"google-ai-studio": [offer("google-ai-studio")]}),
        FakePlanStore(),
    )


async def resolve(service: ConnectionService, workspace: str = "ws") -> uuid.UUID:
    found = await service.resolve(workspace, model=MODEL, format_name="chat", ask=asking())
    assert found is not None
    return found.choice.connection_id


@pytest.mark.parametrize(
    "provider", ["google-ai-studio", "openai", "anthropic", "openrouter", "vercel"]
)
async def test_a_refused_model_leaves_only_itself_on_that_connection(provider: str) -> None:
    said = {"error": {"code": "model_not_found", "message": "Model m-1 not found"}}
    exc = await refusal(provider, 404, said)
    service = one_google_and_openai()
    assert await refuse(service, exc) == []
    assert service.resting_connections() == frozenset()
    with pytest.raises(ApiError) as refused:
        await resolve(service)
    assert "not available to the key" in refused.value.message
    assert await resolve(service, "other") == cid(3)


async def test_an_unclear_404_still_rests_the_connection() -> None:
    service = one_google_and_openai()
    exc = await refusal("google-ai-studio", 404, {"detail": "Not Found"})
    assert await refuse(service, exc) == [MODEL]
    assert service.resting_connections() == frozenset({cid(1)})


async def test_a_withdrawn_model_is_not_offered_until_it_is_tried_again() -> None:
    now = [NOW]
    service = one_google_and_openai()
    service._clock = lambda: now[0]
    await refuse(service, await refusal("google-ai-studio", 404, GOOGLE))

    async def listed(workspace: str = "ws") -> bool:
        catalog, *_ = await service.catalog_for(workspace, format_name="chat", ask=asking())
        return MODEL in catalog.models

    now[0] = NOW + timedelta(seconds=MODEL_RETRY_S - 1)
    assert not await listed()
    assert await listed("other")
    assert not await service.can_serve("ws", model=MODEL, format_name="chat", ask=asking())
    now[0] = NOW + timedelta(seconds=MODEL_RETRY_S + 1)
    assert await listed()
    assert await resolve(service) == cid(1)
