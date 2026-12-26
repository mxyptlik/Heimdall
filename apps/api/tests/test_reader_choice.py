"""Each workspace's choice of decision model, against real PostgreSQL."""

import types
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from decimal import Decimal
from typing import Annotated, Any

import httpx
import pytest
from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

from heimdall_api import db
from heimdall_api.access import Access, Limits, Person
from heimdall_api.config import ConfigError, _reader_choices
from heimdall_api.errors import ApiError
from heimdall_api.generate import Answers
from heimdall_api.people import Wishes
from heimdall_api.preferences import (
    Preferences,
    PreferenceStore,
    operator_preference_routes,
    preference_routes,
)
from heimdall_api.reader import Readers, TaskReading

from .conftest import new_database


class Reader:
    def __init__(self, model: str) -> None:
        self.model, self.input_usd_per_million = model, Decimal("0.5")
        self.read_for: list[str] = []

    async def read(self, workspace: str, *_: Any, **__: Any) -> TaskReading:
        self.read_for.append(workspace)
        return TaskReading("write", 0.9, self.model, 0)


def readers() -> Readers:
    return Readers(Reader("maker/own"), [Reader("other/decider")])  # type: ignore[arg-type,list-item]


def test_the_allowed_list_is_model_and_price_pairs() -> None:
    assert _reader_choices({}) == ()
    found = _reader_choices({"HEIMDALL_TASK_READER_CHOICES": " a/b:free=0, c/d = 0.25 ,"})
    assert [(c.model, c.input_usd_per_million) for c in found] == [
        ("a/b:free", Decimal("0")),
        ("c/d", Decimal("0.25")),
    ]
    for wrong in ("a/b", "a/b=", "=1", "off=1", "default=1", "a/b=-1", "a/b=NaN", "a=1,a=2"):
        with pytest.raises(ConfigError):
            _reader_choices({"HEIMDALL_TASK_READER_CHOICES": wrong})


@pytest.mark.parametrize(
    ("choice", "read_by", "recorded"),
    [
        (None, "maker/own", {}),
        ("off", None, {"reader_choice": "off"}),
        ("other/decider", "other/decider", {"reader_choice": "other/decider"}),
        ("gone/model", None, {"reader_choice": "gone/model", "reader_unavailable": True}),
    ],
)
async def test_only_the_chosen_model_is_asked_and_the_choice_is_recorded(
    choice: str | None, read_by: str | None, recorded: dict[str, Any]
) -> None:
    both = readers()
    answers = Answers(None, None, None, None, both, None, None, {}, None)  # type: ignore[arg-type]
    live = types.SimpleNamespace(decide=lambda *_: None)
    turns = types.SimpleNamespace(
        assistant_turns=0, tool_result_last=False, last_user_text="hello", earlier=()
    )
    ask = _Ask("auto", None, turns)
    key = types.SimpleNamespace(workspace="w", id=uuid.uuid4())
    wishes = Preferences(task_reader=choice)
    _, reading = await answers._read_task(live, key, ask, wishes, None)  # type: ignore[arg-type]
    asked = [r.model for r in (both.default, *both.offered.values()) if r.read_for]  # type: ignore[union-attr]
    assert asked == ([read_by] if read_by else [])
    assert {k: v for k, v in reading.items() if k.startswith("reader_")} == recorded
    assert (reading.get("reader", {}).get("model")) == read_by


@dataclass
class _Ask:
    model: str
    task: str | None
    turns: Any


@dataclass
class World:
    access: Access
    store: PreferenceStore
    client: httpx.AsyncClient
    app: FastAPI

    async def workspace(self) -> tuple[str, dict[str, str]]:
        made = await self.access.create_workspace("Acme", "o@a.example", Limits(1, 1, 1))
        who = {}
        for role in ("owner", "admin", "developer", "viewer"):
            account = await self.access._pool.fetchval(
                "INSERT INTO core.accounts (issuer, subject, email) VALUES ('test', $1, 'x')"
                " RETURNING id",
                f"{role}-{made}",
            )
            await self.access._pool.execute(
                "INSERT INTO core.members (workspace_id, account_id, role) VALUES ($1, $2, $3)",
                made,
                account,
                role,
            )
            who[role] = str(account)
        return made, who

    async def put(self, workspace: str, account: str, choice: str) -> httpx.Response:
        path = f"/v1/workspaces/{workspace}/routing/reader"
        return await self.client.put(path, json={"choice": choice}, headers={"who": account})

    async def shown(self, workspace: str, account: str) -> dict[str, Any]:
        path = f"/v1/workspaces/{workspace}/routing/reader"
        return (await self.client.get(path, headers={"who": account})).json()  # type: ignore[no-any-return]


@pytest.fixture(scope="module")
async def world() -> AsyncIterator[World]:
    async with new_database() as database:
        pool: db.Database = await db.connect(database.url)
        await db.migrate(pool)
        app, access, store = FastAPI(), Access(pool), PreferenceStore(pool)
        app.state.answers = types.SimpleNamespace(readers=readers())

        @app.exception_handler(ApiError)
        async def refused(_: Request, exc: ApiError) -> JSONResponse:
            return JSONResponse({"code": exc.code}, exc.status)

        def me(who: Annotated[str, Header()]) -> Person:
            return Person(uuid.UUID(who), "x")

        def operator(operator: Annotated[str, Header()] = "") -> None:
            if operator != "yes":
                raise ApiError(401, "UNAUTHENTICATED", "The operator key is required.")

        wishes = Wishes(lambda: store, [])
        app.include_router(preference_routes(me, lambda: access, wishes))
        app.include_router(operator_preference_routes(operator, wishes))
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            yield World(access, store, client, app)
        pool.terminate()


