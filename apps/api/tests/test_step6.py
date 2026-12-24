"""Build step 6: comparing hosted decision models.

No decision model is called here. Replies have the shape in OpenRouter's documentation, and
made-up answers show whether the comparison can tell a helpful model from a useless one.
"""

import asyncio
import json
import random
from collections import Counter
from collections.abc import Callable
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import pytest

from heimdall_api.decider import KINDS, QUESTIONS, VERSION, Decider, Reading, read
from heimdall_api.provider import ProviderRefused, ProviderUncertain
from lab import embedllm
from lab.__main__ import DECISIONS, main
from lab.ask import ANSWERS, CANDIDATES, WAITS_S, Answer, Answers, file_for, in_order, load, run
from lab.compare import (
    LENGTH,
    PERFECT,
    SUBJECTS_OF_KIND,
    TABLE,
    Trial,
    by_answers,
    compare,
    subject,
    true_kind,
)
from lab.embedllm import DataError, Question, Recorded
from lab.report import decision_verdict, render_decisions
from lab.stats import cost_per_success_ratio_by, success_difference_by

from .conftest import Database, Upstream, launch

NAME = "maker/decider-1"
Handler = Callable[[httpx.Request], httpx.Response]


def reply(**changes: Any) -> dict[str, Any]:
    """The documented example, with our two questions."""
    shares = dict.fromkeys(KINDS, 0) | {"law": Decimal("0.84"), "ethics": Decimal("0.16")}
    return {
        "id": "gen-dec-1789738314-X5e5eKGQdvR9rblyX250",
        "model": f"{NAME}-20261201",
        "provider": "Maker",
        "answers": {
            "kind": {"type": "choice", "choice": "law", "probabilities": shares},
            "difficulty": {"type": "score", "score": 1.5, "confidence": 0.9},
        },
        "usage": {"cost": 0.000019992, "input_tokens": 476, "output_tokens": 70},
    } | changes


def encoded(data: Any) -> bytes:
    return json.dumps(data, default=float).encode()


def decider(handler: Handler, price: str = "0.05", **settings: Any) -> Decider:
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return Decider(client, "http://test/api/v1", "secret", NAME, Decimal(price), **settings)


# --- The connection -----------------------------------------------------------------------


async def test_a_question_is_asked_and_read() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, content=encoded(reply()))

    found = await decider(handler).ask("May a landlord — keep it?")
    assert found == Reading(
        kind="law",
        kind_share=0.84,
        difficulty=0.5,
        cut_short=False,
        model=f"{NAME}-20261201",
        provider="Maker",
        input_tokens=476,
        cost_nanos=19_992,
    )
    assert str(seen[0].url) == "http://test/api/v1/decisions"
    assert seen[0].headers["authorization"] == "Bearer secret"
    assert json.loads(seen[0].content) == {
        "model": NAME,
        "state": "May a landlord — keep it?",
        "questions": QUESTIONS,
        "provider": {
            "max_price": {"prompt": "0.05", "completion": "0", "request": "0"},
            "data_collection": "allow",
        },
    }


def test_a_declined_question_is_not_guessed() -> None:
    answers = reply()["answers"] | {"difficulty": {"type": "refusal"}}
    found = read(encoded(reply(answers=answers, truncated=True)))
    assert (found.kind, found.difficulty, found.cut_short) == ("law", None, True)


KIND, HARD = reply()["answers"]["kind"], reply()["answers"]["difficulty"]


