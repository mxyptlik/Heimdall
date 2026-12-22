"""Build step 5: the evaluation lab.

The replay runs the gateway's own router on recorded public results.
"""

import asyncio
import json
import random
from collections import Counter
from pathlib import Path
from statistics import fmean
from typing import Any

import httpx
import pytest

from lab import embedllm
from lab.__main__ import REPORT
from lab.embedllm import DataError, Question, Recorded
from lab.replay import Report, billions, plan, replay
from lab.report import render, verdict
from lab.stats import cost_per_success, cost_per_success_ratio, success_difference, success_rate

from .conftest import Database, Upstream, launch

BIG, MIDDLE, SMALL = "big-70b", "middle-7b", "small-2b"
HEADER = "prompt_id,model_id,category_id,label,prompt,model_name,category\n"


@pytest.fixture(scope="module")
def recorded() -> Recorded:
    return embedllm.load()


@pytest.fixture(scope="module")
def report(recorded: Recorded) -> Report:
    return replay(recorded)


# --- Recorded results ---------------------------------------------------------------------


def row(prompt: str, model: str, label: str, text: str = "why?") -> str:
    return f'{prompt},0,0,{label},"{text}",{model},Some_Task\n'


def test_results_are_read_and_kept_without_the_question(tmp_path: Path) -> None:
    lines = [HEADER, row("1", "b", "1"), row("1", "a", "0"), row("2", "a", "1"), row("2", "b", "1")]
    models, questions, left_out = embedllm.collect(lines)
    file = tmp_path / "kept.csv"
    embedllm.save(file, models, {"fit": questions[:1], "test": questions[1:]})
    kept = embedllm.load(file)
    assert (kept.models, left_out) == (("a", "b"), 0)
    assert kept.fit == (Question("1", "some-task", 4, frozenset({"b"})),)
    assert kept.test == (Question("2", "some-task", 4, frozenset({"a", "b"})),)
    assert "why" not in file.read_text()


def test_missing_or_unclear_results_are_refused() -> None:
    with pytest.raises(DataError, match="missing"):
        embedllm.collect([HEADER, row("1", "a", "1"), row("2", "a", "1"), row("2", "b", "1")])
    with pytest.raises(DataError, match="unclear"):
        embedllm.collect([HEADER, row("1", "a", "maybe")])


def test_questions_recorded_repeatedly_are_left_out() -> None:
    once = [row("1", "a", "1"), row("1", "b", "0")]
    twice = [row("2", "a", "1"), row("2", "b", "1"), row("2", "a", "1")]
    two_texts = [row("3", "a", "1"), row("3", "b", "1", "other?")]
    _, questions, left_out = embedllm.collect([HEADER, *once, *twice, *two_texts])
    assert ([q.id for q in questions], left_out) == (["1"], 2)


def test_a_question_cannot_be_used_for_both_choosing_and_scoring(tmp_path: Path) -> None:
    same = [Question("1", "t", 4, frozenset())]
    embedllm.save(tmp_path / "kept.csv", ["a"], {"fit": same, "test": same})
    with pytest.raises(DataError, match="both"):
        embedllm.load(tmp_path / "kept.csv")


# --- Intervals ----------------------------------------------------------------------------


def test_intervals_match_published_values() -> None:
    # Wilson, 81 of 263: Newcombe 1998, table I.
    found = success_rate([1] * 81 + [0] * 182)
    assert (round(found.low, 4), round(found.high, 4)) == (0.2553, 0.3662)
    # No successes in 20 still leaves room for some.
    assert success_rate([0] * 20).high == pytest.approx(0.1611, abs=1e-4)


def test_a_few_questions_without_disagreement_prove_nothing() -> None:
    # By hand: one win and one loss added to 5 makes 7, so 1.96 * sqrt((2 / 7) / 7).
    assert success_difference([1] * 5, [1] * 5).low == pytest.approx(-0.396, abs=1e-3)


def test_intervals_hold_the_truth_about_95_times_in_100() -> None:
    rng, held, rounds = random.Random(5), Counter[str](), 1500
    for _ in range(rounds):
        ours, theirs, spent, spent_theirs = [], [], [], []
        for _ in range(200):
            hard = rng.random() < 0.4  # both do worse on the same questions, as in real life
            ours.append(float(rng.random() < (0.4 if hard else 0.9)))
            theirs.append(float(rng.random() < (0.5 if hard else 0.9)))
            size = rng.uniform(1, 3)
            spent.append(size)
            spent_theirs.append(4 * size)
        gap = success_difference(ours, theirs)
        held["difference"] += gap.low <= -0.04 <= gap.high
        each = cost_per_success(spent, ours)
        assert each
        held["cost"] += each.low <= 2 / 0.70 <= each.high
        ratio = cost_per_success_ratio((spent, ours), (spent_theirs, theirs))
        assert ratio
        held["ratio"] += ratio.low <= 0.74 / 0.70 / 4 <= ratio.high
    assert all(0.93 <= n / rounds <= 0.97 for n in held.values()), held


def test_no_success_has_no_cost_per_success() -> None:
    assert cost_per_success([1, 1], [0, 0]) is None


# --- The comparison -----------------------------------------------------------------------


def questions(part: str, count: int, **right: float) -> list[Question]:
    """Two tasks. Each model is right on this share of each: easy__small=0.9."""
    names = {"big": BIG, "middle": MIDDLE, "small": SMALL}
    made = []
    for task in ("easy", "hard"):
        for i in range(count):
            who = {
                names[key.split("__")[1]]
                for key, share in right.items()
                if key.startswith(task) and i < share * count
            }
            made.append(Question(f"{part}-{task}-{i}", task, 400, frozenset(who)))
    return made


