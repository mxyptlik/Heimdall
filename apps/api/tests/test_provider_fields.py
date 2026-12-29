"""Each connection gets only the fields it accepts, and the receipt names what was left out.

Found on a real run: Google answered 400 "Unknown name \"reasoning\"" to the effort Heimdall chose.
"""

import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from heimdall_api.adapters import ADAPTER_FACTORIES, route_for
from heimdall_api.formats.base import Format
from heimdall_api.formats.bridge import to_chat
from heimdall_api.formats.chat import Chat
from heimdall_api.formats.messages import Messages
from heimdall_api.formats.responses import Responses
from heimdall_api.offer import Abilities, Effort
from heimdall_api.provider_fields import ACCEPTS, OPENROUTER_ONLY, fit_provider

from .test_bridge_messages import CLIENTS, MODEL, chat_only, claude, whole
from .test_integration_e2e import database_url, running_app  # noqa: F401 - pytest fixture

__all__ = ["database_url"]
FORMATS: dict[str, Format] = {"chat": Chat(), "responses": Responses(), "messages": Messages()}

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
    assert fit_provider("openai", Chat(), sent) == ([], True)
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


FMT = {"chat": Chat(), "messages": Messages(), "responses": Responses()}
# Each way of saying how hard to think, by format.
SPELLINGS: dict[str, dict[str, Any]] = {
    "chat reasoning": {"reasoning": {"effort": "?"}},
    "chat reasoning_effort": {"reasoning_effort": "?"},
    "messages output_config": {"output_config": {"effort": "?"}},
    "responses reasoning": {"reasoning": {"effort": "?"}},
}
ALL = ("none", "minimal", "low", "medium", "high", "xhigh", "max")
OPENAI = frozenset(ALL)
GOOGLE = frozenset({"low", "medium", "high"})
CLAUDE = frozenset({"low", "medium", "high", "xhigh", "max"})
NOTHING: frozenset[str] = frozenset()
# The levels each connection takes, for every format it serves. None: whatever OpenRouter takes.
TAKES: dict[str | None, dict[str, frozenset[str] | None]] = {
    None: {"chat": None, "messages": None, "responses": None},
    "openrouter": {"chat": None, "messages": None, "responses": None},
    "vercel": {"chat": None, "responses": None},
    "openai": {"chat": OPENAI, "responses": OPENAI},
    "anthropic": {"messages": CLAUDE},
    "google-ai-studio": {"chat": GOOGLE},
    "opencode-go": {"chat": NOTHING, "messages": CLAUDE, "responses": OPENAI},
    "opencode-zen": {"chat": NOTHING, "messages": CLAUDE, "responses": OPENAI},
}


SERVED = [
    (provider, spelling)
    for provider, formats in TAKES.items()
    for spelling in SPELLINGS
    if spelling.split()[0] in formats
]


@pytest.mark.parametrize("effort", [*ALL, "silly", 7])
@pytest.mark.parametrize("provider, spelling", SERVED)
def test_each_connection_gets_only_the_effort_levels_it_takes(
    provider: str | None, spelling: str, effort: object
) -> None:
    fmt, field = spelling.split()
    takes = TAKES[provider][fmt]
    text = json.dumps(SPELLINGS[spelling]).replace('"?"', json.dumps(effort))
    sent = json.loads(text)
    left, effort_sent = fit_provider(provider, FMT[fmt], sent)
    if takes is None or effort in takes:
        assert effort_sent and not left
        assert str(effort) in json.dumps(sent)
    else:
        named = "output_config.effort" if field == "output_config" else field
        assert (left, effort_sent) == ([named], False)
        assert sent == {}


def test_both_chat_spellings_at_once_are_both_checked() -> None:
    sent: dict[str, Any] = {"reasoning": {"effort": "low"}, "reasoning_effort": "xhigh"}
    assert fit_provider("google-ai-studio", Chat(), sent) == (["reasoning_effort"], True)
    assert sent == {"reasoning_effort": "low"}


@pytest.mark.parametrize("provider", ["anthropic", "opencode-go", "opencode-zen"])
def test_messages_keeps_its_own_fields_and_loses_openrouters(provider: str) -> None:
    native = {
        "thinking": {"type": "enabled", "budget_tokens": 2000},
        "top_k": 5,
        "cache_control": HINT,
    }
    sent = {**native, "session_id": "s", "output_config": {"effort": "minimal", "format": {}}}
    assert fit_provider(provider, Messages(), sent) == (
        ["output_config.effort", "session_id"],
        True,
    )
    assert sent == {**native, "output_config": {"format": {}}}


