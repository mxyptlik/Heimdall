"""Each connection gets only the fields it accepts, and the receipt names what was left out.

Found on a real run: Google answered 400 "Unknown name \"reasoning\"" to the effort Heimdall chose.
"""

import json
from typing import Any

import pytest

from heimdall_api.formats.chat import Chat
from heimdall_api.formats.responses import Responses
from heimdall_api.provider_fields import OPENROUTER_ONLY, fit_provider

HINT = {"type": "ephemeral"}


def body() -> dict[str, Any]:
    return {
        "model": "m",
        "messages": [
            {"role": "user", "content": [{"type": "text", "text": "hi", "cache_control": HINT}]}
        ],
        "tools": [{"type": "function", "function": {"name": "f"}, "cache_control": HINT}],
        "reasoning": {"effort": "low"},
        "top_k": 5,
        "min_p": 0.1,
        "repetition_penalty": 1.1,
        "session_id": "s",
        "cache_control": HINT,
    }


@pytest.mark.parametrize("provider", ["google-ai-studio", "openai"])
def test_google_and_openai_get_their_own_effort_and_no_openrouter_field(provider: str) -> None:
    sent = body()
    left, effort_sent = fit_provider(provider, Chat(), sent)
    assert effort_sent
    assert sent["reasoning_effort"] == "low"
    assert not OPENROUTER_ONLY & sent.keys()
    assert "cache_control" not in json.dumps(sent)
    assert set(left) == {"top_k", "min_p", "repetition_penalty", "session_id", "cache_control"}


@pytest.mark.parametrize("provider", ["opencode-go", "opencode-zen"])
def test_opencode_chat_gets_no_reasoning_object_and_it_is_named(provider: str) -> None:
    sent = body()
    left, effort_sent = fit_provider(provider, Chat(), sent)
    assert not effort_sent
    assert "reasoning" not in sent and "reasoning_effort" not in sent
    assert "reasoning" in left


@pytest.mark.parametrize("effort", ["none", "minimal", "max"])
def test_an_effort_google_may_refuse_is_left_out_and_named(effort: str) -> None:
    sent = {"reasoning": {"effort": effort}}
    assert fit_provider("google-ai-studio", Chat(), sent) == (["reasoning"], False)
    assert sent == {}


def test_a_thinking_budget_is_not_sent_as_an_object_elsewhere() -> None:
    sent: dict[str, Any] = {"reasoning": {"effort": "high", "max_tokens": 500}}
    assert fit_provider("google-ai-studio", Chat(), sent) == (["reasoning.max_tokens"], True)
    assert sent == {"reasoning_effort": "high"}


def test_a_callers_own_reasoning_effort_is_left_alone() -> None:
    sent = {"reasoning_effort": "low"}
    assert fit_provider("opencode-go", Chat(), sent) == ([], True)
    assert sent == {"reasoning_effort": "low"}


@pytest.mark.parametrize("provider", [None, "openrouter", "vercel"])
def test_providers_that_take_the_reasoning_object_keep_it(provider: str | None) -> None:
    sent = body()
    assert fit_provider(provider, Chat(), sent) == ([], True)
    assert sent == body()


@pytest.mark.parametrize("provider", ["openai", "opencode-go"])
def test_responses_keeps_its_own_reasoning(provider: str) -> None:
    sent: dict[str, Any] = {"reasoning": {"effort": "low", "summary": "auto"}}
    assert fit_provider(provider, Responses(), sent) == ([], True)
    assert sent == {"reasoning": {"effort": "low", "summary": "auto"}}
