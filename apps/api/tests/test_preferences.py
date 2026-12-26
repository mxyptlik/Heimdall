"""Choosing which models the router may use, against real PostgreSQL."""

import asyncio
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Annotated, Any

import httpx
import pytest
from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

from heimdall_api import db
from heimdall_api.access import Access, Key, Limits, Person, digest
from heimdall_api.books import DB_ERRORS
from heimdall_api.connection_policy import ConnectionTarget
from heimdall_api.errors import ApiError
from heimdall_api.gates import Rules
from heimdall_api.people import Wishes
from heimdall_api.preferences import (
    _WITH_BALANCE,
    Preferences,
    PreferenceStore,
    check,
    operator_preference_routes,
    preference_routes,
)

from .conftest import Database, new_database

Json = dict[str, Any]
OPERATOR = {"operator": "yes"}


def card(model_id: str, price: float | None = 1.0, **extra: Any) -> Json:
    return {
        "model_id": model_id,
        "provider": model_id.split("/")[0],
        "variant": None,
        "is_router": False,
        "released": "2026-01-01",
        "read_on": "2026-12-22",
        "retires": extra.get("retires"),
        "open_weight": False,
        "limits": {"context_window": 100_000, "max_output": 8000},
        "modality": {"input": extra.get("reads", ["text", "image", "file"]), "output": ["text"]},
        "supports": {"tools": extra.get("tools", True), "structured_output": True},
        "price_usd_per_million": {"input": price, "output": price, "long_prompt": []},
        "hosts": [],
    }


CARDS = [
    card("acme/big", 10),
    card("acme/small", 1),
    card("bolt/fast", 1.5),
    card("bolt/plain", 9, reads=["text"], tools=False),
    card("cube/plain", 1, reads=["text"], tools=False),
    card("dust/retired", 1, retires="2026-01-02"),
    card("dust/unpriced", None),
]


@dataclass
class World:
    database: Database
    access: Access
    store: PreferenceStore
    client: httpx.AsyncClient
    cards: list[Json]
    people: dict[str, Person] = field(default_factory=dict)

    async def workspace(self) -> str:
        """A new workspace with one person in each role, signed in by the role's name."""
        made = await self.access.create_workspace("Acme", "owner@a.example", Limits(1, 1, 1))
        for role in ("owner", "admin", "developer", "viewer"):
            await self.join(made, role, f"{role}-{made}")
        return made

    async def join(self, workspace: str, role: str, name: str) -> None:
        pool = self.access._pool
        account = await pool.fetchval(
            "INSERT INTO core.accounts (issuer, subject, email) VALUES ('test', $1, 'x')"
            " RETURNING id",
            name,
        )
        await pool.execute(
            "INSERT INTO core.members (workspace_id, account_id, role) VALUES ($1, $2, $3)",
            workspace,
            account,
            role,
        )
        self.people[name] = Person(account, "x")

    async def get(self, workspace: str, who: str = "owner") -> httpx.Response:
        return await self.client.get(
            f"/v1/workspaces/{workspace}/routing", headers={"who": self.name(workspace, who)}
        )

    async def put(self, workspace: str, body: Json, who: str = "owner") -> httpx.Response:
        return await self.client.put(
            f"/v1/workspaces/{workspace}/routing",
            json=body,
            headers={"who": self.name(workspace, who)},
        )

    def name(self, workspace: str, who: str) -> str:
        return who if who in self.people else f"{who}-{workspace}"


@pytest.fixture(scope="module")
async def world() -> AsyncIterator[World]:
    async with new_database() as database:
        pool: db.Database = await db.connect(database.url)
        await db.migrate(pool)
        app, access, store, cards = FastAPI(), Access(pool), PreferenceStore(pool), list(CARDS)

        @app.exception_handler(ApiError)
        async def on_api_error(_: Request, exc: ApiError) -> JSONResponse:
            return JSONResponse({"code": exc.code, "message": exc.message}, exc.status)

        async def me(who: Annotated[str, Header()] = "") -> Person:
            if who not in found.people:
                raise ApiError(401, "UNAUTHENTICATED", "Please sign in.")
            return found.people[who]

        async def operator(operator: Annotated[str, Header()] = "") -> None:
            if operator != "yes":
                raise ApiError(401, "UNAUTHENTICATED", "The operator key is required.")

        wishes = Wishes(lambda: store, cards)
        app.include_router(preference_routes(me, lambda: access, wishes))
        app.include_router(operator_preference_routes(operator, wishes))
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            found = World(database, access, store, client, cards)
            yield found
        pool.terminate()


