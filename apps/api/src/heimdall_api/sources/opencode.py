"""OpenCode Go and OpenCode Zen model lists.

Both use the same reply shape. Go is a monthly plan; Zen is paid by use. Prices are already
dollars per million tokens. A multiplier repeats every price it changes under its condition, and
when a context price and a multiplier both apply, the combined line is written too.
"""

from collections.abc import Mapping
from datetime import datetime
from decimal import Decimal
from typing import Any, Literal

from ..offer import (
    Abilities,
    Allowance,
    Door,
    Effort,
    Hours,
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
    DayName,
    Reading,
    Skip,
    Stage,
    day,
    listing,
    mapping,
    media,
    merge_when,
    money,
    number,
    positive,
    read_entries,
    unix_day,
    unread_fields,
    word,
)

GO_CONNECTION = "opencode-go"
ZEN_CONNECTION = "opencode-zen"
GO_URL = "https://opencode.ai/inference/go/openai/v1/models"
ZEN_URL = "https://opencode.ai/inference/openai/v1/models"

_DAYS: dict[str, DayName] = {
    "mon": "mon",
    "tue": "tue",
    "wed": "wed",
    "thu": "thu",
    "fri": "fri",
    "sat": "sat",
    "sun": "sun",
    "monday": "mon",
    "tuesday": "tue",
    "wednesday": "wed",
    "thursday": "thu",
    "friday": "fri",
    "saturday": "sat",
    "sunday": "sun",
}
_KEPT_MINUTES = {"5m": 5, "30m": 30, "1h": 60, "12h": 720}
_KINDS: dict[str, Kind] = {
    "chat": "chat",
    "decision": "decision",
    "embedding": "embedding",
    "image": "image",
    "video": "video",
    "speech": "speech",
    "transcription": "transcription",
    "realtime": "realtime",
}
_STAGES: dict[str, Stage] = {
    "active": "active",
    "beta": "preview",
    "preview": "preview",
    "deprecated": "deprecated",
    "retired": "retired",
}
_UNITS: dict[str, Unit] = {
    "million_tokens": "million_tokens",
    "minute": "minute",
    "second": "second",
    "image": "image",
    "request": "request",
    "thousand_searches": "thousand_searches",
}

_API_PROTOCOLS = (
    "chat-completions",
    "messages",
    "responses",
    "generate-content",
    "interactions",
    "embeddings",
    "systemone",
    "live",
    "images",
    "speech",
    "transcriptions",
    "videos",
)

IGNORED: dict[str, str] = {
    "object": "constant string 'model'",
    "description": "description",
    "last_updated": "last update time; no Offer field",
    "recommended_api": "preferred client API; every door is kept",
    "go.featured": "promotion flag; not in Offer",
    "capabilities.effort_updates": "transport capability; not in Offer",
    "capabilities.system_updates": "transport capability; not in Offer",
    "capabilities.stream_usage": "transport capability; not in Offer",
    "capabilities.service_tier": "service tier list; not in Offer",
    **{
        f"api.{protocol}.{part}": reason
        for protocol in _API_PROTOCOLS
        for part, reason in (
            ("sdk", "SDK package names"),
            ("compatibility", "transport detail; not in Offer"),
            ("capabilities", "transport capability detail; not in Offer"),
            ("path", "endpoint path; Door keeps the base URL"),
        )
    },
}

