"""What the web pages need so that people can pick instead of type: models, sign-up and names."""

import asyncio
from collections.abc import Callable
from typing import Any

import httpx
import pytest
from fastapi import FastAPI

from heimdall_api.catalog import load_catalog
from heimdall_api.config import ConfigError, load_settings
from heimdall_api.model_list import model_list_route

from .conftest import Database, Gateway, Google, Start
from .test_step4 import (
    Browser,
    SignIn,
    address,
    browser,
    call,
    code_of,
    gateway,
    new_key,
    new_workspace,
    signed_in,
    try_sign_in,
)

__all__ = ["browser", "gateway", "signed_in"]


async def test_the_model_list_comes_a_page_at_a_time_and_can_be_searched() -> None:
    catalog = load_catalog()
    app = FastAPI()
    app.include_router(model_list_route(catalog.cards))
    transport = httpx.ASGITransport(app)
    async with httpx.AsyncClient(transport=transport, base_url="http://x") as client:

        async def page(**params: Any) -> dict[str, Any]:
            reply = await client.get("/v1/catalog", params=params)
            assert reply.status_code == 200, reply.text
            found: dict[str, Any] = reply.json()
            return found

        for sort in ("newest", "cheapest", "name"):
            names, at = [], 0
            while at is not None:
                part = await page(sort=sort, offset=at)
                assert 0 < len(part["models"]) <= 50 and part["total"] == len(catalog.cards)
                names += [m["id"] for m in part["models"]]
                at = part["next"]
            assert sorted(names) == sorted(catalog.models)
        claude = await page(search="CLAUDE opus")
        assert claude["total"] and all("opus" in m["id"] for m in claude["models"])
        free = await page(can=["free", "tools"], limit=100)
        assert free["models"]
        assert all(m["input_usd_per_million"] == 0 for m in free["models"])
        assert all({"free", "tools"} <= set(m["can"]) for m in free["models"])
        assert (await page(search="no such model")) == {"models": [], "total": 0, "next": None}
        for bad in ({"limit": 101}, {"offset": -1}, {"sort": "best"}, {"can": "fly"}):
            assert (await client.get("/v1/catalog", params=bad)).status_code == 422


async def test_anyone_can_join_only_when_sign_up_is_on(
    gateway: Gateway, google: Google, browser: Callable[[], Browser]
) -> None:
    options = (await gateway.client.get("/auth/options")).json()
    assert options == {"google": True, "sign_up": False}
    reply = await try_sign_in(google, browser(), address("stranger"))
    assert code_of(reply) == (403, "NOT_INVITED")


@pytest.mark.own_database
async def test_signing_up_gives_one_workspace_with_the_set_limit(
    start: Start, google: Google, browser: Callable[..., Browser], database: Database
) -> None:
    google.sign = google.usual
    own = await start(sign_up="0.50")
    site = str(own.client.base_url).rstrip("/")
    assert (await own.client.get("/auth/options")).json() == {"google": True, "sign_up": True}
    people = [
        httpx.AsyncClient(base_url=site, headers={"Origin": site}, timeout=30) for _ in range(3)
    ]
    email = address("new")
    try:
        # The same person twice at once, and later again, still has one workspace.
        await asyncio.gather(*(try_sign_in(google, p, email) for p in people[:2]))
        await try_sign_in(google, people[0], email)
        mine = [(await p.get("/auth/me")).json()["workspaces"] for p in people[:2]]
        assert mine[0] == mine[1] and len(mine[0]) == 1 and mine[0][0]["role"] == "owner"
        shown = (await people[0].get(f"/v1/workspaces/{mine[0][0]['id']}")).json()
        assert shown["cap"] == "0.500000000"
        key = await new_key(people[0], mine[0][0]["id"])
        assert (await call(own, key["key"])).status_code == 200

        # Someone invited joins that workspace instead of getting their own.
        guest = address("guest")
        invited = await people[0].post(
            f"/v1/workspaces/{mine[0][0]['id']}/invitations", json={"email": guest}
        )
        assert invited.status_code == 201
        await try_sign_in(google, people[2], guest)
        joined = (await people[2].get("/auth/me")).json()["workspaces"]
        assert [(w["id"], w["role"]) for w in joined] == [(mine[0][0]["id"], "developer")]

        # An address Google does not vouch for cannot join, and a busy day stops new workspaces.
        outside = await try_sign_in(google, people[2], "someone@work.example")
        assert code_of(outside) == (403, "NOT_INVITED")
        await database.rows(
            "INSERT INTO core.workspaces (id, name, cap_nanos, requests_per_minute,"
            " concurrent_requests) SELECT 'w' || n, 'w', 0, 1, 1 FROM generate_series(1, 100) n"
        )
        late = await try_sign_in(google, people[2], address("late"))
        assert code_of(late) == (429, "TOO_MANY_SIGN_UPS")
        assert not await database.rows("SELECT 1 FROM core.accounts WHERE email LIKE 'late%'")
    finally:
        for each in people:
            await each.aclose()