def codes(warnings: list[dict[str, str]]) -> set[str]:
    return {w["code"] for w in warnings}


def chosen(**sets: set[str]) -> Preferences:
    return Preferences(**{name: frozenset(found) for name, found in sets.items()})  # type: ignore[arg-type]


# --- Routes and storage ----------------------------------------------------------------------


async def test_the_default_is_any_model_and_balanced(world: World) -> None:
    workspace = await world.workspace()
    assert await world.store.get(workspace) == Preferences()
    reply = await world.get(workspace)
    assert reply.headers["cache-control"] == "no-store"
    assert reply.json() == {
        "setting": "balanced",
        "models": [],
        "blocked": [],
        "no_training": False,
        "version": None,
        "models_left": 5,
        "warnings": [],
        "no_longer_available": [],
        "model_mode": "auto",
        "pinned_model": None,
        "connection_mode": "any",
        "connection_targets": [],
    }


async def test_a_put_preserves_omitted_fields_and_replaces_given_ones(
    world: World,
) -> None:
    workspace = await world.workspace()
    body = {
        "setting": "save",
        "models": ["bolt/fast", "bolt/fast", "acme/big", "acme/small"],
        "blocked": ["cube/plain"],
        "no_training": True,
    }
    reply = await world.put(workspace, body)
    assert reply.status_code == 200, reply.text
    assert reply.headers["cache-control"] == "no-store"
    saved = reply.json()
    assert saved["models"] == ["acme/big", "acme/small", "bolt/fast"]
    assert saved["model_mode"] == "only"
    assert (saved["setting"], saved["models_left"], saved["warnings"]) == ("save", 3, [])
    assert (await world.get(workspace)).json() == saved
    found = await world.store.get(workspace)
    assert found.rules == Rules(
        models=frozenset({"bolt/fast", "acme/big", "acme/small"}),
        blocked=frozenset({"cube/plain"}),
        no_training=True,
    )
    [row] = await world.database.rows(
        f"SELECT updated_by FROM core.preferences WHERE workspace_id = '{workspace}'"
    )
    assert row["updated_by"] == world.people[f"owner-{workspace}"].account_id

    # A policy-only PUT keeps the setting, models, never-use list and privacy rule.
    policy_only = await world.put(
        workspace,
        {
            "connection_mode": "only",
            "connection_targets": [{"kind": "provider", "id": "openai"}],
        },
    )
    assert policy_only.status_code == 200, policy_only.text
    kept = await world.store.get(workspace)
    assert kept == Preferences(
        setting="save",
        models=frozenset({"bolt/fast", "acme/big", "acme/small"}),
        blocked=frozenset({"cube/plain"}),
        no_training=True,
        connection_mode="only",
        connection_targets=(ConnectionTarget("provider", "openai"),),
    )

    # An explicit blocked list still replaces the saved one; omitted fields stay.
    assert (await world.put(workspace, {"blocked": ["acme/big"]})).status_code == 200
    assert await world.store.get(workspace) == Preferences(
        setting="save",
        models=frozenset({"bolt/fast", "acme/big", "acme/small"}),
        blocked=frozenset({"acme/big"}),
        no_training=True,
        connection_mode="only",
        connection_targets=(ConnectionTarget("provider", "openai"),),
    )
    assert (await world.put(workspace, {})).status_code == 200
    assert await world.store.get(workspace) == Preferences(
        setting="save",
        models=frozenset({"bolt/fast", "acme/big", "acme/small"}),
        blocked=frozenset({"acme/big"}),
        no_training=True,
        connection_mode="only",
        connection_targets=(ConnectionTarget("provider", "openai"),),
    )
    assert (await world.put(workspace, {"models": []})).status_code == 200
    cleared = await world.store.get(workspace)
    assert cleared.models == frozenset()
    assert cleared.blocked == frozenset({"acme/big"})
    assert cleared.no_training is True and cleared.setting == "save"

    # Clearing every explicit restriction is possible by naming them all.
    reset = await world.put(
        workspace,
        {
            "setting": "balanced",
            "models": [],
            "blocked": [],
            "no_training": False,
            "connection_mode": "any",
            "connection_targets": [],
        },
    )
    assert reset.status_code == 200, reset.text
    assert await world.store.get(workspace) == Preferences()


