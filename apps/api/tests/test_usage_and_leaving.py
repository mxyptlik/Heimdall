"""Seeing what was used, and deleting a workspace or an account."""

import csv
import io
from collections.abc import Callable
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import httpx
import pytest

from heimdall_api import db
from heimdall_api.leaving import erase_deleted
from heimdall_api.logs import to_csv
from heimdall_api.usage import _starts

from .conftest import KEY, OPERATOR_KEY, Database, Gateway, Google, Start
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


async def join(owner: Browser, workspace: str, signed_in: SignIn, role: str) -> tuple[Browser, str]:
    email = address(role)
    sent = await owner.post(
        f"/v1/workspaces/{workspace}/invitations", json={"email": email, "role": role}
    )
    assert sent.status_code == 201
    return await signed_in(email)


async def test_usage_adds_up_by_model_key_person_and_task(
    gateway: Gateway, signed_in: SignIn, database: Database
) -> None:
    email = address("owner")
    ws = await new_workspace(gateway, email)
    owner, owner_id = await signed_in(email)
    helper, helper_id = await join(owner, ws, signed_in, "developer")
    mine, theirs = await new_key(owner, ws), await new_key(helper, ws)
    for key in (mine, mine, theirs):
        assert (await call(gateway, key["key"])).status_code == 200

    async def usage(who: httpx.AsyncClient = owner, **params: str) -> dict[str, Any]:
        reply = await who.get(f"/v1/workspaces/{ws}/usage", params=params)
        assert reply.status_code == 200, reply.text
        assert reply.headers["cache-control"] == "no-store"
        found: dict[str, Any] = reply.json()
        return found

    spent = (await owner.get(f"/v1/workspaces/{ws}")).json()["spent"]
    assert Decimal(spent) > 0
    for period, bars in (("day", 24), ("week", 7), ("month", 30), ("year", 12)):
        for by in ("model", "key", "person", "task"):
            found = await usage(period=period, by=by)
            assert found["total"]["requests"] == 3 and found["total"]["cost"] == spent
            assert len(found["steps"]) == bars
            assert found["steps"][-1]["requests"] == 3  # the bar for now is the last one
            for part in ("steps", "groups"):
                assert sum(Decimal(g["cost"]) for g in found[part]) == Decimal(spent)

    people = {g["id"]: g["requests"] for g in (await usage(by="person"))["groups"]}
    assert people == {owner_id: 2, helper_id: 1}
    keys = {g["id"]: g["requests"] for g in (await usage(by="key"))["groups"]}
    assert keys == {mine["id"]: 2, theirs["id"]: 1}
    assert (await usage(person=helper_id))["total"]["requests"] == 1
    assert (await usage(helper, key=mine["id"]))["total"]["requests"] == 2  # as in the log

    # A call whose real cost is not known counts in full, as it does against the cap.
    await database.rows(
        "UPDATE core.attempts SET state = 'unknown', held_nanos = 5000000, cost_nanos = NULL"
        f" WHERE api_key_id = '{theirs['id']}'"
    )
    assert (await usage(key=theirs["id"]))["total"]["cost"] == "0.005000000"

    # The log follows the same person, on screen and as a file.
    log = (await owner.get(f"/v1/workspaces/{ws}/requests", params={"person": helper_id})).json()
    assert [r["key"]["id"] for r in log["requests"]] == [theirs["id"]]
    saved = await owner.get(f"/v1/workspaces/{ws}/requests/csv", params={"person": owner_id})
    assert "attachment" in saved.headers["content-disposition"]
    assert saved.headers["cache-control"] == "no-store"
    assert [r["state"] for r in csv.DictReader(io.StringIO(saved.text))] == ["succeeded"] * 2

    outsider_email = address("outsider")
    await new_workspace(gateway, outsider_email)
    outsider, _ = await signed_in(outsider_email)
    for path in ("usage", "requests/csv"):
        reply = await outsider.get(f"/v1/workspaces/{ws}/{path}")
        assert code_of(reply) == (404, "NOT_FOUND")
    bad = await owner.get(f"/v1/workspaces/{ws}/usage", params={"period": "decade"})
    assert bad.status_code == 400


