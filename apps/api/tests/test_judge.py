"""The hosted judge in shadow, always against a stand-in. Nothing here calls a real provider."""

import asyncio
import gc
import json
import logging
import threading
import time
import uuid
from collections.abc import AsyncIterator, Coroutine
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Any

import httpx
import pytest
from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

from heimdall_api import db, judge
from heimdall_api.access import Access, Limits, Person
from heimdall_api.config import ConfigError, _judge
from heimdall_api.connection_policy import ConnectionPolicy, ConnectionTarget
from heimdall_api.errors import ApiError
from heimdall_api.evidence import read_evidence
from heimdall_api.formats.base import Turns
from heimdall_api.leaving import _ERASE
from heimdall_api.ledger import Ending, Hold, Ledger, Usage
from heimdall_api.preferences import Preferences, PreferenceStore
from heimdall_api.ranking import load_tasks
from heimdall_api.receipts import show_receipt

from .conftest import Database, Gateway, Upstream, launch

MODEL, HOST = "maker/judge-1", "goodhost"
QUESTION = "Please translate ZEBEDIAH-MARKER into French"
REPLY = "Voici QUINCE-MARKER en francais"
TASKS = load_tasks()
SETTINGS = judge.JudgeSettings(
    model=MODEL,
    input_usd_per_million=Decimal("1"),
    host=HOST,
    provider_name="GoodHost",
    workspace_budget_nanos=10**9,
    server_budget_nanos=10**10,
    sample=0.05,
    cap=10,
)


# --- Pure parts -------------------------------------------------------------------------------


# Made-up, and built from pieces so that no scanner takes one for a real secret.
@pytest.mark.parametrize(
    "secret",
    [
        "sk" + "-proj-abcdefghijklmnop1234567890",
        "sk" + "-ant-api03-abcdefghij_klmnopqrstuvwx",
        "gh" + "p_abcdefghijklmnopqrstuvwxyz0123456789",
        "gi" + "thub_pat_11ABCDEFG0abcdefghij_klmnopqrstuvwxyz",
        "AK" + "IAIOSFODNN7EXAMPLE",
        "AI" + "zaSyA-abcdefghijklmnopqrstuvwxyz01234",
        "xo" + "xb-1234567890-abcdefghijklmn",
        "ey" + "JhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NSJ9.c2lnbmF0dXJlLWhlcmU",
        "--" + "---BEGIN RSA PRIVATE KEY-----\nMIIEowIBAAKCAQEA\n-----END RSA PRIVATE KEY-----",
        "--" + "---BEGIN OPENSSH PRIVATE KEY-----\nb3BlbnNzaC1rZXktdjEAAAAA",  # never closed
        "Authorization: Bearer abc.def-ghijklmnop",
        "password = hunter2hunter2",
        "API_KEY: 'q9w8e7r6t5y4'",
        "po" + "stgres://admin:s3cretpw@db.example/x",
        "9f8a7b6c5d4e3f2a1b0c9d8e7f6a5b4c3d2e1f0a",
    ],
)
def test_obvious_secrets_are_removed(secret: str) -> None:
    cleaned = judge.cleaned(f"before {secret} after") or ""
    for part in ("abcdefgh", "IOSFODNN", "MIIEow", "b3Blbn", "hunter2", "q9w8e7", "s3cretpw"):
        assert part not in cleaned
    assert secret not in cleaned


def test_ordinary_text_stays() -> None:
    text = "The reset page is slow; see https://example.com/a/b and tokenise the input."
    assert judge.cleaned(text) == text


# Each made up, and each built from pieces so that no scanner takes it for a real one.
_MISSED = {
    "aws env": ("AWS_SECRET_ACCESS_KEY=" + "wJalrXUtnFEMI/K7MDENG/bPxRfiCYzz", "wJalrX"),
    "basic": ("Authorization: Basic " + "dXNlcjpodW50ZXIy", "dXNlcj"),
    "bare basic": ("send Basic " + "dXNlcjpodW50ZXIy with it", "dXNlcj"),
    "password is": ("my password is Tr0ub4dor", "Tr0ub4"),
    "client secret": ('"client_secret": "' + 'Zq8.abc~def"', "Zq8"),
    "mysql": ("mysql -u root -pS3cr3tPw app", "S3cr3t"),
    "redis": ("redis://:" + "h0tsauce@cache:6379", "h0tsauce"),
    "sendgrid": ("SG" + ".abcDEF123456.ghiJKL789012mnoPQR", "abcDEF"),
    "google": ("ya" + "29.a0AfH6SMBxxxxxxxxxxxx", "a0AfH6"),
    "azure": ("AccountKey=" + "abcd1234efgh5678==;", "abcd1234"),
    "curl": ("curl -u admin:letmein9 https://x.example", "letmein9"),
    "cookie": ("Cookie: session=" + "s%3Aabc123def456", "abc123"),
    "slack hook": ("https://hooks.slack" + ".com/services/T00/B00/XyZzY123", "XyZzY"),
    "quoted": ('password: "correct horse battery"', "horse"),
    "bare aws": ("wJalrXUtnFEMI/K7MDENG/" + "bPxRfiCYEXAMPLEKEY", "K7MDENG"),
    "passphrase": ("the passphrase correct horse battery staple", "staple"),
}


