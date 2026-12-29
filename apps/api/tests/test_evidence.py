"""The evidence report (stage 1 of docs/design-outcome-judge.md). Done means:

- per task kind, model and effort, from stored rows only: caller pass rate (tests, then user; never
  judge) with a 95% Wilson interval and sample size, trouble and complaint rates from signs,
  unknown counts, and cost per success beside the best single model;
- under 30 counted reports no rate is shown, only 'not enough data';
- one key, and one conversation, counts at most 10 times in a bucket;
- only kinds the task reader assigned are compared; kinds a caller named are listed apart;
- only members of the workspace read it, and only that workspace's rows are in it;
- a bounded period and a bounded number of requests are read.
"""

import json
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import asyncpg

from heimdall_api import db
from heimdall_api.evidence import read_evidence, wilson

from .conftest import Database, Gateway
from .test_step4 import (
    Browser,
    SignIn,
    address,
    browser,
    gateway,
    new_workspace,
    signed_in,
)
from .test_usage_and_leaving import join

__all__ = ["browser", "gateway", "signed_in"]


class Seed:
    def __init__(self, conn: asyncpg.Connection, workspace: str) -> None:
        self.conn, self.ws = conn, workspace

    async def key(self) -> uuid.UUID:
        found: uuid.UUID = await self.conn.fetchval(
            "INSERT INTO core.api_keys (workspace_id, name, digest, ending)"
            " VALUES ($1, 'k', $2, 'abcd') RETURNING id",
            self.ws,
            uuid.uuid4().bytes,
        )
        return found

    async def work(self, conversation: uuid.UUID | None = None) -> uuid.UUID:
        task, conversation = uuid.uuid4(), conversation or uuid.uuid4()
        await self.conn.execute(
            "INSERT INTO core.tasks (id, workspace_id, conversation, number, kind, messages)"
            " SELECT $1, $2, $3, 1 + count(*), 'code', 1 FROM core.tasks WHERE conversation = $3",
            task,
            self.ws,
            conversation,
        )
        return task

    async def request(
        self,
        key: uuid.UUID | None = None,
        *,
        model: str = "test/a",
        task: str | None = "code",
        task_from: str = "reader",
        work: uuid.UUID | None = None,
        reports: dict[str, str] | None = None,
        signs: list[str] | None = None,
        cost: int = 1_000_000,
        age: timedelta = timedelta(minutes=5),
    ) -> uuid.UUID:
        request = uuid.uuid4()
        decision = {"model": model, "effort": "low", "task": task, "task_from": task_from}
        await self.conn.execute(
            "INSERT INTO core.requests (id, workspace_id, body_hash, requested_model, state,"
            " decision, api_key_id, task_id, signs, created_at)"
            " VALUES ($1, $2, '\\x00', 'auto', 'succeeded', $3::jsonb, $4, $5, $6, $7)",
            request,
            self.ws,
            json.dumps(decision),
            key,
            work,
            signs,
            datetime.now(UTC) - age,
        )
        await self.conn.execute(
            "INSERT INTO core.attempts (id, request_id, workspace_id, model, state, held_nanos,"
            " cost_nanos, lease_expires_at) VALUES ($1, $2, $3, $4, 'settled', $5, $5, now())",
            uuid.uuid4(),
            request,
            self.ws,
            model,
            cost,
        )
        for source, result in (reports or {}).items():
            await self.conn.execute(
                "INSERT INTO core.outcomes (request_id, source, result) VALUES ($1, $2, $3)",
                request,
                source,
                result,
            )
        return request

    async def reported(self, n: int, passed: int, **more: Any) -> None:
        """`n` requests with a test report, one key for every ten."""
        for i in range(n):
            if i % 10 == 0:
                key = await self.key()
            result = "success" if i < passed else "failure"
            await self.request(key, reports={"tests": result}, **more)


async def seeded(gateway: Gateway, database: Database) -> tuple[str, str, Seed]:
    email = address("owner")
    ws = await new_workspace(gateway, email)
    return email, ws, Seed(await asyncpg.connect(database.url), ws)


