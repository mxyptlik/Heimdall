"""Task reader (decision model): TL-039 to TL-046."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lib.harness import PATHS, Skip, Suite, run

suite = Suite()
READER = {"HEIMDALL_TASK_READER": "maker/decider-1", "HEIMDALL_TASK_READER_USD_PER_MILLION": "0.1"}
OTHER = "maker/decider-2"


def choice(value):
    return {"type": "choice", "choice": value, "probabilities": {value: 0.9}}


def answers(task="change-codebase", change="same", wrong="no"):
    return lambda _: {"task": choice(task), "change": choice(change),
                      "uses": choice("no"), "wrong": choice(wrong)}


def reads(t):
    return [c for c in t.standin.calls if "questions" in c["body"]]


def ok(reply):
    assert reply.status_code == 200, reply.text
    return reply


@suite.case("TL-039")
async def off(t):
    w = await t.workspace()
    reply = ok(await w.chat("auto", "please translate this made-up sentence"))
    assert reads(t) == []
    assert "task-reader" not in json.dumps(await w.receipt(reply))
    assert not await t.sql(
        "SELECT 1 FROM core.requests WHERE api = 'task-reader' AND workspace_id = $1", w.id)


@suite.case("TL-040")
async def on(t):
    w = await t.workspace(await t.start(**READER))
    messages = []
    head = {"Heimdall-Session": "reader"}
    seen = []
    for text, decide in (
        ("zebra-marker write a parser", answers(change="new")),
        ("go on", answers()),
        ("that is wrong", answers(wrong="yes")),
    ):
        t.standin.decide = decide
        messages.append({"role": "user", "content": text})
        reply = ok(await w.post(PATHS["chat"], {"model": "auto", "messages": messages}, headers=head))
        messages.append({"role": "assistant", "content": "hello"})
        seen.append(json.dumps(await w.receipt(reply)))
    assert len(reads(t)) == 3, len(reads(t))
    for field in ("new_task", "task_before", "uses_earlier_work"):
        assert any(field in s for s in seen), f"{field} on no receipt"
    await w.settled()
    assert await t.sql(
        "SELECT 1 FROM core.requests WHERE api = 'task-reader' AND workspace_id = $1", w.id)
    for name in await t.sql("SELECT tablename FROM pg_tables WHERE schemaname = 'core'"):
        found = await t.sql(f"SELECT 1 FROM core.{name[0]} x WHERE x::text LIKE '%zebra-marker%'")
        assert not found, f"request words stored in core.{name[0]}"


async def reader_server(t):
    return await t.start(**READER, HEIMDALL_TASK_READER_CHOICES=f"{OTHER}=0.2")


@suite.case("TL-041")
async def choices(t):
    w = await t.workspace(await reader_server(t))
    t.standin.decide = answers()
    for picked, model in (("off", None), (OTHER, OTHER), ("default", "maker/decider-1")):
        saved = await w.owner.put(w.url("/routing/reader"), json={"choice": picked})
        assert saved.status_code == 200, saved.text
        t.standin.calls.clear()
        reply = ok(await w.chat("auto", f"made-up task for {picked}"))
        assert [c["body"]["model"] for c in reads(t)] == ([model] if model else []), picked
        assert "reader_choice" in json.dumps(await w.receipt(reply)) or picked == "default"
    bad = await w.owner.put(w.url("/routing/reader"), json={"choice": "maker/unlisted"})
    assert bad.status_code == 400, bad.text
    for role in ("viewer", "developer"):
        email = f"{role}-{w.id[-8:]}@gmail.com"
        invited = await w.owner.post(w.url("/invitations"), json={"email": email, "role": role})
        assert invited.status_code == 201, invited.text
        member = await t.sign_in(w.server, email)
        refused = await member.put(w.url("/routing/reader"), json={"choice": "off"})
        assert refused.status_code == 403, f"{role}: {refused.status_code}"


@suite.case("TL-042")
async def removed(t):
    server = await reader_server(t)
    w = await t.workspace(server)
    assert (await w.owner.put(w.url("/routing/reader"), json={"choice": OTHER})).status_code == 200
    await server.stop()
    w.server = await t.start(**READER)
    t.standin.decide = answers()
    t.standin.calls.clear()
    ok(await w.chat("auto"))
    assert reads(t) == [], "a removed model is still used or another took its place"


@suite.case("TL-043")
async def faults(t):
    w = await t.workspace(await t.start(**READER))

    def broken(request):
        if request["method"] == "POST" and "questions" in (request["body"] or {}):
            return 500, {"error": {"message": "broken"}}, {}
        return None

    for name, hook in (("broken", broken), ("unreadable", lambda r: (200, b"nonsense", {})
                       if "questions" in (r["body"] or {}) else None)):
        t.standin.reply = hook
        for n in range(5):
            ok(await w.chat("auto", f"{name} {n}"))
    assert len(reads(t)) < 10, f"never paused: {len(reads(t))} calls"
    await w.settled()
    raise Skip("broken and unreadable readers passed; slow, unsure and per-request fee not scripted")


@suite.case("TL-044")
async def skipped(t):
    w = await t.workspace(await t.start(**READER))
    t.standin.decide = answers()
    ok(await w.chat("auto", headers={"Heimdall-Task": "change-codebase"}))
    call = {"id": "c1", "type": "function", "function": {"name": "f", "arguments": "{}"}}
    messages = [{"role": "user", "content": "hi"},
                {"role": "assistant", "content": None, "tool_calls": [call]},
                {"role": "tool", "tool_call_id": "c1", "content": "result"}]
    ok(await w.post(PATHS["chat"], {"model": "auto", "messages": messages}))
    assert reads(t) == [], f"{len(reads(t))} decision calls"


@suite.case("TL-045")
async def context(t):
    w = await t.workspace(await t.start(**READER))
    t.standin.decide = answers()
    call = {"id": "c1", "type": "function", "function": {"name": "f", "arguments": "{}"}}
    messages = [{"role": "user", "content": "a " * 5000},
                {"role": "assistant", "content": None, "tool_calls": [call]},
                {"role": "tool", "tool_call_id": "c1", "content": "TOOL-OUTPUT-MARKER " * 500},
                {"role": "assistant", "content": "b " * 5000},
                {"role": "user", "content": "c " * 5000}]
    ok(await w.post(PATHS["chat"], {"model": "auto", "messages": messages}))
    (read,) = reads(t)
    text = read["body"]["state"]
    assert len(text) <= 6000, len(text)
    assert "TOOL-OUTPUT-MARKER" not in text


@suite.case("TL-046")
async def kinds(t):
    w = await t.workspace(await t.start(**READER))
    for task in ("change-codebase", "write", "sql-simple"):
        t.standin.decide = answers(task, "new")
        reply = ok(await w.chat("auto", f"made-up {task} work", headers={"Heimdall-Session": task}))
        assert task in json.dumps(await w.receipt(reply)), f"{task} not on the receipt"
    await w.settled()
    costs = await t.sql("SELECT a.cost_nanos FROM core.attempts a JOIN core.requests r"
                        " ON r.id = a.request_id WHERE r.api = 'task-reader'"
                        " AND r.workspace_id = $1", w.id)
    assert [r[0] for r in costs] == [1000] * 3, costs
    raise Skip("stand-in part passed; the live OpenRouter part is not run")


run(suite)
