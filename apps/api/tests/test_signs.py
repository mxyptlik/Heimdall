"""Trouble is seen in ordinary traffic, in every format, and good work is left alone."""

import json
import uuid
from pathlib import Path
from typing import Any

import pytest

from heimdall_api.formats import FORMATS, Outcome
from heimdall_api.signs import (
    BAD_CALL,
    CAME_BACK,
    COMPLAINT,
    CUT_OFF,
    OUTSIDE,
    REPEATING,
    STUCK,
    outcome_of,
    result,
    signs,
)

from .conftest import Database, Upstream, launch
from .test_step3 import receipt

CHAT, MESSAGES, RESPONSES = FORMATS
Turn = tuple[str, str, str]
"""A tool, what it was given, and what came back."""
FAIL = "FAILED test_basket.py::test_total - assert 3 == 4\n1 failed, 5 passed in 0.{}s"
TOOLS = ["test", "edit", "read"]


def chat(turns: list[Turn]) -> Any:
    messages: list[Any] = [{"role": "user", "content": "fix it"}]
    for i, (tool, given, back) in enumerate(turns):
        function = {"name": tool, "arguments": given}
        call = {"id": str(i), "type": "function", "function": function}
        messages.append({"role": "assistant", "content": None, "tool_calls": [call]})
        messages.append({"role": "tool", "tool_call_id": str(i), "content": back})
    tools = [{"type": "function", "function": {"name": t}} for t in TOOLS]
    return CHAT, {"model": "auto", "messages": messages, "tools": tools}


def anthropic(turns: list[Turn]) -> Any:
    messages: list[Any] = [{"role": "user", "content": "fix it"}]
    for i, (tool, given, back) in enumerate(turns):
        try:
            asked = json.loads(given)
        except ValueError:
            asked = given
        use = {"type": "tool_use", "id": str(i), "name": tool, "input": asked}
        told = {"type": "tool_result", "tool_use_id": str(i), "content": back}
        reminder = {"type": "text", "text": "Remember to be brief."}  # as some agents add
        messages.append({"role": "assistant", "content": [use]})
        messages.append({"role": "user", "content": [told, reminder]})
    return MESSAGES, {"model": "auto", "messages": messages, "tools": [{"name": t} for t in TOOLS]}


def responses(turns: list[Turn]) -> Any:
    items: list[Any] = [{"role": "user", "content": "fix it"}]
    for i, (tool, given, back) in enumerate(turns):
        items.append({"type": "reasoning", "summary": []})
        items.append({"type": "function_call", "call_id": str(i), "name": tool, "arguments": given})
        items.append({"type": "function_call_output", "call_id": str(i), "output": back})
    return RESPONSES, {
        "model": "auto",
        "input": items,
        "tools": [{"type": "function", "name": t} for t in TOOLS],
    }


def edit(n: int) -> Turn:
    return ("edit", json.dumps({"try": n}), "Edited.")


def run(back: str) -> Turn:
    return ("test", "{}", back)


CASES: list[tuple[str, list[Turn], set[str]]] = [
    ("one failure is normal work", [run(FAIL.format(1))], set()),
    ("fixed", [run(FAIL.format(1)), edit(1), run("6 passed in 0.1s")], set()),
    ("the same error once more", [run(FAIL.format(1)), edit(1), run(FAIL.format(2))], {CAME_BACK}),
    (
        "still the same after two attempts",
        [run(FAIL.format(1)), edit(1), run(FAIL.format(2)), edit(2), run(FAIL.format(3))],
        {STUCK},
    ),
    (
        "a different test fails each time, which is progress",
        [
            run("FAILED test_a - assert 1 == 2\n3 failed in 1s"),
            edit(1),
            run("FAILED test_b - assert 2 == 5\n2 failed in 1s"),
            edit(2),
            run("FAILED test_c - KeyError\n1 failed in 1s"),
        ],
        set(),
    ),
    (
        "a dead service is not the model's fault",
        [t for n in range(4) for t in (run("Error: connect ECONNREFUSED 127.0.0.1:5432"), edit(n))][
            :-1
        ],
        {OUTSIDE},
    ),
    ("the same call and answer four times", [("read", '{"a": "b"}', "same")] * 4, {REPEATING}),
    ("three times is still common in good work", [("read", '{"a": "b"}', "same")] * 3, set()),
    ("waiting for a silent terminal", [("read", '{"keys": "", "wait": 9}', "")] * 6, set()),
    ("waiting for something that changes", [run("10%"), run("40%"), run("90%")], set()),
    (
        "reading code that talks about errors",
        [
            ("read", '{"f": "a"}', "def f():\n    raise ValueError('failed')  # Error: exit code"),
            edit(1),
            ("read", '{"f": "a"}', "def f():\n    raise ValueError('failed')  # Error: exit code"),
            edit(2),
            ("read", '{"f": "a"}', "def f():\n    raise ValueError('failed')  # Error: exit code"),
        ],
        set(),
    ),
    ("a tool that does not exist", [("teleport", "{}", "Unknown tool")], {BAD_CALL}),
]


@pytest.mark.parametrize("shape", [chat, anthropic, responses])
@pytest.mark.parametrize(("name", "turns", "expected"), CASES, ids=[c[0] for c in CASES])
def test_signs(shape: Any, name: str, turns: list[Turn], expected: set[str]) -> None:
    fmt, body = shape(turns)
    fmt.check(body)
    assert set(signs(fmt.turns(body).steps)) == expected