async def report(who: Browser, ws: str, **params: str) -> dict[str, Any]:
    reply = await who.get(f"/v1/workspaces/{ws}/evidence", params=params)
    assert reply.status_code == 200, reply.text
    assert reply.headers["cache-control"] == "no-store"
    found: dict[str, Any] = reply.json()
    return found


def test_wilson_interval() -> None:
    low, high = wilson(24, 30)
    assert (round(low, 3), round(high, 3)) == (0.627, 0.905)
    assert wilson(0, 30)[0] == 0 and wilson(30, 30)[1] == 1


async def test_rates_cost_per_success_and_the_best_model(
    gateway: Gateway, signed_in: SignIn, database: Database
) -> None:
    email, ws, seed = await seeded(gateway, database)
    await seed.reported(40, 32, model="test/a", cost=2_000_000)
    await seed.reported(30, 27, model="test/b", cost=9_000_000)
    await seed.reported(20, 20, model="test/c")
    await seed.request(model="test/a")  # nothing is known of it
    await seed.conn.close()
    owner, _ = await signed_in(email)

    found = await report(owner, ws)
    (kind,) = found["kinds"]
    models = {m["model"]: m for m in kind["models"]}
    a, c = models["test/a"], models["test/c"]
    assert (a["requests"], a["reports"], a["successes"], a["unknown"]) == (41, 40, 32, 1)
    assert a["enough_data"] and a["pass_rate"] == 0.8
    assert a["interval"][0] < 0.8 < a["interval"][1]
    assert a["cost_per_success"] == "0.002500000"
    assert not c["enough_data"] and c["pass_rate"] is None and c["interval"] is None
    assert c["cost_per_success"] is None
    assert kind["best"]["model"] == "test/b"
    assert kind["best"]["cost_per_success"] == "0.010000000"
    assert found["minimum_reports"] == 30 and "observation" in found["note"]


async def test_one_key_or_conversation_counts_ten_times_and_judge_not_at_all(
    gateway: Gateway, signed_in: SignIn, database: Database
) -> None:
    email, ws, seed = await seeded(gateway, database)
    spammer = await seed.key()
    for _ in range(50):
        await seed.request(spammer, model="test/key", reports={"user": "success"})
    conversation = uuid.uuid4()
    works = [await seed.work(conversation) for _ in range(3)]
    for i in range(30):
        await seed.request(
            await seed.key(), model="test/talk", work=works[i % 3], reports={"tests": "success"}
        )
    for _ in range(5):
        await seed.request(model="test/judge", reports={"judge": "success"})
    await seed.request(model="test/both", reports={"tests": "failure", "user": "success"})
    # Requests with no report do not use up a key's ten.
    other = await seed.key()
    for _ in range(12):
        await seed.request(other, model="test/quiet", age=timedelta(minutes=1))
    await seed.request(other, model="test/quiet", reports={"tests": "success"})
    await seed.conn.close()
    owner, _ = await signed_in(email)

    models = {m["model"]: m for m in (await report(owner, ws))["kinds"][0]["models"]}
    assert (models["test/key"]["requests"], models["test/key"]["reports"]) == (50, 10)
    assert models["test/talk"]["reports"] == 10
    assert models["test/judge"]["reports"] == 0 and models["test/judge"]["judge_reports"] == 5
    assert models["test/judge"]["unknown"] == 5
    assert (models["test/both"]["reports"], models["test/both"]["successes"]) == (1, 0)
    assert (models["test/quiet"]["reports"], models["test/quiet"]["successes"]) == (1, 1)


async def test_signs_are_shown_apart_from_reports(
    gateway: Gateway, signed_in: SignIn, database: Database
) -> None:
    email, ws, seed = await seeded(gateway, database)
    for i in range(40):
        if i % 10 == 0:
            key = await seed.key()
        signs = ["stuck"] if i < 4 else ["complaint"] if i < 6 else ["error_came_back"]
        await seed.request(key, signs=signs)
    await seed.request()
    await seed.conn.close()
    owner, _ = await signed_in(email)

    (a,) = (await report(owner, ws))["kinds"][0]["models"]
    assert (a["followed"], a["trouble"], a["complaints"]) == (40, 4, 2)
    assert (a["trouble_rate"], a["complaint_rate"]) == (0.1, 0.05)
    assert a["pass_rate"] is None and a["reports"] == 0
    assert a["unknown"] == 41 - 6  # no trouble seen is not success