@pytest.mark.parametrize("secret,part", _MISSED.values(), ids=_MISSED.keys())
def test_more_secrets_never_get_through(secret: str, part: str) -> None:
    assert part not in (judge.cleaned(f"before {secret} after") or "")


_NAMED = (
    'authToken = "zq81vv"',
    '{"refreshToken": "zq81vv"}',
    "apiToken:zq81vv",
    "token          = zq81vv",
    "deploy --token zq81vv",
    "deploy --key=zq81vv",
    "mariadb -u root -pzq81vv app",
    "DB_PW=zq81vv",
    "pw: zq81vv",
    "https://x.example/f?sv=1&sig=zq81vv",
    "the pin code 481516 opens it",
    "login admin / zq81vv",
    "zq81vv is the key",
    "apikeys: zq81vv",
    "sessionid=zq81vv",
    "OAuthToken2 = zq81vv",
    "client-creds: zq81vv",
)


@pytest.mark.parametrize("text", _NAMED)
def test_a_named_secret_is_never_sent(text: str) -> None:
    assert judge.cleaned(f"before {text} after") is None


@pytest.mark.parametrize(
    "text",
    [
        "design: keep the header small",
        "The design is done and the signal = strong",
        "author: Jane Doe",
        "keyword: routing",
        "compass is pointing north",
        "spin: 3 times a day",
        "assign = the next free worker",
        "the keyboard is broken",
        "monkey is a mammal",
        "Passage 3 is about pipelines",
        "opinion: the signpost was credible",
        "authority is shared, --design flat",
        "This is the key point of the essay",
        "That was as a key part of history",
        "aaaA sigma = 2, pinned: true, passive: false",
    ],
)
def test_ordinary_sentences_are_not_skipped(text: str) -> None:
    assert judge.cleaned(text) == text


_HOSTILE = (
    "aB",
    "A",
    "key_",
    "-key ",
    "--",
    "login ",
    "is the ",
    "token" + " " * 300,
    "pin code ",
    "eyJ-",
    "sk-",
    "a",
    "a1",
    "-----BEGIN ",
    "://",
    "://a",
    "a:",
    "basic ",
    "bearer ",
    "key ",
    "token=",
    "session",
    "mysql -p",
    "curl ",
    "-",
    ".",
    "=",
    " ",
    "\n",
    "Aa+/",
)


@pytest.mark.parametrize("unit", _HOSTILE)
def test_every_pattern_is_linear(unit: str) -> None:
    text = unit * (1_000_000 // len(unit))
    for pattern in judge.PATTERNS:
        started = time.thread_time()  # Processor time: a busy machine does not count.
        for _ in pattern.finditer(text):
            pass
        assert time.thread_time() - started < 1, pattern.pattern
    started = time.thread_time()
    judge.cleaned(text)
    assert time.thread_time() - started < 3


def test_settings_are_off_unless_everything_is_given() -> None:
    env = {
        "HEIMDALL_JUDGE": "on",
        "HEIMDALL_JUDGE_MODEL": MODEL,
        "HEIMDALL_JUDGE_USD_PER_MILLION": "0.5",
        "HEIMDALL_JUDGE_HOST": HOST,
        "HEIMDALL_JUDGE_WORKSPACE_USD": "1",
        "HEIMDALL_JUDGE_SERVER_USD": "5",
    }
    found = _judge(env)
    assert found is not None
    assert (found.sample, found.cap, found.provider_name) == (0.05, 10, HOST)
    assert _judge({}) is None
    for name in env:  # Each one is needed, the kill switch too.
        assert _judge({k: v for k, v in env.items() if k != name}) is None, name
    assert _judge({**env, "HEIMDALL_JUDGE": "off"}) is None
    for name, wrong in (
        ("HEIMDALL_JUDGE", "yes"),
        ("HEIMDALL_JUDGE_USD_PER_MILLION", "-1"),
        ("HEIMDALL_JUDGE_SERVER_USD", "lots"),
        ("HEIMDALL_JUDGE_SAMPLE", "2"),
        ("HEIMDALL_JUDGE_CAP", "0"),
    ):
        with pytest.raises(ConfigError):
            _judge({**env, name: wrong})


@pytest.mark.parametrize(
    ("fmt", "whole", "events"),
    [
        (
            "chat",
            {"choices": [{"message": {"content": "hi"}, "finish_reason": "stop"}]},
            [
                {"choices": [{"delta": {"content": "h"}}]},
                {"choices": [{"delta": {"content": "i"}}]},
            ],
        ),
        (
            "messages",
            {"content": [{"type": "thinking", "thinking": "x"}, {"type": "text", "text": "hi"}]},
            [
                {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "h"}},
                {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "i"}},
            ],
        ),
        (
            "responses",
            {"output": [{"type": "message", "content": [{"type": "output_text", "text": "hi"}]}]},
            [
                {"type": "response.output_text.delta", "delta": "h"},
                {"type": "response.output_text.delta", "delta": "i"},
            ],
        ),
    ],
)
def test_the_answer_is_read_from_every_format(
    fmt: str, whole: dict[str, Any], events: list[dict[str, Any]]
) -> None:
    answer = judge.Answer(fmt)
    answer.whole(json.dumps(whole).encode())
    assert (answer.text, answer.tool) == ("hi", False)
    streamed = judge.Answer(fmt)
    for event in events:
        streamed.event(json.dumps(event).encode())
    streamed.event(b"[DONE]")
    assert (streamed.text, streamed.tool) == ("hi", False)


