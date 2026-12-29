"""API keys: what each may do, spend and use, and the log of what they did."""

import asyncio
import uuid
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest

from heimdall_api import db
from heimdall_api.access import Access, Key, Limits, digest
from heimdall_api.errors import ApiError
from heimdall_api.keys import allowed_workspace_models
from heimdall_api.ledger import (
    Ending,
    Hold,
    KeyReused,
    KeyRevoked,
    Ledger,
    Lookup,
    OverKeyLimit,
    Replay,
    Usage,
)
from heimdall_api.preferences import Preferences, narrowed
from heimdall_api.secret import START, make_secret, mistyped

from .conftest import CHAT, Database, Gateway, Upstream, new_database
from .test_step4 import (
    Browser,
    SignIn,
    address,
    browser,
    call,
    code_of,
    gateway,
    new_workspace,
    signed_in,
)

__all__ = ["browser", "gateway", "signed_in"]
COST = "0.000100000"
Json = dict[str, Any]


def test_a_key_can_be_recognised_and_checked_without_a_database() -> None:
    key = make_secret()
    assert key.startswith(START) and len(key) == len(START) + 49 and not mistyped(key)
    swapped = key[:10] + ("a" if key[10] != "a" else "b") + key[11:]
    assert mistyped(swapped) and mistyped(key[:-1]) and mistyped(START)
    assert not mistyped("hd_made_before_checksums")


def test_a_key_can_only_narrow_what_the_workspace_allows() -> None:
    key = Key(uuid.uuid4(), "w", models=frozenset({"a", "b"}))
    assert narrowed(Preferences(), key).models == {"a", "b"}
    assert narrowed(Preferences(models=frozenset({"b", "c"})), key).models == {"b"}
    # An empty overlap must never read as "any model".
    with pytest.raises(ApiError, match="can use none"):
        narrowed(Preferences(models=frozenset({"c"})), key)


def test_key_allowed_models_apply_blocks_variants_and_pins() -> None:
    known = frozenset({"x/model", "x/model:free", "y/other"})
    blocked = Preferences(
        models=frozenset({"x/model", "x/model:free", "y/other"}),
        blocked=frozenset({"x/model"}),
    )
    assert allowed_workspace_models(blocked, known) == frozenset({"y/other"})
    pinned = Preferences(pinned_model="x/model", blocked=frozenset({"y/other"}))
    assert allowed_workspace_models(pinned, known) == frozenset({"x/model"})
    pinned_blocked = Preferences(pinned_model="x/model", blocked=frozenset({"x/model"}))
    assert allowed_workspace_models(pinned_blocked, known) == frozenset()


async def make(owner: Browser, workspace: str, **limits: Any) -> Json:
    body = {"name": "app", **limits}
    made = await owner.post(f"/v1/workspaces/{workspace}/keys", json=body)
    assert made.status_code == 201, made.text
    found: Json = made.json()
    return found


async def ask(gateway: Gateway, secret: str, path: str, **params: Any) -> httpx.Response:
    headers = {"Authorization": f"Bearer {secret}"}
    return await gateway.client.get(path, headers=headers, params=params)


@pytest.fixture
async def home(gateway: Gateway, signed_in: SignIn) -> tuple[Browser, str]:
    email = address("owner")
    workspace = await new_workspace(gateway, email)
    return (await signed_in(email))[0], workspace


async def test_a_key_stops_at_its_own_limit(
    gateway: Gateway, upstream: Upstream, home: tuple[Browser, str]
) -> None:
    owner, workspace = home
    small = await make(owner, workspace, limit_usd="0", limit_period="day")
    other = await make(owner, workspace)
    assert small["limit"] == "0.000000000" and small["expires_at"] and small["access"] == "call"
    assert code_of(await call(gateway, small["key"])) == (402, "KEY_LIMIT_EXCEEDED")
    assert upstream.calls == []
    assert (await call(gateway, other["key"])).status_code == 200
    path = f"/v1/workspaces/{workspace}/keys/{small['id']}"
    raised = await owner.patch(path, json={"limit_usd": "0.5"})
    assert raised.json()["limit"] == "0.500000000" and raised.json()["limit_period"] == "day"
    assert (await call(gateway, small["key"])).status_code == 200
    own = (await ask(gateway, small["key"], "/v1/usage")).json()["key"]
    assert own["spent"] == COST and own["remaining"] == "0.499900000"
    freed = await owner.patch(path, json={"limit_usd": None})
    assert freed.json()["limit"] is None
    for bad in ("-1", "x", "1000001"):
        assert (await owner.patch(path, json={"limit_usd": bad})).status_code == 400


