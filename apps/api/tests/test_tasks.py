"""The log of tasks: every piece of work in a conversation, and which models did it."""

# ruff: noqa: F811 - fixtures from other files
import asyncio
import uuid
from pathlib import Path
from typing import Any

from heimdall_api import db
from heimdall_api.ledger import Hold, Ledger, Session, Work

from .conftest import Database, Gateway, Upstream, launch
from .test_live import server  # noqa: F401 - a fixture
from .test_red_team import pool, ready  # noqa: F401 - pool is a fixture
from .test_step3 import receipt

SAID = {
    "fix the tests": ("new", "no", "change-codebase"),
    "still red": ("same", "yes", "change-codebase"),
    "write the release note for it": ("new", "yes", "write"),
    "now an email to mum": ("new", "no", "write"),
    "hm": ("new", "no", "other"),
}


def decide(state: str) -> dict[str, Any]:
    change, uses, task = SAID[state.rsplit("user: ", 1)[-1]]
    return {
        "change": {"type": "choice", "choice": change},
        "uses": {"type": "choice", "choice": uses},
        "task": {"type": "choice", "choice": task, "probabilities": {task: 0.9}},
    }


async def log_of(gateway: Gateway, reply: Any) -> list[dict[str, Any]]:
    found = await gateway.client.get(f"/v1/requests/{reply.headers['heimdall-request-id']}/tasks")
    assert found.status_code == 200, found.text
    tasks: list[dict[str, Any]] = found.json()["tasks"]
    return tasks


async def test_the_log_of_a_whole_conversation(
    tmp_path: Path,
    shared_database: Database,
    upstream: Upstream,
    server: Gateway,
) -> None:
    upstream.decide = decide
    extra = {
        "HEIMDALL_POOL_FILE": "",
        "HEIMDALL_CAP_USD": "1000",
        "HEIMDALL_TASK_READER": "maker/decider-1",
        "HEIMDALL_TASK_READER_USD_PER_MILLION": "0",
    }
    gateway = await launch(tmp_path, shared_database, upstream, f"ws-{uuid.uuid4().hex[:8]}", extra)
    said: list[Any] = []
    for text in SAID:
        said.append({"role": "user", "content": text})
        body = {"model": "auto", "messages": said}
        reply = await gateway.client.post("/v1/chat/completions", json=body)
        assert reply.status_code == 200, reply.text
        said.append(reply.json()["choices"][0]["message"])
        if text == "still red":  # What a tool says belongs to the work, but is no message.
            call = {"id": "1", "type": "function", "function": {"name": "t", "arguments": "{}"}}
            asked = {"role": "assistant", "content": None, "tool_calls": [call]}
            told = {"role": "tool", "tool_call_id": "1", "content": "ok"}
            body = {"model": "auto", "messages": [*said[:-1], asked, told]}
            tool = await gateway.client.post("/v1/chat/completions", json=body)
            assert tool.status_code == 200, tool.text
            path = f"/v1/requests/{tool.headers['heimdall-request-id']}/outcome"
            result = {"source": "tests", "result": "success"}
            assert (await gateway.client.post(path, json=result)).status_code == 204
    log = await log_of(gateway, reply)
    assert [(t["number"], t["kind"], t["started_as"], t["messages"]) for t in log] == [
        (1, "change-codebase", "first", 2),
        (2, "write", "next", 1),
        (3, "write", "unrelated", 1),
        (4, None, "unrelated", 1),
    ]
    assert [t["sure"] for t in log] == [0.9, 0.9, 0.9, None]
    assert sum(m["calls"] for m in log[0]["models"]) == 3
    assert log[0]["models"][0]["cost"] is not None
    assert log[0]["outcomes"] == {"success": 1, "failure": 0}
    assert (await receipt(gateway, reply))["task_id"] == log[-1]["task_id"]
    # Nothing that was said is in it, and no other workspace can see it.
    stored = await shared_database.rows("SELECT t::text AS row FROM core.tasks t")
    assert not any(text in r["row"] for r in stored for text in SAID)
    path = f"/v1/requests/{reply.headers['heimdall-request-id']}/tasks"
    assert (await server.client.get(path)).status_code == 404
    await gateway.client.aclose()
    gateway.kill()