_READ = {
    "id",
    "name",
    "type",
    "canonical_id",
    "family",
    "open_weights",
    "knowledge",
    "release_date",
    "created",
    "status",
    "owned_by",
    "modalities.input",
    "modalities.output",
    "limit.context",
    "limit.input",
    "limit.output",
    "capabilities.tools.supported",
    "capabilities.reasoning.supported",
    "capabilities.reasoning.effort",
    "capabilities.reasoning.default.type",
    "capabilities.reasoning.default.value",
    "capabilities.reasoning.budget",
    "capabilities.reasoning.budget.min",
    "capabilities.reasoning.budget.max",
    "capabilities.reasoning.toggle",
    "capabilities.structured_output",
    "capabilities.temperature",
    "capabilities.top_p",
    "capabilities.top_k",
    "capabilities.cache",
    "capabilities.batch",
    "go.monthly_usage",
    "go.training",
    "go.zdr",
    "go.limited_regions",
    # Cost fields that are read into prices. Multiplier date conditions are deliberately absent,
    # so they are reported in not_understood.
    "cost.text.input.price",
    "cost.text.output.price",
    "cost.text.input.unit",
    "cost.text.input.cache.read",
    "cost.text.input.cache.write",
    "cost.text.input.cache.write.5m",
    "cost.text.input.cache.write.30m",
    "cost.text.input.cache.write.1h",
    "cost.text.input.cache.write.12h",
    "cost.text.input.overrides[].price",
    "cost.text.input.overrides[].cache.read",
    "cost.text.input.overrides[].cache.write",
    "cost.text.input.overrides[].cache.write.30m",
    "cost.text.input.overrides[].cache.write.12h",
    "cost.text.input.overrides[].when.context.gt",
    "cost.text.output.overrides[].price",
    "cost.text.output.overrides[].when.context.gt",
    "cost.audio.input.price",
    "cost.audio.output.price",
    "cost.audio.input.unit",
    "cost.audio.input.cache.read",
    "cost.audio.input.cache.write.30m",
    "cost.audio.input.cache.write.12h",
    "cost.audio.input.overrides[].price",
    "cost.audio.input.overrides[].cache.read",
    "cost.audio.input.overrides[].cache.write.30m",
    "cost.audio.input.overrides[].cache.write.12h",
    "cost.audio.input.overrides[].when.context.gt",
    "cost.image.input.price",
    "cost.image.output.price",
    "cost.image.input.unit",
    "cost.image.output.unit",
    "cost.image.output.overrides[].price",
    "cost.image.output.overrides[].when.all[].quality.equals",
    "cost.image.output.overrides[].when.all[].resolution.equals",
    "cost.image.output.overrides[].when.resolution.equals",
    "cost.video.input.price",
    "cost.video.output.price",
    "cost.video.input.unit",
    "cost.video.output.unit",
    "cost.video.input.overrides[].price",
    "cost.video.input.overrides[].when.resolution.equals",
    "cost.video.output.overrides[].price",
    "cost.video.output.overrides[].when.input_video.equals",
    "cost.video.output.overrides[].when.resolution.equals",
    "cost.multipliers[].factor",
    "cost.multipliers[].when.any[].all[].utc_hours.gte",
    "cost.multipliers[].when.any[].all[].utc_hours.lt",
    "cost.multipliers[].when.utc_days.in",
    "cost.multipliers[].when.batch.equals",
    "cost.multipliers[].when.service_tier.equals",
}

READ = frozenset(_READ | {f"api.{protocol}.base_url" for protocol in _API_PROTOCOLS})


def _per(unit: Any) -> Unit | None:
    if unit is None:
        return "million_tokens"
    return _UNITS.get(unit) if isinstance(unit, str) else None


def _clock(value: Any) -> int | None:
    if not isinstance(value, str) or ":" not in value:
        return None
    parts = value.split(":")
    if len(parts) not in (2, 3):
        return None
    try:
        hour, minute = int(parts[0]), int(parts[1])
    except ValueError:
        return None
    if hour == 24 and minute == 0:
        return 1440
    if not (0 <= hour < 24 and 0 <= minute < 60):
        return None
    return hour * 60 + minute


def _days(value: Any) -> tuple[DayName, ...] | None:
    if not isinstance(value, Mapping) or not isinstance(value.get("in"), list):
        return None
    found: list[DayName] = []
    for item in value["in"]:
        if not isinstance(item, str) or item.lower() not in _DAYS:
            return None
        found.append(_DAYS[item.lower()])
    return tuple(found)


