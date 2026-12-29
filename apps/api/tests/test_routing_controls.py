"""Model/provider selection controls, trees, options and key narrowing."""

import time
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Annotated, Any, cast

import httpx
import pytest
from fastapi import FastAPI, Header, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from heimdall_api import db, model_tree
from heimdall_api.access import Access, Key, Limits, Person
from heimdall_api.connection_policy import (
    ConnectionTarget,
    public_provider_groups,
)
from heimdall_api.connection_routes import connection_routes
from heimdall_api.connections import ConnectionStore
from heimdall_api.errors import ApiError, invalid
from heimdall_api.keys import key_routes
from heimdall_api.model_tree import (
    ModelTreeError,
    build_tree,
    catalog_tree_route,
    expand_selection,
)
from heimdall_api.people import Wishes
from heimdall_api.policy import key_narrowing
from heimdall_api.preferences import (
    Preferences,
    PreferenceStore,
    operator_preference_routes,
    preference_routes,
)

from .conftest import Database, new_database

Json = dict[str, Any]
OPERATOR = {"operator": "yes"}
SEED = "routing-controls-secret-for-tests-0001"

OPUS = "anthropic/claude-opus-5.6"
OPUS_FREE = "anthropic/claude-opus-5.6:free"
SONNET = "anthropic/claude-sonnet-5.6"
HAIKU = "anthropic/claude-haiku-5.5"
GPT = "openai/gpt-6.2-sol"
GPT5 = "openai/gpt-5"
GEMINI = "google/gemini-3.8-flash"
DEEPSEEK = "deepseek/deepseek-v4.1-flash"


def card(
    model_id: str,
    family: str,
    *,
    price: float = 1.0,
    variant: str | None = None,
    name: str | None = None,
) -> Json:
    return {
        "model_id": model_id,
        "version": None,
        "name": name or model_id,
        "provider": model_id.split("/")[0],
        "family": family,
        "variant": variant,
        "is_router": False,
        "released": "2026-01-01",
        "listed": "2026-01-01",
        "retires": None,
        "knowledge_cutoff": None,
        "open_weight": False,
        "limits": {"context_window": 100_000, "max_output": 8000},
        "modality": {"input": ["text", "image", "file"], "output": ["text"]},
        "supports": {"tools": True, "structured_output": True},
        "price_usd_per_million": {"input": price, "output": price, "long_prompt": []},
        "hosts": [],
        "scores": [],
        "read_on": "2026-12-22",
    }


CARDS: list[Json] = [
    card(OPUS, "claude", price=10, name="Claude Opus 5.6"),
    card(OPUS_FREE, "claude", price=0, variant="free", name="Claude Opus 5.6 (free)"),
    card(SONNET, "claude", price=8, name="Claude Sonnet 5.6"),
    card(HAIKU, "claude-haiku", price=1, name="Claude Haiku 5.5"),
    card(GPT, "gpt", price=5, name="GPT-6.2 Sol"),
    card(GPT5, "gpt", price=2, name="GPT-5"),
    card(GEMINI, "gemini", price=1, name="Gemini 3.8 Flash"),
    card(DEEPSEEK, "deepseek", price=1, name="DeepSeek V4.1 Flash"),
]