async def test_only_the_readers_kinds_are_compared(
    gateway: Gateway, signed_in: SignIn, database: Database
) -> None:
    email, ws, seed = await seeded(gateway, database)
    read, named, mixed = await seed.work(), await seed.work(), await seed.work()
    old = timedelta(hours=1)
    await seed.request(work=read, model="test/read", age=old)
    await seed.request(work=read, model="test/read", task_from="earlier")
    await seed.request(work=named, model="test/named", task_from="caller", age=old)
    await seed.request(work=named, model="test/named", task_from="earlier")
    await seed.request(work=named, model="test/named", task_from="reader")
    await seed.request(work=mixed, model="test/mixed", age=old)
    await seed.request(work=mixed, model="test/mixed", task="chosen", task_from="earlier")
    await seed.request(model="test/loose", task_from="earlier")
    await seed.request(model="test/none", task=None)
    await seed.conn.close()
    owner, _ = await signed_in(email)

    found = await report(owner, ws)
    shown = {
        part: {(k["task"], m["model"]): m["requests"] for k in found[part] for m in k["models"]}
        for part in ("kinds", "caller_named")
    }
    assert shown["kinds"] == {("code", "test/read"): 2, ("code", "test/mixed"): 1}
    assert shown["caller_named"] == {
        ("code", "test/named"): 3,
        ("chosen", "test/mixed"): 1,
        ("code", "test/loose"): 1,
    }
    assert found["without_a_kind"] == 1
    assert "best" not in found["caller_named"][0]


async def test_only_members_read_it_and_only_their_workspace(
    gateway: Gateway, signed_in: SignIn, database: Database
) -> None:
    email, ws, seed = await seeded(gateway, database)
    other_email, other, theirs = await seeded(gateway, database)
    await seed.request(model="test/mine")
    await theirs.request(model="test/theirs")
    await seed.conn.close()
    await theirs.conn.close()
    owner, _ = await signed_in(email)
    viewer, _ = await join(owner, ws, signed_in, "viewer")
    stranger, _ = await signed_in(other_email)

    for who in (owner, viewer):
        found = await report(who, ws)
        assert [m["model"] for k in found["kinds"] for m in k["models"]] == ["test/mine"]
    for where in (other, "no-such-workspace"):
        assert (await owner.get(f"/v1/workspaces/{where}/evidence")).status_code == 404
    assert (await stranger.get(f"/v1/workspaces/{ws}/evidence")).status_code == 404
    assert (await gateway.client.get(f"/v1/workspaces/{ws}/evidence")).status_code == 401


async def test_the_period_and_the_number_of_requests_are_bounded(
    gateway: Gateway, signed_in: SignIn, database: Database
) -> None:
    email, ws, seed = await seeded(gateway, database)
    await seed.request(model="test/new")
    await seed.request(model="test/older", age=timedelta(days=20))
    await seed.request(model="test/oldest", age=timedelta(days=200))
    owner, _ = await signed_in(email)

    def models(found: dict[str, Any]) -> list[str]:
        return sorted(m["model"] for k in found["kinds"] for m in k["models"])

    assert models(await report(owner, ws, period="week")) == ["test/new"]
    assert models(await report(owner, ws)) == ["test/new", "test/older"]
    assert models(await report(owner, ws, period="quarter")) == ["test/new", "test/older"]
    refused = await owner.get(f"/v1/workspaces/{ws}/evidence", params={"period": "year"})
    assert refused.status_code == 400
    pool = await db.connect(database.url)
    try:
        cut = await read_evidence(pool, ws, "month", most=1)
    finally:
        await pool.close()
        await seed.conn.close()
    assert cut["truncated"] and cut["requests"] == 1 and models(cut) == ["test/new"]
