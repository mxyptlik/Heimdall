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
    Offer,
    Price,
    Privacy,
    Share,
    Unit,
    When,
)
from ._common import (
    DAYS,
    KINDS,
    DayName,
    Reading,
    Skip,
    day,
    dedupe_prices,
    flag,
    identity,
    listing,
    maker,
    mapping,
    merge_when,
    money,
    number,
    positive,
    read_envelope,
    read_limits,
    read_modalities,
    reject_removed_kind,
    stage,
    text,
    unix_day,
    unknown_paths,
    word,
)

GO_CONNECTION = "opencode-go"
ZEN_CONNECTION = "opencode-zen"
GO_URL = "https://opencode.ai/inference/go/openai/v1/models"
ZEN_URL = "https://opencode.ai/inference/openai/v1/models"

_KEPT_MINUTES = {"5m": 5, "30m": 30, "1h": 60, "12h": 720}
_UNITS: dict[str, Unit] = {
    "million_tokens": "million_tokens",
    "minute": "minute",
    "second": "second",
    "image": "image",
    "request": "request",
    "thousand_searches": "thousand_searches",
}
_API_PROTOCOLS = (
    "chat-completions messages responses generate-content interactions embeddings "
    "systemone live images speech transcriptions videos"
).split()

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


def _price_paths(base: str, direction: str) -> set[str]:
    root = f"cost.{base}.{direction}"
    paths = {
        f"{root}.price",
        f"{root}.unit",
        f"{root}.cache.read",
        f"{root}.cache.write",
        f"{root}.overrides[].price",
        f"{root}.overrides[].cache.read",
        f"{root}.overrides[].cache.write",
        f"{root}.overrides[].when.context.gt",
    }
    paths |= {f"{root}.cache.write.{label}" for label in _KEPT_MINUTES}
    paths |= {f"{root}.overrides[].cache.write.{label}" for label in _KEPT_MINUTES}
    return paths


_READ_WORDS = (
    "id name type canonical_id family open_weights knowledge release_date created status "
    "owned_by modalities.input modalities.output limit.context limit.input limit.output "
    "capabilities.tools.supported capabilities.reasoning.supported "
    "capabilities.reasoning.effort capabilities.reasoning.default.type "
    "capabilities.reasoning.default.value capabilities.reasoning.budget "
    "capabilities.reasoning.budget.min capabilities.reasoning.budget.max "
    "capabilities.reasoning.toggle capabilities.structured_output capabilities.temperature "
    "capabilities.top_p capabilities.top_k capabilities.cache capabilities.batch "
    "go.monthly_usage go.training go.zdr go.limited_regions cost.multipliers[].factor "
    "cost.multipliers[].when.any[].all[].utc_hours.gte "
    "cost.multipliers[].when.any[].all[].utc_hours.gt "
    "cost.multipliers[].when.any[].all[].utc_hours.lt "
    "cost.multipliers[].when.any[].all[].utc_hours.lte "
    "cost.multipliers[].when.utc_days.in cost.multipliers[].when.batch.equals "
    "cost.multipliers[].when.service_tier.equals "
    "cost.image.output.overrides[].when.all[].quality.equals "
    "cost.image.output.overrides[].when.all[].resolution.equals "
    "cost.image.output.overrides[].when.resolution.equals "
    "cost.video.input.overrides[].when.resolution.equals "
    "cost.video.output.overrides[].when.input_video.equals "
    "cost.video.output.overrides[].when.resolution.equals"
)
READ = frozenset(
    _READ_WORDS.split()
    + [
        path
        for base in ("text", "audio", "image", "video")
        for direction in ("input", "output")
        for path in _price_paths(base, direction)
    ]
    + [f"api.{protocol}.base_url" for protocol in _API_PROTOCOLS]
)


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
    return hour * 60 + minute if 0 <= hour < 24 and 0 <= minute < 60 else None


def _days(value: Any) -> tuple[DayName, ...] | None:
    if not isinstance(value, Mapping) or not isinstance(value.get("in"), list):
        return None
    found: list[DayName] = []
    for item in value["in"]:
        if not isinstance(item, str) or item.lower() not in DAYS:
            return None
        found.append(DAYS[item.lower()])
    return tuple(found)


def _hours_from(node: Mapping[str, Any], days: tuple[DayName, ...]) -> list[Hours] | None:
    spans: list[Mapping[str, Any]] = []
    if isinstance(node.get("all"), list):
        for part in node["all"]:
            if not isinstance(part, Mapping) or not isinstance(part.get("utc_hours"), Mapping):
                return None
            spans.append(part["utc_hours"])
    elif isinstance(node.get("utc_hours"), Mapping):
        spans.append(node["utc_hours"])
    else:
        return None
    start: int | None = None
    end: int | None = None
    for span in spans:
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


