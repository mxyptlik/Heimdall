"""Many teams at once, each person in a conversation of their own, while models go down.

Everything is real except the models. For a bigger crowd, set CROWD_TEAMS and CROWD_PEOPLE.
"""

import asyncio
import os
import random
import time
import uuid
from collections import Counter
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import pytest

from .conftest import OPERATOR_KEY, Database, Gateway, Google, Upstream, launch
from .test_step2 import FORMATS, text_stream
from .test_step4 import address, try_sign_in

Json = dict[str, Any]
TEAMS = int(os.environ.get("CROWD_TEAMS", "6"))
PEOPLE = int(os.environ.get("CROWD_PEOPLE", "5"))
PRICE = Decimal("0.0001")  # What the stand-in bills for each answer.
OPERATOR = {"Authorization": f"Bearer {OPERATOR_KEY}"}
PATHS = {"chat": "chat/completions", "messages": "messages", "responses": "responses"}
LISTED = ["anthropic/claude-opus-5.6", "anthropic/claude-haiku-5.5", "z-ai/glm-5.3"]
WORK = ("change-codebase", "change-codebase", "change-codebase", "write", "write", "sql-simple")
"""What each turn is about. The third turn answers a tool call, and two turns start new work."""


@dataclass
class Team:
    id: str
    key: str
    cap: Decimal
    listed: bool = False
    answered: int = 0
    refused: Counter[str] = field(default_factory=Counter)
    receipts: list[str] = field(default_factory=list)


@dataclass
class Seen:
    moved: Counter[str] = field(default_factory=Counter)
    stayed: int = 0
    backups: int = 0
    asked_again: int = 0
    unread: int = 0
    """Turns chosen without the decision model, because it did not answer in time."""
    models: Counter[str] = field(default_factory=Counter)
    seconds: list[float] = field(default_factory=list)


def decide(state: str) -> Json:
    """The decision model: each message says what it is about."""
    change, task = state.rsplit("user: ", 1)[-1].split("|")[:2]
    return {
        "change": {"type": "choice", "choice": change},
        "task": {"type": "choice", "choice": task, "probabilities": {task: 0.9}},
    }


def tool_turn(fmt: str, call: str) -> list[Json]:
    if fmt == "chat":
        function = {"name": "read", "arguments": '{"path": "a.py"}'}
        made = [{"id": call, "type": "function", "function": function}]
        return [
            {"role": "assistant", "content": None, "tool_calls": made},
            {"role": "tool", "tool_call_id": call, "content": "print(1)"},
        ]
    if fmt == "messages":
        use = {"type": "tool_use", "id": call, "name": "read", "input": {"path": "a.py"}}
        result = {"type": "tool_result", "tool_use_id": call, "content": "print(1)"}
        return [{"role": "assistant", "content": [use]}, {"role": "user", "content": [result]}]
    return [
        {"type": "function_call", "call_id": call, "name": "read", "arguments": '{"path": "a.py"}'},
        {"type": "function_call_output", "call_id": call, "output": "print(1)"},
    ]


def body_for(fmt: str, said: list[Json]) -> Json:
    shape = {"type": "object", "properties": {"path": {"type": "string"}}}
    about = {"name": "read", "description": "Read a file"}
    tools: dict[str, Json] = {
        "chat": {"type": "function", "function": {**about, "parameters": shape}},
        "messages": {**about, "input_schema": shape},
        "responses": {"type": "function", **about, "parameters": shape, "strict": False},
    }
    talk = "input" if fmt == "responses" else "messages"
    limit = "max_output_tokens" if fmt == "responses" else "max_tokens"
    return {"model": "auto", "stream": True, limit: 1000, talk: said, "tools": [tools[fmt]]}


async def receipt(gateway: Gateway, name: str, headers: dict[str, str], seen: Seen) -> Json:
    """Asks again when the server is too busy, as an agent would."""
    for _ in range(20):
        found = await gateway.client.get(f"/v1/requests/{name}", headers=headers)
        if found.status_code == 200:
            return dict(found.json())
        assert found.status_code == 503, found.text
        seen.asked_again += 1
        await asyncio.sleep(1)
    pytest.fail("no receipt")


