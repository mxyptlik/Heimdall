"""Done criteria for the score file and models that only a workspace's own lists hold.

1. Picking places such a model exactly as it would if it were shared: same efforts, same estimate.
2. Only its exact id counts; another name is not borrowed.
3. The file's extra models move no other model's standing.
4. A new file is picked up with the next catalog. Nothing is worked out per request, and nothing
   about a workspace goes into the ranking.
"""

from collections.abc import Mapping
from datetime import UTC, date, datetime
from functools import cache
from typing import Any

from heimdall_api.catalog import SCORECARD, Catalog, load_catalog, read_cards
from heimdall_api.discovery import discover
from heimdall_api.ranking import Candidate, Ranker
from heimdall_api.score_file import Entry, ScoreFile, apply

from .test_workspace_offers import offer

TODAY = datetime.now(UTC).date()
OWN = "openai/gpt-zz-1"


@cache
def catalog() -> Catalog:
    return load_catalog()


@cache
def cards() -> list[Mapping[str, Any]]:
    return read_cards(SCORECARD)


def scores(value: float, name: str = OWN) -> ScoreFile:
    base = catalog()
    # Enough scored models beside it for the test to be tied to the common scale.
    peers = [c["model_id"] for c in base.cards if c["variant"] is None][:6]
    rows = [(peer, float(n * 10)) for n, peer in enumerate(peers)] + [(name, value)]
    entries = tuple(Entry(m, "coding", "a-site", None, None, "high", v) for m, v in rows)
    return ScoreFile(date(2026, 12, 1), entries)


def ranked(file: ScoreFile, shared: bool = False) -> tuple[Catalog, Ranker]:
    base = catalog()
    offers = [offer("gpt-zz-1")] if shared else []
    found = discover(apply(base, file, cards()), offers, TODAY)
    return base, found.routing.ranker


def placed(ranker: Ranker, name: str = OWN) -> object:
    task = catalog().tasks
    return [
        (c, ranker.estimate(c, t)) for c in ranker.candidates(name) for t in list(task.values())[:3]
    ]


def test_an_own_model_is_placed_as_a_shared_one_is() -> None:
    for name in (OWN, f"{OWN}:free"):
        _, own = ranked(scores(90))
        _, shared = ranked(scores(90), shared=True)
        assert placed(own, name) == placed(shared, name)
        assert own.candidates(name) == [Candidate(name, "high")]
        # The router adds families to the ranking it is given.
        assert placed(own.with_family({}), name) == placed(shared, name)


def test_another_name_is_not_borrowed() -> None:
    _, ranker = ranked(scores(90))
    other = Candidate("openai/gpt-zz-2", "high")
    task = next(iter(catalog().tasks.values()))
    assert ranker.estimate(other, task).evidence == "none"


def test_the_extra_model_moves_no_other_standing() -> None:
    file = scores(1e6)
    _, with_it = ranked(file)
    _, without = ranked(ScoreFile(file.date, file.scores[:-1]))
    for card in catalog().cards:
        assert placed(with_it, card["model_id"]) == placed(without, card["model_id"])


def test_a_new_file_is_picked_up() -> None:
    _, low = ranked(scores(1))
    _, high = ranked(scores(90))
    task = next(iter(catalog().tasks.values()))
    who = Candidate(OWN, "high")
    assert low.estimate(who, task).strength < high.estimate(who, task).strength


def test_a_model_carded_only_as_a_variant_is_not_placed_apart() -> None:
    carded = {c["model_id"] for c in cards()}
    variants = [n for n in carded if ":" in n and n.split(":")[0] not in carded]
    assert variants
    file = scores(1e6)
    extra = tuple(
        Entry(n.split(":")[0], "coding", "a-site", None, None, "high", 1e6) for n in variants
    )
    _, with_them = ranked(ScoreFile(file.date, (*file.scores, *extra)))
    _, without = ranked(file)
    for name in carded:
        assert placed(with_them, name) == placed(without, name), name
