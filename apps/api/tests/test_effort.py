"""A model at low effort and the same model at max are two different choices."""

import pytest

from heimdall_api.catalog import load_catalog
from heimdall_api.effort import LOSS_PER_STEP, STEPS, likely_output, loss
from heimdall_api.live import LiveRouter
from heimdall_api.preferences import Preferences
from heimdall_api.ranking import Candidate, EffortRanker, Ranker, Score, Task

from .test_step3 import asking

ACCEPTS = frozenset(STEPS)
TASK = Task("t", "", frozenset({"a"}), frozenset())


def ranker(effort: str | None, accepts: frozenset[str] = ACCEPTS) -> EffortRanker:
    scores = [Score(Candidate(f"m/{n}", effort), "a", "a|s", float(n)) for n in range(8)]
    return EffortRanker(Ranker(scores, {}), {"m/7": accepts, "m/unknown": accepts})


def test_more_thinking_costs_more_and_a_model_that_cannot_think_does_not() -> None:
    each = [likely_output(1000, e, thinks=True, limit=None) for e in STEPS]
    assert each == sorted(each) and each[0] == 1000 and each[-1] > 6000
    assert likely_output(1000, "max", thinks=False, limit=None) == 1000
    assert likely_output(1000, "max", thinks=True, limit=1500) == 1500


def test_less_than_was_tested_loses_and_more_earns_nothing() -> None:
    assert loss("max", "low") == pytest.approx(4 * LOSS_PER_STEP)
    assert loss("low", "max") == 0
    r = ranker("max")
    strength = {e: r.estimate(Candidate("m/7", e), TASK).strength for e in ("low", "high", "max")}
    assert strength["low"] < strength["high"] < strength["max"]


def test_a_model_is_offered_from_low_up_to_the_effort_it_was_tested_at() -> None:
    def offered(tested: str | None, *accepts: str) -> set[str | None]:
        found = ranker(tested, frozenset(accepts) or ACCEPTS).candidates("m/7")
        return {c.effort for c in found}

    assert offered("max") == {"low", "medium", "high", "xhigh", "max"}
    assert offered("high") == {"low", "medium", "high"}
    assert offered("none") == {"none"}
    assert offered(None) == {None, "low"}  # its default already stands for medium
    assert offered("max", "low", "high") == {"low", "high"}  # only what it accepts
    assert {c.effort for c in ranker("max").candidates("m/unknown")} == {None, "low"}


def test_effort_is_part_of_the_live_choice_and_its_price() -> None:
    router = LiveRouter(load_catalog())
    mine = Preferences(models=frozenset({"anthropic/claude-sonnet-5.6", "openai/gpt-6.2-sol"}))
    chosen = {
        setting: router.decide(asking(task="write-code"), None, Preferences(setting, mine.models))
        for setting in ("best", "balanced", "save")
    }
    cost = {k: float(v.record["expected_cost"]) for k, v in chosen.items()}
    assert STEPS[chosen["best"].choice.effort or "medium"] >= STEPS["xhigh"]
    assert cost["save"] <= cost["balanced"] <= cost["best"]
    assert chosen["save"].choice != chosen["best"].choice
    for found in chosen.values():
        assert found.record["effort"] == found.choice.effort
