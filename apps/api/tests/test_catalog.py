"""Only models with a known worst case are used live, and that worst case is never too low."""

import json
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest

from heimdall_api.catalog import (
    EFFORTS,
    GENERAL,
    Catalog,
    Unusable,
    load_catalog,
    make_model,
)
from heimdall_api.pool import Model, PoolError, load_pool

Json = dict[str, Any]
TODAY = date(2026, 12, 24)
DOLLAR = 1_000_000_000
MILLION = 1_000_000


def price(**changes: Any) -> Json:
    return {
        "input": 1.0,
        "output": 4.0,
        "cache_read": None,
        "cache_write": None,
        "long_prompt": [],
        "by_time": [],
        "other_usd_per_unit": {},
        **changes,
    }


def card(name: str = "maker/one-1", **changes: Any) -> Json:
    return {
        "model_id": name,
        "provider": name.split("/")[0],
        "family": "one",
        "variant": None,
        "is_router": False,
        "released": "2026-06-01",
        "retires": None,
        "open_weight": False,
        "limits": {"context_window": 2 * MILLION, "max_output": 10_000},
        "modality": {"input": ["text"], "output": ["text"]},
        "supports": {"tools": True, "structured_output": True, "effort_levels": ["high", "low"]},
        "price_usd_per_million": price(),
        "hosts": None,
        "scores": [],
        "read_on": "2026-12-22",
        **changes,
    }


def priced(**changes: Any) -> Model:
    return make_model(card(price_usd_per_million=price(**changes)), TODAY)


def saved(folder: Path, *cards: Any) -> Path:
    path = folder / "scorecard.json"
    path.write_text(json.dumps({"models": cards}), encoding="utf-8")
    return path


@pytest.fixture(scope="module")
def shipped() -> Catalog:
    return load_catalog()


# --- What is left out ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"modality": {"input": ["text"], "output": ["image"]}}, "does_not_answer_in_text"),
        ({"is_router": True}, "chooses_a_model_itself"),
        ({"model_id": "openrouter/free"}, "chooses_a_model_itself"),
        ({"variant": "batch"}, "answers_hours_later"),
        ({"retires": "2026-12-24"}, "retired"),
        ({"model_id": "perplexity/sonar"}, "spends_on_its_own"),
        ({"price_usd_per_million": price(input=None)}, "no_known_price"),
        ({"price_usd_per_million": price(output=None)}, "no_known_price"),
        ({"limits": {"context_window": None, "max_output": 10}}, "context_window_unknown"),
        ({"limits": {"context_window": 10, "max_output": None}}, "answer_limit_unknown"),
        ({"limits": {"context_window": 10, "max_output": 0}}, "answer_limit_unknown"),
    ],
)
def test_a_model_that_is_not_safe_to_use_is_left_out(changes: Json, reason: str) -> None:
    with pytest.raises(Unusable, match=f"^{reason}$"):
        make_model(card(**changes), TODAY)


@pytest.mark.parametrize(
    ("unit", "usd"),
    [("request", 0.001), ("image", 0.003), ("internal_reasoning", 5e-06), ("a_new_kind", 1e-09)],
)
def test_a_price_that_cannot_be_bounded_rules_the_model_out(unit: str, usd: float) -> None:
    with pytest.raises(Unusable, match=f"cannot_bound_{unit}"):
        priced(other_usd_per_unit={unit: usd})


def test_prices_already_covered_or_never_charged_do_not() -> None:
    covered = {"image": 1e-06, "internal_reasoning": 4e-06, "request": 0.0}
    refused = {"web_search": 0.01, "audio": 9e-06, "input_audio_cache": 1e-06}
    assert priced(other_usd_per_unit={**covered, **refused}).prices == priced().prices


def test_a_negative_price_is_refused() -> None:
    for name in ("input", "output"):
        with pytest.raises(ValueError, match="out of range"):
            priced(**{name: -1.0})


# --- The most a call can cost --------------------------------------------------------------


def test_missing_cache_prices_become_the_input_price() -> None:
    (only,) = priced().prices
    assert (only.input, only.output) == (DOLLAR, 4 * DOLLAR)
    assert (only.cache_read, only.cache_write) == (DOLLAR, DOLLAR)


