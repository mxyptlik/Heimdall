"""Anthropic's Models API reply, whose shape is in docs/model-schema.md's companion notes."""

from collections.abc import Mapping
from datetime import datetime
from typing import Any

from ..offer import Abilities, Door, Effort, Limits, Media, Offer
from ._common import (
    Reading,
    Skip,
    Stage,
    day,
    positive,
    read_entries,
    unread_fields,
    word,
)

CONNECTION = "anthropic"
URL = "https://api.anthropic.com/v1/models"
BASE_URL = "https://api.anthropic.com"

_LEVELS = ("low", "medium", "high", "xhigh", "max")

IGNORED: dict[str, str] = {
    "first_id": "pagination cursor",
    "last_id": "pagination cursor",
    "has_more": "pagination flag",
    "type": "constant string 'model'",
    "capabilities.async_tools": "async tools; not in Offer",
    "capabilities.citations": "citations; not in Offer",
    "capabilities.code_execution": "code execution; not in Offer",
    "capabilities.context_management": "context management; not in Offer",
    "capabilities.server_tools.supported": "aggregate flag; web_search is kept",
    "capabilities.server_tools.code_execution": "code execution; not in Offer",
    "capabilities.thinking.types.adaptive": "thinking type detail; support is kept",
    "capabilities.thinking.types.between_tools": "thinking type detail; support is kept",
    "capabilities.thinking.types.enabled": "thinking type detail; support is kept",
}

_ENTRY_READ = {
    "id",
    "display_name",
    "created_at",
    "deprecated_at",
    "lifecycle",
    "line",
    "max_input_tokens",
    "max_tokens",
    "retires_at",
    "capabilities.batch.supported",
    "capabilities.effort.supported",
    "capabilities.image_input.supported",
    "capabilities.pdf_input.supported",
    "capabilities.structured_outputs.supported",
    "capabilities.server_tools.web_search.supported",
    "capabilities.thinking.supported",
    "capabilities.thinking.types.disabled.supported",
    *{f"capabilities.effort.{level}.supported" for level in _LEVELS},
}
READ = frozenset(_ENTRY_READ)


def _supported(node: Any, *keys: str) -> bool | None:
    current: Any = node
    for key in keys:
        if not isinstance(current, Mapping):
            return None
        current = current.get(key)
    return current if isinstance(current, bool) else None


_STAGES: dict[str, Stage] = {
    "active": "active",
    "deprecated": "deprecated",
    "retired": "retired",
}


def _stage(entry: Mapping[str, Any]) -> Stage | None:
    lifecycle = entry.get("lifecycle")
    if isinstance(lifecycle, str):
        found = _STAGES.get(lifecycle.strip().lower())
        if found is not None:
            return found
    if day(entry.get("deprecated_at")) is not None:
        return "deprecated"
    return None


def _one(entry: Mapping[str, Any], read_at: datetime) -> Offer:
    raw_id = entry.get("id")
    if not isinstance(raw_id, str) or not raw_id.strip():
        raise Skip("<unknown>", "missing id")
    model_id = raw_id.strip()
    raw_name = entry.get("display_name")
    if not isinstance(raw_name, str) or not raw_name.strip():
        raise Skip(model_id, "missing display_name")
    raw_caps = entry.get("capabilities")
    capabilities = raw_caps if isinstance(raw_caps, Mapping) else None
    reads: frozenset[Media] | None = None
    structured: bool | None = None
    reasoning: bool | None = None
    web_search: bool | None = None
    batch: bool | None = None
    effort: Effort | None = None
    if capabilities is not None:
        kinds: set[Media] = {"text"}
        if _supported(capabilities, "image_input", "supported") is True:
            kinds.add("image")
        if _supported(capabilities, "pdf_input", "supported") is True:
            kinds.add("file")
        reads = frozenset(kinds)
        structured = _supported(capabilities, "structured_outputs", "supported")
        reasoning = _supported(capabilities, "thinking", "supported")
        web_search = _supported(capabilities, "server_tools", "web_search", "supported")
        batch = _supported(capabilities, "batch", "supported")
        levels = tuple(
            level
            for level in _LEVELS
            if _supported(capabilities, "effort", level, "supported") is True
        )
        can_turn_off = _supported(capabilities, "thinking", "types", "disabled", "supported")
        if reasoning is not None or levels or _supported(capabilities, "effort", "supported"):
            effort = Effort(levels=levels, can_turn_off=can_turn_off)
    return Offer(
        connection=CONNECTION,
        id=model_id,
        name=raw_name.strip(),
        kind="chat",
        read_at=read_at,
        maker="anthropic",
        family=word(entry.get("line")),
        stage=_stage(entry),
        released=day(entry.get("created_at")),
        retires=day(entry.get("retires_at")),
        reads=reads,
        writes=frozenset({"text"}),
        limits=Limits(
            input=positive(entry.get("max_input_tokens")),
            output=positive(entry.get("max_tokens"), filler_one=True),
        ),
        can=Abilities(
            structured_output=structured,
            reasoning=reasoning,
            effort=effort,
            batch=batch,
            web_search=web_search,
        ),
        doors=(Door(format="messages", base_url=BASE_URL),),
        paid_by="use",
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
