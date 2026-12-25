"""A card for every model OpenRouter lists, except embedders and rerankers.

Each says what the model can do, what it costs and how it scored.
A malformed entry from OpenRouter is left out and logged, and the rest are kept.
Facts come from OpenRouter. Scores come from OpenRouter and, for tasks it does not cover, from the
public leaderboards copied into published.json. Anything they do not say is null, never a
guess. The one thing worked out here is the family, which comes from the model's name.
"""

import asyncio
import json
import logging
import math
import os
import re
import tempfile
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx

from heimdall_api.catalog import REMOVED_OUTPUTS

FILE = Path(__file__).parents[1] / "src" / "heimdall_api" / "scorecard.json"
PUBLISHED = Path(__file__).parent / "published.json"
API = "https://openrouter.ai/api/v1"
AT_ONCE = 8
LONGEST_ID = 200
# A run that loses more than this is not saved. Of the models, the hosts replies and the results
# in one run, more than this share, and more than the few, may not be unreadable.
MOST_LOST = 0.05
FEW_LOST = 3
# Nor may the cards, or the cards with hosts or with scores, fall by more than this share of the
# file being replaced.
MOST_DROP = 0.10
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
LOG = logging.getLogger(__name__)
MALFORMED = (KeyError, TypeError, ValueError, ArithmeticError, AttributeError, OSError)


class BadEntry(ValueError):
    """Which field of an entry is wrong. Never holds the value."""


class Refused(ValueError):
    """Too much was lost to replace the file."""


def _need(good: bool, field: str) -> None:
    if not good:
        raise BadEntry(field)


def _text(value: Any) -> bool:
    """A string that can be written to the file, which a lone surrogate cannot."""
    return isinstance(value, str) and not any("\ud800" <= c <= "\udfff" for c in value)


def _texts(value: Any) -> bool:
    return isinstance(value, list) and all(_text(x) for x in value)


def _number(value: Any) -> bool:
    return type(value) in (int, float) and math.isfinite(value)


def _price(value: Any) -> bool:
    """Still a finite number once written per million."""
    return type(value) in (str, int, float) and math.isfinite(float(Decimal(value) * 1_000_000))


def _writable(value: Any, depth: int = 0) -> bool:
    """Whether everything inside can be saved as JSON in UTF-8: no lone surrogate, NaN or inf."""
    if value is None or isinstance(value, bool):
        return True
    if isinstance(value, str):
        return _text(value)
    if type(value) in (int, float):
        return math.isfinite(value)
    if depth > 20:
        return False
    if isinstance(value, Mapping):
        return all(_text(k) and _writable(v, depth + 1) for k, v in value.items())
    return isinstance(value, list) and all(_writable(x, depth + 1) for x in value)


def _skip(kind: str, position: int, name: Any, error: Exception) -> None:
    why = f"bad {error}" if isinstance(error, BadEntry) else type(error).__name__
    # Anything but a string may be a whole object, secrets and all, so it is not shown.
    name = name if isinstance(name, str) else None
    # %a keeps a strange id from writing lines of its own into the log.
    LOG.warning("skipped %s %d (%.100a): %s", kind, position, name, why)


def _endpoints_path(model_id: str) -> str:
    """The slash between author and slug stays. Nothing else in the id can change the request."""
    _need(len(model_id) <= LONGEST_ID, "id, too long")
    parts = model_id.split("/")
    _need(len(parts) == 2 and not {"", ".", ".."} & set(parts), "id")
    return f"/models/{'/'.join(quote(part, safe=':') for part in parts)}/endpoints"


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
    benchmarks = model.get("benchmarks") or {}
    arena = (benchmarks.get("design_arena") or []) if isinstance(benchmarks, Mapping) else None
    if not isinstance(arena, list):
        _skip("benchmarks of", 0, model["id"], BadEntry("benchmarks"))
        return []
    made = []
    for position, row in enumerate(arena):
        try:
            _need(isinstance(row, Mapping) and _text(row.get("arena")), "arena")
            if row["arena"] != "agents":
                continue
            _need(_text(row.get("category")), "category")
            _need(_number(row.get("elo")), "elo")
        except MALFORMED as error:
            _skip("benchmark of", position, model["id"], error)
            continue
        area = f"agent_{row['category']}"
        made.append(_score(area, row["elo"], "elo", "design-arena", model["name"], day))
    return made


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