async def test_signing_in_again_ends_the_login_this_browser_had(
    gateway: Gateway, google: Google, signed_in: SignIn
) -> None:
    email = address("owner")
    await new_workspace(gateway, email)
    visitor, _ = await signed_in(email)
    old = dict(visitor.cookies)["heimdall"]
    await try_sign_in(google, visitor, email)
    assert (await visitor.get("/auth/me")).status_code == 200
    stolen = await gateway.client.get("/auth/me", headers={"Cookie": f"heimdall={old}"})
    assert stolen.status_code == 401


async def test_a_login_ends_when_nobody_uses_it(
    gateway: Gateway, signed_in: SignIn, database: Database
) -> None:
    email = address("owner")
    await new_workspace(gateway, email)
    visitor, me = await signed_in(email)

    async def idle(minutes: int) -> int:
        await database.rows(
            f"UPDATE core.logins SET used_at = now() - interval '{minutes} minutes'"  # noqa: S608
            f" WHERE account_id = '{me}'"
        )
        return (await visitor.get("/auth/me")).status_code

    assert await idle(119) == 200
    (row,) = await database.rows(
        f"SELECT used_at > now() - interval '1 minute' AS fresh FROM core.logins"  # noqa: S608
        f" WHERE account_id = '{me}'"
    )
    assert row["fresh"]  # using it keeps it going
    assert await idle(121) == 401


async def test_names_powers_and_filters(gateway: Gateway, signed_in: SignIn) -> None:
    email, helper = address("owner"), address("helper")
    workspace = await new_workspace(gateway, email)
    owner, _ = await signed_in(email)
    path = f"/v1/workspaces/{workspace}"
    assert (await owner.patch(path, json={"name": " Research "})).status_code == 204
    assert (await owner.get(path)).json()["name"] == "Research"
    assert (await owner.patch(path, json={"name": " "})).status_code == 400
    await owner.post(f"{path}/invitations", json={"email": helper})
    developer, _ = await signed_in(helper)
    assert (await developer.patch(path, json={"name": "x"})).status_code == 403

    # What a key can do is fixed when it is made.
    key = await new_key(owner, workspace)
    changed = await owner.patch(f"{path}/keys/{key['id']}", json={"access": "full"})
    assert changed.status_code == 400

    assert (await owner.get(f"{path}/requests/models")).json() == {"models": []}
    used = (await call(gateway, key["key"])).headers["heimdall-model"]
    assert (await owner.get(f"{path}/requests/models")).json() == {"models": [used]}
    stranger, _ = await signed_in(await _elsewhere(gateway))
    assert (await stranger.get(f"{path}/requests/models")).status_code == 404


async def _elsewhere(gateway: Gateway) -> str:
    email = address("elsewhere")
    await new_workspace(gateway, email)
    return email


def test_sign_up_needs_google_and_a_sensible_amount() -> None:
    env = {
        "HEIMDALL_DATABASE_URL": "postgresql://x/y",
        "HEIMDALL_API_KEY": "k" * 24,
        "OPENROUTER_API_KEY": "p",
        "HEIMDALL_WORKSPACE_ID": "w",
        "HEIMDALL_CAP_USD": "1",
        "HEIMDALL_SIGN_UP_CAP_USD": "1",
    }
    with pytest.raises(ConfigError, match="needs Google"):
        load_settings(env)
    google = {
        "HEIMDALL_GOOGLE_CLIENT_ID": "a",
        "HEIMDALL_GOOGLE_CLIENT_SECRET": "b",
        "HEIMDALL_PUBLIC_URL": "https://x.example",
    }
    assert load_settings(env | google).sign_up_cap_nanos == 10**9
    for bad in ("-1", "lots", "1000001"):
        with pytest.raises(ConfigError, match="HEIMDALL_SIGN_UP_CAP_USD"):
            load_settings(env | google | {"HEIMDALL_SIGN_UP_CAP_USD": bad})