def test_a_storage_fee_is_added_to_the_input_price() -> None:
    assert priced(cache_write=0.25).prices[0].cache_write == 1.25 * DOLLAR
    assert priced(cache_write=1.25).prices[0].cache_write == 1.25 * DOLLAR


def test_dear_images_and_hour_long_writes_are_held_for() -> None:
    dear = priced(other_usd_per_unit={"image_token": 3e-06})
    assert dear.worst_case(MILLION, 0, hour_cache=False) == 3 * DOLLAR
    assert dear.prices[0].input == DOLLAR, "a host may still not charge more than the listed price"
    assert priced(cache_write_1h=5.0).worst_case(MILLION, 0, hour_cache=True) == 5 * DOLLAR


def test_the_dearest_hour_is_used() -> None:
    hours = [{"utc_start": 0, "input": 0.5, "output": 9.0}, {"utc_start": 9, "input": 3.0}]
    (only,) = priced(by_time=hours).prices
    assert (only.input, only.output) == (3 * DOLLAR, 9 * DOLLAR)


def test_every_prompt_length_is_kept_in_order() -> None:
    longer = [
        {"above_tokens": 500_000, "input": 4.0, "output": 8.0},
        {"above_tokens": 200_000, "input": 2.0, "output": 6.0},
    ]
    model = priced(cache_write=0.5, long_prompt=longer)
    assert [p.above_tokens for p in model.prices] == [0, 199_999, 499_999]
    # The storage fee carries over to a length that does not name one.
    assert [p.cache_write / DOLLAR for p in model.prices] == [1.5, 2.5, 4.5]
    # The length OpenRouter names already pays the higher price.
    assert model.worst_case(200_000, 0, hour_cache=False) == 0.5 * DOLLAR


def test_prices_round_up() -> None:
    assert priced(input=0.0000000001).prices[0].input == 1


def test_a_free_model_can_be_used() -> None:
    assert priced(input=0.0, output=0.0).worst_case(1000, 1000, hour_cache=True) == 0


# --- What a model can do -------------------------------------------------------------------


def test_abilities_come_only_from_what_the_card_says() -> None:
    able = {"tools": None, "structured_output": False, "effort_levels": ["high", "huge"]}
    model = make_model(card(supports=able), TODAY)
    assert (model.tools, model.json_schema, model.efforts) == (False, False, frozenset({"high"}))


def test_files_in_anthropics_form_go_only_to_anthropic() -> None:
    kinds = {"input": ["text", "image", "file", "audio"], "output": ["text"]}
    assert make_model(card(modality=kinds), TODAY).reads == {"image", "file"}
    claude = make_model(card("anthropic/claude-x", modality=kinds), TODAY)
    assert claude.reads == {"image", "file", "document"}


def test_no_files_where_a_recording_would_cost_more_than_is_held() -> None:
    kinds = {"input": ["text", "file", "audio"], "output": ["text"]}
    for usd, reads in ((1e-06, {"file"}), (2e-06, set())):
        cost = price(other_usd_per_unit={"audio": usd})
        found = make_model(card(modality=kinds, price_usd_per_million=cost), TODAY)
        assert found.reads == frozenset(reads)


# --- The file ------------------------------------------------------------------------------


def test_a_malformed_card_is_skipped(tmp_path: Path) -> None:
    bad = [
        7,
        {},
        {"model_id": "maker/empty"},
        card("maker/prices", price_usd_per_million={}),
        card("maker/text", price_usd_per_million=price(input="cheap")),
        card("maker/negative", price_usd_per_million=price(output=-1.0)),
        card("maker/scores", scores=[{}]),
        card("maker/date", released=5),
        card("maker/hosts", hosts=[{}]),
    ]
    found = load_catalog(saved(tmp_path, *bad, card()))
    assert set(found.models) == {"maker/one-1"} == {c["model_id"] for c in found.cards}
    assert found.version == "scorecard-2026-12-22"


@pytest.mark.parametrize("text", ["", "[]", "{}", '{"models": {}}', '{"models": []}'])
def test_a_broken_file_stops_start_up(tmp_path: Path, text: str) -> None:
    path = tmp_path / "scorecard.json"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(PoolError):
        load_catalog(path)
    with pytest.raises(PoolError):
        load_catalog(tmp_path / "missing.json")


