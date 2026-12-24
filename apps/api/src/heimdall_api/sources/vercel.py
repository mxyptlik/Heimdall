"""Vercel AI Gateway's public model list."""

from collections.abc import Mapping
from datetime import datetime
from decimal import Decimal
from typing import Any, Literal

from ..offer import (
    Abilities,
    Effort,
    Kind,
    Limits,
    Offer,
    Price,
    Privacy,
    Share,
    Unit,
    When,
)
from ._common import (
    Reading,
    Skip,
    Stage,
    day,
    listing,
    mapping,
    media,
    merge_when,
    money,
    positive,
    read_entries,
    unix_day,
    unread_fields,
    word,
)

CONNECTION = "vercel"
URL = "https://ai-gateway.vercel.sh/v1/models"

_KINDS: dict[str, Kind] = {
    "language": "chat",
    "embedding": "embedding",
    "image": "image",
    "video": "video",
    "transcription": "transcription",
    "speech": "speech",
    "realtime": "realtime",
    "reranking": "reranking",
    "evaluation": "decision",
    "extraction": "other",
}
_INVERSE: dict[str, Share] = {"all": "none", "some": "some", "none": "all"}

_REGIONS = ("au", "eu", "jp", "us")
_SERVICE_TIERS = ("flex", "priority", "ultrafast")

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
        f"pricing.{prefix}{name}[].max": "upper bound of a prompt-length tier; the lower bound is kept"
        for prefix in ("", "fast.", *[f"regional.{region}." for region in _REGIONS],
                        *[f"regional.{region}.fast." for region in _REGIONS])
        for name in ("input_tiers", "input_cache_read_tiers", "input_cache_write_tiers", "output_tiers")
    },
}

_BASE_PRICES = (
    "input",
    "output",
    "input_cache_read",
    "input_cache_write",
    "web_search",
    "maps_search",
    "request",
    "image",
    "audio_input_token_cost",
    "audio_output_token_cost",
    "realtime_client_message_cost",
    "realtime_session_duration_cost_per_second",
    "speech_output_cost_per_second",
    "transcription_duration_cost_per_second",
)
_TIER_LISTS = (
    "input_tiers",
    "output_tiers",
    "input_cache_read_tiers",
    "input_cache_write_tiers",
)


def _price_paths(prefix: str) -> set[str]:
    paths = {f"{prefix}.{key}" for key in _BASE_PRICES}
    for name in _TIER_LISTS:
        for leaf in ("cost", "min"):
            paths.add(f"{prefix}.{name}[].{leaf}")
    return paths


_PRICE_PATHS: set[str] = _price_paths("pricing")
_PRICE_PATHS |= _price_paths("pricing.fast")
for _region in _REGIONS:
    _PRICE_PATHS |= _price_paths(f"pricing.regional.{_region}")
    _PRICE_PATHS |= _price_paths(f"pricing.regional.{_region}.fast")
for _tier in _SERVICE_TIERS:
    _PRICE_PATHS |= {
        f"pricing.service_tiers.{_tier}.{key}" for key in ("input", "output", "input_cache_read")
    }
    _PRICE_PATHS |= {
        f"pricing.service_tiers.{_tier}.long_context.{key}"
        for key in ("input", "output", "input_cache_read", "threshold")
    }
_PRICE_PATHS |= {
    "pricing.image_dimension_quality_pricing[].cost",
    "pricing.image_dimension_quality_pricing[].max_pixels",
    "pricing.image_dimension_quality_pricing[].min_pixels",
    "pricing.image_dimension_quality_pricing[].operation",
    "pricing.image_dimension_quality_pricing[].quality",
    "pricing.image_dimension_quality_pricing[].size",
    "pricing.image_dimension_quality_pricing[].style",
    "pricing.transcription_option_pricing[].cost_per_second",
    "pricing.transcription_option_pricing[].option",
    "pricing.transcription_option_pricing[].rate_kind",
    "pricing.transcription_option_pricing[].streaming",
    "pricing.video_duration_pricing[].audio",
    "pricing.video_duration_pricing[].cost_per_second",
    "pricing.video_duration_pricing[].duration_over_seconds",
    "pricing.video_duration_pricing[].mode",
    "pricing.video_duration_pricing[].resolution",
    "pricing.video_duration_pricing[].voice_control",
    "pricing.video_token_pricing.tiers[].no_video_input.cost_per_million_tokens",
    "pricing.video_token_pricing.tiers[].resolution",
    "pricing.video_token_pricing.tiers[].with_video_input.cost_per_million_tokens",
}

READ = frozenset(
    {
        "id",
        "name",
        "owned_by",
        "created",
        "released",
        "deprecated_at",
        "type",
        "knowledge",
        "context_window",
        "max_tokens",
        "modalities.input",
        "modalities.output",
        "zdr",
        "no_training",
        "regions",
        "tags",
        "supported_parameters",
        "temperature",
        "reasoning_options[].type",
        "reasoning_options[].min",
        "reasoning_options[].max",
        "reasoning_options[].values",
    }
    | _PRICE_PATHS
)