def test_every_provider_connection_declares_what_it_accepts() -> None:
    assert {provider for provider, _ in ACCEPTS if provider} == set(ADAPTER_FACTORIES)


async def on_the_wire(provider: str, fmt: Format, sent: dict[str, Any]) -> set[str]:
    """The top-level fields the provider's own adapter really puts in the request."""
    seen: list[bytes] = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(request.content)
        return httpx.Response(200, json={})

    async with httpx.AsyncClient(transport=httpx.MockTransport(answer)) as client:
        route = route_for(provider, "key")
        adapter = ADAPTER_FACTORIES[provider](client, route, 5)
        await adapter.open(fmt, json.dumps(sent).encode(), stream=False)
    return set(json.loads(seen[0]))


def every_field(fmt: Format) -> dict[str, Any]:
    """Each field a caller may send, and each one Heimdall adds."""
    names = fmt.fields | OPENROUTER_ONLY | {"model", "stream", fmt.limit_field, "provider"}
    body: dict[str, Any] = dict.fromkeys(sorted(names | {"plugins"}), 1)
    body.update(reasoning={"effort": "low"}, messages=[], tools=[])
    return body


CONNECTIONS = sorted((provider, name) for provider, name in ACCEPTS if provider)


@pytest.mark.parametrize("provider, name", CONNECTIONS)
async def test_nothing_undeclared_is_sent(provider: str, name: str) -> None:
    sent = every_field(FORMATS[name])
    fit_provider(provider, FORMATS[name], sent)
    assert await on_the_wire(provider, FORMATS[name], sent) <= ACCEPTS[provider, name]


@pytest.mark.parametrize("provider", sorted({p for p, name in CONNECTIONS if name == "chat"}))
@pytest.mark.parametrize(
    "source, sample", [("messages", "claude-code-2.1.358"), ("responses", "codex-0.180.0-auto")]
)
async def test_nothing_undeclared_is_sent_translated(
    provider: str, source: str, sample: str
) -> None:
    body = json.loads((CLIENTS / f"{sample}.json").read_text())[-1]["body"]
    FORMATS[source].check(body)
    sent, _, _ = to_chat(source, body, provider)
    sent["reasoning"] = {"effort": "high"}  # what Heimdall adds when it chooses the effort
    fit_provider(provider, Chat(), sent)
    assert await on_the_wire(provider, Chat(), sent) <= ACCEPTS[provider, "chat"]


async def test_a_google_model_gets_no_field_google_refuses(
    database_url: str,  # noqa: F811
    tmp_path: Path,
) -> None:
    """The real 400, from end to end: the effort Heimdall chose went out as 'reasoning'."""
    async with running_app(database_url, tmp_path) as world:
        can = Abilities(tools=True, effort=Effort(levels=("low", "high")))
        offers = [chat_only("google-ai-studio").model_copy(update={"can": can})]
        await world.connect("google-ai-studio", "google-e2e-key-0001", offers=offers)
        world.upstream.respond = lambda _: whole({"content": "hello"}, "stop")
        await claude(world).messages.create(
            model=MODEL,
            max_tokens=50,
            output_config={"effort": "low"},
            messages=[{"role": "user", "content": "hi"}],
        )
        (sent,) = world.upstream.bodies
        assert set(sent) <= ACCEPTS["google-ai-studio", "chat"]
        assert sent["reasoning_effort"] == "low"


def test_google_chat_restores_only_missing_first_tool_signatures() -> None:
    # OpenCode returned a read call without Google's signature, causing HTTP 400.
    call = {"id": "a", "function": {"name": "read"}, "extra_content": {"other": True}}
    signed = {**call, "extra_content": {"google": {"thought_signature": "original"}}}
    turns = [
        {"role": "assistant", "tool_calls": [call, {"id": "b", "function": {"name": "edit"}}]},
        {"role": "assistant", "tool_calls": [signed]},
    ]
    sent: dict[str, Any] = {"messages": turns}
    assert fit_provider("google-ai-studio", Chat(), sent) == (["thought_signature"], True)
    first, second = sent["messages"][0]["tool_calls"]
    assert first["extra_content"] == {
        "other": True,
        "google": {"thought_signature": "skip_thought_signature_validator"},
    }
    assert "extra_content" not in second
    assert sent["messages"][1] == turns[1]
    assert call["extra_content"] == {"other": True}
    other: dict[str, Any] = {"messages": turns}
    assert fit_provider("openai", Chat(), other) == ([], True)
    assert other["messages"] == turns