async def person(gateway: Gateway, upstream: Upstream, team: Team, fmt: str, seen: Seen) -> None:
    headers = {"Authorization": f"Bearer {team.key}", "anthropic-version": "2023-06-01"}
    said: list[Json] = []
    before: tuple[str, str] | None = None
    lost = False
    for turn, task in enumerate(WORK):
        if turn == 2:
            said += tool_turn(fmt, f"c{uuid.uuid4().hex[:8]}")
        else:
            change = "same" if turn and WORK[turn - 1] == task else "new"
            said.append({"role": "user", "content": f"{change}|{task}|{uuid.uuid4()}"})
        begun = time.perf_counter()
        for _ in range(20):  # A busy server says so with 503, and agents then try again.
            reply = await gateway.client.post(
                f"/v1/{PATHS[fmt]}", json=body_for(fmt, said), headers=headers
            )
            if reply.status_code != 503:
                break
            seen.asked_again += 1
            await asyncio.sleep(random.uniform(1, 4))
        seen.seconds.append(time.perf_counter() - begun)
        if reply.status_code != 200:
            error = reply.json()["error"]
            team.refused[f"{reply.status_code} {error.get('code', error.get('type'))}"] += 1
            return
        assert "hello" in reply.text
        team.answered += 1
        name = reply.headers["heimdall-request-id"]
        team.receipts.append(name)
        shown = await receipt(gateway, name, headers, seen)
        decision, model = shown["decision"], reply.headers["heimdall-model"]
        assert decision["model"] == model
        if decision.get("reader") == "failed":
            seen.unread += 1
            lost = True  # From here on the conversation may hold on to older work.
        assert lost or decision["task"] == task, (turn, decision)
        assert not team.listed or model in LISTED
        seen.models[model] += 1
        seen.backups += decision["reason"] == "backup"
        if before is not None and before[0] == task and not lost:
            if before[1] == model:
                seen.stayed += 1
            else:
                why = "it was down" if before[1] in upstream.down else decision["reason"]
                seen.moved[why] += 1
                # A team nearly out of money goes to a cheaper model before it is refused.
                poor = why == "over_the_spending_limit" and team.cap < 1
                assert why == "it was down" or poor, (why, team.cap)
        before = (task, model)
        said.append({"role": "assistant", "content": "hello"})


