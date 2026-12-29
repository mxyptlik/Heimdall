"""A provider's Retry-After is bounded, rests the model that long and reaches the caller."""

import asyncio
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest

from heimdall_api.calls import MOST_WAIT_S, retry_after_s
from heimdall_api.provider import ProviderRefused
from heimdall_api.routing import AUTO

from .test_integration_e2e import (
    chat_body,
    custom_catalog,
    database_url,
    running_app,
)
from .test_offer_catalog import make_card

__all__ = ["database_url"]
NOW = datetime(2026, 12, 26, 12, 0, 0, tzinfo=UTC)


@pytest.mark.parametrize(
    "said, wait",
    [
        ("7", 7),
        (" 120 ", 120),
        ("1.2", 2),
        ("0", None),
        ("-5", None),
        ("nan", None),
        ("inf", None),
        ("1e30", None),
        ("", None),
        ("soon", None),
        ("999999999999", MOST_WAIT_S),
        ("9" * 5000, None),
        ("Sat, 26 Dec 2026 12:01:30 GMT", 90),
        ("Sat, 26 Dec 2026 11:00:00 GMT", None),
        ("Fri, 01 Jan 2100 00:00:00 GMT", MOST_WAIT_S),
        ("Sat, 26 Dec 2026 12:01:30", None),
        ("Sat, 26 Dec 999999999999 12:01:30 GMT", None),
    ],
)
def test_retry_after_is_bounded_and_checked(said: str, wait: int | None) -> None:
    exc = ProviderRefused(429, headers={"Retry-After": said})
    assert retry_after_s(exc, NOW) == wait


@pytest.mark.parametrize("status", [None, 400, 401, 404, 500])
def test_retry_after_is_only_believed_when_the_refusal_means_later(status: int | None) -> None:
    assert retry_after_s(ProviderRefused(status, headers={"retry-after": "60"})) is None


@pytest.mark.parametrize(
    "status, said, ours, header",
    [
        (429, "120", 429, "120"),
        (503, "45", 502, "45"),
        (429, "86400", 429, str(MOST_WAIT_S)),
        (429, "-1", 429, None),
    ],
)
@pytest.mark.parametrize("stream", [False, True])
async def test_the_caller_is_told_and_the_model_rests_that_long(
    status: int,
    said: str,
    ours: int,
    header: str | None,
    stream: bool,
    database_url: str,
    tmp_path: Any,
) -> None:
    model = "maker/only"
    catalog = custom_catalog(make_card(model, provider="maker", input_price=1, output_price=2))
    async with running_app(database_url, tmp_path, pool_file=False, catalog=catalog) as world:
        world.upstream.respond = lambda _: httpx.Response(status, headers={"retry-after": said})
        live = world.app.state.answers._live
        before = live._clock()
        response = await asyncio.wait_for(
            world.client.post("/v1/chat/completions", json={**chat_body(AUTO), "stream": stream}),
            20,
        )
        assert response.status_code == ours, response.text
        assert response.headers.get("retry-after") == header
        longest = max(30, int(header or 0))
        assert before + longest <= live._resting[model] <= live._clock() + longest