async def test_a_program_sees_its_own_usage(gateway: Gateway, signed_in: SignIn) -> None:
    email = address("owner")
    ws = await new_workspace(gateway, email)
    owner, _ = await signed_in(email)
    app, other = await new_key(owner, ws), await new_key(owner, ws)
    reader = (
        await owner.post(f"/v1/workspaces/{ws}/keys", json={"name": "board", "access": "read"})
    ).json()
    for key in (app, other):
        assert (await call(gateway, key["key"])).status_code == 200

    async def seen(secret: str, **params: str) -> httpx.Response:
        headers = {"Authorization": f"Bearer {secret}"}
        return await gateway.client.get("/v1/usage/history", params=params, headers=headers)

    # Asking for another key's usage does not work for a key that may only call.
    own = (await seen(app["key"], by="key", key=other["id"])).json()
    assert [g["id"] for g in own["groups"]] == [app["id"]]
    assert (await seen(reader["key"])).json()["total"]["requests"] == 2
    assert (await seen(reader["key"], by="person")).status_code == 400  # addresses stay private


def test_bars_begin_where_people_expect() -> None:
    now = datetime(2027, 1, 15, 10, 30, tzinfo=UTC)
    year = _starts("year", now)
    assert (year[0], year[-1]) == (
        datetime(2026, 2, 1, tzinfo=UTC),
        datetime(2027, 1, 1, tzinfo=UTC),
    )
    assert _starts("day", now)[0] == datetime(2027, 1, 14, 11, tzinfo=UTC)
    assert _starts("week", now)[0] == datetime(2027, 1, 9, tzinfo=UTC)


def test_a_saved_log_cannot_run_formulas() -> None:
    row = dict.fromkeys(
        ("created_at", "request_id", "state", "error", "model", "task", "input_tokens",
         "output_tokens", "cost", "reading_cost", "seconds")
    )  # fmt: skip
    text = to_csv([{**row, "requested_model": "=1+1", "key": {"name": "@SUM(A1)"}, "error": ""}])
    (read,) = csv.DictReader(io.StringIO(text))
    assert (read["requested_model"], read["key"], read["error"]) == ("'=1+1", "'@SUM(A1)", "")


async def test_deleting_a_workspace(
    gateway: Gateway, signed_in: SignIn, database: Database
) -> None:
    email = address("owner")
    ws = await new_workspace(gateway, email)
    owner, _ = await signed_in(email)
    admin, _ = await join(owner, ws, signed_in, "admin")
    key = await new_key(owner, ws)
    assert (await call(gateway, key["key"])).status_code == 200

    async def delete(who: Browser, typed: str) -> httpx.Response:
        return await who.post(f"/v1/workspaces/{ws}/delete", json={"typed": typed})

    assert code_of(await delete(admin, "Acme")) == (403, "FORBIDDEN")
    assert code_of(await delete(owner, "acme")) == (400, "INVALID_REQUEST")
    assert (await call(gateway, key["key"])).status_code == 200
    assert (await delete(owner, " Acme ")).status_code == 204

    # Out of reach at once, for people, programs and the operator.
    assert (await owner.get(f"/v1/workspaces/{ws}")).status_code == 404
    assert (await admin.get("/auth/me")).json()["workspaces"] == []
    assert (await call(gateway, key["key"])).status_code == 401
    operator = {"Authorization": f"Bearer {OPERATOR_KEY}"}
    listed = (await gateway.client.get("/v1/operator/workspaces", headers=operator)).json()
    assert ws not in [w["id"] for w in listed["workspaces"]]
    changed = await gateway.client.patch(
        f"/v1/operator/workspaces/{ws}", json={"status": "active"}, headers=operator
    )
    assert changed.status_code == 404

    # Erased later, once no call needs its rows.
    async def left() -> int:
        await erase_deleted(pool)
        rows = await database.rows(f"SELECT 1 FROM core.workspaces WHERE id = '{ws}'")
        return len(rows)

    pool = await db.connect(database.url)
    try:
        assert await left() == 1
        await database.rows(
            f"UPDATE core.workspaces SET deleted_at = now() - interval '1 hour' WHERE id = '{ws}'"
        )
        set_state = "UPDATE core.attempts SET state = '{}' WHERE workspace_id = '" + ws + "'"
        await database.rows(set_state.format("held"))
        assert await left() == 1
        await database.rows(set_state.format("settled"))
        assert await left() == 0
        for table in ("requests", "attempts", "api_keys", "key_events", "tasks", "members"):
            rows = await database.rows(
                f"SELECT 1 FROM core.{table} WHERE workspace_id = '{ws}'"  # noqa: S608
            )
            assert not rows, table
    finally:
        await pool.close()


async def test_every_table_of_a_workspace_is_erased(database: Database, gateway: Gateway) -> None:
    """A table added later must be erased too, or deleting would fail or leave something."""
    from heimdall_api.leaving import _ERASE

    rows = await database.rows(
        "SELECT table_name AS name FROM information_schema.columns"
        " WHERE table_schema = 'core' AND column_name = 'workspace_id'"
    )
    erased = " ".join(_ERASE)
    assert rows and all(f"DELETE FROM core.{r['name']} " in erased for r in rows)