@pytest.mark.parametrize("shape", [chat, responses])
def test_a_call_that_cannot_be_read(shape: Any) -> None:
    fmt, body = shape([("edit", '{"path": "a.py", ', "Could not parse the arguments")])
    assert BAD_CALL in signs(fmt.turns(body).steps)


def test_only_the_latest_turn_is_judged() -> None:
    fmt, body = chat([("teleport", "{}", "Unknown tool"), edit(1)])
    assert signs(fmt.turns(body).steps) == ()
    body["messages"] += [
        {"role": "assistant", "content": "Done."},
        {"role": "user", "content": "ok"},
    ]
    assert signs(fmt.turns(body).steps) == ()


@pytest.mark.parametrize("name", [["a"], {"b": 1}, None, 5])
def test_odd_names_do_no_harm(name: Any) -> None:
    for shape in (chat, anthropic, responses):
        fmt, body = shape([("test", "{}", "ok")])
        text = json.dumps(body).replace('"name": "test"', f'"name": {json.dumps(name)}')
        fmt.turns(json.loads(text))


def test_a_huge_result_is_read_quickly() -> None:
    assert result("a " * 2_000_000 + "\n1 failed").error
    assert not result("= " * 2_000_000).error


@pytest.mark.parametrize(
    ("fmt", "events"),
    [
        (CHAT, [{"choices": [{"finish_reason": "length"}]}]),
        (MESSAGES, [{"type": "message_delta", "delta": {"stop_reason": "max_tokens"}}]),
        (MESSAGES, [{"type": "message", "stop_reason": "max_tokens"}]),
        (
            RESPONSES,
            [
                {
                    "type": "response.incomplete",
                    "response": {"incomplete_details": {"reason": "max_output_tokens"}},
                }
            ],
        ),
    ],
)
def test_an_answer_that_was_cut_off_says_so(fmt: Any, events: list[Any]) -> None:
    outcome = Outcome()
    for event in events:
        fmt.read(event, outcome)
    assert outcome.cut_off


def test_a_report_counts_for_more_than_a_sign() -> None:
    def said(seen: list[str] | None, *reports: tuple[str, str]) -> Any:
        return outcome_of(seen, reports)["result"]

    assert said(None) == "unknown"
    assert said([]) == said([CAME_BACK, OUTSIDE]) == "no_trouble_seen"
    assert said([STUCK]) == said([CUT_OFF]) == "trouble"
    assert said([STUCK, COMPLAINT]) == "redone"
    assert said([STUCK], ("judge", "failure"), ("tests", "success")) == "worked"


async def test_a_request_is_judged_by_the_one_after_it(
    tmp_path: Path, shared_database: Database, upstream: Upstream
) -> None:
    def decide(state: str) -> dict[str, Any]:
        said = state.rsplit("user: ", 1)[-1]
        wrong = "yes" if said in ("still broken", "the login page is broken too") else "no"
        new = "new" if said == "the login page is broken too" else "same"
        return {
            "change": {"type": "choice", "choice": new},
            "wrong": {"type": "choice", "choice": wrong},
            "task": {
                "type": "choice",
                "choice": "change-codebase",
                "probabilities": {"change-codebase": 0.9},
            },
        }

    upstream.decide = decide
    extra = {
        "HEIMDALL_POOL_FILE": "",
        "HEIMDALL_CAP_USD": "1000",
        "HEIMDALL_TASK_READER": "maker/decider-1",
        "HEIMDALL_TASK_READER_USD_PER_MILLION": "0",
    }
    gateway = await launch(tmp_path, shared_database, upstream, f"ws-{uuid.uuid4().hex[:8]}", extra)

    async def send(messages: list[Any]) -> Any:
        body = {"model": "auto", "messages": messages, "tools": chat([])[1]["tools"]}
        reply = await gateway.client.post("/v1/chat/completions", json=body)
        assert reply.status_code == 200, reply.text
        return reply

    async def how(reply: Any) -> Any:
        shown = await receipt(gateway, reply)
        return shown["result"], shown["source"], shown["signs"]

    _, whole = chat(
        [run(FAIL.format(1)), edit(1), run(FAIL.format(2)), edit(2), run(FAIL.format(3))]
    )
    said = whole["messages"]
    first = await send(said[:1])
    assert await how(first) == ("unknown", None, None)
    replies = [await send(said[:n]) for n in (3, 5, 7, 9)]
    await send(said[:9])  # The same request again says nothing about the answer to it.
    assert await how(replies[-1]) == ("unknown", None, None)
    last = await send(said[:11])
    assert await how(first) == ("no_trouble_seen", "observed", [])
    assert await how(replies[1]) == ("no_trouble_seen", "observed", [CAME_BACK])
    talk = [{"role": "assistant", "content": "Fixed."}, {"role": "user", "content": "still broken"}]
    end = await send([*said[:11], *talk])
    assert await how(last) == ("redone", "observed", [COMPLAINT])
    more = [{"role": "assistant", "content": "Ok."}]
    more.append({"role": "user", "content": "the login page is broken too"})
    await send([*said[:11], *talk, *more])  # Another fault is new work, not a complaint.
    assert await how(end) == ("no_trouble_seen", "observed", [])
    path = f"/v1/requests/{end.headers['heimdall-request-id']}/tasks"
    task, _ = (await gateway.client.get(path)).json()["tasks"]
    assert task["signs"] == {COMPLAINT: 1, CAME_BACK: 1, STUCK: 1}
    await gateway.client.aclose()
    gateway.kill()