def _hours_from(node: Mapping[str, Any], days: tuple[DayName, ...]) -> list[Hours] | None:
    """Read one hour branch such as {'all': [{'utc_hours': {'gte': ...}}, ...]}."""
    if "all" in node and isinstance(node["all"], list):
        start = end = None
        for part in node["all"]:
            if not isinstance(part, Mapping) or "utc_hours" not in part:
                return None
            span = part["utc_hours"]
            if not isinstance(span, Mapping):
                return None
            for key, value in span.items():
                if key in ("gte", "gt"):
                    start = _clock(value)
                elif key in ("lt", "lte"):
                    end = _clock(value)
                else:
                    return None
        if start is None and end is None:
            return None
        return [Hours(days=days, start=start or 0, end=end if end is not None else 1440)]
    if "utc_hours" in node and isinstance(node["utc_hours"], Mapping):
        span = node["utc_hours"]
        start = next((_clock(span[k]) for k in ("gte", "gt") if k in span), None)
        end = next((_clock(span[k]) for k in ("lt", "lte") if k in span), None)
        if start is None and end is None:
            return None
        return [Hours(days=days, start=start or 0, end=end if end is not None else 1440)]
    return None


def _multiplier_when(when: Any) -> When | None:
    if not isinstance(when, Mapping):
        return None
    days: tuple[DayName, ...] = ()
    if "utc_days" in when:
        parsed = _days(when["utc_days"])
        if parsed is None:
            return None
        days = parsed
    fields: dict[str, Any] = {}
    hours: list[Hours] = []
    if "any" in when:
        if not isinstance(when["any"], list):
            return None
        for branch in when["any"]:
            if not isinstance(branch, Mapping):
                return None
            found = _hours_from(branch, days)
            if found is None:
                return None
            hours.extend(found)
    elif "all" in when or "utc_hours" in when:
        found = _hours_from(when, days)
        if found is None:
            return None
        hours.extend(found)
    elif days:
        hours.append(Hours(days=days, start=0, end=1440))
    if hours:
        fields["hours"] = tuple(hours)
    for key, value in when.items():
        if key in ("utc_days", "any", "all", "utc_hours"):
            continue
        if key == "batch" and isinstance(value, Mapping) and isinstance(value.get("equals"), bool):
            fields["batch"] = value["equals"]
        elif key == "service_tier" and isinstance(value, Mapping):
            tier = word(value.get("equals"))
            if tier is None:
                return None
            fields["tier"] = tier
        else:
            return None
    try:
        return When(**fields)
    except ValueError:
        return None


def _fragment(name: str, value: Any) -> str | None:
    token: str | None = "true" if value is True else "false" if value is False else word(value)
    return f"{name}_{token}" if token else None


def _override_when(item: Mapping[str, Any]) -> When | None:
    node = item.get("when")
    if node is None:
        return When()
    if not isinstance(node, Mapping):
        return None
    fields: dict[str, Any] = {}
    details: list[str] = []

    def visit(current: Mapping[str, Any]) -> bool:
        for key, value in current.items():
            if key == "context" and isinstance(value, Mapping) and "gt" in value:
                above = positive(value["gt"])
                if above is None:
                    return False
                fields["above_tokens"] = above
            elif key == "all" and isinstance(value, list):
                for part in value:
                    if not isinstance(part, Mapping) or not visit(part):
                        return False
            elif key in ("resolution", "quality", "input_video") and isinstance(value, Mapping):
                if "equals" not in value:
                    return False
                piece = _fragment(key, value["equals"])
                if piece is None:
                    return False
                details.append(piece)
            else:
                return False
        return True

    if not visit(node):
        return None
    detail = word("_".join(details)) if details else None
    if detail is not None:
        fields["detail"] = detail
    try:
        return When(**fields)
    except ValueError:
        return None


def _price(what: str, value: Any, per: Unit, when: When) -> Price | None:
    usd = money(value)
    if usd is None:
        return None
    return Price(what=what, usd=usd, per=per, when=when)