async def test_the_servers_own_workspace_cannot_be_deleted(
    gateway: Gateway, signed_in: SignIn, database: Database
) -> None:
    email = address("owner")
    await new_workspace(gateway, email)
    owner, me = await signed_in(email)
    await database.rows(
        "INSERT INTO core.members (workspace_id, account_id, role)"
        f" VALUES ('shared', '{me}', 'owner')"
    )
    reply = await owner.post("/v1/workspaces/shared/delete", json={"typed": "shared"})
    assert code_of(reply) == (409, "SET_BY_ENVIRONMENT")
    assert (await call(gateway, KEY)).status_code == 200
    await database.rows("DELETE FROM core.members WHERE workspace_id = 'shared'")


async def test_deleting_an_account(gateway: Gateway, signed_in: SignIn, database: Database) -> None:
    email = address("owner")
    ws = await new_workspace(gateway, email)
    owner, owner_id = await signed_in(email)
    helper, _ = await join(owner, ws, signed_in, "admin")
    key = await new_key(owner, ws)
    assert (await call(gateway, key["key"])).status_code == 200

    async def leave(who: Browser, typed: str) -> httpx.Response:
        return await who.post("/auth/delete-account", json={"typed": typed})

    assert code_of(await leave(owner, "someone@else.example")) == (400, "INVALID_REQUEST")
    refused = await leave(owner, email)
    assert code_of(refused) == (409, "LAST_OWNER") and "Acme" in refused.json()["error"]["message"]
    assert (await call(gateway, key["key"])).status_code == 200  # nothing was half done

    members = (await owner.get(f"/v1/workspaces/{ws}/members")).json()["members"]
    other = next(m["id"] for m in members if m["id"] != owner_id)
    named = await owner.patch(f"/v1/workspaces/{ws}/members/{other}", json={"role": "owner"})
    assert named.status_code == 204
    assert (await leave(owner, email.upper())).status_code == 204
    assert (await owner.get("/auth/me")).status_code == 401
    assert (await call(gateway, key["key"])).status_code == 401
    assert not await database.rows(f"SELECT 1 FROM core.accounts WHERE id = '{owner_id}'")

    # What the workspace spent stays in its records, without the person.
    usage = (await helper.get(f"/v1/workspaces/{ws}/usage", params={"by": "person"})).json()
    assert [(g["id"], g["requests"]) for g in usage["groups"]] == [(None, 2)]


async def test_every_mention_of_a_person_is_removed(database: Database, gateway: Gateway) -> None:
    """A table added later that names a person must be handled when they delete their account."""
    rows = await database.rows(
        "SELECT conrelid::regclass::text AS name FROM pg_constraint"
        " WHERE contype = 'f' AND confrelid = 'core.accounts'::regclass"
    )
    assert {r["name"] for r in rows} == {
        "core.api_keys",
        "core.connections",
        "core.invitations",
        "core.key_events",
        "core.logins",
        "core.members",
        "core.preferences",
    }


@pytest.mark.own_database
async def test_starting_over_does_not_give_more_to_spend(
    start: Start, google: Google, browser: Callable[..., Browser], database: Database
) -> None:
    google.sign = google.usual
    own = await start(sign_up="0.50")
    site = str(own.client.base_url).rstrip("/")
    async with httpx.AsyncClient(base_url=site, headers={"Origin": site}, timeout=30) as visitor:
        email = address("again")

        async def mine() -> list[dict[str, Any]]:
            found: list[dict[str, Any]] = (await visitor.get("/auth/me")).json()["workspaces"]
            return found

        await try_sign_in(google, visitor, email)
        (first,) = await mine()
        gone = await visitor.post(
            f"/v1/workspaces/{first['id']}/delete", json={"typed": first["name"]}
        )
        assert gone.status_code == 204
        await try_sign_in(google, visitor, email)
        assert await mine() == []
        gone = await visitor.post("/auth/delete-account", json={"typed": email})
        assert gone.status_code == 204
        refused = await try_sign_in(google, visitor, email)
        assert code_of(refused) == (403, "SIGNED_UP_RECENTLY")
        await database.rows("UPDATE core.sign_ups SET at = now() - interval '31 days'")
        pool = await db.connect(database.url)
        try:
            await erase_deleted(pool)
        finally:
            await pool.close()
        await try_sign_in(google, visitor, email)
        assert len(await mine()) == 1
