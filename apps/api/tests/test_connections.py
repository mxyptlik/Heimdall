"""Provider connections: encrypted storage, routes and settings, against real PostgreSQL."""

import asyncio
import logging
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

import httpx
import pytest
from cryptography.fernet import InvalidToken
from fastapi import FastAPI, Header, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from heimdall_api import db
from heimdall_api.access import Access, Limits, Person
from heimdall_api.config import ConfigError, load_settings
from heimdall_api.connection_routes import connection_routes
from heimdall_api.connection_service import MODEL_RETRY_S, ConnectionService
from heimdall_api.connections import (
    ConnectionStore,
    _cipher,
    auth_headers,
    provider_of,
    public_providers,
)
from heimdall_api.errors import ApiError, invalid

from .conftest import Database, new_database

Json = dict[str, Any]
SEED = "connection-secret-for-tests-only-0001"
OTHER_SEED = "another-connection-secret-for-tests-0002"
API_KEY = "sk-test-owner-secret-key-123456"
OTHER_KEY = "sk-other-workspace-secret-key-9999"
PROVIDER_ORDER = [
    "openrouter",
    "opencode-go",
    "opencode-zen",
    "openai",
    "anthropic",
    "google-ai-studio",
    "vercel",
]


def assert_no_secret(text: str, *secrets: str) -> None:
    for secret in secrets:
        assert secret not in text


@dataclass
class World:
    database: Database
    pool: db.Database
    access: Access
    store: ConnectionStore
    client: httpx.AsyncClient
    people: dict[str, Person]

    async def workspace(self) -> str:
        made = await self.access.create_workspace("Acme", "owner@a.example", Limits(1, 1, 1))
        for role in ("owner", "admin", "developer", "viewer"):
            await self.join(made, role)
        return made

    async def join(self, workspace: str, role: str) -> Person:
        name = f"{role}-{workspace}"
        account = await self.pool.fetchval(
            "INSERT INTO core.accounts (issuer, subject, email) VALUES ('test', $1, 'x')"
            " RETURNING id",
            name,
        )
        await self.pool.execute(
            "INSERT INTO core.members (workspace_id, account_id, role) VALUES ($1, $2, $3)",
            workspace,
            account,
            role,
        )
        person = Person(account, "x")
        self.people[name] = person
        return person

    def subject(self, workspace: str, who: str) -> str:
        return f"{who}-{workspace}"

    def headers(self, workspace: str, who: str = "owner") -> dict[str, str]:
        return {"who": self.subject(workspace, who)}

    def path(self, workspace: str) -> str:
        return f"/v1/workspaces/{workspace}/connections"

    async def get(self, workspace: str, who: str = "owner") -> httpx.Response:
        return await self.client.get(self.path(workspace), headers=self.headers(workspace, who))

    async def post(self, workspace: str, body: Json, who: str = "owner") -> httpx.Response:
        return await self.client.post(
            self.path(workspace), json=body, headers=self.headers(workspace, who)
        )

    async def patch(
        self, workspace: str, connection: uuid.UUID | str, body: Json, who: str = "owner"
    ) -> httpx.Response:
        return await self.client.patch(
            f"{self.path(workspace)}/{connection}",
            json=body,
            headers=self.headers(workspace, who),
        )

    async def reorder(
        self, workspace: str, body: Any, who: str = "owner", seen: list[str] | None = None
    ) -> httpx.Response:
        return await self.client.put(
            f"{self.path(workspace)}/order",
            json=body,
            params=None if seen is None else {"seen": seen},
            headers=self.headers(workspace, who),
        )

    async def delete(
        self, workspace: str, connection: uuid.UUID | str, who: str = "owner"
    ) -> httpx.Response:
        return await self.client.delete(
            f"{self.path(workspace)}/{connection}", headers=self.headers(workspace, who)
        )


def make_app(
    access: Access,
    store: ConnectionStore,
    people: dict[str, Person],
    known_models: frozenset[str] | None = None,
) -> FastAPI:
    app = FastAPI()

    @app.exception_handler(ApiError)
    async def on_api_error(_: Request, exc: ApiError) -> JSONResponse:
        return JSONResponse({"code": exc.code, "message": exc.message}, exc.status)

    @app.exception_handler(RequestValidationError)
    async def on_bad_input(_: Request, __: RequestValidationError) -> JSONResponse:
        error = invalid("The request is not in the expected form.")
        return JSONResponse({"code": error.code, "message": error.message}, error.status)

    async def me(who: Annotated[str, Header()] = "") -> Person:
        if who not in people:
            raise ApiError(401, "UNAUTHENTICATED", "Please sign in.")
        return people[who]

    app.include_router(
        connection_routes(me, lambda: access, lambda: store, known_models=known_models)
    )
    return app


@pytest.fixture(scope="module")
async def world() -> AsyncIterator[World]:
    async with new_database() as database:
        pool = await db.connect(database.url)
        await db.migrate(pool)
        access = Access(pool)
        store = ConnectionStore(pool, SEED)
        people: dict[str, Person] = {}
        app = make_app(access, store, people)
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            yield World(database, pool, access, store, client, people)
        await pool.close()