async def test_a_key_can_be_paused_slowed_and_replaced(
    gateway: Gateway, home: tuple[Browser, str]
) -> None:
    owner, workspace = home
    made = await make(owner, workspace, requests_per_minute=1000)
    path = f"/v1/workspaces/{workspace}/keys/{made['id']}"
    paused = (await owner.patch(path, json={"paused": True})).json()
    assert paused["status"] == "paused"
    assert code_of(await call(gateway, made["key"])) == (403, "KEY_PAUSED")
    assert (await owner.patch(path, json={"paused": False})).json()["status"] == "active"

    new = (await owner.post(f"{path}/replace", json={"grace_hours": 1})).json()
    assert new["id"] == made["id"] and new["key"] != made["key"] and new["old_key_works_until"]
    assert new["requests_per_minute"] == 1000
    for key in (made["key"], new["key"]):
        assert (await call(gateway, key)).status_code == 200
    last = (await owner.post(f"{path}/replace", json={"grace_hours": 0})).json()
    for key in (made["key"], new["key"]):
        assert code_of(await call(gateway, key)) == (401, "UNAUTHENTICATED")
    assert (await call(gateway, last["key"])).status_code == 200

    await owner.patch(path, json={"requests_per_minute": 1})
    replies = [await call(gateway, last["key"]) for _ in range(3)]
    assert 429 in {r.status_code for r in replies}
    assert (await owner.delete(path)).status_code == 204
    assert (await owner.delete(path)).status_code == 204
    assert code_of(await owner.patch(path, json={"paused": False})) == (409, "KEY_REVOKED")
    assert code_of(await owner.post(f"{path}/replace", json={})) == (409, "KEY_REVOKED")

    events = await owner.get(f"/v1/workspaces/{workspace}/key-events")
    done = [e["what"] for e in events.json()["events"]]
    assert done == ["revoked", "changed", "replaced", "replaced", "changed", "changed", "created"]
    assert not any(k["key"] in events.text for k in (made, new, last))


async def test_a_key_does_only_what_it_was_made_for(
    gateway: Gateway, home: tuple[Browser, str]
) -> None:
    owner, workspace = home
    one, two = await make(owner, workspace), await make(owner, workspace, name="two")
    reader = await make(owner, workspace, access="read")
    ids = [(await call(gateway, k["key"])).headers["heimdall-request-id"] for k in (one, two)]
    assert code_of(await call(gateway, reader["key"])) == (403, "KEY_ONLY_READS")

    async def seen(with_key: Json, **params: Any) -> list[str]:
        reply = await ask(gateway, with_key["key"], "/v1/requests", **params)
        return [r["request_id"] for r in reply.json()["requests"]]

    assert await seen(one) == ids[:1]
    assert await seen(one, key=two["id"]) == ids[:1]  # asking for another's changes nothing
    assert await seen(reader) == ids[::-1]
    theirs = f"/v1/requests/{ids[1]}"
    assert (await ask(gateway, reader["key"], theirs)).status_code == 200
    for path in (theirs, f"{theirs}/tasks"):
        assert (await ask(gateway, one["key"], path)).status_code == 404
    body = {"source": "user", "result": "success"}
    for key, status in ((one, 404), (reader, 403), (two, 204)):
        headers = {"Authorization": f"Bearer {key['key']}"}
        sent = await gateway.client.post(f"{theirs}/outcome", json=body, headers=headers)
        assert sent.status_code == status


