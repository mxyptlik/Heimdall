"""What each connection is sent: its own name for the effort, and no field only OpenRouter knows.

Requests are written the way OpenRouter reads them. Whatever a provider would not accept is left
out here and named, so that the receipt says so.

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
"""Besides `provider` and `plugins`, which every other adapter already takes out."""
_TAKES_ALL = frozenset({None, "openrouter", "vercel"})
_CHAT_EFFORTS = {
    "google-ai-studio": frozenset({"low", "medium", "high"}),
    "openai": frozenset({"none", "minimal", "low", "medium", "high", "xhigh", "max"}),
}


def fit_provider(provider: str | None, fmt: Format, sent: Json) -> tuple[list[str], bool]:
    """Change `sent` for this provider.

    Returns the names of what was left out, and False if the effort was among it.
    """
    # Messages is Anthropic's own shape, which its adapters pass on as it is.
    if provider in _TAKES_ALL or fmt.name == "messages":
        return [], True
    left: list[str] = []
    kept_effort = True
    if fmt.name == "chat":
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
    for name in sorted(OPENROUTER_ONLY - {"reasoning"}):
        if sent.pop(name, None) is not None and name not in left:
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