@pytest.mark.parametrize(
    ("fmt", "event"),
    [
        ("chat", {"choices": [{"delta": {"tool_calls": [{"index": 0}]}}]}),
        ("messages", {"type": "content_block_start", "content_block": {"type": "tool_use"}}),
        ("responses", {"type": "response.output_item.added", "item": {"type": "function_call"}}),
    ],
)
def test_a_tool_call_is_noticed(fmt: str, event: dict[str, Any]) -> None:
    answer = judge.Answer(fmt)
    answer.event(json.dumps(event).encode())
    assert answer.tool


# --- With the database ------------------------------------------------------------------------


def turns(text: str = QUESTION, **more: Any) -> Turns:
    return Turns(text, 0, 0, 0, False, 0, False, last_user_text=text, **more)


class FakeJudge:
    def __init__(self) -> None:
        self.seen: list[dict[str, Any]] = []
        self.status = 200
        self.error: Exception | None = None
        self.gate: asyncio.Event | None = None
        self.answer: dict[str, Any] = {
            "type": "choice",
            "choice": "yes",
            "probabilities": {"yes": 0.9},
        }
        self.extra: dict[str, Any] = {}
        self.cost: float | None = 0.000002

    async def __call__(self, request: httpx.Request) -> httpx.Response:
        self.seen.append(json.loads(request.content))
        if self.gate is not None:
            await self.gate.wait()
        if self.error is not None:
            raise self.error
        usage: dict[str, Any] = {"input_tokens": 90}
        if self.cost is not None:
            usage["cost"] = self.cost
        body = {
            "model": f"{MODEL}-20261201",
            "provider": "GoodHost",
            "answers": {"done": self.answer},
            "usage": usage,
        } | self.extra
        return httpx.Response(self.status, json=body)


class Bench:
    def __init__(self, pool: db.Database, **changes: Any) -> None:
        self.pool = pool
        self.ledger = Ledger(pool, 60)
        self.workspace = f"ws-{uuid.uuid4().hex[:8]}"
        self.fake = FakeJudge()
        self.work: set[asyncio.Task[Any]] = set()
        self.draw = 0.0
        self.settings = SETTINGS.__class__(**{**SETTINGS.__dict__, **changes})
        self.judge = judge.Judge(
            httpx.AsyncClient(transport=httpx.MockTransport(self.fake)),
            "http://test/api/v1",
            "stand-in",
            self.settings,
            pool,
            PreferenceStore(pool),
            TASKS,
            self.spawn,
            draw=lambda: self.draw,
        )

    def spawn[T](self, work: Coroutine[Any, Any, T]) -> asyncio.Task[T]:
        task = asyncio.create_task(work)
        self.work.add(task)
        return task

    async def setup(self, on: bool = True) -> "Bench":
        limits = Limits(10**9, 1000, 50)
        await Access(self.pool).set_environment(self.workspace, limits, self.workspace)
        if on:
            await self.pool.execute(
                "INSERT INTO core.preferences (workspace_id, judge_model, judge_host, judge_at)"
                " VALUES ($1, $2, $3, now())",
                self.workspace,
                self.settings.model,
                self.settings.host,
            )
        return self

    async def preferences(self) -> Preferences:
        return await PreferenceStore(self.pool).get(self.workspace)

    after_hold: Any = None

    async def request(self, key: uuid.UUID | None = None, **decision: Any) -> uuid.UUID:
        record = {
            "model": "test/model",
            "effort": "low",
            "task": "translate",
            "task_from": "reader",
            "reason": "auto",
        } | decision
        hold = Hold(uuid.uuid4(), uuid.uuid4(), key)
        await self.ledger.reserve(
            self.workspace,
            "test/model",
            1000,
            b"d" * 32,
            None,
            "chat",
            "auto",
            record,
            None,
            hold=hold,
        )
        await self.ledger.settle(hold, Usage(500), Ending("succeeded"))
        return hold.request_id

    async def judged(
        self,
        text: str = QUESTION,
        reply: str = REPLY,
        *,
        policy: ConnectionPolicy | None = None,
        request: uuid.UUID | None = None,
        tool: bool = False,
        cut_off: bool = False,
        key: uuid.UUID | None = None,
        **decision: Any,
    ) -> uuid.UUID:
        request = request or await self.request(key, **decision)
        sample = self.judge.offer(
            self.workspace,
            await self.preferences(),
            policy or ConnectionPolicy(),
            turns(text),
            "chat",
        )
        if sample is not None:
            message: dict[str, Any] = {"content": reply}
            if tool:
                message["tool_calls"] = [{"id": "c"}]
            sample.whole(json.dumps({"choices": [{"message": message}]}).encode())
            sample.deliver(request, cut_off=cut_off)
        await self.finish()
        return request

    async def finish(self) -> None:
        while self.work:
            await self.work.pop()

    async def rows(self, sql: str = "SELECT * FROM core.judgements") -> list[Any]:
        return list(await self.pool.fetch(f"{sql} WHERE workspace_id = $1", self.workspace))

    async def skips(self) -> dict[str, int]:
        return {r["reason"]: r["n"] for r in await self.rows("SELECT * FROM core.judge_skips")}

    async def money(self) -> tuple[int, int]:
        found = await self.rows("SELECT * FROM core.judge_budget")
        return (found[0]["held_nanos"], found[0]["spent_nanos"]) if found else (0, 0)


