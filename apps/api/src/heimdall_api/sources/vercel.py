"""Vercel AI Gateway's public model list."""

from collections.abc import Mapping
from datetime import datetime
from typing import Any, Literal

from ..offer import Abilities, Door, Kind, Offer, Price, Privacy, Share, Unit, When
from ._common import (
    KINDS,
    Reading,
    Skip,
    day,
    effort_from_options,
    identity,
    listing,
    mapping,
    merge_when,
    money,
    positive,
    read_envelope,
    read_limits,
    read_modalities,
    reject_removed_kind,
    unix_day,
    unknown_paths,
    word,
)

CONNECTION = "vercel"
BASE_URL = "https://ai-gateway.vercel.sh/v1"
URL = f"{BASE_URL}/models"

DOORS = (
    Door(format="chat_completions", base_url=BASE_URL),
    Door(format="responses", base_url=BASE_URL),
)

_KINDS: dict[str, Kind] = {
    **KINDS,
    "language": "chat",
    "evaluation": "decision",
    "extraction": "other",
}
_INVERSE: dict[str, Share] = {"all": "none", "some": "some", "none": "all"}
_REGIONS = ("au", "eu", "jp", "us")
_SERVICE_TIERS = ("flex", "priority", "ultrafast")
_CORE_PRICES = (
    ("input", "input"),
    ("output", "output"),
    ("input_cache_read", "cache_read"),
    ("input_cache_write", "cache_write"),
)
_TIER_PRICES = (
    ("input_tiers", "input"),
    ("output_tiers", "output"),
    ("input_cache_read_tiers", "cache_read"),
    ("input_cache_write_tiers", "cache_write"),
)
_DIRECT_PRICES: tuple[tuple[str, str, Unit, bool], ...] = (
    ("image", "image_output", "image", False),
    ("web_search", "web_search", "thousand_searches", False),
    ("maps_search", "maps_search", "thousand_searches", False),
    ("request", "request", "request", False),
    ("audio_input_token_cost", "audio_input", "million_tokens", True),
    ("audio_output_token_cost", "audio_output", "million_tokens", True),
    ("realtime_client_message_cost", "realtime_message", "request", False),
    ("realtime_session_duration_cost_per_second", "realtime_session", "second", False),
    ("speech_output_cost_per_second", "speech_output", "second", False),
    ("transcription_duration_cost_per_second", "transcription", "second", False),
)
_ITEM_PRICES: tuple[tuple[str, str, Unit, str, tuple[str, ...]], ...] = (
    (
        "image_dimension_quality_pricing",
        "image_output",
        "image",
        "cost",
        ("size", "quality", "style", "operation", "min_pixels", "max_pixels"),
    ),
    (
        "video_duration_pricing",
        "video_output",
        "second",
        "cost_per_second",
        ("resolution", "mode", "audio", "voice_control", "duration_over_seconds"),
    ),
)
_BASE_KEYS = tuple(key for key, _ in _CORE_PRICES) + tuple(row[0] for row in _DIRECT_PRICES)
_TIER_LISTS = tuple(key for key, _ in _TIER_PRICES)
_PREFIXES = (
    "pricing",
    "pricing.fast",
    *(f"pricing.regional.{region}{suffix}" for region in _REGIONS for suffix in ("", ".fast")),
)

IGNORED: dict[str, str] = {
    "object": "constant string 'list' or 'model'",
    "description": "description",
    "audited_zdr": "audit level; not in Offer.Privacy",
    "strict_audited_zdr": "audit level; not in Offer.Privacy",
    "interleaved": "reasoning interleaving detail; not in Offer",
    "supported_specifications": "API version list; not in Offer",
    "kind": "router flag; Offer has no is_router field",
    "models": "router target list; Offer has no is_router field",
    "video_capabilities": "video generation details; not in Offer",
    "pricing.varies_by_provider": "whether price varies by provider; prices are kept",
    "pricing.video_token_pricing.notes": "free-text note",
    "pricing.speech_input_character_cost": "per-character price unit is not in Offer.Unit",
    **{
        f"{prefix}.{name}[].max": "upper bound of a prompt-length tier; the lower bound is kept"
        for prefix in _PREFIXES
        for name in _TIER_LISTS
    },
}


def _price_paths(prefix: str) -> set[str]:
    paths = {f"{prefix}.{key}" for key in _BASE_KEYS}
    paths |= {f"{prefix}.{name}[].{leaf}" for name in _TIER_LISTS for leaf in ("cost", "min")}
    return paths


