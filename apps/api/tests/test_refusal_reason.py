"""A provider's refusal reaches the caller and the log with its reason, and nothing private."""

import json
import time
import uuid
from types import SimpleNamespace
from typing import Any, cast

import pytest

from heimdall_api.calls import Plan, _provider_error
from heimdall_api.errors import ApiError
from heimdall_api.provider import ProviderRefused
from heimdall_api.refusal import said_by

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


def heard(message: str, payload: object = None, key: str = "") -> str | None:
    body = json.dumps({"error": {"message": message}}).encode()
    sent = SimpleNamespace(
        payload=json.dumps(payload or {"model": "maker/m-1"}).encode(),
        route=SimpleNamespace(api_key=key),
    )
    return said_by(ProviderRefused(400, body=body), sent)


def chat(text: str, **more: object) -> dict[str, object]:
    return {"model": "m-1", "messages": [{"role": "user", "content": text}], **more}


@pytest.mark.parametrize(
    "message",
    [
        "Add a card at https://vercel.com/d?to=%2F%5Bteam%5D first",
        "see vercel.com/acme/settings",
        "see mycompany-prod.openai.azure.com for tenant contoso",
        "Project my-acme-prod-417 has been suspended",
        "project_number:12345678",
        "account id 4821-9930-1177",
        "account 438092114455",
        "key sk%2Dproj%2DAbC123dEf456%2DgHi789jKl012 bad",
        "key c2stcHJvai1B/YkMxMjNk+RWY0NTZn/SGk3ODlq+S2wwMTI= bad",
        "key sk-ab***********wxyz",
        "mail john.doe%40acme.com",
        "mail john.doe (at) acme.com",
        "consumer 'api_key:AIzaSyA-1234'",
        "token eyJhbGciOiJI.eyJzdWIiOiIx.SflKxwRJSMeK",
        "secret abcdefgh-ijklmnop-qrstuvwx",
        "org-abcdefghij team_abcdefgh",
        "id 123e4567-e89b-12d3-a456-426614174000",
        "Zx81kQpL0aVb37NmTr55",
        "too long " * 100,
    ],
)
def test_anything_like_an_identifier_drops_the_whole_reason(message: str) -> None:
    assert heard(message) is None


LONG = "Patient Jane Roe has HIV and lives at Elm Road\nDiagnosis confirmed yesterday"
SECRET = "the secret merger with Initech closes friday"


@pytest.mark.parametrize(
    "message, payload",
    [
        ("Rejected input: my pin is 4931 ok", chat("my pin is 4931")),
        ("Bad value 731", chat("room 731")),
        ("Bad: " + " ".join(LONG.split()), chat(LONG.replace(" ", "\n"))),
        ("Bad: Zo\\u00eb M\\u00fcller n\\u00e9e", chat("Zoë\nMüller\nnée")),
        (f"invalid: {SECRET}", {"contents": [{"parts": [{"text": SECRET}]}]}),
        (f"invalid: {SECRET.upper()}", chat("x", response_format={"description": SECRET})),
        ("Rejected: hunter2", chat("hunter2")),
        (f"Bad input: {PROMPT}", chat(PROMPT)),
    ],
)
def test_the_request_is_never_echoed(message: str, payload: object) -> None:
    assert heard(message, payload) is None


def test_part_of_the_key_drops_the_reason() -> None:
    assert heard("bad key abcdefghij", key="abcdefghijklmnop") is None


@pytest.mark.parametrize(
    "message",
    [
        "The key was revoked.",
        "API key not valid. Please pass a valid API key.",
        "This model models/m-1 is no longer available to new users.",
        "Insufficient balance for this request.",
    ],
)
def test_plain_reasons_are_repeated(message: str) -> None:
    assert heard(message, chat("Say hello")) == message


def test_it_is_cheap_on_large_and_hostile_text() -> None:
    huge = chat("a" * 20_000_000)
    body = b'{"error":{"message":"x"},"p":[' + b"{}," * 3_000_000 + b"1]}"
    sent = SimpleNamespace(payload=json.dumps(huge).encode(), route=None)
    near = chat(("a" * 23 + "b ") * 10_000)
    started = time.process_time()
    for message in ("a." * 1000, "abcdefgh " * 60, "'aaaa" * 100):
        said_by(said(message), sent)
        heard(message, near)
    said_by(ProviderRefused(400, body=body), sent)
    assert time.process_time() - started < 1.0


@pytest.mark.parametrize("status", [400, 401, 402, 403, 404, 429, 503])
def test_no_provider_text_reaches_a_caller_of_the_servers_own_key(status: int) -> None:
    error = _provider_error(said("Limit reached, used most", status), plan(None))
    assert "Limit reached" not in error.message and "provider said" not in error.message


@pytest.mark.parametrize("status", [402, 403])
def test_payment_needed_reads_well_without_the_link(status: int) -> None:
    exc = said("Add a payment method at https://vercel.com/acme/billing", status)
    error = _provider_error(exc, plan())
    assert "payment method or more credit" in error.message and "acme" not in error.message


@pytest.mark.parametrize("provider", ["google-ai-studio", "openai", "anthropic", "openrouter"])
async def test_every_adapter_keeps_the_reason_of_a_refused_key(provider: str) -> None:
    exc = await refusal(provider, 401, {"error": {"message": "The key was revoked."}})
    error = _provider_error(exc, plan(provider))
    assert "refused the key" in error.message and "The key was revoked." in error.message


async def test_googles_bad_key_is_named() -> None:
    wrong = [{"error": {"code": 400, "message": "API key not valid. Please pass a valid API key."}}]
    error = _provider_error(await refusal("google-ai-studio", 400, wrong), plan("google-ai-studio"))
    assert "refused the key" in error.message


async def test_a_listed_but_refused_model_is_explained() -> None:
    exc = await refusal("google-ai-studio", 404, GOOGLE)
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
    error = _provider_error(exc, sent)
    assert "not available to the key" in error.message
    assert "no longer available to new users" in error.message


@pytest.mark.parametrize("status", [402, 429, 503])
def test_money_and_passing_trouble_are_not_a_missing_model(status: int) -> None:
    exc = said("Model m-1 is not available", status, code="model_not_found")
    assert "not available to the key" not in _provider_error(exc, plan()).message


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