async def test_owners_and_admins_choose_and_others_only_look(world: World) -> None:
    workspace, who = await world.workspace()
    other, others = await world.workspace()
    assert await world.shown(workspace, who["viewer"]) == {
        "choice": "default",
        "default_model": "maker/own",
        "models": [{"model": "other/decider", "input_usd_per_million": "0.5"}],
        "available": True,
    }
    for role in ("developer", "viewer"):
        assert (await world.put(workspace, who[role], "off")).status_code == 403
    assert (await world.put(workspace, others["owner"], "off")).status_code == 404
    assert (await world.put(workspace, who["owner"], "not/allowed")).status_code == 400
    for role, choice in (("owner", "off"), ("admin", "other/decider"), ("owner", "default")):
        assert (await world.put(workspace, who[role], choice)).json()["choice"] == choice
        assert (await world.shown(workspace, who[role]))["choice"] == choice
    await world.put(workspace, who["owner"], "off")
    assert (await world.store.get(workspace)).task_reader == "off"
    assert (await world.store.get(other)).task_reader is None


async def test_saving_other_choices_and_the_reader_leave_each_other(world: World) -> None:
    workspace, who = await world.workspace()
    version = await world.store.save(workspace, Preferences(no_training=True))
    await world.put(workspace, who["owner"], "off")
    saved = await world.store.get(workspace)
    assert (saved.version, saved.no_training, saved.task_reader) == (version, True, "off")
    # What an older server, which does not know the column, saves leaves it alone too.
    await world.store.save(workspace, Preferences())
    assert (await world.store.get(workspace)).task_reader == "off"


async def test_a_model_taken_off_the_list_is_shown_as_unavailable(world: World) -> None:
    workspace, who = await world.workspace()
    await world.put(workspace, who["owner"], "other/decider")
    before, world.app.state.answers = world.app.state.answers, None
    try:
        shown = await world.shown(workspace, who["owner"])
    finally:
        world.app.state.answers = before
    assert (shown["choice"], shown["available"], shown["models"]) == ("other/decider", False, [])


async def test_a_first_reader_save_does_not_make_other_settings_stale(world: World) -> None:
    workspace, who = await world.workspace()
    path, headers = f"/v1/workspaces/{workspace}/routing", {"who": who["owner"]}
    seen = (await world.client.get(path, headers=headers)).json()["version"]
    assert seen is None
    await world.put(workspace, who["owner"], "off")
    # Shown as older servers show it, and the form read before the row still saves.
    shown = (await world.client.get(path, headers=headers)).json()["version"]
    assert shown == "1970-01-01T00:00:00+00:00"
    saved = await world.client.put(path, json={"version": seen}, headers=headers)
    assert saved.status_code == 200, saved.text
    version = saved.json()["version"]
    assert version is not None
    await world.put(workspace, who["owner"], "default")
    assert (await world.store.get(workspace)).version == version
    stale = await world.client.put(path, json={"version": None}, headers=headers)
    assert stale.status_code == 409


def test_the_default_model_cannot_be_listed_at_another_price() -> None:
    env = {
        "HEIMDALL_TASK_READER": "a/b",
        "HEIMDALL_TASK_READER_USD_PER_MILLION": "0.5",
    }
    same = _reader_choices({**env, "HEIMDALL_TASK_READER_CHOICES": "a/b=0.50,c/d=1"})
    assert [c.model for c in same] == ["a/b", "c/d"]
    for price in ("0", "0.6"):
        with pytest.raises(ConfigError, match="a/b.*two different prices"):
            _reader_choices({**env, "HEIMDALL_TASK_READER_CHOICES": f"a/b={price}"})


async def test_the_default_model_saved_by_name_still_works_off_the_list(world: World) -> None:
    both = readers()
    assert both.chosen("maker/own") is both.default
    workspace, who = await world.workspace()
    saved = await world.put(workspace, who["owner"], "maker/own")
    assert saved.status_code == 200, saved.text
    assert (saved.json()["choice"], saved.json()["available"]) == ("maker/own", True)


async def test_the_operator_can_see_and_set_the_reader(world: World) -> None:
    workspace, who = await world.workspace()
    path = f"/v1/operator/workspaces/{workspace}/routing/reader"
    key = {"operator": "yes"}
    for headers in ({}, {"who": who["owner"]}):
        assert (await world.client.get(path, headers=headers)).status_code == 401
        refused = await world.client.put(path, json={"choice": "off"}, headers=headers)
        assert refused.status_code == 401
    assert (await world.store.get(workspace)).task_reader is None
    put = await world.client.put(path, json={"choice": "off"}, headers=key)
    assert put.status_code == 200, put.text
    assert put.headers["cache-control"] == "no-store"
    assert (await world.client.get(path, headers=key)).json() == put.json()
    assert await world.shown(workspace, who["viewer"]) == put.json()
    assert (await world.store.get(workspace)).version == "1970-01-01T00:00:00+00:00"
    wrong = await world.client.put(path, json={"choice": "not/allowed"}, headers=key)
    assert wrong.status_code == 400
    nowhere = "/v1/operator/workspaces/ws_none/routing/reader"
    assert (await world.client.get(nowhere, headers=key)).status_code == 404
    gone = await world.client.put(nowhere, json={"choice": "off"}, headers=key)
    assert gone.status_code == 404