@pytest.fixture
async def pool(database: Database) -> AsyncIterator[db.Database]:
    found = await db.connect(database.url)
    await db.migrate(found)
    await found.execute("DELETE FROM core.judge_server_budget")
    yield found
    await found.close()


async def bench(pool: db.Database, on: bool = True, **changes: Any) -> Bench:
    return await Bench(pool, **changes).setup(on)


async def test_it_is_off_until_a_workspace_turns_it_on(pool: db.Database) -> None:
    b = await bench(pool, on=False)
    assert (await b.preferences()).judge_model is None
    await b.judged()
    assert b.fake.seen == [] and await b.rows() == []


async def test_consent_holds_only_for_the_model_and_host_it_named(pool: db.Database) -> None:
    for column in ("judge_model", "judge_host"):
        b = await bench(pool)
        await pool.execute(
            f"UPDATE core.preferences SET {column} = 'other' WHERE workspace_id = $1", b.workspace
        )
        await b.judged()
        assert b.fake.seen == []


async def test_a_judged_request_is_pinned_recorded_and_paid_apart(pool: db.Database) -> None:
    b = await bench(pool)
    before = await b.ledger.balance(b.workspace)
    request = await b.request()
    spent = await b.ledger.balance(b.workspace)
    attempts = await b.rows("SELECT * FROM core.attempts")
    await b.judged(request=request)
    (sent,) = b.fake.seen
    assert sent["model"] == MODEL
    assert sent["provider"]["only"] == [HOST]
    assert sent["provider"]["allow_fallbacks"] is False
    assert sent["provider"]["data_collection"] == "deny"
    assert "ZEBEDIAH-MARKER" in sent["state"] and "QUINCE-MARKER" in sent["state"]
    assert b.workspace not in json.dumps(sent) and "test/model" not in json.dumps(sent)
    (row,) = await b.rows()
    assert (row["request_id"], row["verdict"], row["task"]) == (request, "pass", "translate")
    assert (row["model"], row["effort"], row["host"]) == ("test/model", "low", HOST)
    assert row["sample"] == pytest.approx(0.05) and row["cost_nanos"] == 2000
    assert await b.money() == (0, 2000)
    # The ledger, its caps and its rows are as they were.
    assert await b.ledger.balance(b.workspace) == spent != before
    assert len(await b.rows("SELECT * FROM core.attempts")) == len(attempts)
    receipt = show_receipt(await b.ledger.receipt(b.workspace, request))  # type: ignore[arg-type]
    assert receipt["judge"] == {"model": f"{MODEL}-20261201", "host": HOST, "text_sent": True}


@pytest.mark.parametrize(
    ("answer", "verdict"),
    [
        ({"type": "choice", "choice": "no", "probabilities": {"no": 0.8}}, "fail"),
        ({"type": "choice", "choice": "yes", "probabilities": {"yes": 0.6}}, "unsure"),
        ({"type": "choice", "choice": "yes"}, "unsure"),
        (
            {"type": "choice", "choice": "cannot_tell", "probabilities": {"cannot_tell": 1}},
            "unsure",
        ),
        ({"type": "refusal"}, "unsure"),
    ],
)
async def test_verdicts(pool: db.Database, answer: dict[str, Any], verdict: str) -> None:
    b = await bench(pool)
    b.fake.answer = answer
    await b.judged()
    assert [r["verdict"] for r in await b.rows()] == [verdict]


async def test_another_host_answering_discards_and_pauses(pool: db.Database) -> None:
    b = await bench(pool)
    b.fake.extra = {"provider": "Elsewhere"}
    await b.judged()
    await b.judged()
    assert len(b.fake.seen) == 1
    assert [r["verdict"] for r in await b.rows()] == [None]
    assert await b.money() == (0, 2000)  # It was billed all the same.


async def test_a_truncated_reply_is_discarded(pool: db.Database) -> None:
    b = await bench(pool)
    b.fake.extra = {"truncated": True}
    await b.judged()
    assert [r["verdict"] for r in await b.rows()] == [None]
    assert await b.skips() == {"truncated": 1}