def _detail(item: Mapping[str, Any], keys: tuple[str, ...]) -> str | None:
    parts: list[str] = []
    for key in keys:
        if key not in item:
            continue
        value = item[key]
        token: str | None = (
            "true" if value is True else "false" if value is False else word(str(value))
        )
        if token is not None:
            parts.append(f"{key}_{token}")
    return word("_".join(parts)) if parts else None


def _detail_when(when: When, detail: str | None) -> When:
    if detail is None:
        return when
    merged = merge_when(when, When(detail=detail))
    return merged if merged is not None else when


def _prices(pricing: Mapping[str, Any]) -> tuple[Price, ...]:
    lines: dict[tuple[str, str, When], Price] = {}

    def add(
        what: str,
        value: Any,
        per: Unit,
        when: When,
        *,
        per_token: bool = True,
    ) -> None:
        usd: Decimal | None = money(value, per_token=per_token)
        if usd is None:
            return
        key = (what, per, when)
        if key not in lines:
            lines[key] = Price(what=what, usd=usd, per=per, when=when)

    def walk(node: Mapping[str, Any], when: When) -> None:
        for key, what in (
            ("input", "input"),
            ("output", "output"),
            ("input_cache_read", "cache_read"),
            ("input_cache_write", "cache_write"),
        ):
            if key in node:
                add(what, node[key], "million_tokens", when)
        for name, what in (
            ("input_tiers", "input"),
            ("output_tiers", "output"),
            ("input_cache_read_tiers", "cache_read"),
            ("input_cache_write_tiers", "cache_write"),
        ):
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

        if "image" in node:
            add("image_output", node["image"], "image", when, per_token=False)
        if "web_search" in node:
            add("web_search", node["web_search"], "thousand_searches", when, per_token=False)
        if "maps_search" in node:
            add("maps_search", node["maps_search"], "thousand_searches", when, per_token=False)
        if "request" in node:
            add("request", node["request"], "request", when, per_token=False)
        for key, what in (
            ("audio_input_token_cost", "audio_input"),
            ("audio_output_token_cost", "audio_output"),
        ):
            if key in node:
                add(what, node[key], "million_tokens", when)
        if "realtime_client_message_cost" in node:
            add(
                "realtime_message",
                node["realtime_client_message_cost"],
                "request",
                when,
                per_token=False,
            )
        if "realtime_session_duration_cost_per_second" in node:
            add(
                "realtime_session",
                node["realtime_session_duration_cost_per_second"],
                "second",
                when,
                per_token=False,
            )
        if "speech_output_cost_per_second" in node:
            add(
                "speech_output",
                node["speech_output_cost_per_second"],
                "second",
                when,
                per_token=False,
            )
        if "transcription_duration_cost_per_second" in node:
            add(
                "transcription",
                node["transcription_duration_cost_per_second"],
                "second",
                when,
                per_token=False,
            )

        for item in node.get("transcription_option_pricing") or ():
            if not isinstance(item, Mapping):
                continue
            option = word(item.get("option"))
            detail = _detail(item, ("rate_kind", "streaming"))
            if option is not None:
                add(
                    f"transcription_{option}",
                    item.get("cost_per_second"),
                    "second",
                    _detail_when(when, detail),
                    per_token=False,
                )
        for item in node.get("image_dimension_quality_pricing") or ():
            if not isinstance(item, Mapping):
                continue
            detail = _detail(
                item, ("size", "quality", "style", "operation", "min_pixels", "max_pixels")
            )
            add(
                "image_output",
                item.get("cost"),
                "image",
                _detail_when(when, detail),
                per_token=False,
            )
        for item in node.get("video_duration_pricing") or ():
            if not isinstance(item, Mapping):
                continue
            detail = _detail(
                item,
                ("resolution", "mode", "audio", "voice_control", "duration_over_seconds"),
            )
            add(
                "video_output",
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
                    if not isinstance(group, Mapping):
                        continue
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
        tiers = node.get("service_tiers")
        if isinstance(tiers, Mapping):
            for tier, group in tiers.items():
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
                        walk(
                            {k: v for k, v in long_context.items() if k != "threshold"},
                            long_when,
                        )

    walk(pricing, When())
    return tuple(lines.values())


def _effort(reasoning_options: Any) -> Effort | None:
    if not isinstance(reasoning_options, list) or not reasoning_options:
        return None
    levels: list[str] = []
    least: int | None = None
    most: int | None = None
    toggle = False
    for option in reasoning_options:
        if not isinstance(option, Mapping):
            continue
        kind = option.get("type")
        if kind == "effort":
            for value in option.get("values") or ():
                cleaned = word(value)
                if cleaned is not None and cleaned not in levels:
                    levels.append(cleaned)
        elif kind == "toggle":
            toggle = True
        elif kind == "budget_tokens":
            low, high = option.get("min"), option.get("max")
            if isinstance(low, int) and not isinstance(low, bool) and low >= 0:
                least = low if least is None else min(least, low)
            if isinstance(high, int) and not isinstance(high, bool) and high > 0:
                most = high if most is None else max(most, high)
    return Effort(
        levels=tuple(levels),
        can_turn_off=True if toggle else ("none" in levels if levels else None),
        least_tokens=least,
        most_tokens=most,
    )


def _one(entry: Mapping[str, Any], read_at: datetime) -> Offer:
    raw_id = entry.get("id")
    if not isinstance(raw_id, str) or not raw_id.strip():
        raise Skip("<unknown>", "missing id")
    model_id = raw_id.strip()
    raw_name = entry.get("name")
    if not isinstance(raw_name, str) or not raw_name.strip():
        raise Skip(model_id, "missing name")
    raw_type = entry.get("type")
    if not isinstance(raw_type, str) or not raw_type.strip():
        raise Skip(model_id, "missing kind")
    kind: Kind = _KINDS.get(raw_type.strip().lower(), "other")

    tags = listing(entry.get("tags"))
    raw_params = entry.get("supported_parameters")
    params = raw_params if isinstance(raw_params, list) else None
    param_words = (
        tuple(sorted({p for x in params if (p := word(x)) is not None}))
        if isinstance(params, list) and params
        else None
    )
    settings: set[str] = set(param_words or ())
    if entry.get("temperature") is True:
        settings.add("temperature")
    can_tools: bool | None = None
    if isinstance(params, list) and params:
        can_tools = "tools" in params
    elif "tool-use" in tags:
        can_tools = True
    structured: bool | None = None
    if isinstance(params, list) and params:
        structured = "structured_outputs" in params or "response_format" in params
    elif "structured-output" in tags:
        structured = True
    raw_options = entry.get("reasoning_options")
    options = raw_options if isinstance(raw_options, list) else None
    reasoning: bool | None = None
    if options:
        reasoning = True
    elif params:
        reasoning = "reasoning" in params
    elif "reasoning" in tags:
        reasoning = True
    caching: Literal["automatic", "asked_for", "both", "none"] | None = None
    if "implicit-caching" in tags and "explicit-caching" in tags:
        caching = "both"
    elif "implicit-caching" in tags:
        caching = "automatic"
    elif "explicit-caching" in tags:
        caching = "asked_for"

    modalities = mapping(entry.get("modalities"))
    zdr = entry.get("zdr")
    no_training = entry.get("no_training")
    regions = listing(entry.get("regions"))
    privacy = Privacy(
        trains_on_data=_INVERSE.get(no_training) if isinstance(no_training, str) else None,
        keeps_data=_INVERSE.get(zdr) if isinstance(zdr, str) else None,
        regions=(
            tuple(cleaned for item in regions if (cleaned := word(item)) is not None)
            if regions
            else None
        ),
    )
    pricing = mapping(entry.get("pricing"))
    deprecated = unix_day(entry.get("deprecated_at"), milliseconds=True)
    stage: Stage | None = "deprecated" if deprecated is not None else None
    return Offer(
        connection=CONNECTION,
        id=model_id,
        name=raw_name.strip(),
        kind=kind,
        read_at=read_at,
        maker=word(entry.get("owned_by")),
        open_weights=True if "open-weights" in tags else None,
        stage=stage,
        released=unix_day(entry.get("released")) or unix_day(entry.get("created")),
        knowledge_until=day(entry.get("knowledge")),
        reads=media(listing(modalities.get("input"))),
        writes=media(listing(modalities.get("output"))),
        limits=Limits(
            context=positive(entry.get("context_window")),
            output=positive(entry.get("max_tokens"), filler_one=True),
        ),
        can=Abilities(
            tools=can_tools,
            structured_output=structured,
            reasoning=reasoning,
            effort=_effort(options),
            caching=caching,
            web_search=True if "web-search" in tags else None,
            settings=tuple(sorted(settings)) if settings else None,
        ),
        privacy=privacy,
        paid_by="use",
        prices=_prices(pricing),
        not_understood=unread_fields(entry, READ, IGNORED),
    )


def read_models(data: Mapping[str, Any], read_at: datetime) -> Reading:
    entries = data.get("data")
    if not isinstance(entries, list):
        return Reading((), (("<unknown>", "data is not a list"),))
    envelope = {key: value for key, value in data.items() if key != "data"}
    envelope_unknown = unread_fields(envelope, READ, IGNORED)
    reading = read_entries(entries, lambda entry: _one(entry, read_at))
    if not envelope_unknown:
        return reading
    offers = tuple(
        offer.model_copy(
            update={
                "not_understood": tuple(sorted(set(offer.not_understood) | set(envelope_unknown)))
            }
        )
        for offer in reading.offers
    )
    return Reading(offers, reading.skipped)


read = read_models