# --- Provider list and creation ----------------------------------------------------------


async def test_every_provider_is_offered_including_google_ai_studio(world: World) -> None:
    workspace = await world.workspace()
    reply = await world.get(workspace)
    assert reply.status_code == 200, reply.text
    assert reply.headers["cache-control"] == "no-store"
    body = reply.json()
    assert body["connections"] == []
    assert body["available"] is True
    assert body["providers"] == public_providers()
    assert [provider["id"] for provider in body["providers"]] == PROVIDER_ORDER
    google = next(
        provider for provider in body["providers"] if provider["id"] == "google-ai-studio"
    )
    assert google == {
        "id": "google-ai-studio",
        "name": "Google AI Studio",
        "description": "The Gemini models available to your Google AI Studio API key.",
        "paid_by": "use",
        "formats": ["chat_completions"],
    }


def test_public_provider_metadata_omits_addresses_and_auth_styles() -> None:
    for provider in public_providers():
        assert set(provider) == {"id", "name", "description", "paid_by", "formats"}
        assert "base_url" not in provider and "auth" not in provider


async def test_create_returns_metadata_and_never_the_key(world: World) -> None:
    workspace = await world.workspace()
    reply = await world.post(
        workspace,
        {"provider": "openai", "label": " Work ", "api_key": API_KEY, "auto_switch": False},
    )
    assert reply.status_code == 201, reply.text
    assert reply.headers["cache-control"] == "no-store"
    made = reply.json()
    assert set(made) == {
        "id",
        "provider",
        "provider_name",
        "description",
        "paid_by",
        "label",
        "ending",
        "auto_switch",
        "enabled",
        "models_off",
        "created_at",
    }
    assert made["provider"] == "openai"
    assert made["provider_name"] == "OpenAI"
    assert made["description"] == "The models available to your OpenAI API key."
    assert made["paid_by"] == "use"
    assert made["label"] == "Work"
    assert made["ending"] == API_KEY[-4:]
    assert made["auto_switch"] is False
    assert made["enabled"] is True
    uuid.UUID(made["id"])
    assert_no_secret(reply.text, API_KEY)
    assert "credential" not in reply.text

    listed = await world.get(workspace)
    assert listed.status_code == 200
    assert listed.json()["connections"] == [{**made, "not_offered": [], "model_list": None}]
    assert_no_secret(listed.text, API_KEY)
    assert "credential" not in listed.text

    row = await world.pool.fetchrow(
        "SELECT created_by FROM core.connections WHERE workspace_id = $1", workspace
    )
    assert row is not None
    assert row["created_by"] == world.people[world.subject(workspace, "owner")].account_id


async def test_the_key_is_encrypted_at_rest_and_needs_the_server_secret(world: World) -> None:
    workspace = await world.workspace()
    reply = await world.post(workspace, {"provider": "openai", "api_key": API_KEY})
    assert reply.status_code == 201, reply.text
    connection_id = uuid.UUID(reply.json()["id"])
    row = await world.pool.fetchrow(
        "SELECT credential, ending FROM core.connections WHERE workspace_id = $1 AND id = $2",
        workspace,
        connection_id,
    )
    assert row is not None
    raw = str(row["credential"])
    assert raw != API_KEY
    assert API_KEY not in raw
    assert row["ending"] == API_KEY[-4:]
    assert _cipher(SEED).decrypt(raw.encode("ascii")).decode("utf-8") == API_KEY
    assert await world.store.secret_for(workspace, connection_id) == API_KEY

    wrong = ConnectionStore(world.pool, OTHER_SEED)
    with pytest.raises(ApiError) as refused:
        await wrong.secret_for(workspace, connection_id)
    assert (refused.value.status, refused.value.code) == (503, "CONNECTIONS_UNAVAILABLE")
    assert_no_secret(str(refused.value), API_KEY, OTHER_SEED)
    with pytest.raises(ApiError) as served:
        await wrong.serving(workspace)
    assert (served.value.status, served.value.code) == (503, "CONNECTIONS_UNAVAILABLE")
    assert_no_secret(str(served.value), API_KEY, OTHER_SEED)
    with pytest.raises(InvalidToken):
        _cipher(OTHER_SEED).decrypt(raw.encode("ascii"))


# --- Roles and workspace isolation -------------------------------------------------------


async def test_every_member_lists_but_only_owners_and_admins_change(world: World) -> None:
    workspace = await world.workspace()
    for who in ("owner", "admin", "developer", "viewer"):
        reply = await world.get(workspace, who)
        assert reply.status_code == 200, (who, reply.text)
    assert (await world.get(workspace, "nobody")).status_code == 401

    created = await world.post(workspace, {"provider": "openai", "api_key": API_KEY}, "owner")
    assert created.status_code == 201, created.text
    admin = await world.post(workspace, {"provider": "anthropic", "api_key": API_KEY}, "admin")
    assert admin.status_code == 201, admin.text
    connection = created.json()["id"]
    for who in ("developer", "viewer"):
        refused = await world.post(
            workspace, {"provider": "google-ai-studio", "api_key": API_KEY}, who
        )
        assert refused.status_code == 403, (who, refused.text)
        assert (await world.patch(workspace, connection, {"label": "no"}, who)).status_code == 403
        assert (await world.delete(workspace, connection, who)).status_code == 403
    changed = await world.patch(workspace, connection, {"label": "kept"}, "admin")
    assert changed.status_code == 200, changed.text
    assert len((await world.get(workspace)).json()["connections"]) == 2