def _multiplier_when(when: Any, problems: set[str]) -> When | None:
    if not isinstance(when, Mapping):
        return None
    fields: dict[str, Any] = {}
    days: tuple[DayName, ...] = ()
    if "utc_days" in when:
        found_days = _days(when["utc_days"])
        if found_days is None:
            return None
        days = found_days
    if "any" in when:
        branches = when["any"]
        if not isinstance(branches, list):
            return None
        hours: list[Hours] = []
        for branch in branches:
            found = _hours_from(branch, days) if isinstance(branch, Mapping) else None
            if found is None:
                return None
            hours.extend(found)
        fields["hours"] = tuple(hours)
    elif isinstance(when.get("all"), list) or isinstance(when.get("utc_hours"), Mapping):
        found = _hours_from(when, days)
        if found is None:
            return None
        fields["hours"] = tuple(found)
    elif days:
        fields["hours"] = (Hours(days=days, start=0, end=1440),)
    if isinstance(when.get("batch"), Mapping) and isinstance(when["batch"].get("equals"), bool):
        fields["batch"] = when["batch"]["equals"]
    if isinstance(when.get("service_tier"), Mapping):
        tier = word(when["service_tier"].get("equals"))
        if tier is None:
            return None
        fields["tier"] = tier
    for key in when:
        if key not in ("utc_days", "any", "batch", "service_tier"):
            problems.add(f"cost.multipliers[].when.{key}")
            return None
    try:
        return When(**fields)
    except ValueError:
        return None


def _override_when(item: Mapping[str, Any], prefix: str, problems: set[str]) -> When | None:
    node = item.get("when")
    if node is None:
        return When()
    if not isinstance(node, Mapping):
        return None
    parts = node["all"] if isinstance(node.get("all"), list) else [node]
    fields: dict[str, Any] = {}
    details: list[str] = []
    for part in parts:
        if not isinstance(part, Mapping):
            return None
        for key, value in part.items():
            if key == "all":
                continue
            if key == "context" and isinstance(value, Mapping):
                above = positive(value.get("gt"))
                if above is None:
                    return None
                fields["above_tokens"] = above
            elif key in ("resolution", "quality", "input_video") and isinstance(value, Mapping):
                raw = value.get("equals")
                token = "true" if raw is True else "false" if raw is False else word(raw)
                if token is None:
                    return None
                details.append(f"{key}_{token}")
            else:
                return None
    if details:
        fields["detail"] = word("_".join(details))
    try:
        return When(**fields)
    except ValueError:
        return None


def _price(what: str, value: Any, per: Unit, when: When, problems: set[str]) -> Price | None:
    usd = money(value)
    if usd is None and value is not None:
        problems.add(f"cost.{what}")
    return None if usd is None else Price(what=what, usd=usd, per=per, when=when)


def _cache_lines(
    base: str, direction: str, cache: Any, prefix: str, when: When, problems: set[str]
) -> list[Price]:
    if not isinstance(cache, Mapping):
        return []
    if base == "text":
        read_what, write_what = "cache_read", "cache_write"
    else:
        read_what = f"{base}_{direction}_cache_read"
        write_what = f"{base}_{direction}_cache_write"
    found: list[Price] = []
    line = _price(read_what, cache.get("read"), "million_tokens", when, problems)
    if line is not None:
        found.append(line)
    write = cache.get("write")
    if isinstance(write, Mapping):
        for label, value in write.items():
            kept = _KEPT_MINUTES.get(str(label))
            applicable = None if kept is None else merge_when(when, When(kept_minutes=kept))
            if kept is None or applicable is None:
                problems.add(f"{prefix}.cache.write.{label}")
                continue
            line = _price(write_what, value, "million_tokens", applicable, problems)
            if line is not None:
                found.append(line)
    elif write is not None:
        line = _price(write_what, write, "million_tokens", when, problems)
        if line is not None:
            found.append(line)
    return found


def _direction_lines(
    base: str, direction: str, node: Mapping[str, Any], prefix: str, problems: set[str]
) -> list[Price]:
    per = _per(node.get("unit"))
    if per is None:
        problems.add(f"{prefix}.unit")
        return []
    what = direction if base == "text" else f"{base}_{direction}"
    found: list[Price] = []
    line = _price(what, node.get("price"), per, When(), problems)
    if line is not None:
        found.append(line)
    found.extend(_cache_lines(base, direction, node.get("cache"), prefix, When(), problems))
    for item in listing(node.get("overrides")):
        if not isinstance(item, Mapping):
            continue
        when = _override_when(item, prefix, problems)
        if when is None:
            problems.add(f"{prefix}.overrides[]")
            continue
        line = _price(what, item.get("price"), per, when, problems)
        if line is not None:
            found.append(line)
        found.extend(_cache_lines(base, direction, item.get("cache"), prefix, when, problems))
    return found


