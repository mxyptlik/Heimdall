"""The best-value rule: good enough first, then close to the best, then cheapest."""

import random
from datetime import date

import pytest

from heimdall_api.gates import Needs, Reason, Rules, State, Strength, find_replaced, how_far_back
from heimdall_api.ranking import Candidate, Estimate, load_tasks
from heimdall_api.shortlist import Place, Shortlist, shortlist
from heimdall_api.value import CLOSENESS, MOST_BACKUPS, PASS_MARK, Pick, Setting, pick
from lab.which import load_cards, make_ranker, render

SETTINGS: tuple[Setting, ...] = ("best", "balanced", "save")
SEEDS = range(300)
TIERS: tuple[Strength | None, ...] = (None, "rather_not", "not_now")


def place(
    model: str,
    cautious: float,
    cost: float | None = 1.0,
    effort: str | None = None,
    against: Strength | None = None,
) -> Place:
    why = (Reason("because", against),) if against else ()
    return Place(Candidate(model, effort), Estimate(cautious, 0.0, "this task", ()), why, cost)


def cost_of(p: Place) -> float | None:
    return p.likely_usd


def choose(setting: Setting, *places: Place) -> Pick:
    found = pick(Shortlist(places, {}), setting, cost_of)
    assert found
    assert found == pick(Shortlist(places[::-1], {}), setting, cost_of)
    return found


def name(setting: Setting, *places: Place) -> str:
    return choose(setting, *places).place.who.model


# --- Each rule ----------------------------------------------------------------------------


def test_only_an_empty_shortlist_gives_nothing() -> None:
    assert pick(Shortlist((), {}), "balanced", cost_of) is None


def test_each_setting_looks_further_below_the_best_for_a_cheaper_one() -> None:
    places = (place("a", 2.5, 9), place("b", 2.0, 5), place("c", 1.5, 1), place("d", 1.4, 0.1))
    assert [name(s, *places) for s in SETTINGS] == ["a", "b", "c"]
    found = choose("balanced", *places)
    assert (found.reason, found.passed, found.close) == ("best_value", 4, 2)
    assert choose("best", *places).reason == "strongest"


def test_a_cheap_model_below_the_pass_mark_is_not_used() -> None:
    assert name("save", place("good", PASS_MARK, 9), place("weak", PASS_MARK - 0.01, 0)) == "good"


def test_a_good_model_without_objections_beats_a_better_one_with() -> None:
    clean, doubted = place("clean", 1.0, 9), place("doubted", 3.0, 1, against="rather_not")
    assert name("best", clean, doubted) == "clean"
    assert name("best", place("clean", 0.9), doubted) == "doubted"


def test_a_failing_model_is_used_only_when_it_is_all_there_is() -> None:
    down, other = place("down", 3.0, 5, against="not_now"), place("other", 1.5, 1, None, "not_now")
    assert name("best", down, place("weak", -2.0)) == "weak"
    assert name("best", down, place("weak", -2.0, against="rather_not")) == "weak"
    assert (name("best", down, other), name("save", down, other)) == ("down", "down")
    assert name("save", down, place("near", 2.0, 1, against="not_now")) == "near"


def test_if_nothing_passes_the_strongest_is_taken_whatever_it_costs() -> None:
    places = (place("a", 0.5, 1), place("b", 0.9, 9, against="rather_not"))
    for setting in SETTINGS:
        found = choose(setting, *places)
        assert (found.place.who.model, found.reason) == ("b", "strongest_below_pass_mark")
        assert (found.passed, found.close) == (0, 0)


def test_below_the_mark_fewer_objections_break_a_tie_before_cost() -> None:
    assert name("save", place("z", 0.5, 9), place("a", 0.5, 1, against="rather_not")) == "z"
    assert name("save", place("z", 0.5, 1), place("a", 0.5, 9)) == "z"


# --- Each tie -----------------------------------------------------------------------------


def test_an_unknown_cost_comes_last_and_a_free_one_first() -> None:
    assert name("save", place("a", 2.0, None), place("b", 1.5, 99)) == "b"
    assert name("save", place("a", 2.0, 0.01), place("b", 1.5, 0.0)) == "b"
    assert name("save", place("a", 2.0, None)) == "a"


def test_the_same_cost_goes_to_the_least_thinking() -> None:
    efforts = ["none", "minimal", "low", "medium", "high", "xhigh", "max"]
    for less, more in zip(efforts, efforts[1:], strict=False):
        found = choose("balanced", place("a", 2.0, effort=more), place("a", 1.9, effort=less))
        assert found.place.who.effort == less
        assert (found.passed, found.backups) == (1, ())


def test_the_default_effort_counts_as_medium() -> None:
    assert name("save", place("a", 2.0), place("b", 1.9, effort="low")) == "b"
    assert name("save", place("a", 1.9, effort="high"), place("b", 1.8)) == "b"
    assert name("save", place("a", 1.9, effort="medium"), place("b", 2.0)) == "b"