@dataclass
class World:
    database: Database
    pool: db.Database
    access: Access
    store: PreferenceStore
    client: httpx.AsyncClient
    cards: list[Json]
    people: dict[str, Person] = field(default_factory=dict)

    async def workspace(self) -> str:
        made = await self.access.create_workspace(
            "Acme", "owner@a.example", Limits(1_000_000, 1000, 1000)
        )
        for role in ("owner", "admin", "developer", "viewer"):
            await self.join(made, role, f"{role}-{made}")
        return made

    async def join(self, workspace: str, role: str, name: str) -> Person:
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

    def name(self, workspace: str, who: str) -> str:
        return who if who in self.people else f"{who}-{workspace}"

    def headers(self, workspace: str, who: str) -> dict[str, str]:
        return {"who": self.name(workspace, who)}

    async def get(self, workspace: str, who: str = "owner") -> httpx.Response:
        return await self.client.get(
            f"/v1/workspaces/{workspace}/routing", headers=self.headers(workspace, who)
        )

    async def put(self, workspace: str, body: Json, who: str = "owner") -> httpx.Response:
        return await self.client.put(
            f"/v1/workspaces/{workspace}/routing",
            json=body,
            headers=self.headers(workspace, who),
        )

    async def options(self, workspace: str, who: str = "owner") -> httpx.Response:
        return await self.client.get(
            f"/v1/workspaces/{workspace}/routing/options", headers=self.headers(workspace, who)
        )

    async def tree(self, who: str | None = None) -> httpx.Response:
        name = who or next(iter(self.people))
        return await self.client.get("/v1/catalog/tree", headers={"who": name})

    async def key_options(self, workspace: str, who: str = "owner") -> httpx.Response:
        return await self.client.get(
            f"/v1/workspaces/{workspace}/keys/options", headers=self.headers(workspace, who)
        )

    async def create_key(self, workspace: str, body: Json, who: str = "owner") -> httpx.Response:
        return await self.client.post(
            f"/v1/workspaces/{workspace}/keys",
            json={"name": "app", **body},
            headers=self.headers(workspace, who),
        )

    async def patch_key(
        self, workspace: str, key: str, body: Json, who: str = "owner"
    ) -> httpx.Response:
        return await self.client.patch(
            f"/v1/workspaces/{workspace}/keys/{key}",
            json=body,
            headers=self.headers(workspace, who),
        )


@pytest.fixture(scope="module")
async def world() -> AsyncIterator[World]:
    async with new_database() as database:
        pool = await db.connect(database.url)
        await db.migrate(pool)
        app, access, store = FastAPI(), Access(pool), PreferenceStore(pool)
        cards = list(CARDS)

        @app.exception_handler(ApiError)
        async def on_api_error(_: Request, exc: ApiError) -> JSONResponse:
            return JSONResponse({"code": exc.code, "message": exc.message}, exc.status)

        @app.exception_handler(RequestValidationError)
        async def on_bad_input(_: Request, __: RequestValidationError) -> JSONResponse:
            error = invalid("The request is not in the expected form.")
            return JSONResponse({"code": error.code, "message": error.message}, error.status)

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
        known = frozenset(str(item["model_id"]) for item in cards)
        app.include_router(
            key_routes(
                me,
                lambda: access,
                known,
                preferences=lambda: store,
                cards=cards,
            )
        )
        connections = ConnectionStore(pool, SEED)
        app.include_router(connection_routes(me, lambda: access, lambda: connections))
        app.include_router(catalog_tree_route(me, cards))
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            found = World(database, pool, access, store, client, cards)
            try:
                yield found
            finally:
                pass
        await pool.close()


def codes(warnings: list[dict[str, str]]) -> set[str]:
    return {warning["code"] for warning in warnings}


# --- Tree ------------------------------------------------------------------------------------


async def test_catalog_tree_nests_makers_families_and_keeps_variants_as_leaves(
    world: World,
) -> None:
    await world.workspace()
    reply = await world.tree()
    assert reply.status_code == 200, reply.text
    body = reply.json()
    assert set(body) == {"makers", "leaf_ids", "warnings"}
    makers = {maker["id"]: maker for maker in body["makers"]}
    assert set(makers) == {"anthropic", "openai", "google", "deepseek"}
    anthropic = makers["anthropic"]
    assert anthropic["leaf_ids"] == sorted([OPUS, OPUS_FREE, SONNET, HAIKU])
    families = {family["id"]: family for family in anthropic["families"]}
    assert set(families) == {"claude", "claude-haiku"}
    claude = families["claude"]
    assert claude["leaf_ids"] == sorted([OPUS, OPUS_FREE, SONNET])
    assert [leaf["id"] for leaf in claude["models"]] == sorted([OPUS, OPUS_FREE, SONNET])
    variant = next(leaf for leaf in claude["models"] if leaf["id"] == OPUS_FREE)
    assert variant["variant"] == "free" and variant["name"] == "Claude Opus 5.6 (free)"
    assert body["leaf_ids"] == sorted([OPUS, OPUS_FREE, SONNET, HAIKU, GPT, GPT5, GEMINI, DEEPSEEK])
    assert (await world.tree("nobody")).status_code == 401


def test_build_tree_is_deterministic_and_uses_maker_and_family_ids() -> None:
    first = build_tree(CARDS)
    second = build_tree(list(reversed(CARDS)))
    assert first == second
    maker = next(m for m in first["makers"] if m["id"] == "openai")
    assert maker["leaf_ids"] == sorted([GPT, GPT5])
    assert maker["families"][0]["maker"] == "openai"


