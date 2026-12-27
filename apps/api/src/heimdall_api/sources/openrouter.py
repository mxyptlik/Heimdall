"""OpenRouter's public model list."""

from collections.abc import Mapping, Sequence
from datetime import datetime
from decimal import Decimal
from typing import Any

from ..offer import Abilities, Door, Effort, Hours, Kind, Limits, Offer, Price, Unit, When
from ._common import (
    DAYS,
    DayName,
    Reading,
    Skip,
    day,
    dedupe_prices,
    flag,
    identity,
    listing,
    mapping,
    media,
    money,
    positive,
    read_envelope,
    text,
    unix_day,
    unknown_paths,
    word,
)

CONNECTION = "openrouter"
URL = "https://openrouter.ai/api/v1/models"
BASE_URL = "https://openrouter.ai/api/v1"

# OpenRouter prices are dollars per token; these are the keys it has sent.
_PRICE_FIELDS: dict[str, tuple[str, Unit, bool, int | None]] = {
    "prompt": ("input", "million_tokens", True, None),
    "completion": ("output", "million_tokens", True, None),
    "input_cache_read": ("cache_read", "million_tokens", True, None),
    "input_cache_write": ("cache_write", "million_tokens", True, None),
    "input_cache_write_1h": ("cache_write", "million_tokens", True, 60),
    "image": ("image_input", "million_tokens", True, None),
    "image_output": ("image_output", "million_tokens", True, None),
    "image_token": ("image_token", "million_tokens", True, None),
    "audio": ("audio_input", "million_tokens", True, None),
    "audio_output": ("audio_output", "million_tokens", True, None),
    "input_audio_cache": ("audio_input_cache", "million_tokens", True, None),
    "internal_reasoning": ("reasoning", "million_tokens", True, None),
    "request": ("request", "request", False, None),
    "web_search": ("web_search", "request", False, None),
}

_ENDPOINTS = {
    "/api/v1/chat/completions": "chat_completions",
    "/api/v1/completions": "completions",
    "/api/v1/messages": "messages",
    "/api/v1/responses": "responses",
    "/api/v1/images": "images",
    "/api/v1/batches": "batches",
    "/api/v1/videos": "videos",
    "/api/alpha/extractions": "extractions",
}

IGNORED: dict[str, str] = {
    "total_count": "pagination total",
    "links.next": "pagination link",
    "links.details": "link to the model's details page",
    "hugging_face_id": "Hugging Face repository name; not in Offer",
    "description": "description",
    "architecture.modality": "combined string; read from input_modalities and output_modalities",
    "architecture.tokenizer": "tokenizer name",
    "architecture.instruct_type": "instruction type; not in Offer",
    "top_provider.is_moderated": "moderation flag; not in Offer",
    "per_request_limits": "per-request limits; not in Offer",
    "default_parameters": "provider default request settings; not in Offer",
    "supported_voices": "voice list; not in Offer",
    "reasoning.default_enabled": "whether reasoning starts on; not in Offer",
    "reasoning.persistent": "whether reasoning persists; not in Offer",
    "reasoning.supports_max_tokens": "provider flag for a reasoning budget; no limit given",
    "alias_target.name": "display name of the alias target; its slug is kept",
    "benchmarks": "benchmark results belong to the scorecard",
}

_READ_WORDS = (
    "id name canonical_slug is_open_weight created context_length top_provider.context_length "
    "top_provider.max_completion_tokens architecture.input_modalities "
    "architecture.output_modalities supported_parameters knowledge_cutoff expiration_date "
    "endpoints alias_target.slug reasoning.mandatory reasoning.supported_efforts "
    "reasoning.default_effort pricing.overrides[].min_prompt_tokens "
    "pricing.overrides[].utc_start pricing.overrides[].utc_end pricing.overrides[].utc_days"
)
READ = (
    frozenset(_READ_WORDS.split())
    | {f"pricing.{key}" for key in _PRICE_FIELDS}
    | {f"pricing.overrides[].{key}" for key in _PRICE_FIELDS}
)

_WHEN_KEYS = frozenset({"min_prompt_tokens", "utc_start", "utc_end", "utc_days"})


def _kind(outputs: Sequence[str]) -> Kind:
    if "image" in outputs:
        return "image"
    if "video" in outputs:
        return "video"
    if "audio" in outputs:
        return "speech"
    return "chat"


def _hhmm(value: Any) -> int | None:
    """1500 means 15:00, or 900 minutes from midnight."""
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 2400:
        return None
    hour, minute = divmod(value, 100)
    return hour * 60 + minute if minute < 60 else None


def _when(item: Mapping[str, Any]) -> When | None:
    if any(key not in _PRICE_FIELDS and key not in _WHEN_KEYS for key in item):
        return None
    fields: dict[str, Any] = {}
    if "min_prompt_tokens" in item:
        above = positive(item["min_prompt_tokens"])
        if above is None:
            return None
        fields["above_tokens"] = above
    if any(key in item for key in ("utc_start", "utc_end", "utc_days")):
        start = _hhmm(item["utc_start"]) if "utc_start" in item else 0
        end = _hhmm(item["utc_end"]) if "utc_end" in item else _hhmm(2400)
        days: list[DayName] = []
        if "utc_days" in item:
            raw_days = item["utc_days"]
            if not isinstance(raw_days, list):
                return None
            for raw in raw_days:
                if not isinstance(raw, str) or raw.lower() not in DAYS:
                    return None
                days.append(DAYS[raw.lower()])
        if start is None or end is None:
            return None
        fields["hours"] = (Hours(days=tuple(days), start=start, end=end),)
    return When(**fields) if fields else When()