async def test_a_named_model_has_no_log(server: Gateway) -> None:
    body = {"model": "auto", "messages": [{"role": "user", "content": f"Hello {uuid.uuid4()}"}]}
    chosen = await server.client.post("/v1/chat/completions", json=body)
    [task] = await log_of(server, chosen)
    assert [(m["model"], m["calls"]) for m in task["models"]] == [
        (chosen.headers["heimdall-model"], 1)
    ]
    body["model"] = chosen.headers["heimdall-model"]
    named = await server.client.post("/v1/chat/completions", json=body)
    assert named.status_code == 200, named.text
    assert await log_of(server, named) == []


SPOT = b"s" * 32


async def place(
    ledger: Ledger, name: str, current: uuid.UUID | None, kind: str | None, *, starts: bool = True
) -> tuple[Hold, Session]:
    work = Work(current, starts, kind, None, None, said=True)
    session = Session(SPOT, "m", None, kind, ("m", None, None), work)
    hold = Hold(uuid.uuid4(), uuid.uuid4())
    await ledger.reserve(name, "m", 1, b"h", None, "chat", "auto", {}, session, hold=hold)
    return hold, session


async def current_task(ledger: Ledger, name: str) -> uuid.UUID:
    found = await ledger.pool.fetchval(
        "SELECT task_id FROM core.requests"
        " WHERE workspace_id = $1 AND task_id IS NOT NULL"
        " ORDER BY created_at DESC, id DESC LIMIT 1",
        name,
    )
    assert isinstance(found, uuid.UUID)
    return found


async def logged(ledger: Ledger, name: str, hold: Hold) -> list[Any]:
    log = await ledger.tasks(name, hold.request_id)
    assert log is not None
    return list(log["tasks"])


async def test_a_refused_call_leaves_nothing_in_the_log(pool: db.Database) -> None:
    ledger, name, _ = await ready(pool)
    first, _ = await place(ledger, name, None, None)
    current = await current_task(ledger, name)
    for starts in (True, False):
        refused = await place(ledger, name, current, "write", starts=starts)
        await ledger.undo(*refused)
        assert await current_task(ledger, name) == current
        assert [t["messages"] for t in await logged(ledger, name, first)] == [1]


async def test_a_backup_is_logged_as_the_model_that_did_it(
    pool: db.Database,
) -> None:
    ledger, name, _ = await ready(pool)
    first, session = await place(ledger, name, None, "write")
    fresh = Hold(first.request_id, uuid.uuid4())
    await ledger.replace(first, "backup", 1, {}, session, fresh=fresh)
    log = await ledger.tasks(name, first.request_id)
    assert log is not None
    assert [t["messages"] for t in log["tasks"]] == [1]
    assert [(m["model"], m["calls"]) for m in log["models"]] == [("backup", 1)]


async def test_a_kind_can_be_recognised_later_but_never_changes(
    pool: db.Database,
) -> None:
    ledger, name, _ = await ready(pool)
    first, _ = await place(ledger, name, None, None)
    current = await current_task(ledger, name)
    for kind in ("write", "translate"):
        await place(ledger, name, current, kind, starts=False)
    tasks = await logged(ledger, name, first)
    assert [(t["kind"], t["messages"]) for t in tasks] == [("write", 3)]


async def test_twenty_at_once_all_get_their_own_number(pool: db.Database) -> None:
    ledger, name, _ = await ready(pool)
    await pool.execute("UPDATE core.workspaces SET concurrent_requests = 50 WHERE id = $1", name)
    first, _ = await place(ledger, name, None, "write")
    current = await current_task(ledger, name)
    await asyncio.gather(*(place(ledger, name, current, "write") for _ in range(20)))
    tasks = await logged(ledger, name, first)
    assert [t["number"] for t in tasks] == list(range(1, 22))
