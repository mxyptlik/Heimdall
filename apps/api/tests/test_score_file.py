"""The shared score file is taken whole or not at all, and changes only the ranking."""

import json
import os
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from heimdall_api.catalog import GENERAL, SCORECARD, load_catalog, read_cards
from heimdall_api.discovery import discover
from heimdall_api.ranking import Candidate
from heimdall_api.score_file import (
    MAX_BYTES,
    Entry,
    Refused,
    ScoreFile,
    apply,
    parse,
    read,
)
from lab import score_file as exporter

Json = dict[str, Any]
TODAY = date(2026, 12, 26)


def score(name: str = "maker/one", **changes: Any) -> Json:
    return {
        "model_id": name,
        "area": "coding",
        "source": "a-site",
        "effort": None,
        "value": 40,
        **changes,
    }


def body(scores: list[Any] | None = None, **changes: Any) -> bytes:
    raw = {"version": 1, "date": "2026-12-26", "scores": scores or [], **changes}
    return json.dumps(raw).encode()


def several(count: int) -> list[Json]:
    return [score(f"maker/{n}") for n in range(count)]


def test_a_good_file_is_read() -> None:
    found = parse(body([score(test="t", framework="f", effort="high")]), TODAY)
    assert found == ScoreFile(
        TODAY, (Entry("maker/one", "coding", "a-site", "t", "f", "high", 40.0),)
    )


@pytest.mark.parametrize(
    ("data", "why"),
    [
        (b" " * (MAX_BYTES + 1), "too_large"),
        (b"not json", "wrong_shape"),
        (b"\xff", "wrong_shape"),
        (b"[" * 100_000, "wrong_shape"),
        (b"[]", "wrong_shape"),
        (body(extra=1), "wrong_shape"),
        (body(version=2), "wrong_version"),
        (body(version=True), "wrong_version"),
        (body(version="1"), "wrong_version"),
        (body().replace(b"[]", b'{"a": 1}'), "wrong_shape"),
        (body([1]), "wrong_shape"),
        (body([{"model_id": "maker/one"}]), "wrong_shape"),
        (body([score(price=1)]), "wrong_shape"),
        (body([score(area="")]), "wrong_shape"),
        (body([score(source="a|b")]), "wrong_shape"),
        (body([score(value="40")]), "wrong_shape"),
        (body([score(value=True)]), "wrong_shape"),
        (body([score(value=float("nan"))]), "not_finite"),
        (body([score(value=float("inf"))]), "not_finite"),
        (body([score(value=1)]).replace(b'"value": 1', b'"value": 1e999'), "not_finite"),
        (body([score(value=10**400)]), "too_large_value"),
        (body([score(value=1e10)]), "too_large_value"),
        (body([score(value=-1e300)]), "too_large_value"),
        (body([score(effort="huge")]), "unknown_effort"),
        (body([score(effort=[])]), "unknown_effort"),
        (body([score(), score(value=41)]), "duplicate"),
        (body().replace(b'"version": 1', b'"version": 1, "version": 1'), "duplicate"),
        (body(date="2026-12-27"), "in_the_future"),
        (body(date="20261226"), "wrong_shape"),
        (body(date=None), "wrong_shape"),
    ],
)
def test_a_bad_file_is_refused_whole(data: bytes, why: str) -> None:
    with pytest.raises(Refused, match=f"^{why}$"):
        parse(data, TODAY)


def test_it_is_compared_with_the_current_file() -> None:
    current = parse(body(several(20), date="2026-12-25"), TODAY)
    with pytest.raises(Refused, match="older_than_current"):
        parse(body(several(20), date="2026-12-24"), TODAY, current)
    with pytest.raises(Refused, match="too_few_scores"):
        parse(body(several(17)), TODAY, current)
    assert len(parse(body(several(18)), TODAY, current).scores) == 18  # Exactly 10% fewer.
    assert parse(body(several(20), date="2026-12-25"), TODAY, current) == current


def test_only_models_that_exist_count_towards_the_drop(tmp_path: Path) -> None:
    current = parse(body(several(20)), TODAY)
    known = {f"maker/{n}" for n in range(20)}
    padded = body(several(17) + [score("maker/unheard-of")])
    with pytest.raises(Refused, match="^too_few_scores$"):
        parse(padded, TODAY, current, known)
    path = tmp_path / "scores.json"
    path.write_bytes(padded)
    with pytest.raises(Refused, match="^too_few_scores$"):
        read(path, TODAY, current, known)
    assert len(parse(body(several(18)), TODAY, current, known).scores) == 18
    # Scores that the current file had for other models are not missed.
    assert parse(body(several(10)), TODAY, current, {"maker/1"})


def test_a_path_with_a_nul_byte_is_refused(tmp_path: Path) -> None:
    with pytest.raises(Refused, match="^unreadable$"):
        read(tmp_path / "a\0b", TODAY)