async def test_every_member_reads_but_only_owners_and_admins_change(world: World) -> None:
    workspace = await world.workspace()
    for who, status in (("owner", 200), ("admin", 200), ("developer", 403), ("viewer", 403)):
        assert (await world.get(workspace, who)).status_code == 200
        assert (await world.put(workspace, {"setting": "best"}, who)).status_code == status
    assert (await world.get(workspace, "nobody")).status_code == 401


async def test_workspaces_are_kept_apart(world: World) -> None:
    ours, theirs = await world.workspace(), await world.workspace()
    stranger = f"owner-{theirs}"
    assert (await world.put(ours, {"models": ["acme/big", "acme/small"]})).status_code == 200
    unknown = await world.get("ws_none", stranger)
    for reply in (
        await world.get(ours, stranger),
        await world.put(ours, {"setting": "save"}, stranger),
        await world.put(ours, {"models": ["no/such"]}, stranger),
    ):
        assert (reply.status_code, reply.json()) == (404, unknown.json())
    assert await world.store.get(ours) == chosen(models={"acme/big", "acme/small"})
    assert await world.store.get(theirs) == Preferences()


async def test_a_refused_change_leaves_the_old_one(world: World) -> None:
    workspace = await world.workspace()
    await world.put(workspace, {"models": ["acme/big", "acme/small"]})
    refused = await world.put(workspace, {"models": ["no/such"]})
    assert (refused.status_code, refused.json()["code"]) == (400, "INVALID_REQUEST")
    for body in ({"setting": "cheap"}, {"colour": "red"}, {"models": "acme/big"}):
        assert (await world.put(workspace, body)).status_code == 422  # app.py makes this a 400
    assert await world.store.get(workspace) == chosen(models={"acme/big", "acme/small"})


async def test_a_model_that_left_the_catalog_can_still_be_shown(world: World) -> None:
    workspace = await world.workspace()
    await world.put(workspace, {"models": ["acme/big", "acme/small"], "blocked": ["cube/plain"]})
    try:
        world.cards[:] = [c for c in CARDS if c["model_id"] not in ("acme/big", "cube/plain")]
        reply = (await world.get(workspace)).json()
        assert reply["models"] == ["acme/big", "acme/small"]
        assert reply["no_longer_available"] == ["acme/big", "cube/plain"]
        assert reply["models_left"] == 1
        assert "TOO_FEW_MODELS" in codes(reply["warnings"])
        world.cards.clear()
        reply = (await world.get(workspace)).json()
        assert (reply["models_left"], codes(reply["warnings"])) == (0, {"TOO_FEW_MODELS"})
    finally:
        world.cards[:] = CARDS


async def test_changes_at_once_leave_one_whole_version(world: World) -> None:
    workspace = await world.workspace()
    versions: list[Json] = [
        {"setting": "best", "models": ["acme/big", "acme/small"], "blocked": ["cube/plain"]},
        {"setting": "save", "models": ["acme/big", "bolt/fast"], "blocked": []},
        {"setting": "balanced", "models": [], "blocked": ["acme/big"]},
    ]
    replies = await asyncio.gather(*(world.put(workspace, v) for v in versions * 5))
    assert {r.status_code for r in replies} == {200}
    left = (await world.get(workspace)).json()
    assert {name: left[name] for name in versions[0]} in versions