@pytest.mark.own_database
async def test_a_crowd_gets_the_right_answers_bills_and_receipts(
    tmp_path: Path, database: Database, upstream: Upstream, google: Google
) -> None:
    google.sign = google.usual
    upstream.decide, upstream.delay = decide, 0.2
    kinds = {path: fmt for fmt, path in PATHS.items()}
    upstream.script = lambda path, _: text_stream(
        next(fmt for end, fmt in kinds.items() if path.endswith(end))
    )
    extra = {
        "HEIMDALL_POOL_FILE": "",
        "HEIMDALL_CAP_USD": "1000",
        "HEIMDALL_TASK_READER": "nobody/reader",
        "HEIMDALL_TASK_READER_USD_PER_MILLION": "0.1",
    }
    gateway = await launch(tmp_path, database, upstream, "crowd", extra)
    site = str(gateway.client.base_url).rstrip("/")
    await gateway.client.aclose()
    # The server closes a connection after 5 idle seconds, so never reuse one that old.
    limits = httpx.Limits(max_connections=300, keepalive_expiry=1)
    gateway.client = httpx.AsyncClient(base_url=site, timeout=120, limits=limits)
    try:
        teams = []
        for n in range(TEAMS):
            email = address(f"owner{n}")
            # The last team can afford only a few answers.
            cap = Decimal("0.05") if n == TEAMS - 1 else Decimal(100)
            body = {"name": f"Team {n}", "owner_email": email, "cap_usd": str(cap)}
            made = await gateway.client.post("/v1/operator/workspaces", json=body, headers=OPERATOR)
            assert made.status_code == 201, made.text
            async with httpx.AsyncClient(base_url=site, headers={"Origin": site}) as owner:
                assert (await try_sign_in(google, owner, email)).status_code == 303
                where = f"/v1/workspaces/{made.json()['id']}/keys"
                key = (await owner.post(where, json={"name": "agent"})).json()["key"]
            teams.append(Team(made.json()["id"], key, cap, listed=n == 0))
        wishes = {"setting": "balanced", "models": LISTED, "blocked": []}
        path = f"/v1/operator/workspaces/{teams[0].id}/routing"
        saved = await gateway.client.put(path, json=wishes, headers=OPERATOR)
        assert saved.status_code == 200, saved.text

        seen = Seen()

        async def outage() -> None:
            """The two most used models go down once the crowd is under way."""
            while sum(t.answered for t in teams) < TEAMS * PEOPLE * 1.5:
                await asyncio.sleep(0.05)
            upstream.down = {m: 429 for m, _ in seen.models.most_common(2)}

        begun = time.perf_counter()
        breaking = asyncio.create_task(outage())
        crowd = [
            person(gateway, upstream, team, FORMATS[(n + p) % 3], seen)
            for n, team in enumerate(teams)
            for p in range(PEOPLE)
        ]
        await asyncio.gather(*crowd)
        took = time.perf_counter() - begun
        breaking.cancel()

        answered = sum(t.answered for t in teams)
        seen.seconds.sort()
        middle, slow = (seen.seconds[int(len(seen.seconds) * s)] for s in (0.5, 0.95))
        print(f"\n{TEAMS} teams, {TEAMS * PEOPLE} people, {answered} answers in {took:.1f} s")
        print(
            f"half within {middle:.2f} s, 95% within {slow:.2f} s, slowest {seen.seconds[-1]:.2f}"
        )
        print(f"chosen without knowing the work {seen.unread}")
        print(f"told to try again {seen.asked_again}")
        print(f"stayed on the model {seen.stayed}, moved {dict(seen.moved)}")
        print(f"answered by a backup {seen.backups}, down {list(upstream.down)}")
        print(f"models {dict(seen.models)}")
        print(f"refused {[dict(t.refused) for t in teams]}")

        unsure = 0
        for n, team in enumerate(teams):
            mine = {"Authorization": f"Bearer {team.key}"}
            usage: Json = {}
            for _ in range(100):
                usage = (await gateway.client.get("/v1/usage", headers=mine)).json()
                if Decimal(usage["held"]) == 0:
                    break
                await asyncio.sleep(0.1)
            assert Decimal(usage["held"]) == 0
            # A reading cut off by a busy server may have been billed, so its most is counted.
            [row] = await database.rows(
                "SELECT count(*) AS n, coalesce(sum(a.held_nanos), 0) AS most"
                " FROM core.attempts a JOIN core.requests r ON r.id = a.request_id"
                f" WHERE r.workspace_id = '{team.id}' AND a.state = 'unknown'"
                " AND r.api = 'task-reader'"
            )
            unsure += row["n"]
            most = Decimal(int(row["most"])) / 10**9
            assert Decimal(usage["spent"]) == team.answered * PRICE + most <= team.cap
            assert len(set(team.receipts)) == team.answered
            # Nobody can read another team's receipts.
            for name in teams[n - 1].receipts[:3]:
                other = await gateway.client.get(f"/v1/requests/{name}", headers=mine)
                assert other.status_code == 404
            if team is not teams[-1]:
                assert not team.refused, team.refused
                assert team.answered == PEOPLE * len(WORK)
        # Busy means that the rest of the cap is held by answers still on their way.
        spent_out = {"402 BUDGET_EXCEEDED", "402 billing_error"}
        busy = {"429 BUDGET_BUSY", "429 rate_limit_error"}
        # Its model was down, and what it had left was too little for any backup.
        busy.add("429 PROVIDER_BUSY")
        assert set(teams[-1].refused) <= spent_out | busy
        print(f"readings counted at their most {unsure}")
        assert seen.stayed > 0
        assert seen.unread <= answered // 10 or TEAMS * PEOPLE > 50
        assert seen.backups > 0
        assert seen.moved["it was down"] > 0
    finally:
        await gateway.client.aclose()
        gateway.kill()
