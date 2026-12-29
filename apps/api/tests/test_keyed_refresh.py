"""Keyed provider refresh: provider headers, missing keys, logging and redirect safety."""

import asyncio
import json
import logging
from collections.abc import AsyncIterator, Callable, Mapping, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest

from heimdall_api import db
from heimdall_api.app import create_app
from heimdall_api.config import load_settings
from heimdall_api.offer_store import OfferStore, RefreshResult
from heimdall_api.refresh import FetchError, Refresher, download_pages
from heimdall_api.sources import BY_CONNECTION, anthropic

from .conftest import POOL, new_database

OPENAI_KEY = "sk-openai-test-key-0001"
ANTHROPIC_KEY = "sk-ant-test-key-0002"
GOOGLE_KEY = "sk-google-test-key-0003"
ALL_KEYS = {
    "openai": OPENAI_KEY,
    "anthropic": ANTHROPIC_KEY,
    "google-ai-studio": GOOGLE_KEY,
}

OPENAI_REPLY: dict[str, Any] = {
    "object": "list",
    "data": [
        {
            "id": "gpt-6.2-sol",
            "object": "model",
            "created": 1686935002,
            "owned_by": "openai",
            "shutdown_date": None,
        }
    ],
}
ANTHROPIC_REPLY: dict[str, Any] = {
    "data": [
        {
            "id": "claude-opus-5-5",
            "type": "model",
            "display_name": "Claude Opus 5.5",
            "created_at": "2026-09-21T00:00:00Z",
        }
    ]
}
GOOGLE_REPLY: dict[str, Any] = {
    "models": [
        {
            "name": "models/gemini-3.6-flash",
            "displayName": "Gemini 3.6 Flash",
            "inputTokenLimit": 1048576,
            "outputTokenLimit": 65536,
            "supportedGenerationMethods": ["generateContent"],
        }
    ]
}
OPENROUTER_REPLY: dict[str, Any] = {
    "data": [
        {
            "id": "vendor/one",
            "name": "One",
            "pricing": {"prompt": "0.0000015", "completion": "0.000003"},
        }
    ]
}
REPLIES: dict[str, dict[str, Any]] = {
    "openai": OPENAI_REPLY,
    "anthropic": ANTHROPIC_REPLY,
    "google-ai-studio": GOOGLE_REPLY,
    "openrouter": OPENROUTER_REPLY,
}


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 12, 25, 9, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now


def unexpected(request: httpx.Request) -> httpx.Response:
    raise AssertionError(f"unexpected request to {request.url}")


async def read(
    pool: db.Database,
    connection: str,
    handler: Callable[[httpx.Request], httpx.Response],
    *,
    keys: Mapping[str, str] | None = None,
) -> tuple[RefreshResult, list[httpx.Request]]:
    asked: list[httpx.Request] = []

    def record(request: httpx.Request) -> httpx.Response:
        asked.append(request)
        return handler(request)

    transport = httpx.MockTransport(record)
    async with httpx.AsyncClient(transport=transport) as client:
        refresher = Refresher(
            pool,
            [BY_CONNECTION[connection]],
            client,
            clock=Clock(),
            random_fraction=lambda: 0.5,
            keys=keys,
        )
        result = await refresher.refresh(connection)
    return result, asked


@pytest.fixture(scope="module")
async def pool() -> AsyncIterator[db.Database]:
    async with new_database() as found:
        pool = await db.connect(found.url)
        await db.migrate(pool)
        yield pool
        await pool.close()


@pytest.fixture(autouse=True)
async def clean(pool: db.Database) -> None:
    await pool.execute(
        "TRUNCATE core.offer_changes, core.offers, core.offer_readings RESTART IDENTITY"
    )


# --- Provider headers --------------------------------------------------------------------