async def test_the_operator_can_read_and_change_any_workspace(world: World) -> None:
    workspace = await world.workspace()
    path = f"/v1/operator/workspaces/{workspace}/routing"
    assert (await world.client.get(path)).status_code == 401
    assert (await world.client.put(path, json={})).status_code == 401
    body = {"setting": "best", "models": ["acme/big", "acme/small"]}
    put = await world.client.put(path, json=body, headers=OPERATOR)
    assert put.status_code == 200, put.text
    assert put.headers["cache-control"] == "no-store"
    assert (await world.client.get(path, headers=OPERATOR)).json() == put.json()
    assert (await world.get(workspace)).json() == put.json()
    refused = await world.client.put(path, json={"models": ["no/such"]}, headers=OPERATOR)
    assert refused.status_code == 400

    nowhere = "/v1/operator/workspaces/ws_none/routing"
    assert (await world.client.get(nowhere, headers=OPERATOR)).status_code == 404
    assert (await world.client.put(nowhere, json={}, headers=OPERATOR)).status_code == 404
    with pytest.raises(ApiError) as missing:
        await world.store.save("ws_none", Preferences())
    assert missing.value.status == 404


async def test_an_outage_is_a_clean_503(world: World) -> None:
    workspace = await world.workspace()
    path = f"/v1/operator/workspaces/{workspace}/routing"
    await world.database.cut()
    try:
        for reply in (
            await world.get(workspace),
            await world.put(workspace, {}),
            await world.client.get(path, headers=OPERATOR),
            await world.client.put(path, json={}, headers=OPERATOR),
        ):
            assert (reply.status_code, reply.json()["code"]) == (503, "DATABASE_UNAVAILABLE")
        with pytest.raises(DB_ERRORS):
            await world.store.get(workspace)
    finally:
        await world.database.restore()


# --- Refusals and warnings -------------------------------------------------------------------


async def test_with_balance_fetches_the_saved_conversation_too(world: World) -> None:
    workspace = await world.workspace()
    pool = world.access._pool
    chosen = Preferences(setting="save", models=frozenset({"acme/big", "acme/small"}))
    await world.store.save(workspace, chosen)
    key_id = await pool.fetchval(
        "INSERT INTO core.api_keys (workspace_id, name, digest, ending)"
        " VALUES ($1, 'app', $2, 'xxxx') RETURNING id",
        workspace,
        digest("a-key"),
    )
    key = Key(key_id, workspace)
    older, newer, task_id = b"o" * 32, b"n" * 32, uuid.uuid4()
    await pool.execute(
        "INSERT INTO core.tasks (id, workspace_id, conversation, number, messages)"
        " VALUES ($1, $2, $3, 1, 0)",
        task_id,
        workspace,
        uuid.uuid4(),
    )
    await pool.execute(
        "INSERT INTO core.sessions"
        " (workspace_id, key, model, effort, task, task_id, used_at)"
        " VALUES ($1, $2, 'acme/big', 'high', 'write-code', $3, now() - interval '5 seconds')",
        workspace,
        older,
        task_id,
    )
    await pool.execute(
        "INSERT INTO core.sessions (workspace_id, key, model, effort, task, task_id)"
        " VALUES ($1, $2, 'acme/small', 'low', 'chat', $3)",
        workspace,
        newer,
        task_id,
    )
    got, balance, saved = await world.store.with_balance(key, [newer, older])
    assert got == chosen and balance.cap_nanos == 1 and balance.left_nanos == 1
    assert saved is not None
    pin, under = saved
    assert (under, pin.model, pin.effort, pin.task) == (newer, "acme/small", "low", "chat")
    assert pin.task_id == task_id and pin.idle_seconds >= 0
    _, _, again = await world.store.with_balance(key, [older, newer])
    assert again is not None and (again[1], again[0].model) == (older, "acme/big")
    _, _, none = await world.store.with_balance(key, [b"x" * 32])
    assert none is None