_ITEM_KEYS: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "image_dimension_quality_pricing",
        (
            "cost",
            "max_pixels",
            "min_pixels",
            "operation",
            "quality",
            "size",
            "style",
        ),
    ),
    ("transcription_option_pricing", ("cost_per_second", "option", "rate_kind", "streaming")),
    (
        "video_duration_pricing",
        (
            "audio",
            "cost_per_second",
            "duration_over_seconds",
            "mode",
            "resolution",
            "voice_control",
        ),
    ),
    (
        "video_token_pricing.tiers",
        (
            "no_video_input.cost_per_million_tokens",
            "resolution",
            "with_video_input.cost_per_million_tokens",
        ),
    ),
)
_PRICE_PATHS: set[str] = set().union(*(_price_paths(prefix) for prefix in _PREFIXES))
for _tier in _SERVICE_TIERS:
    _PRICE_PATHS |= {
        f"pricing.service_tiers.{_tier}.{key}" for key in ("input", "output", "input_cache_read")
    }
    _PRICE_PATHS |= {
        f"pricing.service_tiers.{_tier}.long_context.{key}"
        for key in ("input", "output", "input_cache_read", "threshold")
    }
_PRICE_PATHS |= {f"pricing.{name}[].{key}" for name, keys in _ITEM_KEYS for key in keys}

_READ_WORDS = (
    "id name owned_by created released deprecated_at type knowledge context_window max_tokens "
    "modalities.input modalities.output zdr no_training regions tags supported_parameters "
    "temperature reasoning_options[].type reasoning_options[].min reasoning_options[].max "
    "reasoning_options[].values"
)
READ = frozenset(_READ_WORDS.split()) | _PRICE_PATHS


def _detail(item: Mapping[str, Any], keys: tuple[str, ...]) -> str | None:
    parts = []
    for key in keys:
        if key not in item:
            continue
        value = item[key]
        token = "true" if value is True else "false" if value is False else word(str(value))
        if token is not None:
            parts.append(f"{key}_{token}")
    return word("_".join(parts)) if parts else None


def _detail_when(when: When, detail: str | None) -> When:
    if detail is None:
        return when
    merged = merge_when(when, When(detail=detail))
    return merged if merged is not None else when


def _prices(pricing: Mapping[str, Any], problems: set[str]) -> tuple[Price, ...]:
    lines: dict[tuple[str, str, When], Price] = {}

    def add(what: str, value: Any, per: Unit, when: When, *, per_token: bool = True) -> None:
        usd = money(value, per_token=per_token)
        if usd is not None:
            lines.setdefault((what, per, when), Price(what=what, usd=usd, per=per, when=when))
        elif value is not None:
            problems.add(f"pricing.{what}")

    def walk(node: Mapping[str, Any], when: When) -> None:
        for key, what in _CORE_PRICES:
            if key in node:
                add(what, node[key], "million_tokens", when)
        for name, what in _TIER_PRICES:
            items = node.get(name)
            if not isinstance(items, list):
                continue
            for item in items:
                if not isinstance(item, Mapping):
                    continue
                lower = positive(item.get("min"))
                applicable = (
                    merge_when(when, When(above_tokens=lower)) if lower is not None else when
                )
                if applicable is not None:
                    add(what, item.get("cost"), "million_tokens", applicable)
        for key, what, per, per_token in _DIRECT_PRICES:
            if key in node:
                add(what, node[key], per, when, per_token=per_token)
        for name, what, unit, cost_key, detail_keys in _ITEM_PRICES:
            for item in node.get(name) or ():
                if isinstance(item, Mapping):
                    detail = _detail(item, detail_keys)
                    add(what, item.get(cost_key), unit, _detail_when(when, detail), per_token=False)
        for item in node.get("transcription_option_pricing") or ():
            if not isinstance(item, Mapping):
                continue
            option = word(item.get("option"))
            if option is not None:
                detail = _detail(item, ("rate_kind", "streaming"))
                add(
                    f"transcription_{option}",
                    item.get("cost_per_second"),
                    "second",
                    _detail_when(when, detail),
                    per_token=False,
                )
        video_tokens = node.get("video_token_pricing")
        if isinstance(video_tokens, Mapping):
            for item in video_tokens.get("tiers") or ():
                if not isinstance(item, Mapping):
                    continue
                resolution = word(item.get("resolution"))
                for name, suffix in (
                    ("no_video_input", "no_video"),
                    ("with_video_input", "with_video"),
                ):
                    group = item.get(name)
                    if isinstance(group, Mapping):
                        detail = word(f"{resolution or 'any'}_{suffix}")
                        add(
                            "input",
                            group.get("cost_per_million_tokens"),
                            "million_tokens",
                            _detail_when(when, detail),
                            per_token=False,
                        )
        fast = node.get("fast")
        if isinstance(fast, Mapping):
            merged = merge_when(when, When(tier="fast"))
            if merged is not None:
                walk(fast, merged)
        regional = node.get("regional")
        if isinstance(regional, Mapping):
            for region, group in regional.items():
                code = word(region)
                if code is not None and isinstance(group, Mapping):
                    merged = merge_when(when, When(region=code))
                    if merged is not None:
                        walk(group, merged)
        service = node.get("service_tiers")
        if isinstance(service, Mapping):
            for tier, group in service.items():
                tier_name = word(tier)
                if tier_name is None or not isinstance(group, Mapping):
                    continue
                merged = merge_when(when, When(tier=tier_name))
                if merged is None:
                    continue
                long_context = group.get("long_context")
                regular = {k: v for k, v in group.items() if k != "long_context"}
                if regular:
                    walk(regular, merged)
                if isinstance(long_context, Mapping):
                    threshold = positive(long_context.get("threshold"))
                    long_when = (
                        merge_when(merged, When(above_tokens=threshold))
                        if threshold is not None
                        else merged
                    )
                    if long_when is not None:
                        rest = {k: v for k, v in long_context.items() if k != "threshold"}
                        walk(rest, long_when)

    walk(pricing, When())
    return tuple(lines.values())