def test_expand_selection_builds_indexes_once_dedupes_and_bounds_work(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original = model_tree._indexes
    calls = 0

    def counted(cards: Any) -> Any:
        nonlocal calls
        calls += 1
        return original(cards)

    monkeypatch.setattr(model_tree, "_indexes", counted)
    started = time.thread_time()  # Processor time: a busy machine does not count.
    expansion = expand_selection(CARDS, families=["claude"] * 15_000)
    elapsed = time.thread_time() - started
    assert calls == 1
    assert expansion.leaves == frozenset({OPUS, OPUS_FREE, SONNET})
    assert expansion.warnings == ()
    assert elapsed < 2.0

    with pytest.raises(ModelTreeError, match="at most 2 entries"):
        expand_selection(CARDS, makers=["anthropic"], limit=2)
    with pytest.raises(ModelTreeError, match="at most 2 entries"):
        expand_selection(CARDS, models=[OPUS, GPT, GEMINI], limit=2)
    many = [card(f"maker/model-{n}", "family") for n in range(201)]
    with pytest.raises(ModelTreeError, match="at most 200 entries"):
        expand_selection(many, makers=["maker"])
    with pytest.raises(ModelTreeError, match="no maker named"):
        expand_selection(CARDS, makers=["nobody"])
    with pytest.raises(ModelTreeError, match="no family named"):
        expand_selection(CARDS, families=["nobody"])


# --- Preferences PUT compatibility and validation -------------------------------------------


async def test_default_routing_shows_new_policy_fields(world: World) -> None:
    workspace = await world.workspace()
    body = (await world.get(workspace)).json()
    assert body["model_mode"] == "auto"
    assert body["pinned_model"] is None
    assert body["connection_mode"] == "any"
    assert body["connection_targets"] == []
    assert body["models"] == []


async def test_put_preserves_omitted_new_fields_and_maps_legacy_models(
    world: World,
) -> None:
    workspace = await world.workspace()
    saved = await world.put(
        workspace,
        {
            "setting": "save",
            "models": [OPUS, GPT],
            "blocked": [],
            "no_training": False,
            "connection_mode": "prefer",
            "connection_targets": [
                {"kind": "provider_group", "id": "opencode"},
                {"kind": "provider", "id": "openai"},
            ],
        },
    )
    assert saved.status_code == 200, saved.text
    shown = saved.json()
    assert (shown["model_mode"], shown["models"]) == ("only", sorted([OPUS, GPT]))
    assert shown["connection_mode"] == "prefer"
    assert shown["connection_targets"] == [
        {"kind": "provider_group", "id": "opencode"},
        {"kind": "provider", "id": "openai"},
    ]

    # Omitted models and the new fields keep their stored values.
    changed = await world.put(workspace, {"setting": "best"})
    assert changed.status_code == 200, changed.text
    body = changed.json()
    assert body["setting"] == "best"
    assert body["models"] == sorted([OPUS, GPT])
    assert body["model_mode"] == "only"
    assert body["connection_mode"] == "prefer"
    assert body["connection_targets"] == [
        {"kind": "provider_group", "id": "opencode"},
        {"kind": "provider", "id": "openai"},
    ]
    stored = await world.store.get(workspace)
    assert stored == Preferences(
        setting="best",
        models=frozenset({OPUS, GPT}),
        version=stored.version,
        connection_mode="prefer",
        connection_targets=(
            ConnectionTarget("provider_group", "opencode"),
            ConnectionTarget("provider", "openai"),
        ),
    )

    # Explicit empty legacy models means auto, while new fields stay stored.
    cleared = await world.put(workspace, {"models": []})
    assert cleared.status_code == 200, cleared.text
    body = cleared.json()
    assert (body["model_mode"], body["models"]) == ("auto", [])
    assert body["connection_mode"] == "prefer"


async def test_policy_only_put_preserves_privacy_blocked_list_and_setting(
    world: World,
) -> None:
    workspace = await world.workspace()
    initial = await world.put(
        workspace,
        {
            "setting": "save",
            "models": [OPUS, GPT, GEMINI],
            "blocked": [GPT],
            "no_training": True,
        },
    )
    assert initial.status_code == 200, initial.text
    changed = await world.put(
        workspace,
        {
            "connection_mode": "only",
            "connection_targets": [{"kind": "provider", "id": "openai"}],
        },
    )
    assert changed.status_code == 200, changed.text
    body = changed.json()
    assert body["setting"] == "save"
    assert body["models"] == sorted([OPUS, GPT, GEMINI])
    assert body["blocked"] == [GPT]
    assert body["no_training"] is True
    assert body["connection_mode"] == "only"
    assert body["connection_targets"] == [{"kind": "provider", "id": "openai"}]

    explicit = await world.put(workspace, {"setting": "best", "blocked": [], "no_training": False})
    assert explicit.status_code == 200, explicit.text
    body = explicit.json()
    assert body["setting"] == "best"
    assert body["models"] == sorted([OPUS, GPT, GEMINI])
    assert body["blocked"] == []
    assert body["no_training"] is False
    assert body["connection_mode"] == "only"
    assert body["connection_targets"] == [{"kind": "provider", "id": "openai"}]


@pytest.mark.parametrize("field", ["models", "blocked", "makers", "families"])
async def test_oversized_choice_lists_are_refused_before_expansion(
    world: World, field: str
) -> None:
    workspace = await world.workspace()
    reply = await world.put(workspace, {field: [OPUS] * 201})
    assert reply.status_code == 400, (field, reply.text)


async def test_oversized_connection_targets_are_refused(world: World) -> None:
    workspace = await world.workspace()
    reply = await world.put(
        workspace,
        {
            "connection_mode": "only",
            "connection_targets": [{"kind": "provider", "id": "openai"}] * 201,
        },
    )
    assert reply.status_code == 400, reply.text


async def test_pinned_stored_with_legacy_models_preserves_or_refuses(world: World) -> None:
    workspace = await world.workspace()
    pinned = await world.put(workspace, {"pinned_model": OPUS, "models": []})
    assert pinned.status_code == 200, pinned.text
    assert pinned.json()["model_mode"] == "pinned"
    assert pinned.json()["pinned_model"] == OPUS

    same = await world.put(workspace, {"models": [OPUS]})
    assert same.status_code == 200, same.text
    assert (same.json()["model_mode"], same.json()["pinned_model"]) == ("pinned", OPUS)

    different = await world.put(workspace, {"models": [GPT]})
    assert different.status_code == 400
    assert (await world.store.get(workspace)).pinned_model == OPUS

    for body in (
        {"pinned_model": OPUS, "models": [GPT]},
        {"pinned_model": OPUS, "blocked": [OPUS]},
        {"pinned_model": "no/such"},
        {"pinned_model": OPUS, "models": [OPUS, GPT]},
    ):
        refused = await world.put(workspace, body)
        assert refused.status_code == 400, (body, refused.text)
    assert (await world.store.get(workspace)).pinned_model == OPUS


async def test_explicit_pin_can_be_cleared_and_alias_is_canonicalised(world: World) -> None:
    workspace = await world.workspace()
    saved = await world.put(workspace, {"pinned_model": "claude-opus-5.6", "models": []})
    assert saved.status_code == 200, saved.text
    assert saved.json()["pinned_model"] == OPUS
    cleared = await world.put(workspace, {"pinned_model": None, "models": [OPUS, GPT]})
    assert cleared.status_code == 200, cleared.text
    assert (cleared.json()["pinned_model"], cleared.json()["model_mode"]) == (None, "only")


async def test_connection_policy_validation(world: World) -> None:
    workspace = await world.workspace()
    refused_bodies: list[Json] = [
        {"connection_mode": "any", "connection_targets": [{"kind": "provider", "id": "openai"}]},
        {"connection_mode": "prefer", "connection_targets": []},
        {"connection_mode": "only", "connection_targets": []},
        {
            "connection_mode": "only",
            "connection_targets": [{"kind": "provider", "id": "no-such-provider"}],
        },
        {
            "connection_mode": "only",
            "connection_targets": [{"kind": "provider_group", "id": "no-such-group"}],
        },
        {
            "connection_mode": "only",
            "connection_targets": [
                {"kind": "provider", "id": "00000000-0000-0000-0000-000000000001"}
            ],
        },
        {
            "connection_mode": "only",
            "connection_targets": [{"kind": "provider_group", "id": "anthropic"}],
        },
        {
            "connection_mode": "only",
            "connection_targets": [{"kind": "maker", "id": "anthropic"}],
        },
        {
            "connection_mode": "only",
            "connection_targets": [{"kind": "provider", "id": "openai", "extra": 1}],
        },
    ]
    for body in refused_bodies:
        reply = await world.put(workspace, body)
        assert reply.status_code == 400, (body, reply.text)
    for body in (
        {"models": ["auto"]},
        {"models": ["auto:best"]},
        {"pinned_model": "auto"},
        {"pinned_model": "Claude"},
    ):
        assert (await world.put(workspace, body)).status_code == 400, body
    # Exact repeats are removed and order is kept.
    saved = await world.put(
        workspace,
        {
            "connection_mode": "only",
            "connection_targets": [
                {"kind": "provider", "id": "openai"},
                {"kind": "provider", "id": "openai"},
                {"kind": "provider_group", "id": "opencode"},
            ],
        },
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["connection_targets"] == [
        {"kind": "provider", "id": "openai"},
        {"kind": "provider_group", "id": "opencode"},
    ]


async def test_connection_mode_any_alone_auto_clears_saved_targets(world: World) -> None:
    for stored_mode in ("only", "prefer"):
        workspace = await world.workspace()
        saved = await world.put(
            workspace,
            {
                "setting": "save",
                "models": [OPUS, GPT],
                "connection_mode": stored_mode,
                "connection_targets": [{"kind": "provider", "id": "openai"}],
            },
        )
        assert saved.status_code == 200, saved.text
        cleared = await world.put(workspace, {"connection_mode": "any"})
        assert cleared.status_code == 200, cleared.text
        body = cleared.json()
        assert body["connection_mode"] == "any"
        assert body["connection_targets"] == []
        assert body["setting"] == "save"
        assert body["models"] == sorted([OPUS, GPT])

    explicit = await world.put(
        workspace,
        {
            "connection_mode": "any",
            "connection_targets": [{"kind": "provider", "id": "openai"}],
        },
    )
    assert explicit.status_code == 400, explicit.text


async def test_key_narrowing_rejects_malformed_stored_targets() -> None:
    bad = Key(
        uuid.uuid4(),
        "ws-malformed",
        connection_targets=cast(Any, ("not valid",)),
    )
    with pytest.raises(ApiError) as refused:
        key_narrowing(bad)
    assert (refused.value.status, refused.value.code) == (403, "KEY_HAS_NO_CONNECTION")
    assert "connection targets" in refused.value.message


async def test_parent_expansion_persists_leaves_and_later_children_are_not_allowed(
    world: World,
) -> None:
    workspace = await world.workspace()
    saved = await world.put(workspace, {"makers": ["anthropic"]})
    assert saved.status_code == 200, saved.text
    body = saved.json()
    assert body["model_mode"] == "only"
    assert body["models"] == sorted([OPUS, OPUS_FREE, SONNET, HAIKU])
    stored = await world.store.get(workspace)
    assert stored.models == frozenset({OPUS, OPUS_FREE, SONNET, HAIKU})

    family = await world.put(workspace, {"families": ["anthropic/claude"]})
    assert family.status_code == 200, family.text
    assert family.json()["models"] == sorted([OPUS, OPUS_FREE, SONNET])

    # A child added later is not captured by the saved leaf ids.
    new_id = "anthropic/claude-opus-5.7"
    world.cards.append(card(new_id, "claude", price=9, name="Claude Opus 5.7"))
    try:
        shown = (await world.get(workspace)).json()
        assert shown["models"] == sorted([OPUS, OPUS_FREE, SONNET])
        options = (await world.options(workspace)).json()
        assert new_id not in options["leaf_ids"]
        assert "UNCAPTURED_PARENT" in codes(options["warnings"])
        assert new_id not in (await world.store.get(workspace)).models
    finally:
        world.cards[:] = CARDS


async def test_retired_pin_stays_saved_and_reported(world: World) -> None:
    workspace = await world.workspace()
    assert (await world.put(workspace, {"pinned_model": OPUS, "models": []})).status_code == 200
    world.cards[:] = [item for item in CARDS if item["model_id"] != OPUS]
    try:
        shown = (await world.get(workspace)).json()
        assert shown["pinned_model"] == OPUS
        assert shown["model_mode"] == "pinned"
        assert OPUS in shown["no_longer_available"]
        assert "TOO_FEW_MODELS" in codes(shown["warnings"])
        options = (await world.options(workspace)).json()
        assert OPUS in options["no_longer_available"]
        assert options["leaf_ids"] == []
        assert "STALE_PARENT" in codes(options["warnings"])
        # An unrelated change that omits the pin keeps it saved and reported.
        kept = await world.put(workspace, {"setting": "best"})
        assert kept.status_code == 200, kept.text
        assert kept.json()["pinned_model"] == OPUS
    finally:
        world.cards[:] = CARDS


async def test_malformed_stored_connection_targets_fail_closed(world: World) -> None:
    workspace = await world.workspace()
    await world.pool.execute(
        "INSERT INTO core.preferences (workspace_id, connection_mode, connection_targets)"
        " VALUES ($1, 'only', '\"not valid\"'::jsonb)",
        workspace,
    )
    try:
        for reply in (
            await world.get(workspace),
            await world.put(workspace, {"models": [OPUS, GPT]}),
        ):
            assert reply.status_code == 500, reply.text
            assert reply.json()["code"] == "POLICY_INVALID"
    finally:
        await world.pool.execute("DELETE FROM core.preferences WHERE workspace_id = $1", workspace)

    saved = await world.put(workspace, {"models": [OPUS, GPT]})
    assert saved.status_code == 200, saved.text
    made = await world.create_key(workspace, {"models": [OPUS]})
    assert made.status_code == 201, made.text
    key_id, secret = made.json()["id"], made.json()["key"]
    await world.pool.execute(
        "UPDATE core.api_keys SET connection_targets = '\"not valid\"'::jsonb WHERE id = $1",
        uuid.UUID(key_id),
    )
    with pytest.raises(ApiError) as refused:
        await world.access.key_for(secret)
    assert (refused.value.status, refused.value.code) == (403, "KEY_HAS_NO_CONNECTION")


# --- Options --------------------------------------------------------------------------------


async def test_routing_options_show_allowed_tree_targets_and_roles(world: World) -> None:
    workspace = await world.workspace()
    saved = await world.put(
        workspace,
        {
            "models": [OPUS, GPT],
            "connection_mode": "only",
            "connection_targets": [
                {"kind": "provider_group", "id": "opencode"},
                {"kind": "provider", "id": "openai"},
            ],
        },
    )
    assert saved.status_code == 200, saved.text
    for role in ("owner", "admin", "developer", "viewer"):
        reply = await world.options(workspace, role)
        assert reply.status_code == 200, (role, reply.text)
    options = (await world.options(workspace)).json()
    assert options["workspace"] == workspace
    assert options["model_mode"] == "only"
    assert options["leaf_ids"] == sorted([OPUS, GPT])
    leaves = {
        leaf["id"]
        for maker in options["tree"]["makers"]
        for family in maker["families"]
        for leaf in family["models"]
    }
    assert leaves == {OPUS, GPT}
    assert options["connection_mode"] == "only"
    assert options["connection_targets"] == [
        {"kind": "provider_group", "id": "opencode"},
        {"kind": "provider", "id": "openai"},
    ]
    assert any(group["id"] == "opencode" for group in options["provider_groups"])
    choices = options["available_connection_targets"]
    assert any(item["kind"] == "provider_group" and item["id"] == "opencode" for item in choices)
    assert any(item["kind"] == "provider" and item["id"] == "openai" for item in choices)
    assert options["allowed_connection_providers"] == ["openai", "opencode-go", "opencode-zen"]

    # A person from another workspace is not a member here.
    other = await world.workspace()
    stranger_name = f"stranger-{workspace}"
    await world.join(other, "viewer", stranger_name)
    assert (
        await world.client.get(
            f"/v1/workspaces/{workspace}/routing/options", headers={"who": stranger_name}
        )
    ).status_code == 404


async def test_key_options_respect_workspace_subset_roles_and_isolation(world: World) -> None:
    workspace = await world.workspace()
    saved = await world.put(
        workspace,
        {
            "models": [OPUS, GPT],
            "connection_mode": "only",
            "connection_targets": [{"kind": "provider", "id": "openai"}],
        },
    )
    assert saved.status_code == 200, saved.text
    version = saved.json()["version"]
    options = (await world.key_options(workspace)).json()
    assert options["workspace_version"] == version
    assert options["leaf_ids"] == sorted([OPUS, GPT])
    assert options["allowed_connection_providers"] == ["openai"]
    assert [item["id"] for item in options["providers"]] == ["openai"]
    assert options["provider_groups"] == []
    assert [target["id"] for target in options["available_connection_targets"]] == ["openai"]
    assert (await world.key_options(workspace, "developer")).status_code == 200
    assert (await world.key_options(workspace, "viewer")).status_code == 403

    other = await world.workspace()
    await world.join(other, "owner", f"other-owner-{workspace}")
    stranger = f"other-owner-{workspace}"
    assert (
        await world.client.get(
            f"/v1/workspaces/{workspace}/keys/options", headers={"who": stranger}
        )
    ).status_code == 404
    text = (await world.key_options(workspace)).text
    assert "api_key" not in text and "credential" not in text and SEED not in text


# --- Key narrowing ---------------------------------------------------------------------------


async def test_key_models_and_connection_targets_are_validated_as_subsets(world: World) -> None:
    workspace = await world.workspace()
    assert (
        await world.put(
            workspace,
            {
                "models": [OPUS, GPT],
                "connection_mode": "only",
                "connection_targets": [
                    {"kind": "provider_group", "id": "opencode"},
                    {"kind": "provider", "id": "openai"},
                ],
            },
        )
    ).status_code == 200
    made = await world.create_key(
        workspace,
        {
            "models": ["claude-opus-5.6"],
            "connection_targets": [{"kind": "provider", "id": "opencode-go"}],
        },
    )
    assert made.status_code == 201, made.text
    key = made.json()
    assert key["models"] == [OPUS]
    assert key["connection_targets"] == [{"kind": "provider", "id": "opencode-go"}]
    assert key["connection_mode"] == "only"

    for body in (
        {"models": [SONNET]},
        {"models": [OPUS, SONNET]},
        {"connection_targets": [{"kind": "provider", "id": "anthropic"}]},
        {
            "connection_targets": [
                {"kind": "provider", "id": "00000000-0000-0000-0000-000000000001"}
            ]
        },
        {"connection_mode": "prefer"},
        {"connection_mode": "any", "connection_targets": [{"kind": "provider", "id": "openai"}]},
    ):
        refused = await world.create_key(workspace, body)
        assert refused.status_code == 400, (body, refused.text)

    # opencode group is allowed only when every member is workspace-allowed.
    assert (
        await world.put(
            workspace,
            {
                "models": [OPUS, GPT],
                "connection_mode": "only",
                "connection_targets": [{"kind": "provider", "id": "opencode-go"}],
            },
        )
    ).status_code == 200
    refused = await world.create_key(
        workspace,
        {"connection_targets": [{"kind": "provider_group", "id": "opencode"}]},
    )
    assert refused.status_code == 400
    single = await world.create_key(
        workspace,
        {"connection_targets": [{"kind": "provider", "id": "opencode-go"}]},
    )
    assert single.status_code == 201
    assert single.json()["connection_targets"] == [{"kind": "provider", "id": "opencode-go"}]
    assert (
        await world.put(
            workspace,
            {
                "models": [OPUS, GPT],
                "connection_mode": "only",
                "connection_targets": [{"kind": "provider_group", "id": "opencode"}],
            },
        )
    ).status_code == 200
    allowed = await world.create_key(
        workspace,
        {"connection_targets": [{"kind": "provider_group", "id": "opencode"}]},
    )
    assert allowed.status_code == 201
    assert allowed.json()["connection_targets"] == [{"kind": "provider_group", "id": "opencode"}]


async def test_key_patch_is_partial_and_preserves_omitted_fields(world: World) -> None:
    workspace = await world.workspace()
    assert (
        await world.put(
            workspace,
            {
                "models": [OPUS, GPT],
                "connection_mode": "only",
                "connection_targets": [{"kind": "provider", "id": "openai"}],
            },
        )
    ).status_code == 200
    made = await world.create_key(
        workspace,
        {
            "models": [OPUS, GPT],
            "connection_targets": [{"kind": "provider", "id": "openai"}],
        },
    )
    assert made.status_code == 201, made.text
    key_id = made.json()["id"]
    changed = await world.patch_key(workspace, key_id, {"models": [OPUS]})
    assert changed.status_code == 200, changed.text
    assert changed.json()["models"] == [OPUS]
    assert changed.json()["connection_targets"] == [{"kind": "provider", "id": "openai"}]
    changed = await world.patch_key(workspace, key_id, {"connection_targets": []})
    assert changed.status_code == 200, changed.text
    assert changed.json()["models"] == [OPUS]
    assert changed.json()["connection_targets"] == []
    assert changed.json()["connection_mode"] == "inherit"
    again = await world.patch_key(workspace, key_id, {"limit_usd": "1.00"})
    assert again.status_code == 200
    assert again.json()["models"] == [OPUS]
    assert again.json()["connection_targets"] == []


async def test_key_models_exclude_workspace_blocked_models_and_variants(
    world: World,
) -> None:
    workspace = await world.workspace()
    saved = await world.put(
        workspace,
        {
            "models": [OPUS, OPUS_FREE, SONNET, GPT],
            "blocked": [OPUS],
        },
    )
    assert saved.status_code == 200, saved.text
    options = (await world.key_options(workspace)).json()
    assert options["leaf_ids"] == sorted([SONNET, GPT])

    for body in ({"models": [OPUS]}, {"models": [OPUS_FREE]}, {"models": [OPUS, SONNET]}):
        refused = await world.create_key(workspace, body)
        assert refused.status_code == 400, (body, refused.text)
        assert "outside the workspace's allowed models" in refused.text

    accepted = await world.create_key(workspace, {"models": [SONNET, GPT]})
    assert accepted.status_code == 201, accepted.text
    assert set(accepted.json()["models"]) <= set(options["leaf_ids"])


async def test_key_connection_mode_only_needs_targets_and_any_clears_them(
    world: World,
) -> None:
    workspace = await world.workspace()
    for body in (
        {"connection_mode": "only"},
        {"connection_mode": "only", "connection_targets": []},
        {"connection_mode": "prefer"},
    ):
        refused = await world.create_key(workspace, body)
        assert refused.status_code == 400, (body, refused.text)

    made = await world.create_key(
        workspace,
        {
            "connection_mode": "only",
            "connection_targets": [{"kind": "provider", "id": "openai"}],
        },
    )
    assert made.status_code == 201, made.text
    key = made.json()
    key_id = key["id"]
    assert key["connection_mode"] == "only"
    assert key["connection_targets"] == [{"kind": "provider", "id": "openai"}]

    kept = await world.patch_key(workspace, key_id, {"connection_mode": "only"})
    assert kept.status_code == 200, kept.text
    assert kept.json()["connection_mode"] == "only"
    assert kept.json()["connection_targets"] == [{"kind": "provider", "id": "openai"}]

    cleared = await world.patch_key(workspace, key_id, {"connection_mode": "any"})
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["connection_targets"] == []
    assert cleared.json()["connection_mode"] == "inherit"

    refused_patch = await world.patch_key(workspace, key_id, {"connection_mode": "only"})
    assert refused_patch.status_code == 400, refused_patch.text
    narrowed = await world.patch_key(
        workspace,
        key_id,
        {"connection_targets": [{"kind": "provider", "id": "openai"}]},
    )
    assert narrowed.status_code == 200, narrowed.text
    assert narrowed.json()["connection_mode"] == "only"
    assert narrowed.json()["connection_targets"] == [{"kind": "provider", "id": "openai"}]
    refused_any = await world.patch_key(
        workspace,
        key_id,
        {
            "connection_mode": "any",
            "connection_targets": [{"kind": "provider", "id": "openai"}],
        },
    )
    assert refused_any.status_code == 400, refused_any.text
    kept = (
        await world.client.get(
            f"/v1/workspaces/{workspace}/keys",
            headers=world.headers(workspace, "owner"),
        )
    ).json()["keys"]
    shown = next(item for item in kept if item["id"] == key_id)
    assert shown["connection_mode"] == "only"
    assert shown["connection_targets"] == [{"kind": "provider", "id": "openai"}]


async def test_connections_list_exposes_opencode_group(world: World) -> None:
    workspace = await world.workspace()
    reply = await world.client.get(
        f"/v1/workspaces/{workspace}/connections", headers=world.headers(workspace, "owner")
    )
    assert reply.status_code == 200, reply.text
    assert reply.json()["provider_groups"] == public_provider_groups()
    group = reply.json()["provider_groups"][0]
    assert group["id"] == "opencode"
    assert group["providers"] == ["opencode-go", "opencode-zen"]