@pytest.mark.parametrize(
    ("status", "error", "cost", "held", "spent"),
    [
        (400, None, None, False, 0),  # certainly not billed
        (None, httpx.ConnectError("x"), None, False, 0),
        (500, None, None, True, 0),  # unknown: the hold stays
        (None, httpx.ReadTimeout("x"), None, True, 0),
        (200, None, None, True, 0),
        (200, None, 0.000002, False, 2000),
    ],
)
async def test_every_end_settles_the_hold(
    pool: db.Database,
    status: int | None,
    error: Exception | None,
    cost: float | None,
    held: bool,
    spent: int,
) -> None:
    b = await bench(pool)
    b.fake.status, b.fake.error, b.fake.cost = status or 200, error, cost
    await b.judged()
    now_held, now_spent = await b.money()
    assert (now_held > 0, now_spent) == (held, spent)
    server = await pool.fetchrow("SELECT held_nanos, spent_nanos FROM core.judge_server_budget")
    assert server is not None and (server[0], server[1]) == (now_held, now_spent)


@pytest.mark.parametrize("which", ["workspace_budget_nanos", "server_budget_nanos"])
async def test_over_budget_nothing_is_sent(pool: db.Database, which: str) -> None:
    b = await Bench(pool, **{which: 10}).setup()
    await b.judged()
    assert b.fake.seen == [] and await b.rows() == []
    assert await b.skips() == {"budget": 1}


async def test_the_server_budget_outlasts_a_deleted_workspace(pool: db.Database) -> None:
    first = await bench(pool)
    await first.judged()
    async with pool.acquire() as conn:
        for statement in _ERASE:
            await conn.execute(statement, first.workspace)
    for table in ("judgements", "judge_budget", "judge_skips"):
        assert (
            await pool.fetch(f"SELECT 1 FROM core.{table} WHERE workspace_id = $1", first.workspace)
            == []
        )
    assert await pool.fetchval("SELECT spent_nanos FROM core.judge_server_budget") == 2000


async def test_an_old_server_deletes_a_workspace_with_judge_rows(pool: db.Database) -> None:
    b = await bench(pool)
    await b.judged()
    await b.judged(tool=True)
    assert await b.skips() == {"tool_call": 1}
    async with pool.acquire() as conn, conn.transaction():
        for statement in (s for s in _ERASE if "core.judge" not in s):  # As an old server.
            await conn.execute(statement, b.workspace)
    for table in ("judgements", "judge_budget", "judge_skips"):
        assert await b.rows(f"SELECT * FROM core.{table}") == []


@pytest.mark.parametrize(
    ("changes", "why"),
    [
        ({"tool": True}, "tool_call"),
        ({"cut_off": True}, "cut_off"),
        ({"text": "x" * 7000}, "too_long"),
        ({"reply": "x " * 7000}, "too_long"),
        ({"text": "my password is hunter22"}, "secret"),
        ({"reply": "the passphrase is correct horse"}, "secret"),
    ],
)
async def test_what_is_not_judged(pool: db.Database, changes: dict[str, Any], why: str) -> None:
    b = await bench(pool)
    await b.judged(**changes)
    assert b.fake.seen == []
    assert await b.skips() == {why: 1}


@pytest.mark.parametrize("decision", [{"task_from": "caller"}, {"task_from": None, "task": None}])
async def test_only_kinds_the_reader_gave(pool: db.Database, decision: dict[str, Any]) -> None:
    b = await bench(pool)
    await b.judged(**decision)
    assert b.fake.seen == []


@pytest.mark.parametrize(
    "policy",
    [
        ConnectionPolicy("only", (ConnectionTarget("provider", "anthropic"),)),
        ConnectionPolicy("only", (ConnectionTarget("provider", "openrouter"),)),
        ConnectionPolicy(key_targets=(ConnectionTarget("provider", "openai"),)),
    ],
)
async def test_an_excluded_host_gets_nothing(pool: db.Database, policy: ConnectionPolicy) -> None:
    b = await bench(pool)
    await b.judged(policy=policy)
    assert b.fake.seen == []
    assert await b.skips() == {"excluded_host": 1}


async def test_policy_saved_after_the_request_counts(pool: db.Database) -> None:
    b = await bench(pool)
    await pool.execute(
        "UPDATE core.preferences SET connection_mode = 'only', connection_targets ="
        ' \'[{"kind": "provider", "id": "anthropic"}]\' WHERE workspace_id = $1',
        b.workspace,
    )
    sample = b.judge.offer(
        b.workspace,
        Preferences(judge_model=MODEL, judge_host=HOST),
        ConnectionPolicy(),
        turns(),
        "chat",
    )
    assert sample is not None
    sample.whole(json.dumps({"choices": [{"message": {"content": REPLY}}]}).encode())
    sample.deliver(await b.request())
    await b.finish()
    assert b.fake.seen == []


