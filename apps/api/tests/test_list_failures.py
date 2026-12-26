"""What a workspace member is told about the reading of each connection's own model list.

Providers are a mock transport. No request leaves the machine.
"""

from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest

from heimdall_api import workspace_lists as wl
from heimdall_api.access import Access
from heimdall_api.people import Person

from .test_connections import make_app
from .test_workspace_lists import KEY_A, KEY_B, World, models, world

__all__ = ["world"]


@dataclass
class Served:
    world: World
    client: httpx.AsyncClient
    people: dict[str, Person]

    async def member(self, workspace: str, role: str = "viewer") -> str:
        name = f"{role}-{workspace}"
        account = await self.world.pool.fetchval(
            "INSERT INTO core.accounts (issuer, subject, email) VALUES ('test', $1, 'x')"
            " RETURNING id",
            name,
        )
        await self.world.pool.execute(
            "INSERT INTO core.members (workspace_id, account_id, role) VALUES ($1, $2, $3)",
            workspace,
            account,
            role,
        )
        self.people[name] = Person(account, "x")
        return name

    async def get(self, workspace: str, who: str) -> httpx.Response:
        return await self.client.get(
            f"/v1/workspaces/{workspace}/connections", headers={"who": who}
        )

    async def states(self, workspace: str, who: str) -> list[Any]:
        reply = await self.get(workspace, who)
        assert reply.status_code == 200, reply.text
        return [each["model_list"] for each in reply.json()["connections"]]


@pytest.fixture
async def served(world: World) -> AsyncIterator[Served]:
    # The route compares with the real time.
    world.now = datetime.now(UTC) - timedelta(days=30)
    people: dict[str, Person] = {}
    app = make_app(Access(world.pool), world.store, people)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        yield Served(world, client, people)


async def test_a_member_sees_the_code_and_it_clears_on_success(served: Served) -> None:
    world = served.world
    await world.connect("ws-a")
    who = await served.member("ws-a")
    assert await served.states("ws-a", who) == [None]

    world.handler = lambda request: httpx.Response(401, text=f"bad key {KEY_A} PROVIDERTEXT")
    world.now = datetime.now(UTC)
    assert await world.tick(timedelta()) == 1
    reply = await served.get("ws-a", who)
    assert await served.states("ws-a", who) == [
        {"last_read": None, "error": "key_refused", "out_of_date": False}
    ]
    assert KEY_A not in reply.text
    assert "PROVIDERTEXT" not in reply.text

    world.handler = lambda request: models("gpt-a")
    assert await world.tick() == 1
    assert await served.states("ws-a", who) == [
        {"last_read": world.now.isoformat(), "error": None, "out_of_date": False}
    ]


async def test_an_old_list_is_out_of_date(served: Served) -> None:
    world = served.world
    await world.connect("ws-a")
    who = await served.member("ws-a")
    world.now = datetime.now(UTC) - wl.KEPT_FOR - timedelta(minutes=1)
    assert await world.tick(timedelta()) == 1
    assert await served.states("ws-a", who) == [
        {"last_read": world.now.isoformat(), "error": None, "out_of_date": True}
    ]


async def test_an_unexpected_exception_is_recorded_without_its_text(
    served: Served, monkeypatch: pytest.MonkeyPatch
) -> None:
    world = served.world
    await world.connect("ws-a")
    who = await served.member("ws-a")

    async def broken(*_: object) -> None:
        raise RuntimeError(f"PROVIDERTEXT {KEY_A}")

    monkeypatch.setattr(world.refresher, "_read", broken)
    assert await world.tick(timedelta()) == 1
    reply = await served.get("ws-a", who)
    assert reply.json()["connections"][0]["model_list"]["error"] == "bad_reply"
    assert "PROVIDERTEXT" not in reply.text


async def test_another_workspace_sees_nothing(served: Served) -> None:
    world = served.world
    await world.connect("ws-a", key=KEY_A)
    await world.connect("ws-b", key=KEY_B)
    a = await served.member("ws-a")
    b = await served.member("ws-b")
    world.handler = lambda request: (
        httpx.Response(401)
        if request.headers["authorization"] == f"Bearer {KEY_A}"
        else models("gpt-b")
    )
    world.now = datetime.now(UTC)
    assert await world.tick(timedelta()) == 2
    assert [each["error"] for each in await served.states("ws-a", a)] == ["key_refused"]
    assert [each["error"] for each in await served.states("ws-b", b)] == [None]
    assert (await served.get("ws-a", b)).status_code == 404
    lists = wl.WorkspaceLists(world.pool)
    assert len(await lists.states("ws-a", world.now)) == 1
    assert await lists.states("ws-none", world.now) == {}
