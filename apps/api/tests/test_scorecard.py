"""The scorecard says only what OpenRouter says, and gives each score to the right model."""

import json
import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pytest

from heimdall_api.catalog import SCORECARD, read_cards
from lab import scorecard

DAY = "2026-12-22"


def model(model_id: str, version: str | None = None, **changes: Any) -> dict[str, Any]:
    return {
        "id": model_id,
        "canonical_slug": version or model_id,
        "name": "Maker: Model",
        "created": 1791397883,
        "is_open_weight": False,
        "context_length": 1000,
        "top_provider": {"max_completion_tokens": 100},
        "architecture": {"input_modalities": ["text"], "output_modalities": ["text"]},
        "pricing": {"prompt": "0.0000001", "completion": "0.0000005"},
        "supported_parameters": ["tools"],
        **changes,
    }


def index(version: str, value: int | None, name: str = "Model (Max)") -> dict[str, Any]:
    return {
        "source": "artificial-analysis",
        "model_permaslug": version,
        "display_name": name,
        "legal_index": value,
        "cyber_index": None,
    }


@pytest.mark.parametrize(
    ("model_id", "expected"),
    [
        ("anthropic/claude-haiku-5.5", "claude-haiku"),
        ("anthropic/claude-3.7-sonnet", "claude-sonnet"),
        ("google/gemini-3.8-flash", "gemini"),
        ("qwen/qwen3-coder:free", "qwen"),
        ("openai/o3-mini", "o"),
        ("openrouter/auto", "auto"),
    ],
)
def test_family_comes_from_the_name(model_id: str, expected: str) -> None:
    assert scorecard.family(model_id) == expected


def test_the_shipped_scorecard_has_no_embedding_or_rerank_cards() -> None:
    cards = read_cards(SCORECARD)
    assert len(cards) == 708
    for card in cards:
        outputs = {str(item).lower() for item in card["modality"]["output"]}
        assert not (outputs & {"embedding", "embeddings", "rerank", "reranking"}), card["model_id"]


def test_scores_go_to_the_exact_version_and_blanks_are_left_out() -> None:
    models = [model("a/new", "a/new-20261214"), model("a/old", "a/old-20261017")]
    cards = scorecard.build(
        models,
        [index("a/new-20261214", 41), index("a/old-20261017", None)],
        {"a/new": [], "a/old": []},
        DAY,
    )
    assert [(s["area"], s["value"], s["effort"]) for s in cards[0]["scores"]] == [
        ("legal", 41, "max")
    ]
    assert cards[1]["scores"] == []
    assert cards[0]["released"] == "2026-12-14"


@pytest.mark.parametrize("output", ["embeddings", "rerank", "Embedding", " reranking "])
def test_embedders_and_rerankers_get_no_card(output: str) -> None:
    both = {"input_modalities": ["text"], "output_modalities": ["text", output]}
    only = {"input_modalities": ["text"], "output_modalities": [output]}
    models = [
        model("a/chat"),
        model("a/only", architecture=only),
        model("a/both", architecture=both),
    ]
    cards = scorecard.build(models, [], {"a/chat": []}, DAY)
    assert [c["model_id"] for c in cards] == ["a/chat"]


@pytest.mark.parametrize(
    "architecture",
    [
        None,
        "text->text",
        ["text"],
        {},
        {"input_modalities": ["text"]},
        {"input_modalities": ["text"], "output_modalities": None},
        {"input_modalities": ["text"], "output_modalities": "text"},
        {"output_modalities": ["text"]},
        {"input_modalities": None, "output_modalities": ["text"]},
    ],
)
def test_a_model_that_does_not_say_what_it_reads_and_writes_gets_no_card(
    architecture: object,
) -> None:
    models = [model("a/chat"), model("a/odd", architecture=architecture)]
    cards = scorecard.build(models, [], {"a/chat": [], "a/odd": []}, DAY)
    assert [c["model_id"] for c in cards] == ["a/chat"]


def test_a_missing_architecture_does_not_stop_the_others() -> None:
    odd, alias = model("a/odd"), model("~a/latest")
    del odd["architecture"], alias["architecture"]
    cards = scorecard.build([model("a/chat"), odd, alias], [], {"a/chat": [], "a/odd": []}, DAY)
    assert [c["model_id"] for c in cards] == ["a/chat"]