async def test_the_log_shows_who_asked_and_what_it_cost_but_no_text(
    gateway: Gateway, home: tuple[Browser, str], signed_in: SignIn
) -> None:
    owner, workspace = home
    key = await make(owner, workspace, name="robot")
    for _ in range(3):
        assert (await call(gateway, key["key"])).status_code == 200
    path = f"/v1/workspaces/{workspace}/requests"
    first = (await owner.get(path, params={"limit": 2})).json()
    rest = (await owner.get(path, params={"limit": 2, "before": first["next"]})).json()
    rows = [*first["requests"], *rest["requests"]]
    assert len({r["request_id"] for r in rows}) == 3 and rest["next"] is None
    assert all(r["key"]["name"] == "robot" and r["cost"] == COST for r in rows)
    assert all(r["state"] == "succeeded" and r["model"] and r["reason"] for r in rows)
    whole = await owner.get(path)
    assert CHAT["messages"][0]["content"] not in whole.text

    async def count(**params: str) -> int:
        return len((await owner.get(path, params=params)).json()["requests"])

    assert await count(state="failed") == 0 and await count(model=rows[0]["model"]) == 3
    assert await count(key=str(uuid.uuid4())) == 0
    assert await count(since="2999-01-01T00:00:00Z") == 0
    one = await owner.get(f"{path}/{rows[0]['request_id']}")
    assert one.json()["cost"] == COST
    email = address("other")
    elsewhere = await new_workspace(gateway, email)
    stranger, _ = await signed_in(email)
    assert (await stranger.get(path)).status_code == 404
    wrong = f"/v1/workspaces/{elsewhere}/requests/{rows[0]['request_id']}"
    assert (await stranger.get(wrong)).status_code == 404


async def test_developers_manage_only_their_own_keys(
    gateway: Gateway, home: tuple[Browser, str], signed_in: SignIn, database: Database
) -> None:
    owner, workspace = home
    base = f"/v1/workspaces/{workspace}"
    email = address("dev")
    await owner.post(f"{base}/invitations", json={"email": email, "role": "developer"})
    developer, _ = await signed_in(email)
    theirs, mine = await make(owner, workspace), await make(developer, workspace)
    listed = (await developer.get(f"{base}/keys")).json()["keys"]
    assert [k["id"] for k in listed] == [mine["id"]]
    assert len((await owner.get(f"{base}/keys")).json()["keys"]) == 2
    for reply in (
        await developer.patch(f"{base}/keys/{theirs['id']}", json={"limit_usd": None}),
        await developer.post(f"{base}/keys/{theirs['id']}/replace", json={}),
        await developer.delete(f"{base}/keys/{theirs['id']}"),
    ):
        assert reply.status_code == 404
    assert (await developer.get(f"{base}/key-events")).status_code == 403
    assert (await owner.patch(f"{base}/keys/{mine['id']}", json={"paused": True})).is_success


# --- The ledger -------------------------------------------------------------------------------


@pytest.fixture
async def pool() -> AsyncIterator[db.Database]:
    async with new_database() as found:
        pool = await db.connect(found.url)
        await db.migrate(pool)
        yield pool
        await pool.close()


async def limited(pool: db.Database, limit: int, period: str | None) -> tuple[Ledger, str, Any]:
    name = f"w-{uuid.uuid4().hex[:8]}"
    access = Access(pool)
    await access.set_environment(name, Limits(10**9, 1000, 1000), name * 4)
    key = (await access.key_for(name * 4)).id
    await pool.execute(
        "UPDATE core.api_keys SET limit_nanos = $2, limit_period = $3 WHERE id = $1",
        key,
        limit,
        period,
    )
    return Ledger(pool, 60), name, key


async def hold(ledger: Ledger, workspace: str, key: uuid.UUID, nanos: int) -> Hold:
    made = Hold(uuid.uuid4(), uuid.uuid4(), key)
    rest: Any = (b"h", None, "chat", "m", {}, None)
    await ledger.reserve(workspace, "m", nanos, *rest, hold=made)
    return made


async def books(pool: db.Database, key: uuid.UUID) -> tuple[int, int]:
    row = await pool.fetchrow("SELECT held_nanos, spent_nanos FROM core.api_keys WHERE id=$1", key)
    assert row is not None
    return row["held_nanos"], row["spent_nanos"]


async def test_many_calls_at_once_cannot_pass_a_keys_limit(pool: db.Database) -> None:
    ledger, name, key = await limited(pool, 50, None)
    tries = [hold(ledger, name, key, 10) for _ in range(20)]
    found = await asyncio.gather(*tries, return_exceptions=True)
    held = [f for f in found if isinstance(f, Hold)]
    assert len(held) == 5
    assert all(isinstance(f, Hold | OverKeyLimit) for f in found)
    assert await books(pool, key) == (50, 0)
    assert (await ledger.balance(name)).held_nanos == 50  # refusals held nothing anywhere
    done = Ending("succeeded")
    await asyncio.gather(*(ledger.settle(h, Usage(2), done) for h in held[:4]))
    await ledger.release(held[4], "REFUSED")
    assert await books(pool, key) == (0, 8)