def test_then_the_stronger_then_the_name() -> None:
    assert name("save", place("a", 1.9), place("b", 2.0)) == "b"
    assert name("save", place("b", 2.0), place("a", 2.0)) == "a"
    # The same model twice, alike in all but how the effort is written.
    assert choose("save", place("a", 2.0), place("a", 2.0, effort="medium"))


def test_equally_strong_models_under_best_go_to_the_cheaper() -> None:
    assert name("best", place("a", 2.0, 5), place("b", 2.0, 1), place("c", 1.9, 0)) == "b"


# --- Backups ------------------------------------------------------------------------------


def test_backups_are_the_close_ones_then_passers_then_the_rest() -> None:
    close = (place("a", 3.0, 3), place("b", 2.8, 1), place("c", 2.7, 2))
    far = (place("d", 1.1, 0), place("e", 1.2, 9))
    rest = (
        place("f", 0.5),
        place("g", 2.9, against="rather_not"),
        place("h", 9, 0, None, TIERS[2]),
    )

    def backups(*places: Place) -> list[str]:
        return [p.who.model for p in choose("balanced", *places).backups]

    assert backups(*close, *far, *rest) == ["c", "a", "e"]
    assert backups(close[0], *far, *rest) == ["e", "d", "g"]
    assert backups(close[0], *rest) == ["g", "f", "h"]


def test_a_backup_is_never_the_same_model_at_another_effort() -> None:
    places = [place(m, 2.0, effort=e) for m in "ab" for e in ("low", "high")]
    found = choose("balanced", *places)
    assert (found.place, found.backups) == (places[0], (places[2],))


# --- Any shortlist ------------------------------------------------------------------------


def some_places(rng: random.Random) -> list[Place]:
    """Few distinct values, so that ties are common."""
    return [
        place(
            f"m{model}",
            rng.choice([-1.0, 0.5, 1.0, 1.25, 1.5, 2.0, 2.5]),
            rng.choice([None, 0.0, 1.0, 2.0, 3.0]),
            effort,
            rng.choice(TIERS),
        )
        for model in range(rng.randint(1, 8))
        for effort in rng.sample([None, "none", "low", "medium", "max"], rng.randint(1, 3))
    ]


def dear(p: Place) -> float:
    return float("inf") if p.likely_usd is None else p.likely_usd


@pytest.mark.parametrize("setting", SETTINGS)
def test_what_holds_for_any_shortlist(setting: Setting) -> None:
    for seed in SEEDS:
        rng = random.Random(seed)  # noqa: S311
        places = some_places(rng)
        found = pick(Shortlist(tuple(places), {}), setting, cost_of)
        assert found and found.place in places
        rng.shuffle(places)
        assert found == pick(Shortlist(tuple(places), {}), setting, cost_of)

        models = [p.who.model for p in (found.place, *found.backups)]
        assert len(models) == len(set(models))
        others = {p.who.model for p in places} - {found.place.who.model}
        assert len(found.backups) == min(MOST_BACKUPS, len(others))

        tier = how_far_back(found.place.against)
        if tier == 2:
            assert all(how_far_back(p.against) == 2 for p in places)
        if found.passed:
            group = [
                p
                for p in places
                if how_far_back(p.against) == tier and p.estimate.cautious >= PASS_MARK
            ]
            best = max(p.estimate.cautious for p in group)
            close = [p for p in group if p.estimate.cautious >= best - CLOSENESS[setting]]
            assert found.place in close
            assert dear(found.place) == min(dear(p) for p in close)
            assert found.passed == len({p.who.model for p in group})
            assert found.close == len({p.who.model for p in close})


def test_a_thriftier_setting_never_costs_more() -> None:
    for seed in SEEDS:
        found = Shortlist(tuple(some_places(random.Random(seed))), {})  # noqa: S311
        picks = [pick(found, s, cost_of) for s in SETTINGS]
        costs = [dear(p.place) for p in picks if p]
        assert len(costs) == 3 and costs == sorted(costs, reverse=True)


# --- The real scorecard -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("task", "expected"),
    [
        (
            "change-codebase",
            ["google/gemini-4-neon", "anthropic/claude-sonnet-5.6", "meta/muse-ember-1.1"],
        ),
        (
            "sql-simple",
            ["anthropic/claude-fable-5.2", "google/gemini-4-neon", "google/gemini-3.8-flash"],
        ),
        (
            "care-action",
            ["anthropic/claude-opus-5.6", "google/gemini-helium", "google/gemini-helium"],
        ),
    ],
)
def test_snapshot_of_the_real_picks(task: str, expected: list[str]) -> None:
    """A snapshot, not a rule: when the scorecard is fetched again, look and then update it."""
    cards, needs = load_cards(), Needs(input_tokens=20_000, tools=True)
    state = State(date(2026, 12, 24), replaced=find_replaced(cards))
    work = load_tasks()[task]
    found = shortlist(work, needs, Rules(), state, cards, make_ranker(cards))
    assert [name(s, *found.order) for s in SETTINGS] == expected
    text = render(work, needs, found)
    assert all(f"| {model} |" in text for model in expected)