def _factor_map(factor: Any) -> dict[str, Decimal]:
    def rate(value: Any) -> Decimal | None:
        found = number(value)
        return found if found is not None and found >= 0 else None

    text_keys = ("input", "output", "cache_read", "cache_write")
    groups: tuple[tuple[str, tuple[str, ...]], ...] = (
        ("text", text_keys),
        (
            "audio",
            ("audio_input", "audio_output", "audio_input_cache_read", "audio_input_cache_write"),
        ),
        ("image", ("image_input", "image_output")),
    )
    direct = rate(factor)
    if direct is not None:
        return dict.fromkeys(text_keys, direct)
    if not isinstance(factor, Mapping):
        return {}
    found: dict[str, Decimal] = {}
    for name, keys in groups:
        value = factor.get(name)
        if value is None:
            continue
        flat = rate(value)
        if flat is not None:
            found.update(dict.fromkeys(keys, flat))
            continue
        if not isinstance(value, Mapping):
            continue
        for direction, index in (("input", 0), ("output", 1)):
            node = value.get(direction)
            if node is None:
                continue
            usd = rate(node if not isinstance(node, Mapping) else node.get("price"))
            if usd is not None:
                found[keys[index]] = usd
            if isinstance(node, Mapping) and isinstance(node.get("cache"), Mapping):
                usd = rate(node["cache"].get("read"))
                if usd is not None:
                    found[keys[2]] = usd
    return found


def _cost_lines(cost: Mapping[str, Any], problems: set[str]) -> tuple[Price, ...]:
    lines: list[Price] = []
    for base in ("text", "audio", "image", "video"):
        group = cost.get(base)
        if not isinstance(group, Mapping):
            continue
        for direction in ("input", "output"):
            node = group.get(direction)
            if isinstance(node, Mapping):
                lines.extend(
                    _direction_lines(base, direction, node, f"cost.{base}.{direction}", problems)
                )
    base_lines = list(lines)
    for multiplier in listing(cost.get("multipliers")):
        if not isinstance(multiplier, Mapping):
            continue
        condition = _multiplier_when(multiplier.get("when") or {}, problems)
        factors = _factor_map(multiplier.get("factor"))
        if condition is None or not factors:
            continue
        for price in base_lines:
            factor = factors.get(price.what)
            if factor is None or factor == 1:
                continue
            applicable = merge_when(price.when, condition)
            if applicable is not None:
                lines.append(
                    Price(
                        what=price.what,
                        usd=price.usd * factor,
                        per=price.per,
                        when=applicable,
                    )
                )
    return dedupe_prices(lines)


def _doors(api: Any) -> tuple[Door, ...]:
    found: list[Door] = []
    for protocol, node in mapping(api).items():
        address = node.get("base_url") if isinstance(node, Mapping) else None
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
    implicit, explicit = bool(cache.get("implicit")), bool(cache.get("explicit"))
    if implicit and explicit:
        return "both"
    return "automatic" if implicit else "asked_for" if explicit else None


def _one(entry: Mapping[str, Any], connection: str, read_at: datetime) -> Offer:
    item_id, name = identity(entry)
    raw_type = entry.get("type")
    if not isinstance(raw_type, str) or not raw_type.strip():
        raise Skip(item_id, "missing kind")
    reject_removed_kind(item_id, raw_type)
    capabilities = mapping(entry.get("capabilities"))
    raw_reasoning = capabilities.get("reasoning")
    reasoning = raw_reasoning if isinstance(raw_reasoning, Mapping) else None
    raw_tools = capabilities.get("tools")
    tools = raw_tools.get("supported") if isinstance(raw_tools, Mapping) else None
    settings = tuple(
        name for name in ("temperature", "top_p", "top_k") if capabilities.get(name) is True
    )
    modalities = mapping(entry.get("modalities"))
    reads, writes = read_modalities(entry, modalities)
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
            allowances = tuple(
                Allowance(plan=plan, amount=usd, unit="usd", every="month")
                for plan_name, amount in monthly.items()
                if (plan := word(plan_name)) is not None
                and (usd := number(amount)) is not None
                and usd >= 0
            )
        if isinstance(go.get("training"), bool):
            trains = "all" if go["training"] else "none"
        if isinstance(go.get("zdr"), bool):
            keeps = "none" if go["zdr"] else "all"
        if go.get("limited_regions") is True:
            regions = ("limited",)

    structures = capabilities.get("structured_output")
    batches = capabilities.get("batch")
    return Offer(
        connection=connection,
        id=item_id,
        name=name,
        kind=KINDS.get(raw_type.strip().lower(), "other"),
        read_at=read_at,
        maker=maker(entry.get("canonical_id"), entry.get("owned_by")),
        family=word(entry.get("family")),
        canonical_id=text(entry.get("canonical_id")),
        open_weights=flag(entry.get("open_weights")),
        stage=stage(entry.get("status")),
        released=day(entry.get("release_date")) or unix_day(entry.get("created")),
        knowledge_until=day(entry.get("knowledge")),
        reads=reads,
        writes=writes,
        limits=read_limits(mapping(entry.get("limit"))),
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
        not_understood=tuple(sorted(set(unknown_paths(entry, READ, IGNORED)) | problems)),
    )


def _read(data: Mapping[str, Any], read_at: datetime, connection: str) -> Reading:
    return read_envelope(data, lambda entry: _one(entry, connection, read_at), READ, IGNORED)


def read_go(data: Mapping[str, Any], read_at: datetime) -> Reading:
    return _read(data, read_at, GO_CONNECTION)


def read_zen(data: Mapping[str, Any], read_at: datetime) -> Reading:
    return _read(data, read_at, ZEN_CONNECTION)


read = read_zen