async def test_hosts_are_not_fetched_for_models_without_a_card(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    embedder = {"input_modalities": ["text"], "output_modalities": ["embeddings"]}
    listed = [model("a/chat"), model("a/embed", architecture=embedder), model("~a/latest")]
    asked: list[str] = []

    def answer(request: httpx.Request) -> httpx.Response:
        path = request.url.path.removeprefix("/api/v1")
        asked.append(path)
        if path == "/models":
            return httpx.Response(200, json={"data": listed})
        if path == "/benchmarks":
            return httpx.Response(200, json={"data": []})
        return httpx.Response(200, json={"data": {"endpoints": []}})

    client = httpx.AsyncClient
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **settings: client(transport=httpx.MockTransport(answer), **settings),
    )
    cards = await scorecard.fetch("test-key")
    assert [c["model_id"] for c in cards] == ["a/chat"]
    assert asked == ["/models", "/benchmarks", "/models/a/chat/endpoints"]


def test_unknown_facts_are_null() -> None:
    odd = model(
        "a/router",
        context_length=0,
        supported_parameters=[],
        pricing={"prompt": "-1", "completion": "-1"},
    )
    (card,) = scorecard.build([odd, model("~a/latest")], [], {"a/router": []}, DAY)
    assert card["is_router"]
    assert card["limits"]["context_window"] is None
    assert card["supports"]["tools"] is None
    assert card["price_usd_per_million"]["input"] is None
    assert card["released"] is None


def test_prices_are_per_million_and_keep_long_prompts() -> None:
    found = scorecard.prices(
        {
            "prompt": "0.0000001",
            "completion": "0.0000005",
            "web_search": "0.01",
            "overrides": [{"min_prompt_tokens": 100000, "prompt": "0.0000005"}],
        }
    )
    assert (found["input"], found["output"], found["cache_read"]) == (0.1, 0.5, None)
    assert found["long_prompt"] == [{"above_tokens": 100000, "input": 0.5}]
    assert found["other_usd_per_unit"] == {"web_search": 0.01}


def test_success_is_a_percentage_with_its_sample() -> None:
    (score,) = scorecard.scores(
        {
            "source": "openrouter",
            "display_name": "Model",
            "benchmark_type": "tau_bench_verified_airline",
            "accuracy": 0.72833325,
            "total_tasks": 200,
            "avg_cost_per_task": 0.0116,
        },
        DAY,
    )
    assert (score["area"], score["value"], score["tasks_tested"]) == (
        "customer_care_airline",
        72.83,
        200,
    )
    assert score["effort"] is None


def test_a_result_without_a_version_goes_to_the_model_of_that_name() -> None:
    (card,) = scorecard.build(
        [model("a/new", "a/new-20261214")], [index("a/new", 41)], {"a/new": None}, DAY
    )
    assert [s["value"] for s in card["scores"]] == [41]
    assert card["hosts"] is None


def test_copied_scores_reach_every_variant_once() -> None:
    models = [model("a/m", "a/m-20261214"), model("a/m:free", "a/m-20261214"), model("a/other")]
    cards = scorecard.build(models, [], dict.fromkeys(("a/m", "a/m:free", "a/other"), []), DAY)
    copied = [{"model_id": name, "source": "board", "value": 5} for name in ("a/m", "a/gone")]
    for _ in range(2):
        assert scorecard.add_published(cards, copied) == ["a/gone"]
    assert [c["scores"] for c in cards] == [
        [{"source": "board", "value": 5}],
        [{"source": "board", "value": 5}],
        [],
    ]