async def test_with_balance_without_a_conversation_does_not_scan_the_sessions(
    world: World,
) -> None:
    workspace = await world.workspace()
    pool = world.access._pool
    key_id = await pool.fetchval(
        "INSERT INTO core.api_keys (workspace_id, name, digest, ending)"
        " VALUES ($1, 'app', $2, 'xxxx') RETURNING id",
        workspace,
        digest("another-key"),
    )
    key = Key(key_id, workspace)
    got, balance, saved = await world.store.with_balance(key)
    assert got == Preferences() and balance.cap_nanos == 1 and saved is None
    _, _, empty = await world.store.with_balance(key, [])
    assert empty is None
    plan = await pool.fetch(
        "EXPLAIN (ANALYZE, COSTS OFF) " + _WITH_BALANCE, workspace, key_id, [], False
    )
    lines = [row[0] for row in plan]
    assert not [line for line in lines if "sessions" in line and "never executed" not in line]


@pytest.mark.parametrize(
    ("choice", "message"),
    [
        (chosen(models={"z/4", "z/3", "z/2", "z/1"}), "models .*: z/1, z/2, z/3 and 1 more"),
        (chosen(models={"acme"}), "models are not in the catalog: acme"),
        # Choices are by model only, so a company's name is not one.
        (chosen(blocked={"acme"}), "models are not in the catalog: acme"),
        (chosen(models={str(uuid.uuid4()) for _ in range(201)}), "models can have at most 200"),
        (chosen(blocked={str(n) for n in range(201)}), "blocked can have at most 200"),
        (chosen(models={"acme/big"}), "leave 1 usable model\\."),
        (
            chosen(blocked={"acme/big", "acme/small", "bolt/fast", "bolt/plain"}),
            "leave 1 usable model\\.",
        ),
        # Retired and unpriced models do not count, because the router would refuse them.
        (chosen(models={"dust/retired", "dust/unpriced"}), "leave 0 usable models"),
        (chosen(models={"acme/big"}, blocked={"acme/big"}), "leave 0 usable models"),
    ],
)
def test_a_choice_that_cannot_work_is_refused(choice: Preferences, message: str) -> None:
    with pytest.raises(ApiError, match=message) as refused:
        check(choice, CARDS)
    assert refused.value.status == 400


@pytest.mark.parametrize(
    ("choice", "expected"),
    [
        (chosen(blocked={"cube/plain"}), set()),
        (chosen(models={"bolt/fast", "acme/big", "acme/small"}), set()),
        (chosen(models={"acme/big", "acme/small"}), {"ONE_COMPANY"}),
        (chosen(models={"acme/small", "bolt/fast"}), {"SIMILAR_PRICES"}),
        (chosen(models={"bolt/plain", "cube/plain"}), {"NO_IMAGES", "NO_FILES", "NO_TOOLS"}),
        (
            chosen(models={"acme/big", "acme/small", "cube/plain"}, blocked={"cube/plain"}),
            {"LISTED_AND_BLOCKED", "ONE_COMPANY"},
        ),
    ],
)
def test_a_choice_with_a_catch_gets_a_warning(choice: Preferences, expected: set[str]) -> None:
    found = check(choice, CARDS)
    assert codes(found) == expected
    assert all(w["message"].endswith(".") for w in found)


def test_nothing_chosen_means_nothing_to_warn_about() -> None:
    plain = [card("cube/plain", reads=["text"], tools=False)]
    assert check(Preferences("save"), plain) == []


def test_free_models_count_as_the_same_price() -> None:
    free = [card("acme/a", 0), card("bolt/b", 0)]
    assert codes(check(chosen(models={"acme/a", "bolt/b"}), free)) == {"SIMILAR_PRICES"}


# --- Saved targets that no longer exist, and versions shared with older servers ---------------

GONE = {"kind": "provider", "id": "retired"}
LOST_GROUP = {"kind": "provider_group", "id": "lost"}
OPENAI = {"kind": "provider", "id": "openai"}


async def with_targets(world: World, mode: str, *targets: Json) -> str:
    """A workspace that saved targets this server no longer knows."""
    workspace = await world.workspace()
    saved = Preferences(connection_mode=mode, connection_targets=tuple(targets))  # type: ignore[arg-type]
    await world.store.save(workspace, saved)
    return workspace


