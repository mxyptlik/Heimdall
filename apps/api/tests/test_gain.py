"""Checkpoint A: the ways of choosing are judged by scores they were not shown."""

import dataclasses

import pytest

from heimdall_api.catalog import load_catalog
from heimdall_api.ranking import Score, read_scores
from lab.gain import OURS, PERFECT, SAVER, STRONG, gain
from lab.which import families, load_cards

CARDS = load_cards()
FAMILY = families(CARDS)
CATALOG = load_catalog()
TEST = "design_website|design-arena||"


@pytest.fixture(scope="module")
def scores() -> list[Score]:
    # Two areas and one general test keep it quick.
    wanted = {"design_website", "design_dataviz", "intelligence"}
    return [s for s in read_scores(CARDS) if s.area in wanted]


def test_the_hidden_scores_do_not_reach_the_choice(scores: list[Score]) -> None:
    upside_down = [
        dataclasses.replace(s, value=-s.value) if s.area == "design_website" else s for s in scores
    ]
    before, after = (gain(s, FAMILY, CATALOG).tests[TEST] for s in (scores, upside_down))
    assert {w: before[w].who for w in (STRONG, OURS)} == {w: after[w].who for w in (STRONG, OURS)}
    assert before[PERFECT].who != after[PERFECT].who
    shown = gain(upside_down, FAMILY, CATALOG, "nothing").tests[TEST]
    assert shown[OURS].who != after[OURS].who


def test_the_perfect_ways_are_the_limits(scores: list[Score]) -> None:
    for picks in gain(scores, FAMILY, CATALOG).tests.values():
        assert picks[PERFECT].behind == 0
        assert all(p.behind >= 0 for p in picks.values())
        assert picks[SAVER].behind <= picks[STRONG].behind
        assert picks[SAVER].cost <= picks[STRONG].cost