def _check_pricing(pricing: Any) -> None:
    _need(isinstance(pricing, Mapping) and _price(pricing.get("prompt")), "pricing")
    for key, value in pricing.items():
        _need(_text(key), "pricing")
        if key in PRICES:
            _need(value is None or _price(value), f"pricing.{key}")
        elif key not in ("overrides", "discount"):
            _need(_price(value), "pricing")
    overrides = pricing.get("overrides") or []
    _need(isinstance(overrides, list), "pricing.overrides")
    for item in overrides:
        _need(isinstance(item, Mapping), "pricing.overrides")
        if "min_prompt_tokens" in item:
            _need(type(item["min_prompt_tokens"]) is int, "min_prompt_tokens")
        for key, value in item.items():
            _need(_text(key), "pricing.overrides")
            if key.startswith("utc_"):
                _need(_writable(value), "pricing.overrides.utc")
        for key in PRICES:
            _need(item.get(key) is None or _price(item[key]), f"pricing.overrides.{key}")


def _check_model(model: Any) -> None:
    """Raises when a card cannot be made from this entry, or would hold a wrong type."""
    _need(isinstance(model, Mapping), "entry")
    _need(_text(model.get("id")) and bool(model["id"]), "id")
    if model["id"].startswith("~"):
        return
    about = model.get("architecture")
    _need(isinstance(about, Mapping), "architecture")
    for side in ("input_modalities", "output_modalities"):
        _need(_texts(about.get(side)), f"architecture.{side}")
    if not has_card(model):
        return
    _endpoints_path(model["id"])
    for key in ("canonical_slug", "name"):
        _need(_text(model.get(key)) and bool(model[key]), key)
    _need(_number(model.get("created")), "created")
    datetime.fromtimestamp(model["created"], UTC)
    _need(isinstance(model.get("is_open_weight"), bool), "is_open_weight")
    _need("context_length" in model, "context_length")
    top = model.get("top_provider")
    _need(isinstance(top, Mapping), "top_provider")
    for key, value in (
        ("context_length", model["context_length"]),
        ("max_completion_tokens", top.get("max_completion_tokens")),
    ):
        _need(value is None or _number(value), key)
    for key in ("expiration_date", "knowledge_cutoff"):
        _need(model.get(key) is None or _text(model[key]), key)
    _need(_texts(model.get("supported_parameters") or []), "supported_parameters")
    reasoning = model.get("reasoning") or {}
    _need(isinstance(reasoning, Mapping), "reasoning")
    _need(_texts(reasoning.get("supported_efforts") or []), "supported_efforts")
    _check_pricing(model.get("pricing"))


def usable_models(models: Iterable[Any]) -> list[Mapping[str, Any]]:
    """The entries that are well formed, whether or not they get a card. The rest are logged."""
    kept: list[Mapping[str, Any]] = []
    seen: set[str] = set()
    for position, model in enumerate(models):
        try:
            _check_model(model)
            _need(model["id"] not in seen, "id, listed twice")
        except MALFORMED as error:
            name = model.get("id") if isinstance(model, Mapping) else None
            _skip("model", position, name, error)
            continue
        seen.add(model["id"])
        kept.append(model)
    return kept


def _checked_scores(item: Any, day: str) -> list[Json]:
    _need(isinstance(item, Mapping), "entry")
    for key in ("source", "display_name", "model_permaslug"):
        _need(_text(item.get(key)), key)
    if item["source"] == "artificial-analysis":
        for key, value in item.items():
            if key.endswith("_index"):
                _need(value is None or _number(value), key)
        name = item.get("coding_agent_name")
        _need(name is None or _text(name), "coding_agent_name")
    elif item["source"] == "design-arena":
        _need(_text(item.get("category")), "category")
        _need(_number(item.get("elo")), "elo")
        _need(_number(item["tournament_stats"]["total"]), "tournament_stats.total")
    elif item["source"] == "openrouter":
        _need(_text(item.get("benchmark_type")), "benchmark_type")
        share = "accuracy" if "accuracy" in item else "primary_score"
        _need(_number(item.get(share)), share)
        _need(_number(item.get("total_tasks")), "total_tasks")
        cost = item["avg_cost_per_task"]
        _need(cost is None or _number(cost), "avg_cost_per_task")
    else:
        raise BadEntry("source")
    made = scores(item, day)
    _need(_writable(made), "value")
    return made


def _host(row: Any) -> None:
    _need(isinstance(row, Mapping), "entry")
    _need(_text(row.get("provider_name")), "provider_name")
    uptime = row.get("uptime_last_1d")
    _need(uptime is None or _number(uptime), "uptime_last_1d")
    for key in ("latency_last_30m", "throughput_last_30m"):
        value = row.get(key)
        _need(value is None or _number(value) or isinstance(value, Mapping), key)
        _need(_writable(value), key)


def _usable_hosts(model_id: str, rows: Sequence[Any] | None) -> list[Any] | None:
    if rows is None:
        return None
    if not isinstance(rows, list):
        _skip("hosts of", 0, model_id, BadEntry("endpoints"))
        return None
    kept = []
    for position, row in enumerate(rows):
        try:
            _host(row)
        except MALFORMED as error:
            _skip("host", position, model_id, error)
            continue
        kept.append(row)
    return kept