@pytest.mark.parametrize(
    "data",
    [
        b'{"secret": ',
        b"\xffsecret",
        body(date="secret"),
        body(version="secret"),
        body([score(value="secret")]),
        b'{"secret": 1, "secret": 2}',
    ],
)
def test_a_refusal_carries_nothing_from_the_file(data: bytes) -> None:
    with pytest.raises(Refused) as caught:
        parse(data, TODAY)
    assert caught.value.__cause__ is None
    assert caught.value.__context__ is None


@pytest.mark.parametrize(
    "padding",
    [
        [score(f"maker/{n}:free") for n in range(3)],
        [score("maker/0", test=f"made-up-{n}") for n in range(3)],
        [score("maker/0", effort=e) for e in ("low", "medium", "high")],
        [score(f"maker/{n}", area="openness") for n in range(3)],
        [score(f"maker/{n}", source="another") for n in range(3)],
    ],
)
def test_scores_that_replace_nothing_lost_do_not_hide_a_drop(padding: list[Json]) -> None:
    current = parse(body(several(20)), TODAY)
    known = {f"maker/{n}{way}" for n in range(20) for way in ("", ":free")}
    for models in (known, None):
        with pytest.raises(Refused, match="^too_few_scores$"):
            parse(body(several(17) + padding), TODAY, current, models)


def test_a_pipe_or_a_folder_is_refused_without_waiting(tmp_path: Path) -> None:
    pipe = tmp_path / "pipe"
    os.mkfifo(pipe)
    for path in (pipe, tmp_path, Path(os.devnull)):
        with pytest.raises(Refused, match="^unreadable$") as caught:
            read(path, TODAY)
        assert caught.value.__context__ is None


def test_reading_a_path(tmp_path: Path) -> None:
    path = tmp_path / "scores.json"
    with pytest.raises(Refused, match="unreadable"):
        read(path, TODAY)
    path.write_bytes(body([score()]))
    assert len(read(path, TODAY).scores) == 1
    path.write_bytes(b" " * (MAX_BYTES + 10))
    with pytest.raises(Refused, match="too_large"):
        read(path, TODAY)


def test_no_scores_leave_the_ranking_as_it_was() -> None:
    base, cards = load_catalog(), read_cards(SCORECARD)
    new = apply(base, ScoreFile(TODAY, ()), cards)
    assert new.version != base.version
    assert new.models == base.models
    assert new.cards == base.cards
    for model in base.models:
        for who in base.ranker.candidates(model):
            assert new.ranker.estimate(who, GENERAL) == base.ranker.estimate(who, GENERAL)


def test_scores_change_the_ranking_and_nothing_else() -> None:
    base, cards = load_catalog(), read_cards(SCORECARD)
    scored = [
        c
        for c in base.cards
        if c["variant"] is None and any(s["area"] == "intelligence" for s in c["scores"])
    ]
    name = scored[0]["model_id"]
    old = [s for s in scored[0]["scores"] if s["area"] == "intelligence"][0]
    high = Entry(name, "intelligence", old["source"], None, None, old["effort"], 1000.0)
    unknown = Entry("maker/never-heard-of", "intelligence", old["source"], None, None, None, 1.0)
    before = base.version, base.cards, dict(base.models)
    new = apply(base, ScoreFile(TODAY, (high, unknown)), cards)

    who = Candidate(name, old["effort"])
    assert new.ranker.estimate(who, GENERAL).strength > base.ranker.estimate(who, GENERAL).strength
    assert new.models == base.models  # No model is added and no price changes.
    assert [c["model_id"] for c in new.cards] == [c["model_id"] for c in base.cards]
    assert new.known == base.known
    changed = next(c for c in new.cards if c["model_id"] == name)
    assert changed["price_usd_per_million"] == scored[0]["price_usd_per_million"]
    others = [s for s in scored[0]["scores"] if s["source"] != old["source"]]
    assert changed["scores"][:-1] == others
    assert (base.version, base.cards, dict(base.models)) == before
    assert discover(new, [], TODAY).routing.ranker.estimate(who, GENERAL) == new.ranker.estimate(
        who, GENERAL
    )


def test_by_default_the_export_has_no_scores(tmp_path: Path) -> None:
    assert frozenset() == exporter.ALLOWED_SOURCES
    path = tmp_path / "scores.json"
    exporter.main([str(path)])
    assert json.loads(path.read_bytes())["scores"] == []


def test_the_export_holds_only_allowed_sources() -> None:
    cards = read_cards(SCORECARD)
    allowed = frozenset({"design-arena", "artificial-analysis"})
    found = parse(exporter.export(cards, TODAY, allowed), TODAY)
    assert found.scores
    assert {e.source for e in found.scores} == allowed


def test_the_export_keeps_the_best_of_repeats_and_skips_variants() -> None:
    def card(name: str, variant: str | None, *values: int) -> Json:
        rows = [{"area": "coding", "source": "a-site", "effort": None, "value": v} for v in values]
        return {"model_id": name, "variant": variant, "scores": rows}

    data = exporter.export(
        [card("maker/one", None, 3, 9, 5), card("maker/one:free", "free", 9)],
        TODAY,
        frozenset({"a-site"}),
    )
    assert [(e.model_id, e.value) for e in parse(data, TODAY).scores] == [("maker/one", 9.0)]
