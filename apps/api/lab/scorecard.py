"""A card for every model OpenRouter lists, except embedders and rerankers.

Each says what the model can do, what it costs and how it scored.
Facts come from OpenRouter. Scores come from OpenRouter and, for tasks it does not cover, from the
public leaderboards copied into published.json. Anything they do not say is null, never a
guess. The one thing worked out here is the family, which comes from the model's name.
"""

import asyncio
import json
import re
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx

from heimdall_api.catalog import REMOVED_OUTPUTS

FILE = Path(__file__).parents[1] / "src" / "heimdall_api" / "scorecard.json"
PUBLISHED = Path(__file__).parent / "published.json"
API = "https://openrouter.ai/api/v1"
AT_ONCE = 8
EFFORTS = {"max", "xhigh", "high", "medium", "low", "minimal"}
PRICES = {
    "prompt": "input",
    "completion": "output",
    "input_cache_read": "cache_read",
    "input_cache_write": "cache_write",
    "input_cache_write_1h": "cache_write_1h",
}
PERCENT = {
    "gpqa_diamond": "science_questions",
    "tau_bench_verified_airline": "customer_care_airline",
}

Json = dict[str, Any]


def family(model_id: str) -> str:
    """The name before its version: claude-haiku-5.5 is claude-haiku, qwen3-coder is qwen."""
    words = model_id.split("/")[-1].split(":")[0].lower().split("-")
    first = next((i for i, word in enumerate(words) if re.search(r"\d", word)), len(words))
    if first == 0:
        return re.split(r"\d", words[0])[0].rstrip("._") or words[0]
    name = words[:first]
    if name == ["claude"]:  # Older ones put the version first: claude-3.7-sonnet.
        name += [w for w in words[first:] if w.isalpha()][:1]
    return "-".join(name)


def _million(price: Any) -> float | None:
    """Dollars per million. A router has no price of its own, shown there as -1."""
    if price is None or Decimal(price) < 0:
        return None
    return float(Decimal(price) * 1_000_000)


def _prices(found: Mapping[str, Any]) -> Json:
    return {ours: _million(found[theirs]) for theirs, ours in PRICES.items() if theirs in found}


def prices(found: Mapping[str, Any]) -> Json:
    known = {*PRICES, "overrides", "discount"}
    long, timed = [], []
    for item in found.get("overrides") or []:
        if "min_prompt_tokens" in item:
            long.append({"above_tokens": item["min_prompt_tokens"], **_prices(item)})
        else:
            when = {k: v for k, v in item.items() if k.startswith("utc_")}
            timed.append({**when, **_prices(item)})
    return {
        **dict.fromkeys(("input", "output", "cache_read", "cache_write")),
        **_prices(found),
        "long_prompt": long,
        "by_time": timed,
        # Images, audio, searches and so on, each in OpenRouter's own unit.
        "other_usd_per_unit": {k: float(Decimal(v)) for k, v in found.items() if k not in known},
    }


def _effort(tested_as: str) -> str | None:
    for part in re.findall(r"\(([^)]*)\)", tested_as):
        for word in re.split(r",\s*", part.lower()):
            if word in EFFORTS:
                return word
            if word == "non-reasoning":
                return "none"
    return None


def _score(area: str, value: float, unit: str, source: str, tested_as: str, day: str) -> Json:
    return {
        "area": area,
        "value": value,
        "unit": unit,
        "effort": _effort(tested_as),
        "tested_as": tested_as,
        "source": source,
        "read_on": day,
    }


def scores(item: Mapping[str, Any], day: str) -> list[Json]:
    """One published result can hold several scores."""
    source, name = item["source"], item["display_name"]
    if source == "artificial-analysis":
        made = []
        for key, value in item.items():
            if key.endswith("_index") and value is not None:
                area = key.removesuffix("_index")
                score = _score(area, value, "index", source, name, day)
                if area == "coding_agent":
                    score["framework"] = item.get("coding_agent_name")
                made.append(score)
        return made
    if source == "design-arena":
        area = f"design_{item['category']}"
        score = _score(area, item["elo"], "elo", source, name, day)
        return [{**score, "matches": item["tournament_stats"]["total"]}]
    if source == "openrouter":
        kind = item["benchmark_type"]
        share = item["accuracy"] if "accuracy" in item else item["primary_score"]
        score = _score(
            PERCENT.get(kind, kind), round(100 * share, 2), "percent_success", source, name, day
        )
        return [
            {
                **score,
                "tasks_tested": item["total_tasks"],
                "cost_per_task_usd": item["avg_cost_per_task"],
            }
        ]
    raise ValueError(f"unknown source of scores: {source}")


def _agent_scores(model: Mapping[str, Any], day: str) -> list[Json]:
    """Design Arena's agent results are only given with the model itself."""
    arena = (model.get("benchmarks") or {}).get("design_arena") or []
    return [
        _score(f"agent_{x['category']}", x["elo"], "elo", "design-arena", model["name"], day)
        for x in arena
        if x["arena"] == "agents"
    ]


