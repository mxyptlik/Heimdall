"""What each connection is sent: its own name for the effort, and no field only OpenRouter knows.

Requests are written the way OpenRouter reads them. Whatever a provider would not accept is left
out here and named, so that the receipt says so.

`ACCEPTS` is every top-level field a provider may be sent, per format. Nothing else leaves: a new
field has to be added here, for each provider that takes it, or it is dropped and named.
OpenRouter and Vercel are gateways and take everything Heimdall sends. No provider publishes the
whole list for its Chat-compatible address, so for those the standard OpenAI fields that were
already passed on are kept, and only what the provider or its format is known not to have is left
out. https://platform.openai.com/docs/api-reference
https://platform.claude.com/docs/en/api/messages

- Google takes `reasoning_effort`; other levels than these are refused by some of its models.
  https://ai.google.dev/gemini-api/docs/openai
- OpenAI takes `reasoning_effort` in Chat, and its own `reasoning` in Responses.
- Vercel takes OpenRouter's `reasoning` object.
  https://vercel.com/docs/ai-gateway/sdks-and-apis/openai-chat-completions/reasoning
- OpenCode documents no effort setting for Chat, so none is sent. https://opencode.ai/docs/go/
"""

from .formats.base import Format, Json

OPENROUTER_ONLY = frozenset(
    {"reasoning", "top_k", "min_p", "repetition_penalty", "session_id", "cache_control"}
)
ADAPTER_REMOVES = frozenset({"provider", "plugins"})
"""Every adapter but OpenRouter's takes these out as it sends."""

_CHAT = frozenset(
    "model messages max_tokens max_completion_tokens stream stream_options temperature top_p stop"
    " seed frequency_penalty presence_penalty logit_bias logprobs top_logprobs response_format"
    " tools tool_choice parallel_tool_calls reasoning_effort service_tier user metadata"
    " prompt_cache_key verbosity".split()
)
_RESPONSES = frozenset(
    "model input instructions max_output_tokens stream temperature top_p top_logprobs tools"
    " tool_choice parallel_tool_calls reasoning text include truncation metadata prompt_cache_key"
    " safety_identifier service_tier user".split()
)
_MESSAGES = frozenset(
    "model messages system max_tokens stream temperature top_p top_k stop_sequences tools"
    " tool_choice thinking output_config context_management metadata cache_control"
    " service_tier".split()
)
_GATEWAY = (
    _CHAT
    | _RESPONSES
    | _MESSAGES
    | OPENROUTER_ONLY
    | ADAPTER_REMOVES
    | {"frequency_penalty", "presence_penalty"}
)
_OPENCODE = {
    "chat": _CHAT,
    # Passed on to OpenCode until now, and it documents neither way.
    "responses": _RESPONSES | {"frequency_penalty", "presence_penalty"},
    "messages": _MESSAGES | {"session_id"},
}
ACCEPTS: dict[tuple[str | None, str], frozenset[str]] = {
    **{(p, f): _GATEWAY for p in (None, "openrouter") for f in ("chat", "responses", "messages")},
    **{("vercel", f): _GATEWAY for f in ("chat", "responses")},
    ("google-ai-studio", "chat"): _CHAT,
    ("openai", "chat"): _CHAT,
    ("openai", "responses"): _RESPONSES,
    ("anthropic", "messages"): _MESSAGES,
    **{(p, f): v for p in ("opencode-go", "opencode-zen") for f, v in _OPENCODE.items()},
}

_TAKES_REASONING = frozenset({None, "openrouter", "vercel"})
_CHAT_EFFORTS = {
    "google-ai-studio": frozenset({"low", "medium", "high"}),
    "openai": frozenset({"none", "minimal", "low", "medium", "high", "xhigh", "max"}),
}


def fit_provider(provider: str | None, fmt: Format, sent: Json) -> tuple[list[str], bool]:
    """Change `sent` for this provider.

    Returns the names of what was left out, and False if the effort was among it.
    """
    left: list[str] = []
    kept_effort = True
    if fmt.name == "chat" and provider not in _TAKES_REASONING:
        asked = sent.pop("reasoning", None)
        if asked is not None:
            effort = asked.get("effort")
            if effort in _CHAT_EFFORTS.get(provider or "", ()):
                sent.setdefault("reasoning_effort", effort)
                left += [f"reasoning.{name}" for name in asked if name != "effort"]
            else:
                left.append("reasoning")
                kept_effort = False
        if _drop_cache_hints(sent):
            left.append("cache_control")
    accepted = ACCEPTS.get((provider, fmt.name))
    if accepted is not None:
        for name in sorted(sent.keys() - accepted - ADAPTER_REMOVES):
            if sent.pop(name) is not None and name not in left:
                left.append(name)
    return left, kept_effort


def _drop_cache_hints(sent: Json) -> bool:
    """Take the cache marks off messages, their parts and tools. Copies, as the caller's stay."""
    found = False

    def without(item: Json) -> Json:
        nonlocal found
        if "cache_control" not in item:
            return item
        found = True
        return {name: value for name, value in item.items() if name != "cache_control"}

    if isinstance(sent.get("messages"), list):
        messages = []
        for message in sent["messages"]:
            message = without(message)
            if isinstance(message.get("content"), list):
                message = {**message, "content": [without(part) for part in message["content"]]}
            messages.append(message)
        sent["messages"] = messages
    if sent.get("tools"):
        sent["tools"] = [without(tool) for tool in sent["tools"]]
    return found
