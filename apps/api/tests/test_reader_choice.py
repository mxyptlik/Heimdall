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
from heimdall_api.preferences import Preferences, PreferenceStore, preference_routes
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

        app.include_router(preference_routes(me, lambda: access, Wishes(lambda: store, [], {})))  # type: ignore[arg-type]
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