async def test_a_limit_starts_again_each_period_and_late_bills_stay_in_theirs(
    pool: db.Database,
) -> None:
    ledger, name, key = await limited(pool, 10, "day")
    unknown = await hold(ledger, name, key, 10)
    await ledger.settle_unknown(unknown, Ending("unknown"))
    with pytest.raises(OverKeyLimit):
        await hold(ledger, name, key, 1)
    # A day later.
    await pool.execute(
        "UPDATE core.api_keys SET period_start = period_start - interval '1 day' WHERE id = $1", key
    )
    await pool.execute("UPDATE core.attempts SET finished_at = finished_at - interval '1 day'")
    running = await hold(ledger, name, key, 6)
    assert await books(pool, key) == (6, 0)
    await ledger.correct(Lookup(unknown.attempt_id, "g", 1), Usage(3))
    assert await books(pool, key) == (6, 0)
    assert (await ledger.balance(name)).spent_nanos == 3
    await ledger.settle(running, Usage(4), Ending("succeeded"))
    assert await books(pool, key) == (0, 4)


async def test_a_paused_key_cannot_hold_money(pool: db.Database) -> None:
    ledger, name, key = await limited(pool, 10, None)
    await pool.execute("UPDATE core.api_keys SET paused_at = now() WHERE id = $1", key)
    with pytest.raises(KeyRevoked):
        await hold(ledger, name, key, 1)


# --- Admission in one statement -------------------------------------------------------------


async def admitted_workspace(
    pool: db.Database,
    *,
    workspace_limit: int = 1000,
    key_limit: int | None = None,
    keys: int = 2,
) -> tuple[Access, str, list[tuple[str, uuid.UUID]]]:
    name = f"w-{uuid.uuid4().hex[:8]}"
    access = Access(pool)
    first = make_secret()
    await access.set_environment(name, Limits(10**9, workspace_limit, 1000), first)
    secrets = [first]
    for n in range(1, keys):
        secret = make_secret()
        await pool.execute(
            "INSERT INTO core.api_keys (workspace_id, name, digest, ending)"
            " VALUES ($1, $2, $3, $4)",
            name,
            f"k{n}",
            digest(secret),
            secret[-4:],
        )
        secrets.append(secret)
    if key_limit is not None:
        await pool.execute(
            "UPDATE core.api_keys SET requests_per_minute = $2 WHERE workspace_id = $1",
            name,
            key_limit,
        )
    rows = await pool.fetch("SELECT id, digest FROM core.api_keys WHERE workspace_id = $1", name)
    by_digest = {r["digest"]: r["id"] for r in rows}
    # The burst assertions cover one fixed database minute.
    remaining = await pool.fetchval("SELECT 60 - extract(second FROM clock_timestamp())::float8")
    if remaining < 3:
        await asyncio.sleep(remaining + 0.05)
    return access, name, [(secret, by_digest[digest(secret)]) for secret in secrets]


async def counts(pool: db.Database, workspace: str) -> tuple[int, list[int]]:
    whole = await pool.fetchval(
        "SELECT minute_requests FROM core.workspaces WHERE id = $1", workspace
    )
    rows = await pool.fetch(
        "SELECT minute_requests FROM core.api_keys WHERE workspace_id = $1 ORDER BY created_at, id",
        workspace,
    )
    return int(whole), [r["minute_requests"] for r in rows]


async def test_40_requests_at_once_on_two_keys_take_exactly_ten(pool: db.Database) -> None:
    access, name, keys = await admitted_workspace(pool, workspace_limit=10, key_limit=100)
    tries = [access.admit_key(keys[n % 2][0]) for n in range(40)]
    found = await asyncio.gather(*tries, return_exceptions=True)
    assert all(isinstance(f, Key | ApiError) for f in found)
    admitted = [f for f in found if isinstance(f, Key)]
    refused = [f for f in found if isinstance(f, ApiError)]
    assert len(admitted) == 10 and len(refused) == 30
    assert all((r.status, r.code) == (429, "TOO_MANY_REQUESTS") for r in refused)
    assert all(1 <= (r.retry_after or 0) <= 60 for r in refused)
    whole, each = await counts(pool, name)
    assert whole == 10 and sum(each) == 10