def _one(entry: Mapping[str, Any], read_at: datetime) -> Offer:
    item_id, name = identity(entry)
    raw_type = entry.get("type")
    if not isinstance(raw_type, str) or not raw_type.strip():
        raise Skip(item_id, "missing kind")
    reject_removed_kind(item_id, raw_type)
    tags = listing(entry.get("tags"))
    raw_params = entry.get("supported_parameters")
    params = raw_params if isinstance(raw_params, list) else None
    param_words = (
        tuple(sorted({p for x in params if (p := word(x)) is not None})) if params else None
    )
    settings: set[str] = set(param_words or ())
    if entry.get("temperature") is True:
        settings.add("temperature")
    tools: bool | None = None
    structured: bool | None = None
    reasoning: bool | None = None
    if params:
        tools = "tools" in params
        structured = "structured_outputs" in params or "response_format" in params
        reasoning = "reasoning" in params
    else:
        if "tool-use" in tags:
            tools = True
        if "structured-output" in tags:
            structured = True
        if "reasoning" in tags:
            reasoning = True
    raw_options = entry.get("reasoning_options")
    options = raw_options if isinstance(raw_options, list) else None
    if options:
        reasoning = True
    caching: Literal["automatic", "asked_for", "both", "none"] | None = None
    if "implicit-caching" in tags and "explicit-caching" in tags:
        caching = "both"
    elif "implicit-caching" in tags:
        caching = "automatic"
    elif "explicit-caching" in tags:
        caching = "asked_for"
    modalities = mapping(entry.get("modalities"))
    reads, writes = read_modalities(entry, modalities)
    zdr, no_training = entry.get("zdr"), entry.get("no_training")
    problems: set[str] = set()
    pricing = mapping(entry.get("pricing"))
    prices = _prices(pricing, problems)
    # Charged per character, which no price line can say.
    if (speech := pricing.get("speech_input_character_cost")) is not None and money(speech) != 0:
        problems.add("pricing.speech_input_character_cost")
    regions = listing(entry.get("regions"))
    deprecated = unix_day(entry.get("deprecated_at"), milliseconds=True)
    stage: Literal["deprecated"] | None = "deprecated" if deprecated is not None else None
    limits = read_limits(
        {"context": entry.get("context_window"), "output": entry.get("max_tokens")}
    )
    return Offer(
        connection=CONNECTION,
        id=item_id,
        name=name,
        kind=_KINDS.get(raw_type.strip().lower(), "other"),
        read_at=read_at,
        maker=word(entry.get("owned_by")),
        open_weights=True if "open-weights" in tags else None,
        stage=stage,
        released=unix_day(entry.get("released")) or unix_day(entry.get("created")),
        knowledge_until=day(entry.get("knowledge")),
        reads=reads,
        writes=writes,
        limits=limits,
        doors=DOORS,
        can=Abilities(
            tools=tools,
            structured_output=structured,
            reasoning=reasoning,
            effort=effort_from_options(options),
            caching=caching,
            web_search=True if "web-search" in tags else None,
            settings=tuple(sorted(settings)) if settings else None,
        ),
        privacy=Privacy(
            trains_on_data=_INVERSE.get(no_training) if isinstance(no_training, str) else None,
            keeps_data=_INVERSE.get(zdr) if isinstance(zdr, str) else None,
            regions=(
                tuple(cleaned for item in regions if (cleaned := word(item)) is not None)
                if regions
                else None
            ),
        ),
        paid_by="use",
        prices=prices,
        not_understood=tuple(sorted(set(unknown_paths(entry, READ, IGNORED)) | problems)),
    )


def read_models(data: Mapping[str, Any], read_at: datetime) -> Reading:
    return read_envelope(data, lambda entry: _one(entry, read_at), READ, IGNORED)


read = read_models