SKILLS = {"easy__big": 0.9, "easy__small": 0.9, "hard__big": 0.8, "hard__small": 0.1}
SKILLS |= {"easy__middle": 0.9, "hard__middle": 0.3}


def made_up(test: dict[str, float] = SKILLS, count: int = 500) -> Recorded:
    fit, scored = questions("fit", count, **SKILLS), questions("test", count, **test)
    return Recorded((BIG, MIDDLE, SMALL), tuple(fit), tuple(scored))


def test_every_baseline_is_reported_with_intervals(report: Report) -> None:
    assert [s.name for s in report.scores] == [
        "Heimdall router",
        "Best single model",
        "Cheapest model",
        "Task table",
        "Router choices, shuffled",
    ]
    for score in report.scores:
        assert score.cost_per_success and score.cost_ratio
        for found in (score.success, score.cost_per_success):
            assert found.low < found.value < found.high
    text = render(report)
    assert all(f"| {s.name} " in text for s in report.scores)


def test_good_routing_is_recognised() -> None:
    found = replay(made_up())
    router, best, cheapest, table, shuffled = found.scores
    assert router.used == {SMALL: pytest.approx(0.5), BIG: pytest.approx(0.5)}
    assert router.success.value == best.success.value == pytest.approx(0.85)
    assert router.beats_best and verdict(found).startswith("Routing wins")
    assert not cheapest.beats_best
    assert table.success == router.success
    # Half small, half big, on every question: the average of all four cases.
    assert shuffled.success.value == pytest.approx((0.9 + 0.9 + 0.8 + 0.1) / 4)
    assert shuffled.cost == pytest.approx(router.cost)
    assert found.perfect.success.value >= router.success.value


def test_routing_that_fails_on_new_questions_is_rejected() -> None:
    found = replay(made_up({**SKILLS, "easy__small": 0.5}))
    assert not found.scores[0].beats_best
    assert verdict(found) == f"Use one model, `{BIG}`: routing succeeded less often."


def test_too_few_questions_cannot_prove_that_routing_wins() -> None:
    found = replay(made_up(count=20))
    assert found.scores[0].success.value == found.scores[1].success.value
    assert verdict(found) == f"Use one model, `{BIG}`: routing may succeed too much less often."


def test_routing_that_saves_nothing_is_rejected() -> None:
    same = {**SKILLS, "easy__small": 0.1, "easy__middle": 0.1}
    fit, scored = questions("fit", 5000, **same), questions("test", 5000, **same)
    found = replay(Recorded((BIG, MIDDLE, SMALL), tuple(fit), tuple(scored)))
    assert verdict(found) == f"Use one model, `{BIG}`: routing is not clearly cheaper."


def test_choices_never_depend_on_the_questions_used_for_scoring(recorded: Recorded) -> None:
    flipped = tuple(
        Question(q.id, q.task, q.input_bytes, frozenset(recorded.models) - q.right)
        for q in recorded.test
    )
    changed = replay(Recorded(recorded.models, recorded.fit, flipped))
    assert changed.plan == plan(recorded.models, recorded.fit)
    assert changed.scores[0].used == replay(recorded).scores[0].used


def test_model_sizes_are_read_from_names_or_not_at_all() -> None:
    assert billions("Qwen__Qwen1.5-0.5B-Chat") == 0.5
    assert billions("mlabonne__AlphaMonarch-7B") == 7
    assert billions("bigscience__bloom-7b1") is None
    assert billions("Plaban81__Moe-4x7b-math-reason-code") is None
    assert billions("cloudyu__Mixtral_11Bx2_MoE_19B") is None
    assert billions("microsoft__phi-2") is None


def test_the_saved_report_is_what_the_lab_produces(report: Report) -> None:
    assert REPORT.read_text(encoding="utf-8") == render(report)


@pytest.mark.own_database
async def test_the_real_gateway_makes_the_replayed_choices(
    recorded: Recorded, database: Database, upstream: Upstream, tmp_path: Path
) -> None:
    chosen = plan(recorded.models, recorded.fit)
    file = tmp_path / "lab-pool.json"
    file.write_text(json.dumps(chosen.pool_file))
    gateway = await launch(tmp_path, database, upstream, "lab", {"HEIMDALL_POOL_FILE": str(file)})
    firsts = list({q.task: q for q in recorded.test}.values())
    assert len(firsts) > 50

    async def send(q: Question) -> httpx.Response:
        body: dict[str, Any] = {
            "model": "auto",
            "max_tokens": 200,
            "messages": [{"role": "user", "content": q.id + "x" * q.input_bytes}],
        }
        return await gateway.client.post(
            "/v1/chat/completions", json=body, headers={"Heimdall-Task": q.task}
        )

    try:
        replies = await asyncio.gather(*(send(q) for q in firsts))
        assert {r.status_code for r in replies} == {200}
        decisions = await database.rows("SELECT decision::text AS made FROM core.requests")
    finally:
        await gateway.client.aclose()
        gateway.kill()
    made = [json.loads(r["made"]) for r in decisions]
    assert {d["task"]: d["model"] for d in made} == dict(chosen.table)
    assert Counter(c["model"] for c in upstream.calls) == Counter(d["model"] for d in made)


def test_the_lab_averages_are_plain_averages(recorded: Recorded, report: Report) -> None:
    best = report.plan.best
    by_hand = fmean(best in q.right for q in recorded.test)
    assert report.scores[1].success.value == pytest.approx(by_hand)