@pytest.mark.parametrize(
    "changes",
    [
        {"answers": {"kind": KIND}},
        {"answers": {"kind": {**KIND, "choice": "invented"}, "difficulty": HARD}},
        {"answers": {"kind": HARD, "difficulty": HARD}},
        {"answers": {"kind": KIND, "difficulty": {**HARD, "score": 3.01}}},
        {"answers": {"kind": KIND, "difficulty": {**HARD, "score": -0.1}}},
        {"answers": {"kind": KIND, "difficulty": {**HARD, "score": True}}},
        {"answers": {"kind": KIND, "difficulty": {**HARD, "score": float("nan")}}},
        {"answers": [KIND, HARD]},
        {"model": None},
        {"usage": {}},
    ],
)
def test_unclear_replies_are_rejected(changes: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        read(encoded(reply(**changes)))


async def test_failures_say_whether_money_may_be_owed() -> None:
    def lost(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow")

    def unreachable(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down")

    with pytest.raises(ProviderRefused) as refused:
        error = {"error": {"code": 400, "message": "score is not supported"}}
        await decider(lambda r: httpx.Response(400, json=error)).ask("?")
    assert (refused.value.status, refused.value.reason) == (400, "score is not supported")
    with pytest.raises(ProviderRefused):
        await decider(unreachable).ask("?")
    for handler in (lost, lambda r: httpx.Response(502), lambda r: httpx.Response(200, text="?")):
        with pytest.raises(ProviderUncertain):
            await decider(handler).ask("?")


def test_the_most_a_question_can_cost_is_known_beforehand() -> None:
    asked = decider(lambda r: httpx.Response(500), price="0.1")
    # $0.1 per million tokens is 100 billionths each, and no token is shorter than a byte.
    assert asked.most("é" * 1000) - asked.most("") == 2000 * 100
    assert asked.most("") > len(json.dumps(QUESTIONS)) * 100
    with pytest.raises(ValueError, match="output"):
        decider(lambda r: httpx.Response(500), output_usd_per_million=Decimal(1))


# --- Asking within a limit ----------------------------------------------------------------


def some(count: int) -> tuple[list[Question], dict[str, str]]:
    made = [Question(str(i), "task", 9, frozenset()) for i in range(count)]
    return made, {q.id: f"question {q.id}" for q in made}


async def no_pause(seconds: float) -> None:
    await asyncio.sleep(0)


async def test_the_limit_is_never_passed_even_with_many_at_once(tmp_path: Path) -> None:
    most = decider(lambda r: httpx.Response(500)).most("question 10")
    busy = highest = 0

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal busy, highest
        busy += 1
        highest = max(highest, busy)
        await asyncio.sleep(0.01)
        busy -= 1
        cost = {"cost": most / 1e9, "input_tokens": 1}  # Every call costs as much as it can.
        return httpx.Response(200, content=encoded(reply(usage=cost)))

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    asked = Decider(client, "http://test", "secret", NAME, Decimal("0.05"))
    questions, texts = some(100)
    done = await run(asked, questions, texts, 20 * most, tmp_path, no_pause)
    assert highest > 1
    assert done.spent_nanos <= 20 * most
    assert 19 <= done.answered <= 20
    assert (done.left, done.stopped) == (100 - done.answered, "the spending limit was reached")


async def test_a_stopped_run_continues_without_asking_twice(tmp_path: Path) -> None:
    asked: Counter[str] = Counter()

    def handler(request: httpx.Request) -> httpx.Response:
        asked[json.loads(request.content)["state"]] += 1
        return httpx.Response(200, content=encoded(reply()))

    questions, texts = some(30)
    first = await run(decider(handler), in_order(questions)[:10], texts, 10**9, tmp_path)
    second = await run(decider(handler), questions, texts, 10**9, tmp_path)
    assert (first.answered, second.answered, second.left) == (10, 20, 0)
    assert set(asked.values()) == {1} and len(asked) == 30
    saved = load(file_for(NAME, tmp_path))
    assert saved.found.keys() == {q.id for q in questions}
    assert saved.model == f"{NAME}-20261201"
    assert "question 1" not in file_for(NAME, tmp_path).read_text()  # Never the question's text.


async def test_a_question_is_tried_again_and_unknown_costs_count(tmp_path: Path) -> None:
    replies = [
        httpx.Response(429),
        httpx.Response(502),
        httpx.Response(200, content=encoded(reply(usage={"input_tokens": 5}))),
    ]
    pauses: list[float] = []

    async def pause(seconds: float) -> None:
        pauses.append(seconds)

    asked = decider(lambda r: replies.pop(0))
    questions, texts = some(1)
    done = await run(asked, questions, texts, 10**9, tmp_path, pause)
    assert (done.answered, done.stopped, pauses) == (1, None, list(WAITS_S[:2]))
    # The first was not billed. The second may have been, and the third did not say.
    assert done.spent_nanos == 2 * asked.most(texts["0"])


@pytest.mark.parametrize("status", [400, 401, 402, 404])
async def test_a_refusal_stops_the_run_at_once(tmp_path: Path, status: int) -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(status)

    questions, texts = some(50)
    done = await run(decider(handler), questions, texts, 10**9, tmp_path, no_pause)
    assert calls <= 8 and done.answered == done.spent_nanos == 0
    assert done.stopped and f"status {status}" in done.stopped


async def test_a_new_version_is_never_mixed_in(tmp_path: Path) -> None:
    questions, texts = some(3)
    old = decider(lambda r: httpx.Response(200, content=encoded(reply())))
    new = decider(lambda r: httpx.Response(200, content=encoded(reply(model="newer"))))
    await run(old, questions[:1], texts, 10**9, tmp_path)
    done = await run(new, questions, texts, 10**9, tmp_path)
    assert done.answered == 0 and done.stopped and "version changed" in done.stopped
    assert len(load(file_for(NAME, tmp_path)).found) == 1


def test_damaged_or_outdated_answers_are_refused(tmp_path: Path) -> None:
    line = json.dumps({"id": "1", "reading": read(encoded(reply())).__dict__, "ms": 5})
    head = json.dumps({"asked": NAME, "questions": VERSION})
    for text, problem in (
        (f"{head}\n{line}\n{line[:40]}", "line 3 is damaged"),
        (f"{head}\n{line}\n{line}", "twice"),
        (json.dumps({"asked": NAME, "questions": "older"}), "worded"),
    ):
        (tmp_path / "a.jsonl").write_text(text)
        with pytest.raises(DataError, match=problem):
            load(tmp_path / "a.jsonl")


def test_asking_needs_a_listed_model_a_limit_and_a_key(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    model = next(iter(CANDIDATES))
    for bad in (["typesafe/jev-1.16", "1"], [model, "6"], [model, "NaN"], [model, "1", "0"]):
        assert main(["ask", *bad]) == 2
        assert "Give a listed model" in capsys.readouterr().out
    assert main(["ask", model, "1"]) == 2
    assert "is not set" in capsys.readouterr().out
    assert main(["ask", model]) == 2


def test_changed_question_text_is_refused(tmp_path: Path) -> None:
    file = tmp_path / "questions.csv"
    file.write_text("prompt_id,prompt\n1,changed\n")
    with pytest.raises(DataError, match="not the file"):
        embedllm.texts([], file)


# --- The comparison -----------------------------------------------------------------------


@pytest.fixture(scope="module")
def recorded() -> Recorded:
    return embedllm.load()


@pytest.fixture(scope="module")
def trial(recorded: Recorded) -> Trial:
    return Trial(recorded)


def reading(kind: str | None, difficulty: float | None, cost: int = 9000) -> Reading:
    return Reading(kind, None, difficulty, False, "made-up-1", None, 400, cost)


def answers(
    name: str, recorded: Recorded, say: Callable[[Question], tuple[str | None, float | None]]
) -> Answers:
    everyone = (*recorded.fit, *recorded.test)
    found = {q.id: Answer(q.id, reading(*say(q)), 100) for q in everyone}
    return Answers(name, "made-up-1", found)


def helpful(recorded: Recorded, seed: int = 1) -> Answers:
    """Names the kind of work, wrongly one time in ten, and roughly senses difficulty."""
    rng = random.Random(seed)

    def say(q: Question) -> tuple[str, float]:
        failed = 1 - len(q.right) / len(recorded.models)
        kind = true_kind(q) if rng.random() < 0.9 else rng.choice(list(KINDS))
        return kind, min(1, max(0, failed + rng.gauss(0, 0.2)))

    return answers("maker/helpful", recorded, say)


def useless(recorded: Recorded, seed: int = 2) -> Answers:
    rng = random.Random(seed)
    return answers("maker/useless", recorded, lambda q: (rng.choice(list(KINDS)), rng.random()))


def test_the_comparison_tells_a_helpful_model_from_a_useless_one(
    recorded: Recorded, trial: Trial
) -> None:
    good = trial.score(by_answers(helpful(recorded)), recorded.test, hide=False)
    assert good.beats_table and good.beats_shuffled and good.fee_share > 0
    bad = trial.score(by_answers(useless(recorded)), recorded.test, hide=False)
    assert not bad.beats_shuffled


def test_the_controls_are_sorted_with_real_names(recorded: Recorded) -> None:
    subjects = {subject(q.task) for q in recorded.test}
    named = [name for names in SUBJECTS_OF_KIND.values() for name in names.split()]
    assert len(named) == len(set(named)) and set(named) <= subjects
    assert subjects - set(named) == {"miscellaneous", "truthfulqa-mc1"}
    assert set(SUBJECTS_OF_KIND) < set(KINDS)


def test_the_table_knows_nothing_about_hidden_work(recorded: Recorded, trial: Trial) -> None:
    row = trial.score(TABLE, recorded.test, hide=True)
    assert len(row.used) == 1
    assert row.difference.value == row.lift.value == 0
    assert row.cost_ratio and row.cost_ratio.value == pytest.approx(1)


def small(count: int = 60) -> Recorded:
    """Twelve subjects, each half easy and half hard. Only the big model manages hard ones."""

    def part(name: str) -> tuple[Question, ...]:
        made = []
        for i in range(12 * count):
            easy = i % 2 == 0
            who = {"big-70b", "small-2b"} if easy else {"big-70b"}
            ident = f"{name}-{'easy' if easy else 'hard'}-{i}"
            made.append(Question(ident, f"subject-{i % 24 // 2}", 400, frozenset(who)))
        return tuple(made)

    return Recorded(("big-70b", "small-2b"), part("fit"), part("test"))


def told(q: Question) -> tuple[str | None, float | None]:
    return None, 0.1 if "easy" in q.id else 0.9


def test_rules_carry_over_to_hidden_subjects() -> None:
    data = small()
    found = compare(data, [answers("maker/told", data, told)])
    row = found.hidden[0]
    assert found.passes and decision_verdict(found).startswith("Use `maker/told`")
    assert row.used == {"small-2b": pytest.approx(0.5), "big-70b": pytest.approx(0.5)}
    assert row.success == 1 and row.lift.value == pytest.approx(0.25)


def test_the_hidden_subject_never_shapes_its_own_rules() -> None:
    data = small()
    # Subject 0 is the opposite of the others: its "easy" questions defeat the small model.
    fit = tuple(
        Question(q.id, q.task, 400, frozenset({"big-70b"})) if q.task == "subject-0" else q
        for q in data.fit
    )
    way = by_answers(answers("maker/told", data, told))
    plain, turned = Trial(data), Trial(Recorded(data.models, fit, data.test))
    assert turned.rules(way, "subject-0")[1] == plain.rules(way, "subject-0")[1]
    assert turned.rules(way, None)[1] != plain.rules(way, None)[1]


def test_a_fee_can_cost_more_than_it_saves() -> None:
    data = small()
    dear = {
        key: Answer(key, reading(a.reading.kind, a.reading.difficulty, 10**6), 100)
        for key, a in answers("maker/told", data, told).found.items()
    }
    found = compare(data, [Answers("maker/told", "made-up-1", dear)])
    assert not found.passes
    assert "does not clearly beat the task table." in decision_verdict(found)


def test_a_failure_is_blamed_on_the_data_when_even_the_control_fails() -> None:
    data = small()
    found = compare(data, [answers("maker/silent", data, lambda q: (None, None))])
    assert not found.passes and not found.can_tell
    assert decision_verdict(found).startswith("Not shown: ")
    row = next(r for r in found.hidden if r.name == "maker/silent")
    # A control that passes means the data can tell, so the decision model is to blame.
    passing = compare(data, [answers("maker/told", data, told)]).hidden[0]
    able = replace(found, hidden=(row, replace(passing, name=PERFECT.name)))
    assert decision_verdict(able).startswith("Use no decision model: ")


def test_the_winner_is_picked_before_the_final_questions() -> None:
    data = small()
    # One is only good on the first set, the other only on the last.
    early = answers("maker/early", data, lambda q: told(q) if q.id[0] == "f" else (None, 0.5))
    late = answers("maker/late", data, lambda q: told(q) if q.id[0] == "t" else (None, 0.5))
    found = compare(data, [late, early])
    assert found.picked == "maker/early"


def test_a_declined_question_goes_to_the_safe_default() -> None:
    data = small()
    row = Trial(data).score(
        by_answers(answers("maker/silent", data, lambda q: (None, None))), data.test, hide=True
    )
    assert row.used == {"big-70b": 1}


def test_unfinished_answers_are_left_out_and_said_so() -> None:
    data = small()
    whole = answers("maker/told", data, told)
    part = Answers("maker/part", "made-up-1", dict(list(whole.found.items())[:100]))
    found = compare(data, [part])
    assert (found.picked, found.unfinished) == (None, {"maker/part": 100})
    text = render_decisions(found)
    assert "Not decided" in text and "`maker/part` has answered only 100." in text


def test_similar_tasks_are_hidden_together(recorded: Recorded) -> None:
    assert subject("gpqa-main-n-shot") == subject("gpqa-diamond-zeroshot")
    assert subject("mmlu-high-school-physics") == subject("mmlu-conceptual-physics") == "physics"
    assert subject("mmlu-professional-law") != subject("mmlu-international-law")
    assert len({subject(q.task) for q in recorded.test}) == 56


def test_ranges_hold_when_whole_subjects_go_well_or_badly(recorded: Recorded) -> None:
    """With the real, very unequal, subject sizes."""
    sizes = list(Counter(subject(q.task) for q in recorded.test).values())
    groups = [i for i, n in enumerate(sizes) for _ in range(n // 4 + 1)]
    rng, rounds, held = random.Random(6), 600, Counter[str]()
    ones = [1.0] * len(groups)
    for _ in range(rounds):
        shift = [rng.uniform(-0.15, 0.15) for _ in sizes]
        ours = [float(rng.random() < 0.7 + shift[g]) for g in groups]
        theirs = [float(rng.random() < 0.7) for _ in groups]
        gap = success_difference_by(ours, theirs, groups)
        held["difference"] += gap.low <= 0 <= gap.high
        ratio = cost_per_success_ratio_by((ones, ours), (ones, theirs), groups)
        assert ratio
        held["ratio"] += ratio.low <= 1 <= ratio.high
    assert all(0.93 <= n / rounds for n in held.values()), held


def test_the_saved_comparison_is_what_the_lab_produces(recorded: Recorded) -> None:
    saved = [load(path) for path in sorted(ANSWERS.glob("*.jsonl"))]
    text = render_decisions(compare(recorded, saved))
    assert DECISIONS.read_text(encoding="utf-8") == text
    assert f"| {LENGTH.name} " in text and f"| {TABLE.name} " in text


@pytest.mark.own_database
async def test_the_real_gateway_makes_the_compared_choices(
    recorded: Recorded, trial: Trial, database: Database, upstream: Upstream, tmp_path: Path
) -> None:
    way = by_answers(helpful(recorded))
    labels, good = trial.rules(way, "law")
    law = [q for q in recorded.test if subject(q.task) == "law"][:40]
    file = tmp_path / "lab-pool.json"
    file.write_text(json.dumps(trial.pool_file(good)))
    gateway = await launch(tmp_path, database, upstream, "lab", {"HEIMDALL_POOL_FILE": str(file)})

    async def send(q: Question) -> None:
        body = {
            "model": "auto",
            "max_tokens": 200,
            "messages": [{"role": "user", "content": q.id + "x" * q.input_bytes}],
        }
        said = await gateway.client.post(
            "/v1/chat/completions", json=body, headers={"Heimdall-Task": labels(q)[0]}
        )
        assert said.status_code == 200

    try:
        await asyncio.gather(*(send(q) for q in law))
    finally:
        await gateway.client.aclose()
        gateway.kill()
    expected = Counter(trial.choose_all(way, "law", law).values())
    assert len(expected) > 1
    assert Counter(c["model"] for c in upstream.calls) == expected