async def test_other_workspaces_and_non_members_cannot_see_change_or_delete(
    world: World,
) -> None:
    ours, theirs = await world.workspace(), await world.workspace()
    made = await world.post(ours, {"provider": "openai", "label": "Ours", "api_key": API_KEY})
    assert made.status_code == 201, made.text
    connection = made.json()["id"]
    other = await world.post(
        theirs, {"provider": "openai", "label": "Theirs", "api_key": OTHER_KEY}
    )
    assert other.status_code == 201, other.text
    other_id = other.json()["id"]

    stranger = world.headers(theirs, "owner")
    unknown = await world.client.get(world.path("ws_none"), headers=stranger)
    assert (unknown.status_code, unknown.json()["code"]) == (404, "NOT_FOUND")
    for reply in (
        await world.client.get(world.path(ours), headers=stranger),
        await world.client.post(
            world.path(ours),
            json={"provider": "anthropic", "api_key": API_KEY},
            headers=stranger,
        ),
        await world.client.patch(
            f"{world.path(ours)}/{connection}", json={"label": "stolen"}, headers=stranger
        ),
        await world.client.delete(f"{world.path(ours)}/{connection}", headers=stranger),
    ):
        assert (reply.status_code, reply.json()) == (404, unknown.json())
    listed = (await world.get(ours)).json()["connections"]
    assert [(item["id"], item["label"]) for item in listed] == [(connection, "Ours")]
    assert_no_secret(str(listed), API_KEY, OTHER_KEY)

    ours_owner = world.headers(ours, "owner")
    for reply in (
        await world.client.get(world.path(theirs), headers=ours_owner),
        await world.client.patch(
            f"{world.path(theirs)}/{other_id}", json={"label": "x"}, headers=ours_owner
        ),
        await world.client.delete(f"{world.path(theirs)}/{other_id}", headers=ours_owner),
    ):
        assert reply.status_code == 404
    assert len((await world.get(theirs)).json()["connections"]) == 1


async def test_the_list_shows_only_this_workspaces_refused_models(world: World) -> None:
    ours, theirs = await world.workspace(), await world.workspace()
    for workspace in (ours, theirs):
        made = await world.post(workspace, {"provider": "openai", "api_key": API_KEY})
        assert made.status_code == 201, made.text
    (mine,) = await world.store.every(ours)
    (other,) = await world.store.every(theirs)
    now = [datetime(2026, 12, 26, 12, tzinfo=UTC)]
    service = ConnectionService(world.store, clock=lambda: now[0])
    service.withdraw_model(mine.id, "maker/gone")
    service.withdraw_model(other.id, "maker/theirs")

    app = make_app(world.access, world.store, world.people)
    app.state.connection_service = service
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:

        async def shown(who: str) -> list[object]:
            reply = await client.get(world.path(ours), headers=world.headers(ours, who))
            assert reply.status_code == 200, reply.text
            assert "maker/theirs" not in reply.text
            assert_no_secret(reply.text, API_KEY)
            (item,) = reply.json()["connections"]
            return list(item["not_offered"])

        retry_at = (now[0] + timedelta(seconds=MODEL_RETRY_S)).isoformat()
        assert await shown("viewer") == [{"model": "maker/gone", "retry_at": retry_at}]
        now[0] += timedelta(seconds=MODEL_RETRY_S)
        assert await shown("owner") == []


# --- Duplicates and input checks ---------------------------------------------------------


