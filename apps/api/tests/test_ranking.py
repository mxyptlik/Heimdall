"""Every task gets a full order, whatever is missing, and every removal says why."""

import copy
import random
from datetime import date
from typing import Any

import pytest

from heimdall_api.gates import (
    Needs,
    Reason,
    Rules,
    State,
    find_replaced,
    how_far_back,
    line_of,
    most_it_could_cost,
    reasons,
)
from heimdall_api.ranking import Candidate, Ranker, Task, load_tasks, read_scores
from heimdall_api.shortlist import Shortlist, shortlist
from lab.which import families, load_cards, make_ranker, render

Json = dict[str, Any]
CARDS = load_cards()
TASKS = load_tasks()
TODAY = State(date(2026, 12, 23))
EASY = Needs(input_tokens=1000)


def card(name: str, **changes: Any) -> Json:
    found: Json = {
        "model_id": name,
        "provider": name.split("/")[0],
        "family": "f",
        "variant": None,
        "is_router": False,
        "released": "2026-06-01",
        "retires": None,
        "open_weight": False,
        "limits": {"context_window": 100_000, "max_output": 10_000},
        "modality": {"input": ["text"], "output": ["text"]},
        "supports": {"tools": True, "structured_output": True},
        "price_usd_per_million": {
            "input": 1.0, "output": 2.0, "cache_write": None, "long_prompt": [],
        },
        "hosts": [{"uptime_1d": 99.9}],
        "scores": [],
    }  # fmt: skip
    return {**found, **changes}


def order(cards: list[Json], task: Task, needs: Needs = EASY, rules: Rules | None = None) -> Any:
    return shortlist(task, needs, rules or Rules(), TODAY, cards, make_ranker(cards))


def complete(found: Shortlist, cards: list[Json]) -> None:
    """Every model is either placed or ruled out by name, and there is a choice."""
    assert found.order and found.close
    placed = {p.who.model for p in found.order}
    assert placed.isdisjoint(found.out) and placed | set(found.out) == {
        c["model_id"] for c in cards
    }
    assert all(any(r.strength == "never" for r in why) for why in found.out.values())
    assert all(r.name for p in found.order for r in p.against)


# --- The order ----------------------------------------------------------------------------


def test_every_task_gets_a_full_order() -> None:
    ranker = make_ranker(CARDS)
    for task in TASKS.values():
        complete(shortlist(task, EASY, Rules(), TODAY, CARDS, ranker), CARDS)


@pytest.mark.parametrize("seed", range(3))
def test_it_still_does_when_scores_prices_and_facts_are_missing(seed: int) -> None:
    pick = random.Random(seed)  # noqa: S311
    cards = copy.deepcopy(CARDS)
    for c in cards:
        c["scores"] = [s for s in c["scores"] if pick.random() > 0.8]
        if pick.random() < 0.3:
            c["price_usd_per_million"]["input"] = None
        if pick.random() < 0.3:
            c["supports"] = dict.fromkeys(c["supports"])
            c["limits"] = dict.fromkeys(c["limits"])
            c["hosts"] = None
    ranker = make_ranker(cards)
    for task in TASKS.values():
        complete(
            shortlist(task, Needs(tools=True, json_schema=True), Rules(), TODAY, cards, ranker),
            cards,
        )


def test_no_scores_at_all_still_gives_an_order() -> None:
    cards = [{**c, "scores": []} for c in CARDS]
    found = order(cards, TASKS["change-codebase"])
    complete(found, cards)
    assert {p.estimate.evidence for p in found.order} == {"none"}
    assert found == order(cards[::-1], TASKS["change-codebase"])  # ties do not depend on chance


def test_every_test_a_task_names_exists() -> None:
    areas = {s.area for s in read_scores(CARDS)}
    for task in TASKS.values():
        assert (task.tests | task.related) <= areas, task.id
        assert not task.tests & task.related, task.id


def scored(area: str, values: dict[str, float], effort: str | None = None) -> dict[str, list[Json]]:
    return {
        m: [{"area": area, "source": "s", "effort": effort, "value": v}] for m, v in values.items()
    }


def test_a_test_among_the_strong_is_not_read_as_one_among_the_weak() -> None:
    # Everyone took "wide". Only the strongest took "elite", where s4 came last with a low number.
    strong = {f"s{i}/m": 90.0 - i for i in range(5)}
    weak = {f"w{i}/m": 30.0 - i for i in range(5)}
    wide = scored("wide", {**strong, **weak})
    elite = scored("elite", {m: v / 10 for m, v in strong.items()})
    easy = scored("easy", {m: v * 10 for m, v in weak.items()})
    cards = [card(m, family=m, scores=wide[m] + elite.get(m, []) + easy.get(m, [])) for m in wide]
    found = order(cards, Task("t", "", frozenset({"elite", "easy"}), frozenset()))
    assert [p.who.model for p in found.order][:5] == sorted(strong)