def _cache_lines(
    base: str,
    direction: str,
    cache: Any,
    prefix: str,
    when: When,
    problems: set[str],
) -> list[Price]:
    if not isinstance(cache, Mapping):
        return []
    if base == "text":
        read_what, write_what = "cache_read", "cache_write"
    else:
        read_what = f"{base}_{direction}_cache_read"
        write_what = f"{base}_{direction}_cache_write"
    found: list[Price] = []
    line = _price(read_what, cache.get("read"), "million_tokens", when)
    if line is not None:
        found.append(line)
    write = cache.get("write")
    if isinstance(write, Mapping):
        for label, value in write.items():
            kept = _KEPT_MINUTES.get(str(label))
            if kept is None:
                problems.add(f"{prefix}.cache.write.{label}")
                continue
            applicable = merge_when(when, When(kept_minutes=kept))
            if applicable is None:
                problems.add(f"{prefix}.cache.write.{label}")
                continue
            line = _price(write_what, value, "million_tokens", applicable)
            if line is not None:
                found.append(line)
    elif write is not None:
        line = _price(write_what, write, "million_tokens", when)
        if line is not None:
            found.append(line)
    return found


def _direction_lines(
    base: str,
    direction: str,
    node: Mapping[str, Any],
    prefix: str,
    problems: set[str],
) -> list[Price]:
    per = _per(node.get("unit"))
    if per is None:
        problems.add(f"{prefix}.unit")
        return []
    what = direction if base == "text" else f"{base}_{direction}"
    found: list[Price] = []
    line = _price(what, node.get("price"), per, When())
    if line is not None:
        found.append(line)
    found.extend(_cache_lines(base, direction, node.get("cache"), prefix, When(), problems))
    for item in listing(node.get("overrides")):
        if not isinstance(item, Mapping):
            continue
        when = _override_when(item)
        if when is None:
            continue
        line = _price(what, item.get("price"), per, when)
        if line is not None:
            found.append(line)
        found.extend(_cache_lines(base, direction, item.get("cache"), prefix, when, problems))
    return found


def _factor_map(factor: Any) -> dict[str, Decimal]:
    text_keys = ("input", "output", "cache_read", "cache_write")
    audio_keys = (
        "audio_input",
        "audio_output",
        "audio_input_cache_read",
        "audio_input_cache_write",
    )
    image_keys = ("image_input", "image_output")
    direct = number(factor)
    if direct is not None:
        return {key: direct for key in text_keys}
    if not isinstance(factor, Mapping):
        return {}
    found: dict[str, Decimal] = {}

    def put(key: str, value: Any) -> None:
        parsed = number(value)
        if parsed is not None and parsed >= 0:
            found[key] = parsed

    def branch(name: str, keys: tuple[str, ...]) -> None:
        if name not in factor:
            return
        value = factor[name]
        if isinstance(value, Mapping):
            if "price" in value:
                put(keys[0], value["price"])
            if "input" in value:
                inner = value["input"]
                if isinstance(inner, Mapping):
                    if "price" in inner:
                        put(keys[0], inner["price"])
                    cache = inner.get("cache")
                    if isinstance(cache, Mapping) and len(keys) > 3:
                        put(keys[2], cache.get("read"))
                        put(keys[3], cache.get("write"))
                else:
                    put(keys[0], inner)
            if "output" in value and len(keys) > 1:
                inner = value["output"]
                if isinstance(inner, Mapping):
                    if "price" in inner:
                        put(keys[1], inner["price"])
                    cache = inner.get("cache")
                    if isinstance(cache, Mapping) and len(keys) > 3:
                        put(keys[2], cache.get("read"))
                        put(keys[3], cache.get("write"))
                else:
                    put(keys[1], inner)
            if "cache" in value and isinstance(value["cache"], Mapping) and len(keys) > 3:
                put(keys[2], value["cache"].get("read"))
                put(keys[3], value["cache"].get("write"))
        else:
            parsed = number(value)
            if parsed is not None and parsed >= 0:
                for key in keys:
                    found[key] = parsed

    branch("text", text_keys)
    branch("audio", audio_keys)
    branch("image", image_keys)
    for key in (*text_keys, *audio_keys, *image_keys):
        if key in factor:
            put(key, factor[key])
    return found


