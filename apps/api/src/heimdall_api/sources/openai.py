"""OpenAI's Models API reply: the current account can use these model ids."""

from collections.abc import Mapping
from datetime import datetime
from typing import Any

from ..offer import Door, Kind, Offer
from ._common import (
    Reading,
    Skip,
    day,
    model_id,
    read_envelope,
    reject_removed_kind,
    unix_day,
    unknown_paths,
    word,
)

CONNECTION = "openai"
URL = "https://api.openai.com/v1/models"
BASE_URL = "https://api.openai.com/v1"

IGNORED: dict[str, str] = {
    "object": "constant string 'model' or 'list'",
    "first_id": "pagination cursor",
    "last_id": "pagination cursor",
    "has_more": "pagination flag",
}

READ = frozenset({"id", "created", "owned_by", "shutdown_date"})

DOORS = (
    Door(format="chat_completions", base_url=BASE_URL),
    Door(format="responses", base_url=BASE_URL),
)
OWN_NAMES = frozenset({"system", "openai-internal"})
"""Other names it uses for itself in `owned_by`."""


def _kind(item_id: str) -> Kind:
    """The list carries no type; only unambiguous documented families are named, else other."""
    name = item_id.lower()
    if name.startswith(("dall-e", "gpt-image")):
        return "image"
    if name.startswith("sora"):
        return "video"
    if name.startswith(("tts", "gpt-4o-mini-tts")) or "-tts" in name:
        return "speech"
    if name.startswith(("whisper", "gpt-4o-transcribe", "gpt-4o-mini-transcribe")):
        return "transcription"
    if "realtime" in name:
        return "realtime"
    if name.startswith(("gpt", "o1", "o3", "o4", "chatgpt", "codex", "computer-use")):
        return "chat"
    return "other"


def _one(entry: Mapping[str, Any], read_at: datetime) -> Offer:
    item_id = model_id(entry)
    lowered = item_id.lower()
    if (
        lowered.startswith(("text-embedding", "text-similarity"))
        or "embedding" in lowered
        or "rerank" in lowered
    ):
        raise Skip(item_id, "embedding and reranking models are not supported")
    reject_removed_kind(item_id, entry.get("type"))
    owner = word(entry.get("owned_by"))
    return Offer(
        connection=CONNECTION,
        id=item_id,
        name=item_id,
        kind=_kind(item_id),
        read_at=read_at,
        maker="openai" if owner in OWN_NAMES else owner,
        released=unix_day(entry.get("created")),
        retires=day(entry.get("shutdown_date")),
        doors=DOORS,
        paid_by="use",
        not_understood=unknown_paths(entry, READ, IGNORED),
    )


def read_models(data: Mapping[str, Any], read_at: datetime) -> Reading:
    return read_envelope(data, lambda entry: _one(entry, read_at), READ, IGNORED)


read = read_models
