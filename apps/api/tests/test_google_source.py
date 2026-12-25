"""Google AI Studio (Gemini API) model list reader."""

import copy
import json
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from heimdall_api.offer import Abilities, Door, Offer
from heimdall_api.sources import google


def load(text: str) -> Any:
    return json.loads(text, parse_float=Decimal)


READ_AT = datetime(2026, 12, 25, 9, 30, tzinfo=UTC)

GOOGLE = load(
    r"""{
      "models": [
        {
          "name": "models/gemini-3.6-flash",
          "baseModelId": "gemini-3.6-flash",
          "version": "001",
          "displayName": "Gemini 3.6 Flash",
          "description": "Fast Gemini model balancing multimodal reasoning and cost",
          "inputTokenLimit": 1048576,
          "outputTokenLimit": 65536,
          "supportedGenerationMethods": ["generateContent", "countTokens"],
          "temperature": 1.0,
          "maxTemperature": 2.0,
          "topP": 0.95,
          "topK": 64,
          "thinking": true
        },
        {
          "name": "models/gemini-embedding-001",
          "baseModelId": "gemini-embedding-001",
          "version": "001",
          "displayName": "Gemini Embedding 001",
          "description": "High-dimensional vector representations for search and RAG",
          "inputTokenLimit": 2048,
          "outputTokenLimit": 1,
          "supportedGenerationMethods": ["embedContent", "batchEmbedContents"],
          "temperature": 0.0,
          "maxTemperature": 1.0,
          "topP": 0.95,
          "topK": 1,
          "thinking": false
        },
        {
          "name": "models/imagen-4.0-generate-001",
          "baseModelId": "imagen-4.0-generate-001",
          "version": "001",
          "displayName": "Imagen 4",
          "description": "Text-to-image generation model",
          "inputTokenLimit": 480,
          "outputTokenLimit": 0,
          "supportedGenerationMethods": ["predict"],
          "temperature": 1.0,
          "maxTemperature": 2.0,
          "topP": 0.95,
          "topK": 0,
          "thinking": false
        },
        {
          "name": "models/veo-3.1-generate-preview",
          "baseModelId": "veo-3.1-generate-preview",
          "version": "3.1",
          "displayName": "Veo 3.1",
          "description": "Video generation model with native audio",
          "inputTokenLimit": 480,
          "outputTokenLimit": 0,
          "supportedGenerationMethods": ["predictLongRunning"],
          "temperature": 1.0,
          "maxTemperature": 2.0,
          "topP": 0.95,
          "topK": 0,
          "thinking": false
        },
        {
          "name": "models/gemma-3-27b-it",
          "baseModelId": "gemma-3-27b-it",
          "version": "001",
          "displayName": "Gemma 3 27B",
          "description": "Open model",
          "inputTokenLimit": 131072,
          "outputTokenLimit": 8192,
          "supportedGenerationMethods": ["generateContent", "streamGenerateContent"],
          "temperature": 1.0,
          "maxTemperature": 2.0,
          "topP": 0.95,
          "topK": 64,
          "thinking": false
        },
        {
          "name": "models/custom-count-only",
          "inputTokenLimit": 1,
          "outputTokenLimit": 1,
          "supportedGenerationMethods": ["countTokens"]
        }
      ],
      "nextPageToken": "page-2"
    }"""
)


def _entry(methods: Any) -> dict[str, Any]:
    return {
        "name": "models/test-model",
        "displayName": "Test Model",
        "inputTokenLimit": 1024,
        "outputTokenLimit": 128,
        "supportedGenerationMethods": methods,
    }


def _by_id(data: dict[str, Any]) -> dict[str, Offer]:
    reading = google.read_models(data, READ_AT)
    return {offer.id: offer for offer in reading.offers}


def test_google_constants_and_reader_alias() -> None:
    assert google.CONNECTION == "google-ai-studio"
    assert google.LIST_URL == "https://generativelanguage.googleapis.com/v1beta/models"
    assert google.URL == google.LIST_URL
    assert google.BASE_URL == "https://generativelanguage.googleapis.com/v1beta/openai"
    assert google.read is google.read_models


def test_google_reads_the_documented_model_list() -> None:
    reading = google.read_models(GOOGLE, READ_AT)
    assert len(reading.offers) == 5
    assert reading.skipped == (
        ("gemini-embedding-001", "embedding and reranking models are not supported"),
    )
    assert all(offer.not_understood == () for offer in reading.offers)
    offers = {offer.id: offer for offer in reading.offers}

    chat = offers["gemini-3.6-flash"]
    assert chat.connection == "google-ai-studio"
    assert chat.name == "Gemini 3.6 Flash"
    assert chat.kind == "chat"
    assert chat.maker == "google"
    assert chat.read_at == READ_AT
    assert chat.limits.context == 1048576
    assert chat.limits.output == 65536
    assert chat.limits.input is None
    assert chat.doors == (Door(format="chat_completions", base_url=google.BASE_URL),)
    assert chat.paid_by == "use"
    assert chat.prices == ()
    assert chat.reads is None
    assert chat.writes is None
    assert chat.released is None
    assert chat.retires is None
    assert chat.can == Abilities()

    assert "gemini-embedding-001" not in offers

    image = offers["imagen-4.0-generate-001"]
    assert image.name == "Imagen 4"
    assert image.kind == "image"
    assert image.limits.context == 480
    assert image.limits.output is None

    video = offers["veo-3.1-generate-preview"]
    assert video.name == "Veo 3.1"
    assert video.kind == "video"
    assert video.limits.context == 480
    assert video.limits.output is None

    gemma = offers["gemma-3-27b-it"]
    assert gemma.name == "Gemma 3 27B"
    assert gemma.kind == "chat"
    assert gemma.limits.context == 131072
    assert gemma.limits.output == 8192

    custom = offers["custom-count-only"]
    assert custom.name == "custom-count-only"
    assert custom.kind == "other"
    assert custom.limits.context == 1
    assert custom.limits.output is None