def card(
    model: Mapping[str, Any], hosts: Sequence[Mapping[str, Any]] | None, found: list[Json], day: str
) -> Json:
    model_id, version = model["id"], model["canonical_slug"]
    maker, _, short = model_id.partition("/")
    stamp = re.search(r"-(\d{4})(\d{2})(\d{2})$", version)
    supports = model.get("supported_parameters") or []
    reasoning = model.get("reasoning")
    router = Decimal(model["pricing"]["prompt"]) < 0
    return {
        "model_id": model_id,
        "version": version,
        "name": model["name"].split(": ", 1)[-1],
        "provider": maker,
        "family": family(model_id),
        "variant": short.partition(":")[2] or None,
        "is_router": router,
        "released": "-".join(stamp.groups()) if stamp else None,
        "listed": datetime.fromtimestamp(model["created"], UTC).date().isoformat(),
        "retires": (model.get("expiration_date") or "")[:10] or None,
        "knowledge_cutoff": model.get("knowledge_cutoff"),
        "open_weight": model["is_open_weight"],
        "limits": {
            "context_window": model["context_length"] or None,
            "max_output": model["top_provider"].get("max_completion_tokens") or None,
        },
        "modality": {
            "input": model["architecture"]["input_modalities"],
            "output": model["architecture"]["output_modalities"],
        },
        "supports": {
            "tools": "tools" in supports if supports else None,
            "structured_output": "structured_outputs" in supports if supports else None,
            "reasoning": bool(reasoning) or "reasoning" in supports if supports else None,
            "effort_levels": (reasoning or {}).get("supported_efforts") or [],
        },
        "price_usd_per_million": prices(model["pricing"]),
        "hosts": None
        if hosts is None
        else [
            {
                "name": h["provider_name"],
                "uptime_1d": h.get("uptime_last_1d"),
                "latency": h.get("latency_last_30m"),
                "throughput": h.get("throughput_last_30m"),
            }
            for h in hosts
        ],
        "scores": [*found, *_agent_scores(model, day)],
        "read_on": day,
    }


def has_card(model: Mapping[str, Any]) -> bool:
    """Not a name that only points at another model, and not an embedder or reranker.

    A model that does not say what it reads and writes gets no card either.
    """
    if model["id"].startswith("~"):
        return False
    about = model.get("architecture")
    if not isinstance(about, Mapping):
        return False
    reads, writes = about.get("input_modalities"), about.get("output_modalities")
    if not isinstance(reads, list) or not isinstance(writes, list):
        return False
    return not {str(kind).strip().lower() for kind in writes} & REMOVED_OUTPUTS


def build(
    models: Iterable[Mapping[str, Any]],
    results: Iterable[Mapping[str, Any]],
    hosts: Mapping[str, Sequence[Mapping[str, Any]] | None],
    day: str,
) -> list[Json]:
    """Scores belong to an exact version. `has_card` says which models get one.

    A few results name the model without its version, and those go to the model of that name.
    """
    models = list(models)
    versions = {m["id"]: m["canonical_slug"] for m in models}
    by_version: dict[str, list[Json]] = defaultdict(list)
    for item in results:
        named = item["model_permaslug"]
        by_version[versions.get(named, named)] += scores(item, day)
    return [
        card(m, hosts[m["id"]], by_version[m["canonical_slug"]], day)
        for m in sorted(models, key=lambda m: str(m["id"]))
        if has_card(m)
    ]


def add_published(cards: Sequence[Json], found: Sequence[Mapping[str, Any]]) -> list[str]:
    """Add each copied score to its model and that model's variants. Returns names not listed."""
    versions = {c["model_id"]: c["version"] for c in cards}
    by_version: dict[str, list[Json]] = defaultdict(list)
    sources, gone = {item["source"] for item in found}, []
    for item in found:
        score = dict(item)
        model_id = score.pop("model_id")
        if model_id in versions:
            by_version[versions[model_id]].append(score)
        else:
            gone.append(model_id)
    for c in cards:
        old = [s for s in c["scores"] if s["source"] not in sources]
        c["scores"] = old + by_version[c["version"]]
    return gone


async def fetch(key: str) -> list[Json]:
    async with httpx.AsyncClient(timeout=60) as client:

        async def get(path: str, **settings: Any) -> Any:
            for wait in (2, 8, 20, None):
                try:
                    reply = await client.get(API + path, **settings)
                except httpx.TransportError:
                    if wait is None:
                        raise
                else:
                    if wait is None or reply.status_code not in (429, 500, 502, 503, 504):
                        break
                await asyncio.sleep(wait or 0)
            reply.raise_for_status()
            return reply.json()["data"]

        models = await get("/models", params={"output_modalities": "all"})
        # Free to read, but it needs a key.
        results = await get("/benchmarks", headers={"Authorization": f"Bearer {key}"})
        slots = asyncio.Semaphore(AT_ONCE)
        hosts: dict[str, list[Json] | None] = {}

        async def host(model_id: str) -> None:
            async with slots:
                try:
                    hosts[model_id] = (await get(f"/models/{model_id}/endpoints"))["endpoints"]
                except httpx.HTTPStatusError as error:
                    if error.response.status_code != 404:
                        raise
                    hosts[model_id] = None  # Listed, but its hosts are not shown.

        async with asyncio.TaskGroup() as group:
            for model in models:
                if has_card(model):
                    group.create_task(host(model["id"]))
    return build(models, results, hosts, datetime.now(UTC).date().isoformat())


def save(cards: Sequence[Json], path: Path = FILE) -> None:
    published = json.loads(PUBLISHED.read_text(encoding="utf-8"))
    for name in add_published(cards, published["scores"]):
        print(f"no longer listed, score left out: {name}")
    about = {
        "about": "Published facts and scores. Null means the source does not say.",
        "credits": {
            "artificial-analysis": "https://artificialanalysis.ai",
            "design-arena": "https://www.designarena.ai",
            "openrouter": "https://openrouter.ai/benchmarks",
            **published["credits"],
        },
        "models": cards,
    }
    path.write_text(
        json.dumps(about, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n"
    )