def _prices_from(
    pricing: Mapping[str, Any], when: When, problems: set[str], prefix: str
) -> list[Price]:
    found: list[Price] = []
    for key, (what, per, per_token, kept) in _PRICE_FIELDS.items():
        if key not in pricing:
            continue
        usd: Decimal | None = money(pricing[key], per_token=per_token)
        if usd is None:
            problems.add(f"{prefix}.{key}")
            continue
        applicable = when
        if kept is not None:
            if when.kept_minutes is not None and when.kept_minutes != kept:
                continue
            applicable = when.model_copy(update={"kept_minutes": kept})
        found.append(Price(what=what, usd=usd, per=per, when=applicable))
    return found


def _prices(pricing: Mapping[str, Any], problems: set[str]) -> tuple[Price, ...]:
    lines = _prices_from(pricing, When(), problems, "pricing")
    for item in listing(pricing.get("overrides")):
        when = _when(item) if isinstance(item, Mapping) else None
        if when is None:
            problems.add("pricing.overrides[]")
            continue
        lines.extend(_prices_from(item, when, problems, "pricing.overrides[]"))
    return dedupe_prices(lines)


def _doors(endpoints: Sequence[Any]) -> tuple[Door, ...]:
    doors: list[Door] = []
    for path in endpoints:
        if not isinstance(path, str):
            continue
        fmt = _ENDPOINTS.get(path) or word(path.rsplit("/", 1)[-1])
        if fmt is None:
            continue
        door = Door(format=fmt, base_url=BASE_URL)
        if door not in doors:
            doors.append(door)
    return tuple(doors)


def _effort(reasoning: Mapping[str, Any] | None) -> Effort | None:
    if reasoning is None:
        return None
    levels = tuple(
        cleaned for value in listing(reasoning.get("supported_efforts")) if (cleaned := word(value))
    )
    default = word(reasoning.get("default_effort"))
    if default not in levels:
        default = None
    mandatory = reasoning.get("mandatory")
    can_turn_off: bool | None = None
    if isinstance(mandatory, bool):
        can_turn_off = not mandatory
    elif levels:
        can_turn_off = "none" in levels
    return Effort(levels=levels, default=default, can_turn_off=can_turn_off)


def _maker(item_id: str) -> str | None:
    return word(item_id.split("/", 1)[0].lstrip("~"))


def _one(entry: Mapping[str, Any], read_at: datetime) -> Offer:
    item_id, name = identity(entry)
    architecture = mapping(entry.get("architecture"))
    inputs = listing(architecture.get("input_modalities"))
    outputs = listing(architecture.get("output_modalities"))
    output_names = {str(o).strip().lower() for o in outputs}
    if output_names & {"embedding", "embeddings", "rerank", "reranking"}:
        raise Skip(item_id, "embedding and reranking models are not supported")
    kind = _kind([str(o) for o in outputs]) if outputs else "chat"
    top = mapping(entry.get("top_provider"))
    context = positive(entry.get("context_length")) or positive(top.get("context_length"))
    answer = positive(top.get("max_completion_tokens"), filler_one=True)
    raw_params = entry.get("supported_parameters")
    params = raw_params if isinstance(raw_params, list) else None
    settings: tuple[str, ...] | None = None
    tools: bool | None = None
    structured: bool | None = None
    reasoning_word: bool | None = None
    if params:
        names = tuple(sorted(p for p in (word(x) for x in params) if p is not None))
        settings = names or None
        tools = "tools" in params
        structured = "structured_outputs" in params
        reasoning_word = "reasoning" in params
    raw_reasoning = entry.get("reasoning")
    reasoning = raw_reasoning if isinstance(raw_reasoning, Mapping) else None
    reasoning_supported: bool | None = None
    if reasoning is not None:
        reasoning_supported = True
    elif params is not None:
        reasoning_supported = reasoning_word
    alias = mapping(entry.get("alias_target"))
    problems: set[str] = set()
    prices = _prices(mapping(entry.get("pricing")), problems)
    return Offer(
        connection=CONNECTION,
        id=item_id,
        name=name,
        kind=kind,
        read_at=read_at,
        maker=_maker(item_id),
        canonical_id=text(entry.get("canonical_slug")),
        alias_of=text(alias.get("slug")),
        open_weights=flag(entry.get("is_open_weight")),
        released=unix_day(entry.get("created")),
        retires=day(entry.get("expiration_date")),
        knowledge_until=day(entry.get("knowledge_cutoff")),
        reads=media(inputs),
        writes=media(outputs),
        limits=Limits(context=context, output=answer),
        can=Abilities(
            tools=tools,
            structured_output=structured,
            reasoning=reasoning_supported,
            effort=_effort(reasoning),
            settings=settings,
        ),
        doors=_doors(listing(entry.get("endpoints"))),
        paid_by="use",
        prices=prices,
        not_understood=tuple(sorted(set(unknown_paths(entry, READ, IGNORED)) | problems)),
    )


def read_models(data: Mapping[str, Any], read_at: datetime) -> Reading:
    return read_envelope(data, lambda entry: _one(entry, read_at), READ, IGNORED)


read = read_models