async def test_a_provider_can_only_be_connected_once(
    world: World, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    workspace = await world.workspace()
    first = await world.post(
        workspace, {"provider": "openai", "label": "First", "api_key": API_KEY}
    )
    assert first.status_code == 201, first.text
    second_key = "sk-second-key-should-not-be-stored"
    second = await world.post(
        workspace, {"provider": "openai", "label": "Second", "api_key": second_key}
    )
    assert second.status_code == 409, second.text
    assert second.json()["code"] == "CONNECTION_EXISTS"
    assert "already connected" in second.json()["message"]
    assert_no_secret(second.text, API_KEY, second_key)
    listed = (await world.get(workspace)).json()["connections"]
    assert [(item["label"], item["ending"]) for item in listed] == [("First", API_KEY[-4:])]
    assert await world.store.secret_for(workspace, uuid.UUID(first.json()["id"])) == API_KEY
    assert (await world.patch(workspace, first.json()["id"], {"enabled": False})).status_code == 200
    still = await world.post(workspace, {"provider": "openai", "api_key": second_key})
    assert still.status_code == 409
    assert_no_secret(caplog.text, API_KEY, second_key)


async def test_bad_provider_key_label_and_auto_switch_are_refused(
    world: World, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    workspace = await world.workspace()
    spacey_key = "sk bad key with spaces"
    too_long_key = "sk-" + "x" * 1000
    cases: list[tuple[Json, str]] = [
        ({"provider": "no-such-provider", "api_key": API_KEY}, "That provider is not supported."),
        (
            {"provider": "openai", "api_key": "short"},
            "The request is not in the expected form.",
        ),
        (
            {"provider": "openai", "api_key": "        "},
            "Enter the provider's API key.",
        ),
        (
            {"provider": "openai", "api_key": spacey_key},
            "Enter the provider's API key.",
        ),
        (
            {"provider": "openai", "api_key": too_long_key},
            "The request is not in the expected form.",
        ),
        (
            {"provider": "openai", "label": "x" * 101, "api_key": API_KEY},
            "The request is not in the expected form.",
        ),
        (
            {"provider": "openai", "api_key": API_KEY, "auto_switch": "maybe"},
            "The request is not in the expected form.",
        ),
        (
            {"provider": "openai", "api_key": API_KEY, "extra": 1},
            "The request is not in the expected form.",
        ),
        (
            {"api_key": API_KEY},
            "The request is not in the expected form.",
        ),
    ]
    for body, message in cases:
        reply = await world.post(workspace, body)
        assert reply.status_code == 400, (body, reply.text)
        assert reply.json()["message"] == message
        assert_no_secret(reply.text, API_KEY, spacey_key, too_long_key)
        assert_no_secret(caplog.text, API_KEY, spacey_key, too_long_key)
    assert await world.store.every(workspace) == []

    made = await world.post(workspace, {"provider": "openai", "label": "Fine", "api_key": API_KEY})
    assert made.status_code == 201, made.text
    connection = made.json()["id"]
    changes: list[tuple[Json, str]] = [
        ({"label": ""}, "A connection name must be 1 to 100 characters."),
        ({"label": "   "}, "A connection name must be 1 to 100 characters."),
        ({"label": "x" * 101}, "The request is not in the expected form."),
        ({"enabled": "maybe"}, "The request is not in the expected form."),
        ({"auto_switch": "maybe"}, "The request is not in the expected form."),
        ({"extra": True}, "The request is not in the expected form."),
    ]
    for change, message in changes:
        reply = await world.patch(workspace, connection, change)
        assert reply.status_code == 400, (change, reply.text)
        assert reply.json()["message"] == message
        assert_no_secret(reply.text, API_KEY)
    assert [
        (item.label, item.enabled, item.auto_switch) for item in await world.store.every(workspace)
    ] == [("Fine", True, True)]
    assert_no_secret(caplog.text, API_KEY)


# --- Changing and removing ----------------------------------------------------------------


async def test_rename_enable_disable_and_delete(world: World) -> None:
    workspace = await world.workspace()
    made = await world.post(
        workspace, {"provider": "openai", "label": "Original", "api_key": API_KEY}
    )
    assert made.status_code == 201, made.text
    connection = made.json()["id"]
    renamed = await world.patch(workspace, connection, {"label": " Renamed "})
    assert renamed.status_code == 200, renamed.text
    assert renamed.json()["label"] == "Renamed"
    assert_no_secret(renamed.text, API_KEY)

    changed = await world.patch(workspace, connection, {"enabled": False, "auto_switch": False})
    assert changed.status_code == 200, changed.text
    assert (
        changed.json()["label"],
        changed.json()["enabled"],
        changed.json()["auto_switch"],
    ) == ("Renamed", False, False)
    unchanged = await world.patch(workspace, connection, {})
    assert unchanged.status_code == 200
    assert unchanged.json() == changed.json()
    enabled = await world.patch(workspace, connection, {"enabled": True})
    assert enabled.status_code == 200, enabled.text
    assert (enabled.json()["enabled"], enabled.json()["auto_switch"]) == (True, False)

    gone = await world.delete(workspace, connection)
    assert gone.status_code == 204
    assert gone.content == b""
    assert (await world.get(workspace)).json()["connections"] == []
    for reply in (
        await world.patch(workspace, connection, {"label": "x"}),
        await world.delete(workspace, connection),
    ):
        assert (reply.status_code, reply.json()["code"]) == (404, "NOT_FOUND")
    assert (await world.patch(workspace, uuid.uuid4(), {"label": "x"})).status_code == 404


# --- Serving and ordering -----------------------------------------------------------------


async def test_serving_keeps_enabled_connections_in_position_order(world: World) -> None:
    workspace = await world.workspace()
    keys = {
        "openai": "sk-openai-first-key",
        "anthropic": "sk-ant-second-key",
        "google-ai-studio": "sk-google-third-key",
        "vercel": "sk-vercel-fourth-key",
    }
    ids: dict[str, str] = {}
    for provider, key in keys.items():
        reply = await world.post(workspace, {"provider": provider, "api_key": key})
        assert reply.status_code == 201, reply.text
        ids[provider] = reply.json()["id"]

    every = await world.store.every(workspace)
    assert [item.provider for item in every] == list(keys)
    assert [item.position for item in every] == [0, 1, 2, 3]
    serving = await world.store.serving(workspace)
    assert [(item.provider, key) for item, key in serving] == list(keys.items())

    assert (await world.patch(workspace, ids["anthropic"], {"enabled": False})).status_code == 200
    serving = await world.store.serving(workspace)
    assert [(item.provider, key) for item, key in serving] == [
        ("openai", keys["openai"]),
        ("google-ai-studio", keys["google-ai-studio"]),
        ("vercel", keys["vercel"]),
    ]
    assert [item.provider for item in await world.store.every(workspace)] == list(keys)

    await world.pool.execute(
        "UPDATE core.connections SET position = CASE provider"
        " WHEN 'vercel' THEN 0 WHEN 'openai' THEN 1"
        " WHEN 'anthropic' THEN 2 WHEN 'google-ai-studio' THEN 3 END"
        " WHERE workspace_id = $1",
        workspace,
    )
    assert [item.provider for item in await world.store.every(workspace)] == [
        "vercel",
        "openai",
        "anthropic",
        "google-ai-studio",
    ]
    listed = (await world.get(workspace)).json()["connections"]
    assert [item["provider"] for item in listed] == [
        "vercel",
        "openai",
        "anthropic",
        "google-ai-studio",
    ]
    serving = await world.store.serving(workspace)
    assert [(item.provider, key) for item, key in serving] == [
        ("vercel", keys["vercel"]),
        ("openai", keys["openai"]),
        ("google-ai-studio", keys["google-ai-studio"]),
    ]
    assert (await world.delete(workspace, ids["openai"])).status_code == 204
    assert [item.provider for item, _ in await world.store.serving(workspace)] == [
        "vercel",
        "google-ai-studio",
    ]


# --- Reordering connections ---------------------------------------------------------------


async def add_three(world: World, workspace: str) -> list[str]:
    made: list[str] = []
    for provider in ("openai", "anthropic", "google-ai-studio"):
        reply = await world.post(workspace, {"provider": provider, "api_key": API_KEY})
        assert reply.status_code == 201, reply.text
        made.append(reply.json()["id"])
    return made


async def listed_ids(world: World, workspace: str) -> list[str]:
    reply = await world.get(workspace)
    assert reply.status_code == 200, reply.text
    return [item["id"] for item in reply.json()["connections"]]


async def test_reorder_saves_the_exact_order_and_get_returns_it(world: World) -> None:
    workspace = await world.workspace()
    ids = await add_three(world, workspace)
    wanted = list(reversed(ids))
    reply = await world.reorder(workspace, {"connection_ids": wanted})
    assert reply.status_code == 200, reply.text
    assert reply.headers["cache-control"] == "no-store"
    assert [item["id"] for item in reply.json()["connections"]] == wanted
    assert [item["provider"] for item in reply.json()["connections"]] == [
        "google-ai-studio",
        "anthropic",
        "openai",
    ]
    assert await listed_ids(world, workspace) == wanted
    every = await world.store.every(workspace)
    assert [str(item.id) for item in every] == wanted
    assert [item.position for item in every] == [0, 1, 2]
    serving = await world.store.serving(workspace)
    assert [item.provider for item, _ in serving] == [
        "google-ai-studio",
        "anthropic",
        "openai",
    ]
    assert_no_secret(reply.text, API_KEY)

    again = await world.reorder(workspace, {"connection_ids": wanted})
    assert again.status_code == 200, again.text
    assert await listed_ids(world, workspace) == wanted


async def test_owner_and_admin_may_reorder_but_other_members_and_strangers_may_not(
    world: World,
) -> None:
    workspace = await world.workspace()
    ids = await add_three(world, workspace)
    wanted = list(reversed(ids))

    admin = await world.reorder(workspace, {"connection_ids": wanted}, "admin")
    assert admin.status_code == 200, admin.text
    assert await listed_ids(world, workspace) == wanted

    owner = await world.reorder(workspace, {"connection_ids": ids}, "owner")
    assert owner.status_code == 200, owner.text
    assert await listed_ids(world, workspace) == ids

    for who in ("developer", "viewer"):
        refused = await world.reorder(workspace, {"connection_ids": wanted}, who)
        assert (refused.status_code, refused.json()["code"]) == (403, "FORBIDDEN")
        assert await listed_ids(world, workspace) == ids

    stranger = await world.reorder(workspace, {"connection_ids": wanted}, "nobody")
    assert (stranger.status_code, stranger.json()["code"]) == (401, "UNAUTHENTICATED")
    assert await listed_ids(world, workspace) == ids

    theirs = await world.workspace()
    other_owner = world.headers(theirs, "owner")
    other_reply = await world.client.put(
        f"{world.path(workspace)}/order",
        json={"connection_ids": wanted},
        headers=other_owner,
    )
    assert (other_reply.status_code, other_reply.json()["code"]) == (404, "NOT_FOUND")
    assert await listed_ids(world, workspace) == ids


async def test_suspended_workspace_cannot_reorder_even_as_owner(world: World) -> None:
    workspace = await world.workspace()
    ids = await add_three(world, workspace)
    wanted = list(reversed(ids))
    await world.pool.execute(
        "UPDATE core.workspaces SET status = 'suspended' WHERE id = $1", workspace
    )
    refused = await world.reorder(workspace, {"connection_ids": wanted})
    assert (refused.status_code, refused.json()["code"]) == (403, "WORKSPACE_SUSPENDED")
    assert await listed_ids(world, workspace) == ids
    await world.pool.execute(
        "UPDATE core.workspaces SET status = 'active' WHERE id = $1", workspace
    )
    allowed = await world.reorder(workspace, {"connection_ids": wanted})
    assert allowed.status_code == 200, allowed.text
    assert await listed_ids(world, workspace) == wanted


async def test_reorder_refuses_missing_duplicate_unknown_and_foreign_ids_atomically(
    world: World,
) -> None:
    workspace = await world.workspace()
    ids = await add_three(world, workspace)
    theirs = await world.workspace()
    foreign = await world.post(
        theirs, {"provider": "openai", "label": "Theirs", "api_key": OTHER_KEY}
    )
    assert foreign.status_code == 201, foreign.text
    foreign_id = foreign.json()["id"]
    unknown_id = str(uuid.uuid4())

    partial = await world.reorder(workspace, {"connection_ids": ids[:2]})
    assert (partial.status_code, partial.json()["code"]) == (400, "INVALID_REQUEST")
    assert await listed_ids(world, workspace) == ids

    empty = await world.reorder(workspace, {"connection_ids": []})
    assert (empty.status_code, empty.json()["code"]) == (400, "INVALID_REQUEST")
    assert await listed_ids(world, workspace) == ids

    for duplicated in (
        [ids[0], ids[0]],
        [ids[0], ids[1], ids[1]],
        [ids[0], ids[1], ids[2], ids[0]],
    ):
        refused = await world.reorder(workspace, {"connection_ids": duplicated})
        assert (refused.status_code, refused.json()["code"]) == (400, "INVALID_REQUEST")
        assert await listed_ids(world, workspace) == ids

    for unknown in (
        [unknown_id],
        [*ids, unknown_id],
        [ids[0], ids[1], unknown_id],
        [ids[0], ids[1], foreign_id],
        [foreign_id],
    ):
        refused = await world.reorder(workspace, {"connection_ids": unknown})
        assert (refused.status_code, refused.json()["code"]) == (404, "NOT_FOUND")
        assert refused.json()["message"] == "There is no such connection."
        assert await listed_ids(world, workspace) == ids

    assert await listed_ids(world, theirs) == [foreign_id]

    empty_workspace = await world.workspace()
    empty_reply = await world.reorder(empty_workspace, {"connection_ids": []})
    assert empty_reply.status_code == 200, empty_reply.text
    assert empty_reply.json() == {"connections": []}


async def test_reorder_refuses_malformed_and_extra_payloads_atomically(world: World) -> None:
    workspace = await world.workspace()
    ids = await add_three(world, workspace)
    cases: list[Any] = [
        ids,
        {"connection_ids": "not-a-list"},
        {"connection_ids": ids[0]},
        {"connection_ids": [ids[0], "not-a-uuid", ids[2]]},
        {"connection_ids": [ids[0], 123, ids[2]]},
        {"connection_ids": [ids[0], None, ids[2]]},
        {"connections": ids},
        {"connection_ids": ids, "extra": True},
        {"ids": ids},
        {},
        {"connection_ids": None},
    ]
    for body in cases:
        refused = await world.reorder(workspace, body)
        assert (refused.status_code, refused.json()["code"]) == (400, "INVALID_REQUEST"), body
        assert refused.json()["message"] == "The request is not in the expected form."
        assert await listed_ids(world, workspace) == ids


async def test_reorder_from_an_outdated_order_is_refused_and_changes_nothing(
    world: World,
) -> None:
    workspace = await world.workspace()
    first, second, third = await add_three(world, workspace)
    seen = [first, second, third]
    mine = await world.reorder(workspace, {"connection_ids": [second, first, third]}, seen=seen)
    assert mine.status_code == 200, mine.text

    theirs = await world.reorder(
        workspace, {"connection_ids": [first, third, second]}, "admin", seen=seen
    )
    assert theirs.status_code == 409, theirs.text
    assert theirs.json()["code"] == "CONNECTION_ORDER_CHANGED"
    assert await listed_ids(world, workspace) == [second, first, third]

    # A client that says nothing about what it saw is treated as before.
    plain = await world.reorder(workspace, {"connection_ids": [third, second, first]})
    assert plain.status_code == 200, plain.text


async def test_reorder_after_a_connection_came_or_went_is_the_same_conflict(
    world: World,
) -> None:
    workspace = await world.workspace()
    ids = await add_three(world, workspace)
    for seen, wanted in (
        (ids[:2], ids[:2]),  # one was added since
        ([*ids, str(uuid.uuid4())], [*ids, str(uuid.uuid4())]),  # one was removed since
    ):
        refused = await world.reorder(workspace, {"connection_ids": wanted}, seen=seen)
        assert refused.status_code == 409, refused.text
        assert refused.json()["code"] == "CONNECTION_ORDER_CHANGED"
    assert await listed_ids(world, workspace) == ids


async def test_two_reorders_of_the_same_seen_order_cannot_both_succeed(world: World) -> None:
    workspace = await world.workspace()
    first, second, third = await add_three(world, workspace)
    seen = [first, second, third]
    replies = await asyncio.gather(
        world.reorder(workspace, {"connection_ids": [second, first, third]}, seen=seen),
        world.reorder(workspace, {"connection_ids": [first, third, second]}, "admin", seen=seen),
    )
    assert sorted(reply.status_code for reply in replies) == [200, 409]
    winner = next(reply for reply in replies if reply.status_code == 200)
    assert await listed_ids(world, workspace) == [
        each["id"] for each in winner.json()["connections"]
    ]


async def test_reorder_new_connection_still_appends_at_the_end(world: World) -> None:
    workspace = await world.workspace()
    ids = await add_three(world, workspace)
    wanted = list(reversed(ids))
    assert (await world.reorder(workspace, {"connection_ids": wanted})).status_code == 200
    added = await world.post(workspace, {"provider": "vercel", "api_key": "sk-vercel-fourth-key"})
    assert added.status_code == 201, added.text
    new_id = added.json()["id"]
    assert await listed_ids(world, workspace) == [*wanted, new_id]
    every = await world.store.every(workspace)
    assert [str(item.id) for item in every] == [*wanted, new_id]
    assert [item.position for item in every] == [0, 1, 2, 3]


async def test_reorder_affects_serving_order_and_chooser_position_tie_break(
    world: World,
) -> None:
    from typing import cast

    from heimdall_api.connection_service import ConnectionService
    from heimdall_api.offer_store import OfferStore

    from .test_connection_serving import (
        CARDS,
        MODEL,
        NOW,
        FakeOfferStore,
        asking,
        offer,
        price_lines,
    )

    workspace = await world.workspace()
    first = await world.post(
        workspace, {"provider": "openai", "label": "First", "api_key": API_KEY}
    )
    second = await world.post(
        workspace, {"provider": "openrouter", "label": "Second", "api_key": API_KEY}
    )
    assert first.status_code == 201 and second.status_code == 201
    first_id = first.json()["id"]
    second_id = second.json()["id"]
    offers = FakeOfferStore(
        {
            "openai": [offer("openai", prices=price_lines("1", "2"))],
            "openrouter": [offer("openrouter", prices=price_lines("1", "2"))],
        }
    )
    service = ConnectionService(
        world.store,
        cast(OfferStore, offers),
        None,
        cards=CARDS,
        clock=lambda: NOW,
    )

    before = await service.resolve(workspace, model=MODEL, format_name="chat", ask=asking())
    assert before is not None
    assert str(before.choice.connection_id) == first_id
    assert before.choice.reason == "cheapest_paid_by_use"

    reordered = await world.reorder(workspace, {"connection_ids": [second_id, first_id]})
    assert reordered.status_code == 200, reordered.text
    assert [conn.provider for conn, _ in await world.store.serving(workspace)] == [
        "openrouter",
        "openai",
    ]
    after = await service.resolve(workspace, model=MODEL, format_name="chat", ask=asking())
    assert after is not None
    assert str(after.choice.connection_id) == second_id
    assert after.choice.reason == "cheapest_paid_by_use"


async def test_connection_store_reorder_is_atomic_without_a_supplied_transaction(
    world: World,
) -> None:
    workspace = await world.workspace()
    first = await world.store.create(workspace, "openai", "First", API_KEY, None)
    second = await world.store.create(workspace, "anthropic", "Second", API_KEY, None)
    found = await world.store.reorder(workspace, [second.id, first.id])
    assert [item.id for item in found] == [second.id, first.id]
    assert [item.position for item in found] == [0, 1]

    with pytest.raises(ApiError) as duplicate:
        await world.store.reorder(workspace, [second.id, second.id])
    assert (duplicate.value.status, duplicate.value.code) == (400, "INVALID_REQUEST")
    assert [str(item.id) for item in await world.store.every(workspace)] == [
        str(second.id),
        str(first.id),
    ]

    with pytest.raises(ApiError) as unknown:
        await world.store.reorder(workspace, [second.id, uuid.uuid4()])
    assert (unknown.value.status, unknown.value.code) == (404, "NOT_FOUND")
    assert [str(item.id) for item in await world.store.every(workspace)] == [
        str(second.id),
        str(first.id),
    ]


# --- Secret setup and configuration ------------------------------------------------------


async def test_connections_are_unavailable_without_a_connection_secret(world: World) -> None:
    workspace = await world.workspace()
    store = ConnectionStore(world.pool, None)
    assert store.available is False
    assert world.store.available is True
    app = make_app(world.access, store, world.people)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        listed = await client.get(world.path(workspace), headers=world.headers(workspace))
        assert listed.status_code == 200, listed.text
        assert listed.json()["available"] is False
        assert listed.json()["connections"] == []
        assert [provider["id"] for provider in listed.json()["providers"]] == PROVIDER_ORDER
        created = await client.post(
            world.path(workspace),
            json={"provider": "openai", "api_key": API_KEY},
            headers=world.headers(workspace),
        )
        assert created.status_code == 503, created.text
        assert created.json() == {
            "code": "CONNECTIONS_UNAVAILABLE",
            "message": "Connecting provider accounts is not set up on this server.",
        }
        assert_no_secret(created.text, API_KEY, SEED)
    assert await world.store.every(workspace) == []

    with pytest.raises(ApiError) as refused:
        await store.secret_for(workspace, uuid.uuid4())
    assert (refused.value.status, refused.value.code) == (503, "CONNECTIONS_UNAVAILABLE")
    with pytest.raises(ApiError) as served:
        await store.serving(workspace)
    assert (served.value.status, served.value.code) == (503, "CONNECTIONS_UNAVAILABLE")


def settings_env() -> dict[str, str]:
    return {
        "HEIMDALL_DATABASE_URL": "postgresql://u:pass@db.example/x",
        "HEIMDALL_API_KEY": "k" * 32,
        "OPENROUTER_API_KEY": "provider-secret",
        "HEIMDALL_WORKSPACE_ID": "ws",
        "HEIMDALL_CAP_USD": "1",
    }


def test_connection_secret_settings_need_32_characters_and_stay_hidden() -> None:
    base = settings_env()
    assert load_settings(base).connection_secret is None
    assert load_settings(base | {"HEIMDALL_CONNECTION_SECRET": "   "}).connection_secret is None
    short = "s" * 31
    with pytest.raises(
        ConfigError, match="HEIMDALL_CONNECTION_SECRET must be at least 32 characters"
    ) as caught:
        load_settings(base | {"HEIMDALL_CONNECTION_SECRET": short})
    assert short not in str(caught.value)
    good = "c" * 32
    settings = load_settings(base | {"HEIMDALL_CONNECTION_SECRET": good})
    assert settings.connection_secret == good
    assert good not in repr(settings)


def test_provider_key_settings_are_optional_hidden_and_google_aliases_work() -> None:
    base = settings_env()
    plain = load_settings(base)
    assert (plain.openai_api_key, plain.anthropic_api_key, plain.google_api_key) == (
        None,
        None,
        None,
    )
    filled = load_settings(
        base
        | {
            "OPENAI_API_KEY": "openai-secret",
            "ANTHROPIC_API_KEY": "anthropic-secret",
            "GEMINI_API_KEY": "gemini-secret",
            "GOOGLE_API_KEY": "google-secret",
        }
    )
    assert filled.openai_api_key == "openai-secret"
    assert filled.anthropic_api_key == "anthropic-secret"
    assert filled.google_api_key == "gemini-secret"
    for secret in ("openai-secret", "anthropic-secret", "gemini-secret", "google-secret"):
        assert secret not in repr(filled)
    fallback = load_settings(base | {"GEMINI_API_KEY": "  ", "GOOGLE_API_KEY": "google-secret"})
    assert fallback.google_api_key == "google-secret"
    assert fallback.google_api_key not in repr(fallback)


def test_auth_headers_for_each_provider_style() -> None:
    key = API_KEY
    for name in ("openrouter", "opencode-go", "opencode-zen", "openai", "vercel"):
        assert auth_headers(provider_of(name), key) == {"Authorization": f"Bearer {key}"}
    assert auth_headers(provider_of("anthropic"), key) == {
        "x-api-key": key,
        "anthropic-version": "2023-06-01",
    }
    assert auth_headers(provider_of("google-ai-studio"), key) == {"Authorization": f"Bearer {key}"}
    with pytest.raises(ApiError) as refused:
        provider_of("no-such-provider")
    assert (refused.value.status, refused.value.code) == (400, "INVALID_REQUEST")


# --- Turning a model off on one connection ------------------------------------------------


async def test_only_owners_and_admins_of_the_workspace_switch_a_model(world: World) -> None:
    workspace, theirs = await world.workspace(), await world.workspace()
    made = await world.post(workspace, {"provider": "openai", "api_key": API_KEY})
    path = f"{world.path(workspace)}/{made.json()['id']}/models-off"
    app = make_app(world.access, world.store, world.people, frozenset({"openai/gpt-5"}))
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:

        async def put(model: str, off: bool, who: str, where: str = workspace) -> httpx.Response:
            return await client.put(
                path, json={"model": model, "off": off}, headers=world.headers(where, who)
            )

        for who in ("developer", "viewer"):
            assert (await put("openai/gpt-5", True, who)).status_code == 403
        assert (await put("openai/gpt-5", True, "nobody")).status_code == 401
        assert (await put("openai/gpt-5", True, "owner", theirs)).status_code == 404
        # Another workspace's owner, addressing this connection under their own workspace.
        foreign = await client.put(
            path.replace(workspace, theirs),
            json={"model": "openai/gpt-5", "off": True},
            headers=world.headers(theirs),
        )
        assert foreign.status_code == 404
        unknown = await put("openai/GPT-5", True, "owner")
        assert (unknown.status_code, unknown.json()["code"]) == (404, "MODEL_NOT_FOUND")
        assert (await world.get(workspace)).json()["connections"][0]["models_off"] == []

        # A short alias is saved as the card's own id.
        done = await put("gpt-5", True, "admin")
        assert done.status_code == 200, done.text
        assert done.json()["models_off"] == ["openai/gpt-5"]
        assert_no_secret(done.text, API_KEY)
        assert (await put("openai/gpt-5", False, "owner")).json()["models_off"] == []
        # A model that left the list can still be turned back on.
        assert (await put("gone/model", False, "owner")).status_code == 200