def test_a_result_on_the_task_beats_general_strength() -> None:
    names = [f"p{i}/m" for i in range(8)]
    general = scored("general", {m: 80.0 - i for i, m in enumerate(names)})
    special = scored("sql", {m: 10.0 * i for i, m in enumerate(names)})
    cards = [card(m, family=m, scores=general[m] + special[m]) for m in names]
    ranker = make_ranker(cards)
    task = Task("sql", "", frozenset({"sql"}), frozenset())
    first, last = (ranker.estimate(Candidate(m, None), task) for m in (names[0], names[-1]))
    assert last.strength > first.strength
    assert (last.evidence, last.tests) == ("this task", ("sql",))


def test_a_free_or_batch_copy_adds_no_evidence() -> None:
    copies = [c for c in CARDS if c["variant"]]
    assert copies and not read_scores(copies)
    ranker = make_ranker(CARDS)
    for c in copies:
        plain = c["model_id"].split(":")[0]
        task = TASKS["change-codebase"]
        a, b = (ranker.estimate(Candidate(m, None), task) for m in (plain, c["model_id"]))
        assert a == b


def test_an_empty_ranker_answers() -> None:
    guess = Ranker([], {}).estimate(Candidate("a/b", None), TASKS["write"])
    assert guess.evidence == "none"
    assert families(CARDS[:1])


# --- The reasons --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("changes", "needs", "rules", "expected"),
    [
        ({}, {}, {"models": {"x/y"}}, "not_on_the_customers_list"),
        ({}, {}, {"providers": {"x"}}, "provider_not_allowed"),
        ({}, {}, {"blocked": {"a"}}, "blocked_by_the_customer"),
        ({}, {}, {"open_weights_only": True}, "not_open_weights"),
        ({}, {}, {"left_to_spend_usd": 0.000001}, "over_the_spending_limit"),
        ({"modality": {"input": ["text"], "output": ["image"]}}, {}, {}, "does_not_answer_in_text"),
        ({"is_router": True}, {}, {}, "chooses_a_model_itself"),
        ({"variant": "batch"}, {}, {}, "answers_hours_later"),
        ({"retires": "2026-12-23"}, {}, {}, "retired"),
        ({}, {"reads": {"text", "image"}}, {}, "cannot_read_image"),
        ({"supports": {"tools": False}}, {"tools": True}, {}, "no_tools"),
        ({}, {"input_tokens": 95_000}, {}, "too_long_for_it"),
        ({}, {"output_tokens": 20_000}, {}, "answer_too_long_for_it"),
        ({"price_usd_per_million": {"input": None, "output": 1}}, {}, {}, "no_known_price"),
    ],
)
def test_reasons_that_are_final(changes: Json, needs: Json, rules: Json, expected: str) -> None:
    wanted: Json = {k: frozenset(v) if isinstance(v, set) else v for k, v in needs.items()}
    allowed: Json = {k: frozenset(v) if isinstance(v, set) else v for k, v in rules.items()}
    found = reasons(card("a/b", **changes), Needs(**wanted), Rules(**allowed), TODAY)
    assert found == [Reason(expected, "never")]
    assert how_far_back(found) is None


def test_softer_reasons_only_move_a_model_back() -> None:
    cards = [
        card("a/down", hosts=[{"uptime_1d": 10.0}]),
        card("a/new-preview"),
        card("a/unknown", supports={"tools": None}, hosts=None),
        card("a/well"),
    ]
    found = order(cards, TASKS["write"], Needs(tools=True))
    assert [p.who.model for p in found.order] == ["a/well", "a/new-preview", "a/unknown", "a/down"]
    # With the good one gone there is still a choice, down to the last.
    assert order(cards[:1], TASKS["write"]).order[0].who.model == "a/down"


def test_only_the_customers_own_rules_can_leave_nothing_and_they_are_named() -> None:
    found = order(CARDS, TASKS["write"], rules=Rules(providers=frozenset({"nobody"})))
    assert found.order == ()
    assert found.rules_to_blame()[0] == "provider_not_allowed"
    assert "provider_not_allowed" in render(TASKS["write"], EASY, found)


def test_newer_versions_are_recognised_within_one_line_only() -> None:
    assert line_of("openai/gpt-6.2-sol") == line_of("openai/gpt-6.1-sol") == "openai/gpt-sol"
    assert line_of("openai/gpt-6.2-astra") != line_of("openai/gpt-6.2-sol")
    old = card("a/m-1", released="2026-01-01")
    new, trial = card("a/m-2"), card("a/m-3-preview", released="2026-12-01")
    assert find_replaced([old, new, trial]) == {"a/m-1": "a/m-2"}


def test_a_long_prompt_is_priced_at_its_dearer_rate() -> None:
    c = card("a/b")
    c["price_usd_per_million"]["long_prompt"] = [{"above_tokens": 500, "input": 3.0, "output": 4.0}]
    assert most_it_could_cost(c, Needs(input_tokens=1000)) == pytest.approx(0.007)
    assert most_it_could_cost(c, Needs(input_tokens=400)) == pytest.approx(0.0024)