async def test_a_workspace_refusal_does_not_count_against_the_key(pool: db.Database) -> None:
    access, name, keys = await admitted_workspace(pool, workspace_limit=10, key_limit=10)
    await pool.execute(
        "UPDATE core.workspaces SET minute_start = date_trunc('minute', now()),"
        " minute_requests = requests_per_minute WHERE id = $1",
        name,
    )
    with pytest.raises(ApiError) as refused:
        await access.admit_key(keys[0][0])
    assert (refused.value.status, refused.value.code) == (429, "TOO_MANY_REQUESTS")
    assert await counts(pool, name) == (10, [0, 0])
    await pool.execute(
        "UPDATE core.workspaces SET minute_start = date_trunc('minute', now()),"
        " minute_requests = 9 WHERE id = $1",
        name,
    )
    found = await asyncio.gather(
        *(access.admit_key(keys[n % 2][0]) for n in range(40)), return_exceptions=True
    )
    assert sum(isinstance(f, Key) for f in found) == 1
    whole, each = await counts(pool, name)
    assert whole == 10 and sum(each) == 1


async def test_a_key_refusal_does_not_count_against_the_workspace(pool: db.Database) -> None:
    access, name, keys = await admitted_workspace(pool, workspace_limit=1000, key_limit=10)
    found = await asyncio.gather(
        *(access.admit_key(keys[n % 2][0]) for n in range(40)), return_exceptions=True
    )
    assert sum(isinstance(f, Key) for f in found) == 20
    whole, each = await counts(pool, name)
    assert whole == 20 and each == [10, 10]


async def test_a_keys_own_limit_of_ten_lets_exactly_ten_of_40_in(pool: db.Database) -> None:
    access, name, keys = await admitted_workspace(pool, workspace_limit=1000, key_limit=10, keys=1)
    secret, _ = keys[0]
    found = await asyncio.gather(
        *(access.admit_key(secret) for _ in range(40)), return_exceptions=True
    )
    assert all(isinstance(f, Key | ApiError) for f in found)
    admitted = [f for f in found if isinstance(f, Key)]
    refused = [f for f in found if isinstance(f, ApiError)]
    assert len(admitted) == 10 and len(refused) == 30
    assert all((r.status, r.code) == (429, "TOO_MANY_REQUESTS") for r in refused)
    assert await counts(pool, name) == (10, [10])


async def test_a_key_revoked_while_requests_arrive_refuses_every_one_after(
    pool: db.Database,
) -> None:
    access, name, keys = await admitted_workspace(pool, workspace_limit=1000, key_limit=100, keys=1)
    secret, key_id = keys[0]
    arriving_count = 5
    async with pool.acquire(timeout=10) as conn, conn.transaction():
        await conn.fetchval("SELECT 1 FROM core.workspaces WHERE id = $1 FOR NO KEY UPDATE", name)
        arriving = [asyncio.create_task(access.admit_key(secret)) for _ in range(arriving_count)]
        blocked = 0
        for _ in range(500):
            blocked = int(
                await pool.fetchval(
                    "SELECT count(*) FROM pg_stat_activity WHERE datname = current_database()"
                    " AND wait_event_type = 'Lock' AND query LIKE '%admit_key%'"
                )
            )
            if blocked >= arriving_count:
                break
            await asyncio.sleep(0.01)
        assert blocked >= arriving_count
        await conn.execute("UPDATE core.api_keys SET revoked_at = now() WHERE id = $1", key_id)
    found = await asyncio.gather(*arriving, return_exceptions=True)
    assert all(isinstance(f, ApiError) for f in found)
    refused = [f for f in found if isinstance(f, ApiError)]
    assert len(refused) == arriving_count
    assert all((r.status, r.code) == (401, "UNAUTHENTICATED") for r in refused)
    for _ in range(10):
        with pytest.raises(ApiError) as caught:
            await access.admit_key(secret)
        assert (caught.value.status, caught.value.code) == (401, "UNAUTHENTICATED")
    assert await counts(pool, name) == (0, [0])