@pytest.mark.parametrize("mode", ["only", "prefer"])
async def test_a_target_that_is_gone_does_not_stop_other_settings(world: World, mode: str) -> None:
    workspace = await with_targets(world, mode, GONE, LOST_GROUP)
    for path, headers in (
        (f"/v1/workspaces/{workspace}/routing", {"who": f"owner-{workspace}"}),
        (f"/v1/operator/workspaces/{workspace}/routing", OPERATOR),
    ):
        reply = await world.client.put(path, json={"setting": "save"}, headers=headers)
        assert reply.status_code == 200, reply.text
        assert reply.json()["connection_mode"] == mode
        assert reply.json()["connection_targets"] == [GONE, LOST_GROUP]
    kept = (await world.store.get(workspace)).connection_policy
    # An "only" list whose targets are all gone allows nothing. It never becomes "any".
    assert kept.allowed_providers == (frozenset() if mode == "only" else None)


async def test_a_gone_target_may_stay_in_a_changed_list_or_be_removed(world: World) -> None:
    workspace = await with_targets(world, "only", GONE)
    for targets in ([OPENAI, GONE], [GONE, OPENAI], [OPENAI]):
        reply = await world.put(workspace, {"connection_targets": targets})
        assert reply.status_code == 200, reply.text
        assert reply.json()["connection_targets"] == targets
    # Once removed it is new again.
    assert (await world.put(workspace, {"connection_targets": [GONE]})).status_code == 400


@pytest.mark.parametrize(
    "added",
    [
        {"kind": "provider", "id": "another"},
        LOST_GROUP,
        {"kind": "provider_group", "id": "retired"},
    ],
)
async def test_a_new_unknown_target_is_still_refused(world: World, added: Json) -> None:
    workspace = await with_targets(world, "only", GONE)
    reply = await world.put(workspace, {"connection_targets": [GONE, added]})
    assert (reply.status_code, reply.json()["code"]) == (400, "INVALID_REQUEST")
    assert [t.as_dict() for t in (await world.store.get(workspace)).connection_targets] == [GONE]


async def test_clearing_every_target_of_an_only_list_is_refused(world: World) -> None:
    workspace = await with_targets(world, "only", GONE)
    assert (await world.put(workspace, {"connection_targets": []})).status_code == 400
    assert (await world.store.get(workspace)).connection_mode == "only"


async def older_server_takes(world: World, workspace: str, version: str | None) -> bool:
    """The rule of servers from d961f70: a row's version is always its `updated_at`."""
    when = await world.access._pool.fetchval(
        "SELECT updated_at FROM core.preferences WHERE workspace_id = $1", workspace
    )
    return version == (None if when is None else when.isoformat())


async def choose_reader(world: World, workspace: str) -> None:
    async with world.store.changing(workspace) as conn:
        await world.store.save_reader(workspace, "off", None, conn)


async def test_older_and_newer_servers_agree_after_a_decision_model_save(world: World) -> None:
    workspace = await world.workspace()
    await choose_reader(world, workspace)
    shown = (await world.get(workspace)).json()["version"]
    # Read here, saved there.
    assert await older_server_takes(world, workspace, shown)
    # Read there, saved here.
    old = "1970-01-01T00:00:00+00:00"
    reply = await world.put(workspace, {"setting": "save", "version": old})
    assert reply.status_code == 200, reply.text
    # That was a real save, so both forms from before it are now stale.
    for stale in (shown, old, None):
        lost = await world.put(workspace, {"setting": "best", "version": stale})
        assert (lost.status_code, lost.json()["code"]) == (409, "CHANGED_MEANWHILE")


async def test_a_form_from_before_the_decision_model_row_is_not_stale(world: World) -> None:
    workspace = await world.workspace()
    await choose_reader(world, workspace)
    reply = await world.put(workspace, {"setting": "save", "version": None})
    assert reply.status_code == 200, reply.text


async def test_the_marker_version_does_not_pass_for_a_real_save(world: World) -> None:
    workspace = await world.workspace()
    await world.put(workspace, {"setting": "save"})
    for stale in ("1970-01-01T00:00:00+00:00", None):
        lost = await world.put(workspace, {"setting": "best", "version": stale})
        assert lost.status_code == 409