@pytest.mark.parametrize("connection", ["openai", "anthropic", "google-ai-studio"])
async def test_keyed_sources_send_their_providers_headers(
    pool: db.Database, connection: str
) -> None:
    key = ALL_KEYS[connection]
    result, asked = await read(
        pool,
        connection,
        lambda request: httpx.Response(200, json=REPLIES[connection]),
        keys={connection: key},
    )
    assert result.ok and result.offers == 1, result.error
    assert len(asked) == 1
    request = asked[0]
    assert str(request.url.copy_with(query=None)) == BY_CONNECTION[connection].url
    if connection == "openai":
        assert request.headers["authorization"] == f"Bearer {key}"
        assert "x-api-key" not in request.headers
        assert "x-goog-api-key" not in request.headers
    elif connection == "anthropic":
        assert request.headers["x-api-key"] == key
        assert request.headers["anthropic-version"] == "2023-06-01"
        assert "authorization" not in request.headers
    else:
        assert request.headers["x-goog-api-key"] == key
        assert "authorization" not in request.headers
        assert "x-api-key" not in request.headers


async def test_public_sources_send_no_auth_header(pool: db.Database) -> None:
    result, asked = await read(
        pool,
        "openrouter",
        lambda request: httpx.Response(200, json=OPENROUTER_REPLY),
        keys=ALL_KEYS,
    )
    assert result.ok and result.offers == 1, result.error
    assert len(asked) == 1
    headers = asked[0].headers
    assert "authorization" not in headers
    assert "x-api-key" not in headers
    assert "anthropic-version" not in headers
    assert "x-goog-api-key" not in headers


# --- OpenAI through the real source ------------------------------------------------------