def test_google_kind_follows_supported_generation_methods() -> None:
    cases: tuple[tuple[Any, str], ...] = (
        (["generateContent"], "chat"),
        (["streamGenerateContent", "countTokens"], "chat"),
        (["predict"], "image"),
        (["generateImage"], "image"),
        (["predictLongRunning"], "video"),
        (["generateVideo"], "video"),
        (["countTokens"], "other"),
        ([], "other"),
        (None, "other"),
        ("generateContent", "other"),
    )
    for methods, expected in cases:
        reading = google.read_models({"models": [_entry(methods)]}, READ_AT)
        assert reading.offers[0].kind == expected, methods
    for methods in (["embedContent"], ["batchEmbedContents"]):
        reading = google.read_models({"models": [_entry(methods)]}, READ_AT)
        assert reading.offers == ()
        assert reading.skipped == (
            ("test-model", "embedding and reranking models are not supported"),
        )


def test_google_reports_unknown_entry_and_envelope_fields() -> None:
    data = copy.deepcopy(GOOGLE)
    data["models"][0]["a_new_field"] = True
    offers = _by_id(data)
    assert offers["gemini-3.6-flash"].not_understood == ("a_new_field",)
    assert "gemini-embedding-001" not in offers

    data = copy.deepcopy(GOOGLE)
    data["a_new_envelope_field"] = True
    offers = _by_id(data)
    assert offers["gemini-3.6-flash"].not_understood == ("a_new_envelope_field",)
    assert offers["gemma-3-27b-it"].not_understood == ("a_new_envelope_field",)

    data = copy.deepcopy(GOOGLE)
    data["a_new_envelope_field"] = {"nested": 1}
    data["models"][0]["a_new_field"] = True
    offers = _by_id(data)
    assert offers["gemini-3.6-flash"].not_understood == (
        "a_new_envelope_field",
        "a_new_field",
    )
    assert offers["gemma-3-27b-it"].not_understood == ("a_new_envelope_field",)


def test_google_skips_bad_entries_and_keeps_the_others() -> None:
    good = copy.deepcopy(GOOGLE["models"][0])
    missing: dict[str, Any] = {"displayName": "No Name"}
    blank: dict[str, Any] = {"name": "   "}
    empty_id: dict[str, Any] = {"name": "models/"}
    non_string: dict[str, Any] = {"name": 7}
    data: dict[str, Any] = {"models": [missing, blank, "not-an-object", empty_id, non_string, good]}
    reading = google.read_models(data, READ_AT)
    assert reading.skipped == (
        ("<unknown>", "missing name"),
        ("<unknown>", "missing name"),
        ("<unknown>", "entry is not an object"),
        ("<unknown>", "missing id"),
        ("<unknown>", "missing name"),
    )
    assert [offer.id for offer in reading.offers] == ["gemini-3.6-flash"]


def test_google_rejects_envelope_that_is_not_a_model_list() -> None:
    cases: tuple[dict[str, Any], ...] = (
        {},
        {"models": {}},
        {"models": None},
        {"models": "not-a-list"},
        {"models": 7},
    )
    for bad in cases:
        reading = google.read_models(bad, READ_AT)
        assert reading.offers == ()
        assert reading.skipped == (("<unknown>", "models is not a list"),)
    empty = google.read_models({"models": []}, READ_AT)
    assert empty.offers == ()
    assert empty.skipped == ()


def test_google_placeholder_limits_stay_unknown() -> None:
    entry = copy.deepcopy(GOOGLE["models"][0])
    entry["inputTokenLimit"] = 0
    entry["outputTokenLimit"] = 1
    reading = google.read_models({"models": [entry]}, READ_AT)
    offer = reading.offers[0]
    assert offer.limits.context is None
    assert offer.limits.output is None

    entry["inputTokenLimit"] = 1
    entry["outputTokenLimit"] = 2
    reading = google.read_models({"models": [entry]}, READ_AT)
    offer = reading.offers[0]
    assert offer.limits.context == 1
    assert offer.limits.output == 2

    entry["inputTokenLimit"] = True
    entry["outputTokenLimit"] = "1000"
    reading = google.read_models({"models": [entry]}, READ_AT)
    offer = reading.offers[0]
    assert offer.limits.context is None
    assert offer.limits.output is None


def test_google_uses_id_when_display_name_is_missing_or_blank() -> None:
    entry: dict[str, Any] = {
        "name": "models/gemini-3.6-flash",
        "displayName": "   ",
        "inputTokenLimit": 1048576,
        "outputTokenLimit": 65536,
        "supportedGenerationMethods": ["generateContent"],
    }
    reading = google.read_models({"models": [entry]}, READ_AT)
    assert reading.offers[0].name == "gemini-3.6-flash"
    assert reading.offers[0].not_understood == ()

    del entry["displayName"]
    reading = google.read_models({"models": [entry]}, READ_AT)
    assert reading.offers[0].name == "gemini-3.6-flash"
