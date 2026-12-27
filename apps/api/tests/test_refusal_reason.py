"""A provider's refusal reaches the caller and the log with its reason, and nothing private."""

import json
import logging
import uuid
from typing import Any, cast

import pytest

from heimdall_api.calls import Plan, _refused
from heimdall_api.errors import ApiError
from heimdall_api.provider import ProviderRefused
from heimdall_api.refusal import MOST_REASON, said_by

from .test_connection_serving import (
    MODEL,
    FakeConnectionStore,
    FakeOfferStore,
    FakePlanStore,
    asking,
    cid,
    connection,
    make_service,
    offer,
)
from .test_model_unavailable import GOOGLE, refusal

PROMPT = "Please summarise the confidential merger between Alpha and Omega today."


def plan(provider: str | None = "vercel", model: str = "maker/m-1") -> Plan:
    body = json.dumps({"model": "m-1", "messages": [{"role": "user", "content": PROMPT}]}).encode()
    connection = None if provider is None else uuid.uuid4()
    return Plan(
        model, None, body, 1, {}, None, connection_id=connection, connection_provider=provider
    )


def said(message: str, status: int = 403, **fields: Any) -> ProviderRefused:
    body = json.dumps({"error": {"message": message, **fields}}).encode()
    return ProviderRefused(status, body=body)


@pytest.mark.parametrize(
    "private",
    [
        "https://vercel.com/d?to=%2F%5Bteam%5D%2F%7E%2Fai&modal=add-credit-card",
        "vercel.com/acme-team/settings/billing",
        "www.example.com/account",
        "owner.name@example.co.uk",
        "sk-proj-AbCd1234efgh",
        "sk-ab***********wxyz",
        "AIzaSyD4example0123456789abcdefg",
        "org-9fKq2LmN7pQr",
        "team_8HsJ2kLm9",
        "123e4567-e89b-12d3-a456-426614174000",
        "438092114455",
        "Zx81kQpL0aVb37NmTr55",
    ],
)
def test_private_parts_are_removed(private: str) -> None:
    error = _refused(said(f"Add a payment method at {private} first."), plan())
    assert private not in error.message
    assert "payment method" in error.message and "first" in error.message


def test_model_names_survive() -> None:
    message = "claude-3-5-sonnet-20241022 and maker/m-1 and gemini-2.5-flash-lite need a plan"
    assert message in (said_by(said(message), plan()) or "")


def test_the_prompt_is_never_echoed() -> None:
    for message in (f"Bad input: {PROMPT}", "Invalid value: 'Alpha and Omega'"):
        found = said_by(said(message, 400), plan()) or ""
        assert "Alpha" not in found and "merger" not in found


def test_the_reason_is_bounded() -> None:
    assert len(said_by(said("too long " * 5000), plan()) or "") <= MOST_REASON + 1


@pytest.mark.parametrize("provider", ["google-ai-studio", "openai", "anthropic", "openrouter"])
async def test_every_adapter_keeps_the_reason_of_a_refused_key(provider: str) -> None:
    exc = await refusal(provider, 401, {"error": {"message": "The key was revoked."}})
    error = _refused(exc, plan(provider))
    assert "refused the key" in error.message and "The key was revoked." in error.message


async def test_googles_bad_key_is_named() -> None:
    wrong = [{"error": {"code": 400, "message": "API key not valid. Please pass a valid API key."}}]
    error = _refused(await refusal("google-ai-studio", 400, wrong), plan("google-ai-studio"))
    assert "refused the key" in error.message


async def test_a_listed_but_refused_model_is_explained() -> None:
    exc = await refusal("google-ai-studio", 404, GOOGLE)
    error = _refused(exc, plan("google-ai-studio", "google/gemini-2.5-flash"))
    # the plan's payload names another model, so send the one Google refused
    sent = Plan(
        "google/gemini-2.5-flash",
        None,
        b'{"model":"gemini-2.5-flash"}',
        1,
        {},
        None,
        connection_id=uuid.uuid4(),
        connection_provider="google-ai-studio",
    )
    error = _refused(exc, sent)
    assert "not available to the key" in error.message
    assert "no longer available to new users" in error.message


@pytest.mark.parametrize("status", [402, 429, 503])
def test_money_and_passing_trouble_are_not_a_missing_model(status: int) -> None:
    exc = said("Model m-1 is not available", status, code="model_not_found")
    assert "not available to the key" not in _refused(exc, plan()).message


def test_the_servers_own_account_is_not_described_to_callers() -> None:
    error = _refused(said("Your balance is 0.13 USD", 402), plan(None))
    assert "balance" not in error.message


def test_a_key_is_removed_from_the_log(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING):
        found = said_by(said("key sk-live-0123456789abcdef refused"), plan())
    assert found and "0123456789abcdef" not in found


class RefusedList:
    """A workspace list reader that found the Google key refused."""

    async def ids(self, *_: Any) -> dict[uuid.UUID, Any]:
        return {}

    async def offers_named(self, *_: Any) -> tuple[Any, ...]:
        return ()

    async def entries(self, *_: Any) -> tuple[Any, ...]:
        return ()

    async def states(self, *_: Any) -> dict[uuid.UUID, dict[str, Any]]:
        return {cid(1): {"error": "key_refused"}}


async def test_no_offer_names_a_key_refused_when_the_list_was_read() -> None:
    service = make_service(
        FakeConnectionStore(
            [connection("google-ai-studio", id=cid(1)), connection("openai", id=cid(2))],
            {cid(1): "sk-test-key-0001", cid(2): "sk-test-key-0002"},
        ),
        FakeOfferStore({"openai": [offer("openai")]}),
        FakePlanStore(),
    )
    service._lists = cast(Any, RefusedList())
    with pytest.raises(ApiError) as refused:
        await service.resolve(
            "ws", model=MODEL, format_name="chat", ask=asking(), named_connection=cid(1)
        )
    assert "Google AI Studio refused the key" in refused.value.message