async def test_the_real_openai_source_round_trips_through_the_refresher(
    pool: db.Database, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    result, asked = await read(
        pool,
        "openai",
        lambda request: httpx.Response(200, json=OPENAI_REPLY),
        keys={"openai": OPENAI_KEY},
    )
    assert result.ok, result.error
    assert (result.offers, result.new, result.changed, result.gone, result.back) == (
        1,
        0,
        0,
        0,
        0,
    )
    assert len(asked) == 1
    assert str(asked[0].url) == "https://api.openai.com/v1/models"
    assert asked[0].headers["authorization"] == f"Bearer {OPENAI_KEY}"
    offers = await OfferStore(pool).present("openai")
    assert [(offer.connection, offer.id, offer.name, offer.kind) for offer in offers] == [
        ("openai", "gpt-6.2-sol", "gpt-6.2-sol", "chat")
    ]
    offer = offers[0]
    assert (offer.maker, offer.released, offer.retires, offer.paid_by) == (
        "openai",
        "2023-06-16",
        None,
        "use",
    )
    assert [(door.format, door.base_url) for door in offer.doors] == [
        ("chat_completions", "https://api.openai.com/v1"),
        ("responses", "https://api.openai.com/v1"),
    ]
    assert OPENAI_KEY not in caplog.text


# --- Missing keys and logging ------------------------------------------------------------


@pytest.mark.parametrize(
    ("connection", "keys"),
    [
        ("openai", None),
        ("openai", {"anthropic": ANTHROPIC_KEY, "google-ai-studio": GOOGLE_KEY}),
        ("anthropic", {"openai": OPENAI_KEY, "google-ai-studio": GOOGLE_KEY}),
        (
            "google-ai-studio",
            {"openai": OPENAI_KEY, "anthropic": ANTHROPIC_KEY, "google-ai-studio": ""},
        ),
    ],
)
async def test_a_missing_key_is_a_failed_reading_without_a_crash(
    pool: db.Database,
    connection: str,
    keys: Mapping[str, str] | None,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    result, asked = await read(pool, connection, unexpected, keys=keys)
    assert not result.ok
    assert result.error == f"The {connection} list needs an API key."
    assert result.offers == 0
    assert asked == []
    state = await OfferStore(pool).state(connection)
    assert state is not None
    assert state.failures == 1
    assert state.last_error == result.error
    assert state.offer_count == 0
    assert f"reading {connection} failed" in caplog.text
    for secret in (OPENAI_KEY, ANTHROPIC_KEY, GOOGLE_KEY):
        assert secret not in caplog.text


async def test_keys_are_never_logged_on_success_failure_or_redirect(
    pool: db.Database, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    successes, asked_success = await read(
        pool,
        "openai",
        lambda request: httpx.Response(200, json=OPENAI_REPLY),
        keys={"openai": OPENAI_KEY},
    )
    assert successes.ok, successes.error
    refusals, asked_failure = await read(
        pool,
        "anthropic",
        lambda request: httpx.Response(500, text="down"),
        keys={"anthropic": ANTHROPIC_KEY},
    )
    assert not refusals.ok
    assert refusals.error == "The provider answered with status 500."
    redirects, asked_redirect = await read(
        pool,
        "google-ai-studio",
        lambda request: httpx.Response(302, headers={"location": "https://evil.example/v1/models"}),
        keys={"google-ai-studio": GOOGLE_KEY},
    )
    assert not redirects.ok
    assert redirects.error == "The provider redirected to another host, which is refused."
    assert len(asked_success) == len(asked_failure) == len(asked_redirect) == 1
    assert asked_success[0].headers["authorization"] == f"Bearer {OPENAI_KEY}"
    assert asked_failure[0].headers["x-api-key"] == ANTHROPIC_KEY
    assert asked_redirect[0].headers["x-goog-api-key"] == GOOGLE_KEY
    for secret in (OPENAI_KEY, ANTHROPIC_KEY, GOOGLE_KEY):
        assert secret not in caplog.text
        assert secret not in (successes.error or "")
        assert secret not in (refusals.error or "")
        assert secret not in (redirects.error or "")


# --- Redirects ---------------------------------------------------------------------------


async def test_a_keyed_redirect_to_another_host_never_sends_the_key_there(
    pool: db.Database, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    result, asked = await read(
        pool,
        "openai",
        lambda request: httpx.Response(
            302, headers={"location": "https://other.example/v1/models"}
        ),
        keys={"openai": OPENAI_KEY},
    )
    assert not result.ok
    assert result.error == "The provider redirected to another host, which is refused."
    assert [str(request.url) for request in asked] == ["https://api.openai.com/v1/models"]
    assert asked[0].headers["authorization"] == f"Bearer {OPENAI_KEY}"
    assert OPENAI_KEY not in caplog.text
    assert OPENAI_KEY not in (result.error or "")
    assert await OfferStore(pool).present("openai") == []


async def test_a_keyed_redirect_on_the_same_host_keeps_the_header(pool: db.Database) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url) == "https://api.openai.com/v1/models":
            return httpx.Response(301, headers={"location": "/v2/models"})
        return httpx.Response(200, json=OPENAI_REPLY)

    result, asked = await read(pool, "openai", handler, keys={"openai": OPENAI_KEY})
    assert result.ok and result.offers == 1, result.error
    assert [str(request.url) for request in asked] == [
        "https://api.openai.com/v1/models",
        "https://api.openai.com/v2/models",
    ]
    assert [request.headers["authorization"] for request in asked] == [
        f"Bearer {OPENAI_KEY}",
        f"Bearer {OPENAI_KEY}",
    ]


async def test_a_keyed_redirect_with_a_username_or_password_is_refused(
    pool: db.Database, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    result, asked = await read(
        pool,
        "openai",
        lambda request: httpx.Response(
            302, headers={"location": "https://user:pass@api.openai.com/v1/models"}
        ),
        keys={"openai": OPENAI_KEY},
    )
    assert not result.ok
    assert result.error == "The address must not contain a username or password."
    assert [str(request.url) for request in asked] == ["https://api.openai.com/v1/models"]
    assert asked[0].headers["authorization"] == f"Bearer {OPENAI_KEY}"
    assert OPENAI_KEY not in caplog.text
    assert OPENAI_KEY not in (result.error or "")
    assert await OfferStore(pool).present("openai") == []


async def test_a_keyed_redirect_to_plain_http_is_refused(
    pool: db.Database, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    result, asked = await read(
        pool,
        "anthropic",
        lambda request: httpx.Response(
            302, headers={"location": "http://api.anthropic.com/v1/models"}
        ),
        keys={"anthropic": ANTHROPIC_KEY},
    )
    assert not result.ok
    assert result.error == "The provider redirected to an address that is not https."
    assert [str(request.url) for request in asked] == [
        "https://api.anthropic.com/v1/models?limit=1000"
    ]
    assert ANTHROPIC_KEY not in caplog.text


# --- App source gating -------------------------------------------------------------------


def app_env(database_url: str, pool_file: Path, **extra: str) -> dict[str, str]:
    return {
        "HEIMDALL_DATABASE_URL": database_url,
        "HEIMDALL_API_KEY": "k" * 32,
        "OPENROUTER_API_KEY": "stand-in",
        "HEIMDALL_WORKSPACE_ID": "ws-gating",
        "HEIMDALL_CAP_USD": "1",
        "HEIMDALL_POOL_FILE": str(pool_file),
        "HEIMDALL_OFFER_INTERVAL_S": "0",
        **extra,
    }


async def test_app_only_refreshes_keyed_sources_whose_keys_are_configured(
    tmp_path: Path,
) -> None:
    pool_file = tmp_path / "pool.json"
    pool_file.write_text(json.dumps(POOL))
    public = {"openrouter", "opencode-go", "opencode-zen", "vercel"}
    async with new_database() as database:
        without = create_app(load_settings(app_env(database.url, pool_file)))
        async with without.router.lifespan_context(without):
            refresher = without.state.refresher
            assert set(refresher._sources) == public
            assert refresher._keys == {}

        with_keys = create_app(
            load_settings(
                app_env(
                    database.url,
                    pool_file,
                    OPENAI_API_KEY="openai-secret",
                    ANTHROPIC_API_KEY="anthropic-secret",
                    GEMINI_API_KEY="gemini-secret",
                )
            )
        )
        async with with_keys.router.lifespan_context(with_keys):
            refresher = with_keys.state.refresher
            assert set(refresher._sources) == public | {
                "openai",
                "anthropic",
                "google-ai-studio",
            }
            assert refresher._keys == {
                "openai": "openai-secret",
                "anthropic": "anthropic-secret",
                "google-ai-studio": "gemini-secret",
            }


# --- Lists that come in pages ------------------------------------------------------------

PAGED = ["anthropic", "google-ai-studio"]
ENTRIES = {"anthropic": "data", "google-ai-studio": "models"}
CURSOR_PARAM = {"anthropic": "after_id", "google-ai-studio": "pageToken"}
SIZE_PARAM = {"anthropic": "limit", "google-ai-studio": "pageSize"}


def page_of(connection: str, ids: list[str], cursor: str | None, pad: int = 0) -> dict[str, Any]:
    if connection == "anthropic":
        entries = [{"id": i, "type": "model", "display_name": i} for i in ids]
        page: dict[str, Any] = {"data": entries, "has_more": cursor is not None}
        if cursor is not None:
            page["last_id"] = cursor
    else:
        page = {"models": [{"name": f"models/{i}"} for i in ids]}
        if cursor is not None:
            page["nextPageToken"] = cursor
    if pad:
        page[ENTRIES[connection]][0]["description" if connection != "anthropic" else "type"] = (
            "x" * pad
        )
    return page


async def read_pages(
    pool: db.Database, connection: str, pages: Sequence[dict[str, Any] | httpx.Response]
) -> tuple[RefreshResult, list[httpx.Request]]:
    """One good single-page reading, then a reading that is answered with `pages`."""
    replies = [page_of(connection, ["old"], None), *pages]
    asked: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        asked.append(request)
        reply = replies.pop(0)
        return reply if isinstance(reply, httpx.Response) else httpx.Response(200, json=reply)

    clock = Clock()
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        refresher = Refresher(pool, [BY_CONNECTION[connection]], client, clock=clock, keys=ALL_KEYS)
        assert (await refresher.refresh(connection)).ok
        clock.now += timedelta(hours=1)
        result = await refresher.refresh(connection)
    return result, asked[1:]


async def stored(pool: db.Database, connection: str) -> set[str]:
    return {offer.id for offer in await OfferStore(pool).present(connection)}


@pytest.mark.parametrize("connection", PAGED)
async def test_every_page_of_a_list_is_read(
    pool: db.Database, connection: str, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    cursor = "next &key=1"
    result, asked = await read_pages(
        pool,
        connection,
        [page_of(connection, ["old", "a"], cursor), page_of(connection, ["b"], None)],
    )
    assert result.ok and result.offers == 3, result.error
    assert await stored(pool, connection) == {"old", "a", "b"}
    first, second = (dict(request.url.params) for request in asked)
    assert first == {SIZE_PARAM[connection]: "1000"}
    assert second == {SIZE_PARAM[connection]: "1000", CURSOR_PARAM[connection]: cursor}
    if connection == "google-ai-studio":
        for request in asked:
            assert request.headers["x-goog-api-key"] == GOOGLE_KEY
            assert "authorization" not in request.headers
    assert all(ALL_KEYS[connection] not in str(request.url) for request in asked)
    assert ALL_KEYS[connection] not in caplog.text


def bad_pages(connection: str) -> dict[str, tuple[list[Any], str]]:
    def more(ids: list[str], cursor: str, pad: int = 0) -> dict[str, Any]:
        return page_of(connection, ids, cursor, pad)

    many = [f"m{n}" for n in range(1001)]
    return {
        "status": ([more(["a"], "c1"), httpx.Response(500)], "status 500"),
        "json": ([more(["a"], "c1"), httpx.Response(200, content=b"{")], "not valid JSON"),
        "shape": ([more(["a"], "c1"), {"error": "no"}], "later page"),
        "repeat": ([more(["a"], "c1"), more(["b"], "c2"), more(["c"], "c1")], "repeated"),
        "pages": ([more([f"a{n}"], f"c{n}") for n in range(10)], "more than 10 pages"),
        "entries": ([more(many[:1000], "c1"), more(many, "c2")], "more than 2000 entries"),
        "bytes": (
            [more(["a"], "c1", 2_200_000), more(["b"], "c2", 2_200_000)],
            "larger than 4 MB",
        ),
    }


@pytest.mark.parametrize("connection", PAGED)
@pytest.mark.parametrize("case", sorted(bad_pages("anthropic")))
async def test_a_bad_later_page_keeps_the_last_good_offers(
    pool: db.Database, connection: str, case: str
) -> None:
    pages, expected = bad_pages(connection)[case]
    result, asked = await read_pages(pool, connection, pages)
    assert not result.ok and expected in (result.error or ""), result.error
    assert len(asked) == len(pages)
    assert await stored(pool, connection) == {"old"}
    state = await OfferStore(pool).state(connection)
    assert state is not None and state.last_error == result.error and state.failures == 1


async def test_ten_pages_are_allowed(pool: db.Database) -> None:
    pages = [page_of("anthropic", [f"a{n}"], f"c{n}" if n < 9 else None) for n in range(10)]
    result, _ = await read_pages(pool, "anthropic", pages)
    assert result.ok and result.offers == 10, result.error


async def test_more_pages_without_a_cursor_is_a_failed_reading(pool: db.Database) -> None:
    page = {**page_of("anthropic", ["a"], None), "has_more": True}
    result, _ = await read_pages(pool, "anthropic", [page])
    assert not result.ok and "more pages" in (result.error or "")
    assert await stored(pool, "anthropic") == {"old"}


async def test_the_time_limit_covers_all_pages_together() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(0.15)
        number = int(request.url.params.get("after_id", "0"))
        return httpx.Response(200, json=page_of("anthropic", ["a"], str(number + 1)))

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(FetchError, match="longer than 0.4 seconds"):
            await download_pages(
                client, BY_CONNECTION["anthropic"].url, anthropic.PAGING, timeout_s=0.4
            )