@pytest.mark.parametrize(
    "bad",
    [
        None,
        "a/text",
        ["a/list"],
        {},
        model("a/odd", id=7),
        model("a/odd", id=""),
        model("a/odd", name=None),
        model("a/odd", name=5),
        model("a/odd", name="\ud800"),
        model("a/odd", canonical_slug=None),
        model("a/odd", canonical_slug=3),
        model("a/odd", created="yesterday"),
        model("a/odd", created=10**30),
        model("a/odd", is_open_weight="no"),
        model("a/odd", context_length="1000"),
        model("a/odd", top_provider=None),
        model("a/odd", top_provider={"max_completion_tokens": "100"}),
        model("a/odd", pricing=None),
        model("a/odd", pricing={}),
        model("a/odd", pricing={"prompt": "free"}),
        model("a/odd", pricing={"prompt": "NaN"}),
        model("a/odd", pricing={"prompt": "0", "web_search": None}),
        model("a/odd", pricing={"prompt": "0", "overrides": ["x"]}),
        model("a/odd", pricing={"prompt": "0", "overrides": [{"min_prompt_tokens": "9"}]}),
        model("a/odd", supported_parameters="tools"),
        model("a/odd", reasoning="high"),
        model("a/odd", expiration_date=2027),
        model("no-slash"),
        model("a/b/c"),
        model("a/.."),
        model("../b"),
        model("a/chat", name="Maker: Again"),
    ],
)
def test_a_malformed_model_is_skipped_and_logged(
    bad: object, caplog: pytest.LogCaptureFixture
) -> None:
    good = model("a/chat")
    hosts: dict[str, list[Any]] = {"a/chat": []}
    cards = scorecard.build([good, bad], [], hosts, DAY)  # type: ignore[list-item]
    assert cards == scorecard.build([good], [], hosts, DAY)
    assert "skipped model 1" in caplog.text


@pytest.mark.parametrize("field", ["name", "canonical_slug", "created", "pricing", "id"])
def test_a_model_missing_a_field_is_skipped(field: str, caplog: pytest.LogCaptureFixture) -> None:
    odd = model("a/odd")
    del odd[field]
    cards = scorecard.build([odd, model("a/chat")], [], {"a/chat": []}, DAY)
    assert [c["model_id"] for c in cards] == ["a/chat"]
    assert "skipped model 0" in caplog.text


@pytest.mark.parametrize(
    "bad",
    [
        None,
        "row",
        {},
        {**index("a/chat", 1), "model_permaslug": ["a/chat"]},
        {**index("a/chat", 1), "display_name": None},
        {**index("a/chat", 1), "legal_index": "high"},
        {**index("a/chat", 1), "source": "unheard-of"},
        {**index("a/chat", 1), "source": "design-arena"},
        {**index("a/chat", 1), "source": "openrouter"},
    ],
)
def test_a_malformed_result_is_skipped_and_logged(
    bad: object, caplog: pytest.LogCaptureFixture
) -> None:
    results = [index("a/chat", 41), bad]
    (card,) = scorecard.build([model("a/chat")], results, {"a/chat": []}, DAY)  # type: ignore[arg-type]
    assert [s["value"] for s in card["scores"]] == [41]
    assert "skipped result 1" in caplog.text


def test_bad_host_and_agent_rows_are_skipped_but_the_model_is_kept(
    caplog: pytest.LogCaptureFixture,
) -> None:
    rows = [
        {"arena": "agents", "category": "web", "elo": 1200},
        None,
        {"category": "web"},
        {"arena": "agents", "category": "web"},
    ]
    listed = model("a/chat", benchmarks={"design_arena": rows})
    hosts: list[Any] = [None, {}, {"provider_name": "H", "uptime_last_1d": "up"}]
    hosts.append({"provider_name": "Good"})
    (card,) = scorecard.build([listed], [], {"a/chat": hosts}, DAY)
    assert [h["name"] for h in card["hosts"]] == ["Good"]
    assert [s["value"] for s in card["scores"]] == [1200]
    assert caplog.text.count("skipped host ") == 3
    assert caplog.text.count("skipped benchmark of") == 3


def serve(monkeypatch: pytest.MonkeyPatch, answer: Any) -> None:
    client = httpx.AsyncClient
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **settings: client(transport=httpx.MockTransport(answer), **settings),
    )