async def test_sampling(pool: db.Database) -> None:
    b = await bench(pool)
    b.draw = 0.05
    await b.judged()
    b.draw = 0.049
    await b.judged()
    assert len(b.fake.seen) == 1


async def test_each_key_and_conversation_counts_at_most_the_cap(pool: db.Database) -> None:
    b = await bench(pool, cap=2)
    for _ in range(4):
        await b.judged()  # one key (none) for all
    assert len(b.fake.seen) == 2
    assert await b.skips() == {"capped": 2}


async def test_held_texts_are_bounded(pool: db.Database) -> None:
    b = await bench(pool)
    wishes = await b.preferences()

    def offer(workspace: str) -> Any:
        return b.judge.offer(workspace, wishes, ConnectionPolicy(), turns(), "chat")

    held = [offer(b.workspace) for _ in range(judge.MOST_HELD_EACH)]
    assert all(s.skip is None for s in held)
    extra = offer(b.workspace)
    assert (extra.skip, extra.latest, extra.earlier) == ("memory_full", "", ())
    others = [offer(f"ws-other-{n}") for n in range(judge.MOST_HELD)]
    taken = [s for s in others if s.skip is None]
    assert len(held) + len(taken) == judge.MOST_HELD  # One workspace cannot take them all.
    assert len(taken) > judge.MOST_HELD_EACH
    extra.deliver(await b.request())
    await b.finish()
    assert await b.skips() == {"memory_full": 1} and b.fake.seen == []
    del held, others, taken, extra
    gc.collect()
    assert offer(b.workspace).skip is None


def test_a_long_stream_is_not_kept() -> None:
    answer = judge.Answer("chat")
    for _ in range(1000):
        answer.event(json.dumps({"choices": [{"delta": {"content": "y" * 100}}]}).encode())
    assert answer.too_long and len(answer.text) <= judge.MOST_ANSWER + 100