def test_ids_are_unique_and_never_look_like_auto(tmp_path: Path) -> None:
    for cards in ([card(), card()], [card(), card("auto:cheap")]):
        with pytest.raises(PoolError, match="unique"):
            load_catalog(saved(tmp_path, *cards))


def test_a_model_we_cannot_use_replaces_nothing(tmp_path: Path) -> None:
    newer = card("maker/one-2", released="2026-09-01")
    assert load_catalog(saved(tmp_path, card(), newer)).replaced == {"maker/one-1": "maker/one-2"}
    gone = {**newer, "retires": "2026-01-01"}
    assert load_catalog(saved(tmp_path, card(), gone)).replaced == {}


# --- The file we ship ----------------------------------------------------------------------


def test_the_shipped_file_loads(shipped: Catalog) -> None:
    assert len(shipped.models) > 250
    assert [c["model_id"] for c in shipped.cards] == list(shipped.models)
    assert shipped.version.startswith("scorecard-2")
    assert set(shipped.replaced) | set(shipped.replaced.values()) <= set(shipped.models)
    for model in shipped.models.values():
        assert model.context_tokens > 0 and model.max_output_tokens > 0
        assert model.efforts <= EFFORTS
        lengths = [p.above_tokens for p in model.prices]
        assert lengths[0] == 0 and lengths == sorted(set(lengths))
    (best, *_) = shipped.ranker.candidates("openai/gpt-6.2-sol")
    assert shipped.ranker.estimate(best, GENERAL).evidence != "none"


def test_no_listed_price_is_above_what_is_held(shipped: Catalog) -> None:
    for c in shipped.cards:
        model, listed = shipped.models[c["model_id"]], c["price_usd_per_million"]
        entries = [(1, listed), *[(1, p) for p in listed["by_time"]]]
        entries += [(p["above_tokens"], p) for p in listed["long_prompt"]]
        for tokens, p in entries:
            if tokens > model.context_tokens:
                continue
            read = max(p["input"], p.get("cache_write") or 0, p.get("cache_read") or 0)
            for hour, rate in ((False, read), (True, max(read, p.get("cache_write_1h") or 0))):
                cost = (tokens * rate + 1000 * p["output"]) * 1000  # In nanos.
                assert model.worst_case(tokens, 1000, hour_cache=hour) >= int(cost), model.id


def test_the_hand_checked_models_agree(shipped: Catalog) -> None:
    """The pool was read from the same source, so a difference means one of them is out of date."""
    for name, by_hand in load_pool().models.items():
        found = shipped.models[name]
        assert found.image_tokens == by_hand.image_tokens
        for field in ("context_tokens", "max_output_tokens", "efforts", "reads", "tools"):
            assert getattr(found, field) == getattr(by_hand, field), (name, field)
        for tokens in (1000, 300_000):
            ours = found.worst_case(tokens, 1000, hour_cache=False)
            assert ours >= by_hand.worst_case(tokens, 1000, hour_cache=False), name


def test_the_hand_checked_pool_is_the_fixed_lab_table_with_only_chat_models(
    shipped: Catalog,
) -> None:
    pool = load_pool()
    assert [model.id for model in pool.models.values()] == [
        "openai/gpt-6.2-sol",
        "anthropic/claude-opus-5.6",
        "google/gemini-3.8-flash",
        "anthropic/claude-haiku-5.5",
        "deepseek/deepseek-v4.1-flash",
    ]
    by_name = {card["model_id"]: card for card in shipped.cards}
    for name in pool.models:
        outputs = {str(item).lower() for item in by_name[name]["modality"]["output"]}
        assert "text" in outputs, name
        assert not (outputs & {"embedding", "embeddings", "rerank", "reranking"}), name


def test_a_model_stops_being_used_on_the_day_it_retires() -> None:
    leaving = card(retires=TODAY.isoformat())
    assert make_model(leaving, TODAY - timedelta(days=1)).id == leaving["model_id"]
    with pytest.raises(Unusable, match="retired"):
        make_model(leaving, TODAY)