async def test_ids_are_escaped_and_bad_replies_do_not_stop_the_run(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    ids = ["a/chat:free", "a/q?x=1#f", "a/%2e%2e", "a/..", "a/b/../../key", "a/broken"]
    asked: list[bytes] = []

    def answer(request: httpx.Request) -> httpx.Response:
        path = request.url.raw_path.removeprefix(b"/api/v1")
        if path.startswith(b"/models?"):
            return httpx.Response(200, json={"data": [None, *map(model, ids)]})
        if path == b"/benchmarks":
            return httpx.Response(200, json={"data": []})
        asked.append(path)
        if b"broken" in path:
            return httpx.Response(200, json={"data": {}})
        return httpx.Response(200, json={"data": {"endpoints": []}})

    serve(monkeypatch, answer)
    cards = await scorecard.fetch("test-key")
    assert sorted(asked) == [
        b"/models/a/%252e%252e/endpoints",
        b"/models/a/broken/endpoints",
        b"/models/a/chat:free/endpoints",
        b"/models/a/q%3Fx%3D1%23f/endpoints",
    ]
    assert {c["model_id"]: c["hosts"] for c in cards}["a/broken"] is None
    assert len(cards) == 4
    assert caplog.text.count("skipped model") == 3
    assert "test-key" not in caplog.text


@pytest.mark.parametrize("listed", [{"error": "x"}, [], [None]])
async def test_a_reply_with_no_readable_models_stops_the_run(
    monkeypatch: pytest.MonkeyPatch, listed: object
) -> None:
    serve(monkeypatch, lambda request: httpx.Response(200, json={"data": listed}))
    with pytest.raises(ValueError, match="OpenRouter"):
        await scorecard.fetch("test-key")


SURROGATE = "\ud800"
NAN, INF = float("nan"), float("inf")


@pytest.mark.parametrize(
    "pricing",
    [
        {"prompt": "0", SURROGATE: "1"},
        {"prompt": "0", "overrides": [{"utc_start": SURROGATE}]},
        {"prompt": "0", "overrides": [{"utc_days": [SURROGATE]}]},
        {"prompt": "0", "overrides": [{"utc_start": NAN}]},
        {"prompt": "0", "overrides": [{f"utc_{SURROGATE}": 1}]},
        {"prompt": "1e999"},
        {"prompt": "0", "web_search": "1e999"},
    ],
)
def test_a_price_that_cannot_be_saved_skips_the_model(pricing: dict[str, Any]) -> None:
    models = [model("a/chat"), model("a/odd", pricing=pricing)]
    cards = scorecard.build(models, [], {"a/chat": [], "a/odd": []}, DAY)
    assert [c["model_id"] for c in cards] == ["a/chat"]


@pytest.mark.parametrize(
    "value",
    [{"p50": SURROGATE}, {SURROGATE: 1}, {"p50": NAN}, {"p50": [INF]}, NAN],
)
@pytest.mark.parametrize("field", ["latency_last_30m", "throughput_last_30m"])
def test_a_host_row_that_cannot_be_saved_is_skipped(field: str, value: object) -> None:
    rows: list[Any] = [{"provider_name": "Bad", field: value}]
    rows.append({"provider_name": "Good", field: {"p50": 1}})
    (card,) = scorecard.build([model("a/chat")], [], {"a/chat": rows}, DAY)
    assert [h["name"] for h in card["hosts"]] == ["Good"]


@pytest.mark.parametrize(
    "bad",
    [
        {**index("a/chat", 1), f"{SURROGATE}_index": 1},
        {**index("a/chat", 1), "legal_index": INF},
        {
            "source": "openrouter",
            "model_permaslug": "a/chat",
            "display_name": "M",
            "benchmark_type": "k",
            "accuracy": 1e308,
            "total_tasks": 1,
            "avg_cost_per_task": None,
        },
    ],
)
def test_a_score_that_cannot_be_saved_is_skipped(bad: dict[str, Any]) -> None:
    (card,) = scorecard.build([model("a/chat")], [index("a/chat", 4), bad], {"a/chat": []}, DAY)
    assert [s["value"] for s in card["scores"]] == [4]


@pytest.mark.parametrize("bad", [SURROGATE, NAN])
def test_a_failed_save_leaves_the_old_file_whole(bad: object, tmp_path: Path) -> None:
    path = tmp_path / "scorecard.json"
    path.write_text("old")
    with pytest.raises(ValueError):  # noqa: PT011
        scorecard.save([{"model_id": "a/m", "version": "v", "scores": [], "x": bad}], path)
    assert path.read_text() == "old"
    assert os.listdir(tmp_path) == ["scorecard.json"]


def saved(count: int, hosts: int = 0, scored: int = 0) -> list[dict[str, Any]]:
    return [
        {
            "model_id": f"a/{i}",
            "version": f"a/{i}",
            "hosts": [{}] if i < hosts else None,
            "scores": [{"source": "x"}] if i < scored else [],
        }
        for i in range(count)
    ]


@pytest.mark.parametrize("new", [saved(89, 89, 89), saved(100, 89, 100), saved(100, 100, 89)])
def test_a_sharp_drop_is_not_saved(new: list[dict[str, Any]], tmp_path: Path) -> None:
    path = tmp_path / "scorecard.json"
    scorecard.save(saved(100, 100, 100), path)
    before = path.read_bytes()
    with pytest.raises(scorecard.Refused):
        scorecard.save(new, path)
    assert path.read_bytes() == before


def test_a_small_drop_is_saved(tmp_path: Path) -> None:
    path = tmp_path / "scorecard.json"
    scorecard.save(saved(100, 100, 100), path)
    path.chmod(0o640)
    scorecard.save(saved(90, 90, 90), path)
    assert len(json.loads(path.read_text())["models"]) == 90
    assert path.stat().st_mode & 0o777 == 0o640


def openrouter(
    monkeypatch: pytest.MonkeyPatch,
    listed: list[Any],
    results: list[Any],
    host: Callable[[str], httpx.Response],
) -> None:
    def answer(request: httpx.Request) -> httpx.Response:
        path = request.url.path.removeprefix("/api/v1")
        if path in ("/models", "/benchmarks"):
            return httpx.Response(200, json={"data": listed if path == "/models" else results})
        return host(path)

    serve(monkeypatch, answer)


def fine(path: str) -> httpx.Response:
    return httpx.Response(200, json={"data": {"endpoints": [{"provider_name": "H"}]}})


GOOD = [model(f"a/{i}") for i in range(100)]


@pytest.mark.parametrize(
    ("listed", "results", "host"),
    [
        ([model("a/chat"), *[None] * 299], [], fine),
        ([*GOOD, *[None] * 6], [], fine),
        (GOOD, [], lambda path: httpx.Response(200, text="<html>")),
        (GOOD, [], lambda path: httpx.Response(200, json={"data": {"endpoints": [None]}})),
        (GOOD, [None] * 4, fine),
    ],
)
async def test_a_mostly_broken_reply_is_refused(
    monkeypatch: pytest.MonkeyPatch,
    listed: list[Any],
    results: list[Any],
    host: Callable[[str], httpx.Response],
) -> None:
    openrouter(monkeypatch, listed, results, host)
    with pytest.raises(scorecard.Refused):
        await scorecard.fetch("test-key")


@pytest.mark.parametrize(
    "host",
    [
        fine,
        lambda path: httpx.Response(404),
        lambda path: httpx.Response(200, json={"data": {"endpoints": []}}),
    ],
)
async def test_a_few_bad_entries_and_absent_hosts_are_not_refused(
    monkeypatch: pytest.MonkeyPatch, host: Any
) -> None:
    openrouter(monkeypatch, [*GOOD, *[None] * 5], [None] * 3, host)
    assert len(await scorecard.fetch("test-key")) == 100


@pytest.mark.parametrize("secret", [{"token": "sk-secret"}, ["sk-secret"]])
def test_a_value_that_is_not_a_string_is_not_logged(
    secret: object, caplog: pytest.LogCaptureFixture
) -> None:
    result = {**index("a/chat", 1), "model_permaslug": secret}
    scorecard.build([model("a/chat"), model("a/odd", id=secret)], [result], {"a/chat": []}, DAY)
    assert "skipped model" in caplog.text
    assert "skipped result" in caplog.text
    assert "sk-secret" not in caplog.text


async def test_a_very_long_id_skips_only_that_model(monkeypatch: pytest.MonkeyPatch) -> None:
    openrouter(monkeypatch, [model("a/chat"), model("a/" + "x" * 70_000)], [], fine)
    assert [c["model_id"] for c in await scorecard.fetch("test-key")] == ["a/chat"]