async def test_no_text_reaches_the_database_or_the_logs(
    pool: db.Database, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    b = await bench(pool)
    b.fake.status = 400
    b.fake.extra = {"error": {"message": f"bad input {QUESTION}"}}
    await b.judged()
    b.fake.status = 200
    b.fake.extra = {}
    await b.judged()
    b.fake.answer = {"type": "choice", "choice": "ZEBEDIAH-MARKER"}
    await b.judged()
    tables = await pool.fetch(
        "SELECT table_name FROM information_schema.tables WHERE table_schema = 'core'"
    )
    stored = [
        str(dict(r))
        for t in tables
        for r in await pool.fetch(f"SELECT * FROM core.{t['table_name']}")
    ]
    for marker in ("ZEBEDIAH-MARKER", "QUINCE-MARKER"):
        assert marker not in "\n".join(stored)
        assert marker not in caplog.text


async def test_the_report_adds_the_judge(pool: db.Database) -> None:
    b = await bench(pool)
    await b.judged()
    b.fake.answer = {"type": "choice", "choice": "no", "probabilities": {"no": 0.9}}
    await b.judged()
    b.fake.answer = {"type": "refusal"}
    await b.judged()
    await b.judged(tool=True)
    report = await read_evidence(pool, b.workspace, "month")
    (row,) = report["kinds"][0]["models"]
    assert row["judge"]["sampled"] == 3
    assert row["judge"]["skipped"] == {"tool_call": 1}
    (version,) = row["judge"]["versions"]
    assert version["judge"] == f"{MODEL}-20261201" and version["host"] == HOST
    assert (version["n"], version["passes"], version["pass_rate"], version["unsure"]) == (
        2,
        1,
        0.5,
        1,
    )
    assert version["unsure_rate"] == pytest.approx(1 / 3, abs=1e-4)
    assert len(version["interval"]) == 2 and version["checked"] is False
    assert report["judge_spend"] == {"month_spent": "0.000006000", "month_held": "0.000000000"}


SERVER = {
    "HEIMDALL_POOL_FILE": "",
    "HEIMDALL_TASK_READER": "nobody/reader",
    "HEIMDALL_TASK_READER_USD_PER_MILLION": "0.01",
    "HEIMDALL_JUDGE": "on",
    "HEIMDALL_JUDGE_MODEL": MODEL,
    "HEIMDALL_JUDGE_USD_PER_MILLION": "0.1",
    "HEIMDALL_JUDGE_HOST": HOST,
    "HEIMDALL_JUDGE_PROVIDER_NAME": "GoodHost",
    "HEIMDALL_JUDGE_WORKSPACE_USD": "1",
    "HEIMDALL_JUDGE_SERVER_USD": "2",
    "HEIMDALL_JUDGE_SAMPLE": "1",
    "HEIMDALL_CAP_USD": "100",
}


# --- The real server, with a stand-in for every provider --------------------------------------


@pytest.mark.own_database
async def test_the_server_judges_after_replying(
    tmp_path: Path, database: Database, upstream: Upstream
) -> None:
    upstream.host_name = "GoodHost"
    upstream.decide = lambda _: {
        "task": {"type": "choice", "choice": "translate", "probabilities": {"translate": 0.9}},
        "done": {"type": "choice", "choice": "yes", "probabilities": {"yes": 0.9}},
    }
    gateway: Gateway = await launch(tmp_path, database, upstream, "judged", SERVER)
    try:
        body = {"model": "auto", "messages": [{"role": "user", "content": QUESTION}]}
        reply = await gateway.chat(body=body)
        assert reply.status_code == 200, reply.text
        await asyncio.sleep(1)
        judged = [c for c in upstream.calls if "done" in c.get("questions", {})]
        assert judged == []  # off by default
        await database.rows(
            "INSERT INTO core.preferences (workspace_id, judge_model, judge_host, judge_at)"
            f" VALUES ('judged', '{MODEL}', '{HOST}', now())"
        )
        reply = await gateway.chat(body=body)
        assert reply.status_code == 200, reply.text
        for _ in range(100):
            rows = await database.rows("SELECT * FROM core.judgements WHERE verdict IS NOT NULL")
            if rows:
                break
            await asyncio.sleep(0.05)
        assert [r["verdict"] for r in rows] == ["pass"]
        receipt = await gateway.client.get(f"/v1/requests/{reply.headers['Heimdall-Request-Id']}")
        assert receipt.json()["judge"]["text_sent"] is True
    finally:
        await gateway.client.aclose()
        gateway.kill()
    assert QUESTION not in next(tmp_path.glob("server-*.log")).read_text()


@pytest.mark.own_database
async def test_the_server_judges_a_stream(
    tmp_path: Path, database: Database, upstream: Upstream
) -> None:
    def chunk(**delta: Any) -> bytes:
        body = {"object": "chat.completion.chunk", "choices": [{"index": 0, **delta}]}
        return f"data: {json.dumps(body)}\n\n".encode()

    upstream.host_name = "GoodHost"
    upstream.decide = lambda _: {
        "task": {"type": "choice", "choice": "translate", "probabilities": {"translate": 0.9}},
        "done": {"type": "choice", "choice": "no", "probabilities": {"no": 0.9}},
    }
    upstream.script = lambda *_: [
        chunk(delta={"content": "QUINCE-"}),
        chunk(delta={"content": "MARKER"}, finish_reason="stop"),
        b"data: [DONE]\n\n",
    ]
    gateway = await launch(tmp_path, database, upstream, "streamed", SERVER)
    try:
        await database.rows(
            "INSERT INTO core.preferences (workspace_id, judge_model, judge_host, judge_at)"
            f" VALUES ('streamed', '{MODEL}', '{HOST}', now())"
        )
        body = {
            "model": "auto",
            "stream": True,
            "messages": [{"role": "user", "content": QUESTION}],
        }
        reply = await gateway.chat(body=body)
        assert reply.status_code == 200 and "MARKER" in reply.text
        for _ in range(100):
            rows = await database.rows("SELECT * FROM core.judgements WHERE verdict IS NOT NULL")
            if rows:
                break
            await asyncio.sleep(0.05)
        assert [r["verdict"] for r in rows] == ["fail"]
        judged = [c for c in upstream.calls if "done" in c.get("questions", {})]
        assert "QUINCE-MARKER" in judged[0]["state"]
    finally:
        await gateway.client.aclose()
        gateway.kill()


async def test_only_owners_and_admins_turn_it_on(pool: db.Database) -> None:
    b = await bench(pool, on=False)
    access, store = Access(pool), PreferenceStore(pool)
    who = {}
    for role in ("owner", "admin", "developer", "viewer"):
        account = await pool.fetchval(
            "INSERT INTO core.accounts (issuer, subject, email) VALUES ('test', $1, 'x')"
            " RETURNING id",
            f"{role}-{b.workspace}",
        )
        await pool.execute(
            "INSERT INTO core.members (workspace_id, account_id, role) VALUES ($1, $2, $3)",
            b.workspace,
            account,
            role,
        )
        who[role] = account
    app = FastAPI()
    app.state.judge = b.judge

    @app.exception_handler(ApiError)
    async def refused(_: Request, exc: ApiError) -> JSONResponse:
        return JSONResponse({"code": exc.code}, exc.status)

    def me(who: Annotated[str, Header()]) -> Person:
        return Person(uuid.UUID(who), "x")

    app.include_router(judge.judge_routes(me, lambda: access, lambda: store))
    path = f"/v1/workspaces/{b.workspace}/routing/judge"
    wanted = {"on": True, "model": MODEL, "host": HOST}
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:

        async def put(role: str, body: dict[str, Any]) -> httpx.Response:
            return await client.put(path, json=body, headers={"who": str(who[role])})

        for role in ("developer", "viewer"):
            assert (await put(role, wanted)).status_code == 403
        assert (await put("owner", {**wanted, "host": "other"})).status_code == 400
        assert (await store.get(b.workspace)).judge_model is None
        assert (await put("admin", wanted)).json()["on"] is True
        saved = await pool.fetchrow(
            "SELECT judge_by, judge_at FROM core.preferences WHERE workspace_id = $1", b.workspace
        )
        assert saved is not None and saved["judge_by"] == who["admin"] and saved["judge_at"]
        seen = await client.get(path, headers={"who": str(who["viewer"])})
        assert seen.json()["on"] is True
        assert (await put("owner", {"on": False})).json()["on"] is False


async def test_the_judge_never_holds_up_the_caller(pool: db.Database) -> None:
    b = await bench(pool)
    b.fake.gate = asyncio.Event()  # The judge does not answer until this is set.
    sample = b.judge.offer(b.workspace, await b.preferences(), ConnectionPolicy(), turns(), "chat")
    assert sample is not None
    sample.whole(json.dumps({"choices": [{"message": {"content": REPLY}}]}).encode())
    sample.deliver(await b.request())  # Returns at once: nothing here is awaited.
    for _ in range(200):
        if b.fake.seen:
            break
        await asyncio.sleep(0.01)
    assert b.fake.seen and [r["verdict"] for r in await b.rows()] == [None]
    b.fake.gate.set()
    await b.finish()
    assert [r["verdict"] for r in await b.rows()] == ["pass"]


async def test_filtering_stays_off_the_loop(
    pool: db.Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    b, on = await bench(pool), []
    real = judge.cleaned

    def seen(text: str) -> str | None:
        on.append(threading.current_thread() is threading.main_thread())
        return real(text)

    monkeypatch.setattr(judge, "cleaned", seen)
    await b.judged()
    assert b.fake.seen and on and not any(on)


async def test_a_very_long_earlier_message_skips_the_sample(pool: db.Database) -> None:
    b = await bench(pool)
    sample = b.judge.offer(
        b.workspace,
        await b.preferences(),
        ConnectionPolicy(),
        turns(earlier=(("user", "x " * 20_000),)),
        "chat",
    )
    assert sample is not None and (sample.skip, sample.earlier) == ("too_long", ())


@pytest.mark.parametrize(
    "change",
    [
        "UPDATE core.api_keys SET revoked_at = now() WHERE workspace_id = $1",
        "UPDATE core.api_keys SET paused_at = now() WHERE workspace_id = $1",
        "UPDATE core.api_keys SET expires_at = now() - interval '1 s' WHERE workspace_id = $1",
        "UPDATE core.workspaces SET status = 'suspended' WHERE id = $1",
        "UPDATE core.preferences SET judge_model = NULL WHERE workspace_id = $1",
    ],
)
async def test_it_is_asked_again_right_before_sending(
    pool: db.Database, change: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    b = await bench(pool)
    key = await pool.fetchval("SELECT id FROM core.api_keys WHERE workspace_id = $1", b.workspace)
    hold = judge.Judge._hold

    async def then_changed(*args: Any) -> bool:
        kept = await hold(*args)

        async def later() -> None:  # Once the hold is saved.
            await pool.execute(change, b.workspace)

        b.after_hold = later
        return kept

    send = judge.Judge._still_allowed

    async def checked(*args: Any) -> bool:
        await b.after_hold()
        return await send(*args)

    monkeypatch.setattr(judge.Judge, "_hold", then_changed)
    monkeypatch.setattr(judge.Judge, "_still_allowed", checked)
    await b.judged(key=key)
    assert b.fake.seen == [] and await b.rows() == []
    assert await b.money() == (0, 0)


@pytest.mark.parametrize(
    "said",
    [
        "other/model",
        f"{MODEL} QUINCE-MARKER",
        f"{MODEL}-ZEBEDIAH-MARKER",
        f"{MODEL}" + "-1" * 60,
        None,
    ],
)
async def test_an_odd_model_name_is_not_stored(pool: db.Database, said: str | None) -> None:
    b = await bench(pool)
    b.fake.extra = {"model": said}
    request = await b.judged()
    (row,) = await b.rows()
    assert (row["judge"], row["verdict"]) == (MODEL, None)
    receipt = show_receipt(await b.ledger.receipt(b.workspace, request))  # type: ignore[arg-type]
    assert receipt["judge"]["model"] == MODEL


async def test_a_failed_call_is_no_version_in_the_report(pool: db.Database) -> None:
    b = await bench(pool)
    await b.judged()
    b.fake.status = 500
    await b.judged()
    (row,) = (await read_evidence(pool, b.workspace, "month"))["kinds"][0]["models"]
    assert [v["judge"] for v in row["judge"]["versions"]] == [f"{MODEL}-20261201"]
    assert (row["judge"]["sampled"], row["judge"]["skipped"]) == (2, {"failed": 1})


async def test_the_report_keeps_its_own_caps_and_read_limit(pool: db.Database) -> None:
    b = await bench(pool, cap=100)
    for _ in range(12):
        await b.judged()
    (row,) = (await read_evidence(pool, b.workspace, "quarter"))["kinds"][0]["models"]
    assert row["judge"]["versions"][0]["n"] == 10  # One key, so ten, as for reports.
    (row,) = (await read_evidence(pool, b.workspace, "quarter", most=3))["kinds"][0]["models"]
    assert (row["judge"]["sampled"], row["judge"]["versions"][0]["n"]) == (3, 3)