def _cost_lines(cost: Mapping[str, Any], problems: set[str]) -> tuple[Price, ...]:
    lines: list[Price] = []
    for base in ("text", "audio", "image", "video"):
        raw_group = cost.get(base)
        if not isinstance(raw_group, Mapping):
            continue
        for direction in ("input", "output"):
            raw_node = raw_group.get(direction)
            if isinstance(raw_node, Mapping):
                lines.extend(
                    _direction_lines(
                        base, direction, raw_node, f"cost.{base}.{direction}", problems
                    )
                )
    base_lines = list(lines)
    for multiplier in listing(cost.get("multipliers")):
        if not isinstance(multiplier, Mapping):
            continue
        condition = _multiplier_when(multiplier.get("when") or {})
        if condition is None:
            continue
        factors = _factor_map(multiplier.get("factor"))
        if not factors:
            continue
        for price in base_lines:
            factor = factors.get(price.what)
            if factor is None or factor == 1:
                continue
            applicable = merge_when(price.when, condition)
            if applicable is None:
                continue
            lines.append(
                Price(
                    what=price.what,
                    usd=price.usd * factor,
                    per=price.per,
                    when=applicable,
                )
            )
    seen: set[tuple[str, str, When]] = set()
    unique: list[Price] = []
    for price in lines:
        key = (price.what, price.per, price.when)
        if key not in seen:
            seen.add(key)
            unique.append(price)
    return tuple(unique)


def _doors(api: Any) -> tuple[Door, ...]:
    if not isinstance(api, Mapping):
        return ()
    found: list[Door] = []
    for protocol, node in api.items():
        if not isinstance(node, Mapping):
            continue
        address = node.get("base_url")
        fmt = word(str(protocol).replace("-", "_"))
        if (
            fmt is not None
            and isinstance(address, str)
            and address.startswith("https://")
            and len(address) <= 300
        ):
            door = Door(format=fmt, base_url=address)
            if door not in found:
                found.append(door)
    return tuple(found)


def _effort(reasoning: Mapping[str, Any] | None) -> Effort | None:
    if reasoning is None or reasoning.get("supported") is False:
        return None
    levels = tuple(
        cleaned for value in listing(reasoning.get("effort")) if (cleaned := word(value))
    )
    default_node = reasoning.get("default")
    default: str | None = None
    if isinstance(default_node, Mapping) and default_node.get("type") == "effort":
        default = word(default_node.get("value"))
    if default not in levels:
        default = None
    toggle = reasoning.get("toggle")
    can_turn_off = toggle if isinstance(toggle, bool) else ("none" in levels if levels else None)
    budget = mapping(reasoning.get("budget"))
    return Effort(
        levels=levels,
        default=default,
        can_turn_off=can_turn_off,
        least_tokens=positive(budget.get("min")),
        most_tokens=positive(budget.get("max")),
    )


def _caching(cache: Any) -> Literal["automatic", "asked_for", "both", "none"] | None:
    if isinstance(cache, bool):
        return "automatic" if cache else "none"
    if not isinstance(cache, Mapping):
        return None
    implicit = bool(cache.get("implicit"))
    explicit = bool(cache.get("explicit"))
    if implicit and explicit:
        return "both"
    if implicit:
        return "automatic"
    if explicit:
        return "asked_for"
    return None


def _maker(entry: Mapping[str, Any]) -> str | None:
    canonical = entry.get("canonical_id")
    if isinstance(canonical, str) and "/" in canonical:
        return word(canonical.split("/", 1)[0])
    return word(entry.get("owned_by"))