def _refuse_if_lost(what: str, lost: int, of: int) -> None:
    if lost > max(FEW_LOST, MOST_LOST * of):
        raise Refused(
            f"not saved: {lost} of {of} {what} could not be read "
            f"(more than {FEW_LOST} and {MOST_LOST:.0%})"
        )


def build(
    models: Iterable[Mapping[str, Any]],
    results: Iterable[Mapping[str, Any]],
    hosts: Mapping[str, Sequence[Mapping[str, Any]] | None],
    day: str,
) -> list[Json]:
    """Scores belong to an exact version. `has_card` says which models get one.

    A few results name the model without its version, and those go to the model of that name.
    """
    models = usable_models(models)
    versions = {m["id"]: m["canonical_slug"] for m in models if _text(m.get("canonical_slug"))}
    by_version: dict[str, list[Json]] = defaultdict(list)
    for position, item in enumerate(results):
        try:
            made = _checked_scores(item, day)
        except MALFORMED as error:
            name = item.get("model_permaslug") if isinstance(item, Mapping) else None
            _skip("result", position, name, error)
            continue
        named = item["model_permaslug"]
        by_version[versions.get(named, named)] += made
    cards = []
    for position, m in enumerate(sorted(models, key=lambda m: str(m["id"]))):
        if has_card(m):
            rows = _usable_hosts(m["id"], hosts[m["id"]])
            try:
                made_card = card(m, rows, by_version[m["canonical_slug"]], day)
                _need(_writable(made_card), "value")
            except MALFORMED as error:
                _skip("model", position, m["id"], error)
                continue
            cards.append(made_card)
    return cards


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

        listed = await get("/models", params={"output_modalities": "all"})
        # Free to read, but it needs a key.
        results = await get("/benchmarks", headers={"Authorization": f"Bearer {key}"})
        # Not one bad entry but a reply we cannot read: stop, and keep the old file.
        if not isinstance(listed, list) or not isinstance(results, list):
            raise ValueError("OpenRouter did not send a list")
        models = usable_models(listed)
        slots = asyncio.Semaphore(AT_ONCE)
        hosts: dict[str, list[Json] | None] = {}
        not_shown: set[str] = set()

        async def host(model_id: str) -> None:
            async with slots:
                try:
                    hosts[model_id] = (await get(_endpoints_path(model_id)))["endpoints"]
                except (KeyError, TypeError, ValueError) as error:
                    _skip("hosts of", 0, model_id, error)
                    hosts[model_id] = None
                except httpx.HTTPStatusError as error:
                    if error.response.status_code != 404:
                        raise
                    not_shown.add(model_id)
                    hosts[model_id] = None  # Listed, but its hosts are not shown.

        async with asyncio.TaskGroup() as group:
            for model in models:
                if has_card(model):
                    group.create_task(host(model["id"]))
    day = datetime.now(UTC).date().isoformat()
    cards = build(models, results, hosts, day)
    carded = sum(has_card(m) for m in models)
    _refuse_if_lost("models", len(listed) - len(models) + carded - len(cards), len(listed))
    # A card without hosts although OpenRouter neither refused them nor sent none.
    unread = sum(
        not c["hosts"] and c["model_id"] not in not_shown and hosts[c["model_id"]] != []
        for c in cards
    )
    _refuse_if_lost("hosts replies", unread, len(cards))
    unread = 0
    for item in results:
        try:
            _checked_scores(item, day)
        except MALFORMED:
            unread += 1
    _refuse_if_lost("results", unread, len(results))
    if not cards:
        raise ValueError("no model in OpenRouter's list could be read")
    return cards


def _counts(cards: Sequence[Any]) -> dict[str, int]:
    return {
        "cards": len(cards),
        "cards with hosts": sum(bool(c.get("hosts")) for c in cards),
        "cards with scores": sum(bool(c.get("scores")) for c in cards),
    }


def _refuse_if_dropped(cards: Sequence[Json], path: Path) -> None:
    """With no file to compare with, or one that cannot be read, anything is saved."""
    try:
        before = _counts(json.loads(path.read_text(encoding="utf-8"))["models"])
    except MALFORMED:
        return
    for what, now in _counts(cards).items():
        if now < before[what] * (1 - MOST_DROP):
            raise Refused(
                f"not saved: {what} fell from {before[what]} to {now} (more than "
                f"{MOST_DROP:.0%}). If that is right, delete {path.name} and run again."
            )


def _replace(path: Path, data: bytes) -> None:
    """The old file stays whole until the new one is."""
    handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(handle, "wb") as out:
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
        os.chmod(temporary, path.stat().st_mode if path.exists() else 0o644)
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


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
    _refuse_if_dropped(cards, path)
    text = json.dumps(about, indent=2, ensure_ascii=False, allow_nan=False)
    _replace(path, f"{text}\n".encode())
