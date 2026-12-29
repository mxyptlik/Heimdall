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

- Messages keeps its own shape; `output_config.effort` takes low to max.
  https://platform.claude.com/docs/en/build-with-claude/effort
- Google takes `reasoning_effort`; other levels than these are refused by some of its models.
  https://ai.google.dev/gemini-api/docs/openai
- OpenAI takes `reasoning_effort` in Chat, and its own `reasoning` in Responses.
- Vercel takes OpenRouter's `reasoning` object.
  https://vercel.com/docs/ai-gateway/sdks-and-apis/openai-chat-completions/reasoning
- OpenCode documents no effort setting for Chat, so none is sent. Its Messages and Responses
  addresses take those formats' own. https://opencode.ai/docs/go/
"""

from .formats.base import Format, Json
from .formats.bridge import MISSING_SIGNATURE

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

_TAKES_ALL = frozenset({None, "openrouter", "vercel"})
_OPENAI = frozenset({"none", "minimal", "low", "medium", "high", "xhigh", "max"})
_CLAUDE = frozenset({"low", "medium", "high", "xhigh", "max"})
_EFFORTS: dict[str, dict[str, frozenset[str]]] = {
    "chat": {"openai": _OPENAI, "google-ai-studio": frozenset({"low", "medium", "high"})},
    "messages": {"anthropic": _CLAUDE, "opencode-go": _CLAUDE, "opencode-zen": _CLAUDE},
    "responses": {"openai": _OPENAI, "opencode-go": _OPENAI, "opencode-zen": _OPENAI},
}
"""The levels each connection takes, by format. One that is not here takes none."""


def fit_provider(provider: str | None, fmt: Format, sent: Json) -> tuple[list[str], bool]:
    """Change `sent` for this provider.

    Returns the names of what was left out, and False if no effort setting is left because of it.
    """
    # A null optional field means it was not sent. Keep nested nulls, which can be data.
    for name in [name for name, value in sent.items() if value is None]:
        del sent[name]
    if provider in _TAKES_ALL:
        return [], True
    takes = _EFFORTS.get(fmt.name, {}).get(provider or "", frozenset())
    left: list[str] = []
    refused = False

    def taken(effort: object) -> bool:
        return isinstance(effort, str) and effort in takes

    if fmt.name == "messages":
        # Anthropic's own shape: `thinking` and the cache marks are part of it.
        config = sent.get("output_config")
        if isinstance(config, dict) and "effort" in config and not taken(config["effort"]):
            rest = {name: value for name, value in config.items() if name != "effort"}
            sent.pop("output_config")
            if rest:
                sent["output_config"] = rest
            left.append("output_config.effort")
            refused = True
        extensions = frozenset({"session_id"})
    else:
        if fmt.name == "chat":
            if "reasoning_effort" in sent and not taken(sent["reasoning_effort"]):
                del sent["reasoning_effort"]
                left.append("reasoning_effort")
                refused = True
            asked = sent.pop("reasoning", None)
            if asked is not None:
                if taken(asked.get("effort")):
                    sent.setdefault("reasoning_effort", asked["effort"])
                    left += [f"reasoning.{name}" for name in asked if name != "effort"]
                else:
                    left.append("reasoning")
                    refused = True
            if provider == "google-ai-studio" and _restore_signatures(sent):
                left.append("thought_signature")
            if _drop_cache_hints(sent):
                left.append("cache_control")
        elif (asked := sent.get("reasoning")) is not None:
            # Responses' own object has an effort and a summary; the rest is OpenRouter's.
            kept = {name: value for name, value in asked.items() if name in ("effort", "summary")}
            if "effort" in kept and not taken(kept["effort"]):
                del kept["effort"]
                refused = True
            left += [f"reasoning.{name}" for name in asked if name not in kept]
            if kept:
                sent["reasoning"] = kept
            else:
                del sent["reasoning"]
                left = [name for name in left if not name.startswith("reasoning.")]
                left.append("reasoning")
        extensions = OPENROUTER_ONLY - {"reasoning"}
    for name in sorted(extensions):
        if sent.pop(name, None) is not None and name not in left:
            left.append(name)
    config = sent.get("output_config")
    still = "reasoning_effort" in sent or isinstance(config, dict) and "effort" in config
    still = still or "thinking" in sent or "effort" in (sent.get("reasoning") or {})
    accepted = ACCEPTS.get((provider, fmt.name))
    if accepted is not None:
        for name in sorted(sent.keys() - accepted - ADAPTER_REMOVES):
            if sent.pop(name) is not None and name not in left:
                left.append(name)
    return left, still or not refused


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


def _restore_signatures(sent: Json) -> bool:
    """Chat clients can lose Google's signature too. Only the first parallel call needs it."""
    messages = list(sent.get("messages") or [])
    changed = False
    for index, message in enumerate(messages):
        calls = message.get("tool_calls")
        if message.get("role") != "assistant" or not calls:
            continue
        first = calls[0]
        extra = first.get("extra_content") or {}
        if not isinstance(extra, dict):
            continue
        google = extra.get("google") or {}
        if not isinstance(google, dict) or google.get("thought_signature"):
            continue
        extra = {**extra, "google": {**google, "thought_signature": MISSING_SIGNATURE}}
        calls = [{**first, "extra_content": extra}, *calls[1:]]
        messages[index] = {**message, "tool_calls": calls}
        changed = True
    if changed:
        sent["messages"] = messages
    return changed