def _one(entry: Mapping[str, Any], connection: str, read_at: datetime) -> Offer:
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
    kind = _KINDS.get(raw_type.strip().lower(), "other")

    capabilities = mapping(entry.get("capabilities"))
    raw_reasoning = capabilities.get("reasoning")
    reasoning = raw_reasoning if isinstance(raw_reasoning, Mapping) else None
    raw_tools = capabilities.get("tools")
    tools = raw_tools.get("supported") if isinstance(raw_tools, Mapping) else None
    settings = tuple(
        name for name in ("temperature", "top_p", "top_k") if capabilities.get(name) is True
    )
    structures = capabilities.get("structured_output")
    batches = capabilities.get("batch")
    limit = mapping(entry.get("limit"))
    modalities = mapping(entry.get("modalities"))
    canonical = entry.get("canonical_id")
    status = entry.get("status")
    stage: Stage | None = _STAGES.get(status.lower()) if isinstance(status, str) else None

    problems: set[str] = set()
    prices = _cost_lines(mapping(entry.get("cost")), problems)

    trains: Share | None = None
    keeps: Share | None = None
    regions: tuple[str, ...] | None = None
    allowances: tuple[Allowance, ...] = ()
    paid_by: Literal["use", "plan"] = "use"
    if connection == GO_CONNECTION:
        paid_by = "plan"
        go = mapping(entry.get("go"))
        monthly = go.get("monthly_usage")
        if isinstance(monthly, Mapping):
            lines: list[Allowance] = []
            for plan_name, amount in monthly.items():
                plan = word(plan_name)
                usd = number(amount)
                if plan is not None and usd is not None and usd >= 0:
                    lines.append(Allowance(plan=plan, amount=usd, unit="usd", every="month"))
            allowances = tuple(lines)
        if isinstance(go.get("training"), bool):
            trains = "all" if go["training"] else "none"
        if isinstance(go.get("zdr"), bool):
            keeps = "none" if go["zdr"] else "all"
        if go.get("limited_regions") is True:
            regions = ("limited",)

    unknown = set(unread_fields(entry, READ, IGNORED)) | problems
    return Offer(
        connection=connection,
        id=model_id,
        name=raw_name.strip(),
        kind=kind,
        read_at=read_at,
        maker=_maker(entry),
        family=word(entry.get("family")),
        canonical_id=(
            canonical.strip() if isinstance(canonical, str) and canonical.strip() else None
        ),
        open_weights=entry.get("open_weights")
        if isinstance(entry.get("open_weights"), bool)
        else None,
        stage=stage,
        released=day(entry.get("release_date")) or unix_day(entry.get("created")),
        knowledge_until=day(entry.get("knowledge")),
        reads=media(listing(modalities.get("input"))),
        writes=media(listing(modalities.get("output"))),
        limits=Limits(
            context=positive(limit.get("context")),
            input=positive(limit.get("input")),
            output=positive(limit.get("output"), filler_one=True),
        ),
        can=Abilities(
            tools=tools if isinstance(tools, bool) else None,
            structured_output=structures if isinstance(structures, bool) else None,
            reasoning=reasoning.get("supported")
            if isinstance(reasoning, Mapping) and isinstance(reasoning.get("supported"), bool)
            else None,
            effort=_effort(reasoning),
            caching=_caching(capabilities.get("cache")),
            batch=batches if isinstance(batches, bool) else None,
            settings=settings or None,
        ),
        doors=_doors(entry.get("api")),
        privacy=Privacy(trains_on_data=trains, keeps_data=keeps, regions=regions),
        paid_by=paid_by,
        prices=prices,
        allowances=allowances,
        not_understood=tuple(sorted(unknown)),
    )


def _read(data: Mapping[str, Any], read_at: datetime, connection: str) -> Reading:
    entries = data.get("data")
    if not isinstance(entries, list):
        return Reading((), (("<unknown>", "data is not a list"),))
    envelope = {key: value for key, value in data.items() if key != "data"}
    envelope_unknown = unread_fields(envelope, READ, IGNORED)
    reading = read_entries(entries, lambda entry: _one(entry, connection, read_at))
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


def read_go(data: Mapping[str, Any], read_at: datetime) -> Reading:
    return _read(data, read_at, GO_CONNECTION)


def read_zen(data: Mapping[str, Any], read_at: datetime) -> Reading:
    return _read(data, read_at, ZEN_CONNECTION)


read = read_zen
