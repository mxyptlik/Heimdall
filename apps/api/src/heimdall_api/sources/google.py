"""Google AI Studio (Gemini API) model list: models available to the key."""

from collections.abc import Mapping
from datetime import datetime
from typing import Any

from ..offer import Door, Kind, Limits, Offer
from ._common import (
    Paging,
    Reading,
    Skip,
    add_not_understood,
    positive,
    read_entries,
    text,
    unknown_paths,
)

CONNECTION = "google-ai-studio"
LIST_URL = "https://generativelanguage.googleapis.com/v1beta/models"
BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai"
URL = LIST_URL

IGNORED: dict[str, str] = {
    "nextPageToken": "pagination cursor",
    "baseModelId": "base model id; the offer id is the resource name",
    "version": "version detail; not in Offer",
    "description": "description; not in Offer",
    "temperature": "sampling default; not in Offer",
    "maxTemperature": "sampling limit; not in Offer",
    "topP": "sampling default; not in Offer",
    "topK": "sampling default; not in Offer",
    "thinking": "reasoning flag; abilities stay unknown",
}

READ = frozenset(
    {
        "name",
        "displayName",
        "inputTokenLimit",
        "outputTokenLimit",
        "supportedGenerationMethods",
    }
)

_CHAT = frozenset({"generatecontent", "streamgeneratecontent"})
_EMBEDDING = frozenset({"embedcontent", "batchembedcontents"})
_IMAGE = frozenset({"predict", "generateimage"})
_VIDEO = frozenset({"predictlongrunning", "generatevideo"})

DOORS = (Door(format="chat_completions", base_url=BASE_URL),)


def _cursor(page: Mapping[str, Any]) -> str | None:
    token = page.get("nextPageToken")
    if token is None or token == "":
        return None
    if not isinstance(token, str):
        raise ValueError("the next page token is not text")
    return token


PAGING = Paging("models", ("pageSize", 1000), "pageToken", _cursor)


def _kind(raw: Any) -> Kind:
    if not isinstance(raw, list):
        return "other"
    methods = {item.strip().lower() for item in raw if isinstance(item, str)}
    if methods & _CHAT:
        return "chat"
    if methods & _IMAGE:
        return "image"
    if methods & _VIDEO:
        return "video"
    return "other"


def _identity(entry: Mapping[str, Any]) -> tuple[str, str]:
    raw = entry.get("name")
    if not isinstance(raw, str) or not raw.strip():
        raise Skip("<unknown>", "missing name")
    item_id = raw.strip().removeprefix("models/").strip()
    if not item_id:
        raise Skip("<unknown>", "missing id")
    return item_id, text(entry.get("displayName")) or item_id


def _one(entry: Mapping[str, Any], read_at: datetime) -> Offer:
    item_id, name = _identity(entry)
    methods = entry.get("supportedGenerationMethods")
    if (
        isinstance(methods, list)
        and {item.strip().lower() for item in methods if isinstance(item, str)} & _EMBEDDING
    ):
        raise Skip(item_id, "embedding and reranking models are not supported")
    return Offer(
        connection=CONNECTION,
        id=item_id,
        name=name,
        kind=_kind(methods),
        read_at=read_at,
        maker="google",
        limits=Limits(
            context=positive(entry.get("inputTokenLimit")),
            output=positive(entry.get("outputTokenLimit"), filler_one=True),
        ),
        doors=DOORS,
        paid_by="use",
        not_understood=unknown_paths(entry, READ, IGNORED),
    )


def read_models(data: Mapping[str, Any], read_at: datetime) -> Reading:
    entries = data.get("models")
    if not isinstance(entries, list):
        return Reading((), (("<unknown>", "models is not a list"),))
    envelope = {key: value for key, value in data.items() if key != "models"}
    envelope_unknown = unknown_paths(envelope, (), IGNORED)
    reading = read_entries(entries, lambda entry: _one(entry, read_at))
    if not envelope_unknown:
        return reading
    return Reading(
        tuple(add_not_understood(offer, envelope_unknown) for offer in reading.offers),
        reading.skipped,
    )


read = read_models