async def test_a_wrong_key_takes_one_trip_and_counts_nothing(
    pool: db.Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    access, name, _ = await admitted_workspace(pool, workspace_limit=10, key_limit=10, keys=1)
    trips = 0
    real = pool.fetchrow

    async def counted(sql: str, *args: Any) -> Any:
        nonlocal trips
        trips += 1
        return await real(sql, *args)

    monkeypatch.setattr(pool, "fetchrow", counted)
    with pytest.raises(ApiError) as caught:
        await access.admit_key(make_secret())
    assert (caught.value.status, caught.value.code) == (401, "UNAUTHENTICATED")
    assert trips == 1
    assert await counts(pool, name) == (0, [0])
    assert (
        await pool.fetchval("SELECT last_used_at FROM core.api_keys WHERE workspace_id = $1", name)
        is None
    )


async def test_refused_keys_do_not_count_and_keep_the_key_errors_first(pool: db.Database) -> None:
    access, name, keys = await admitted_workspace(pool, workspace_limit=10, key_limit=10, keys=1)
    secret, key_id = keys[0]
    bad = secret[:-1] + ("a" if secret[-1] != "a" else "b")
    with pytest.raises(ApiError) as caught:
        await access.admit_key(bad)
    assert (caught.value.status, caught.value.code) == (401, "UNAUTHENTICATED")
    await pool.execute("UPDATE core.api_keys SET access = 'read' WHERE id = $1", key_id)
    with pytest.raises(ApiError) as caught:
        await access.admit_key(secret)
    assert (caught.value.status, caught.value.code) == (403, "KEY_ONLY_READS")
    await pool.execute(
        "UPDATE core.api_keys SET access = 'call', paused_at = now() WHERE id = $1", key_id
    )
    with pytest.raises(ApiError) as caught:
        await access.admit_key(secret)
    assert (caught.value.status, caught.value.code) == (403, "KEY_PAUSED")
    await pool.execute("UPDATE core.api_keys SET paused_at = NULL WHERE id = $1", key_id)
    await pool.execute("UPDATE core.workspaces SET status = 'suspended' WHERE id = $1", name)
    with pytest.raises(ApiError) as caught:
        await access.admit_key(secret)
    assert (caught.value.status, caught.value.code) == (403, "WORKSPACE_SUSPENDED")
    await pool.execute("UPDATE core.api_keys SET paused_at = now() WHERE id = $1", key_id)
    with pytest.raises(ApiError) as caught:
        await access.admit_key(secret)
    assert (caught.value.status, caught.value.code) == (403, "WORKSPACE_SUSPENDED")
    await pool.execute("UPDATE core.api_keys SET paused_at = NULL WHERE id = $1", key_id)
    await pool.execute("UPDATE core.workspaces SET status = 'active' WHERE id = $1", name)
    await pool.execute("UPDATE core.api_keys SET revoked_at = now() WHERE id = $1", key_id)
    with pytest.raises(ApiError) as caught:
        await access.admit_key(secret)
    assert (caught.value.status, caught.value.code) == (401, "UNAUTHENTICATED")
    assert await counts(pool, name) == (0, [0])


async def test_a_key_and_a_limit_change_at_once(pool: db.Database) -> None:
    access, name, keys = await admitted_workspace(pool, workspace_limit=1000, key_limit=10, keys=1)
    secret, key_id = keys[0]
    assert (await access.admit_key(secret)).id == key_id
    await pool.execute("UPDATE core.api_keys SET requests_per_minute = 1 WHERE id = $1", key_id)
    with pytest.raises(ApiError) as caught:
        await access.admit_key(secret)
    assert (caught.value.status, caught.value.code) == (429, "TOO_MANY_REQUESTS")
    assert await counts(pool, name) == (1, [1])
    await pool.execute("UPDATE core.api_keys SET requests_per_minute = 10 WHERE id = $1", key_id)
    await pool.execute("UPDATE core.workspaces SET requests_per_minute = 1 WHERE id = $1", name)
    with pytest.raises(ApiError) as caught:
        await access.admit_key(secret)
    assert (caught.value.status, caught.value.code) == (429, "TOO_MANY_REQUESTS")
    assert await counts(pool, name) == (1, [1])
    await pool.execute("UPDATE core.api_keys SET revoked_at = now() WHERE id = $1", key_id)
    with pytest.raises(ApiError) as caught:
        await access.admit_key(secret)
    assert (caught.value.status, caught.value.code) == (401, "UNAUTHENTICATED")


async def test_last_used_is_written_at_most_once_a_minute(pool: db.Database) -> None:
    access, name, keys = await admitted_workspace(pool, workspace_limit=1000, keys=1)
    secret, key_id = keys[0]
    long_ago = await pool.fetchval("SELECT now() - interval '2 minutes'")
    await pool.execute("UPDATE core.api_keys SET last_used_at = $2 WHERE id = $1", key_id, long_ago)
    await access.admit_key(secret)
    first = await pool.fetchval("SELECT last_used_at FROM core.api_keys WHERE id = $1", key_id)
    assert first > long_ago
    await access.admit_key(secret)
    again = await pool.fetchval("SELECT last_used_at FROM core.api_keys WHERE id = $1", key_id)
    assert again == first
    recent = await pool.fetchval("SELECT now() - interval '30 seconds'")
    await pool.execute("UPDATE core.api_keys SET last_used_at = $2 WHERE id = $1", key_id, recent)
    await access.admit_key(secret)
    kept = await pool.fetchval("SELECT last_used_at FROM core.api_keys WHERE id = $1", key_id)
    assert kept == recent


async def test_a_malformed_idempotency_key_is_not_counted(
    gateway: Gateway, upstream: Upstream, home: tuple[Browser, str]
) -> None:
    owner, workspace = home
    made = await make(owner, workspace, requests_per_minute=2)
    headers = {"Authorization": f"Bearer {made['key']}"}
    bad = await gateway.client.post(
        "/v1/chat/completions", json=CHAT, headers={**headers, "Idempotency-Key": "a b"}
    )
    assert code_of(bad) == (400, "INVALID_REQUEST")
    for _ in range(2):
        sent = await gateway.client.post("/v1/chat/completions", json=CHAT, headers=headers)
        assert sent.status_code == 200, sent.text
    limited = await gateway.client.post("/v1/chat/completions", json=CHAT, headers=headers)
    assert code_of(limited) == (429, "TOO_MANY_REQUESTS")


async def test_another_key_cannot_replay_a_stored_answer(
    gateway: Gateway, upstream: Upstream, home: tuple[Browser, str]
) -> None:
    owner, workspace = home
    first = (await make(owner, workspace, name="one"))["key"]
    second = (await make(owner, workspace, name="two"))["key"]

    async def send(secret: str) -> httpx.Response:
        headers = {"Authorization": f"Bearer {secret}", "Idempotency-Key": "same"}
        return await gateway.client.post("/v1/chat/completions", json=CHAT, headers=headers)

    answered = await send(first)
    assert answered.status_code == 200, answered.text
    other = await send(second)
    assert (other.status_code, other.json()["error"]["code"]) == (422, "IDEMPOTENCY_KEY_REUSED")
    again = await send(first)
    assert again.headers["idempotency-replayed"] == "true" and again.content == answered.content
    assert len(upstream.calls) == 1


async def test_another_key_cannot_take_a_replay_when_reserving(pool: db.Database) -> None:
    """The second way to a stored answer: the claim itself, when two calls start together."""
    access, name, ((_, one), (_, two)) = await admitted_workspace(pool)
    ledger = Ledger(pool, 60)
    rest: Any = (b"h", "same", "chat", "m", {}, None)
    first = Hold(uuid.uuid4(), uuid.uuid4(), one)
    await ledger.reserve(name, "m", 1, *rest, hold=first)
    await ledger.settle(first, Usage(1), Ending("succeeded", response=b"private"))
    with pytest.raises(KeyReused):
        await ledger.reserve(name, "m", 1, *rest, hold=Hold(uuid.uuid4(), uuid.uuid4(), two))
    again = await ledger.reserve(name, "m", 1, *rest, hold=Hold(uuid.uuid4(), uuid.uuid4(), one))
    assert isinstance(again, Replay) and again.response == b"private"


async def test_a_revoked_key_gets_no_stored_answer_and_nothing_else_shows_it(
    gateway: Gateway, upstream: Upstream, home: tuple[Browser, str]
) -> None:
    owner, workspace = home
    made = await make(owner, workspace, name="one")
    headers = {"Authorization": f"Bearer {made['key']}", "Idempotency-Key": "once"}
    answered = await gateway.client.post("/v1/chat/completions", json=CHAT, headers=headers)
    assert answered.status_code == 200, answered.text
    text = answered.json()["choices"][0]["message"]["content"]
    request = answered.headers["heimdall-request-id"]
    log = f"/v1/workspaces/{workspace}/requests"
    for path in (log, f"{log}/{request}", f"{log}/csv"):
        shown = await owner.get(path)
        assert shown.status_code == 200 and text not in shown.text, path
    gone = await owner.delete(f"/v1/workspaces/{workspace}/keys/{made['id']}")
    assert gone.status_code == 204, gone.text
    again = await gateway.client.post("/v1/chat/completions", json=CHAT, headers=headers)
    assert again.status_code == 401 and text not in again.text
    assert len(upstream.calls) == 1
