"""Serving a Messages or Responses request with a model that only speaks Chat.

Chat is the only bridge: a request is turned into Chat just before it is sent, and the Chat
reply is turned back. Money, limits and screening keep reading the Chat reply. A model that
speaks the caller's own format never comes here.

A hint that cannot be carried is left out and named. What would change the answer makes the
model unable to serve the request: see `blocker`.
"""

import json
import time
from collections.abc import Collection
from dataclasses import dataclass
from typing import Any

from ..errors import invalid
from ..sse import data_of
from .base import Outcome, clean_text, count
from .chat import Chat

Json = dict[str, Any]
# Google refuses its own tool calls sent back without the signature it made them with. A caller
# in another format cannot keep it, and this is the value Google documents for that case.
MISSING_SIGNATURE = "skip_thought_signature_validator"
_EFFORTS = ("none", "minimal", "low", "medium", "high", "xhigh", "max")


@dataclass(frozen=True)
class Bridge:
    """What turning one request into Chat changed, and what the reply needs to know."""

    source: str
    left_out: tuple[str, ...]
    custom: frozenset[str] = frozenset()
    """Tools that take plain text, carried as functions with one text field."""
    tools: tuple[Json, ...] = ()
    tool_choice: str | Json = "auto"
    parallel_tool_calls: bool = True


def blocker(source: str, body: Json) -> str | None:
    """Why a Chat model cannot serve this checked request, or None if it can."""
    if source == "responses":
        return _responses_blocker(body)
    for block in _every_block(body):
        kind = block.get("type")
        if kind == "search_result":
            return "it cannot take search results with citations"
        if kind == "document":
            if (block.get("source") or {}).get("type") == "url":
                return "it cannot open a document from a web address"
            if (block.get("citations") or {}).get("enabled"):
                return "it cannot cite the document"
    return None


def _every_block(body: Json) -> list[Json]:
    found: list[Json] = []
    for message in body.get("messages") or []:
        content = message.get("content")
        for block in content if isinstance(content, list) else []:
            found.append(block)
            if block.get("type") == "tool_result" and isinstance(block.get("content"), list):
                found += block["content"]
    return found


def fit_effort(wanted: str, known: Collection[str]) -> str | None:
    """The effort asked for, or else the highest the model has below it."""
    if wanted in known:
        return wanted
    if wanted not in _EFFORTS:
        return None
    below = [e for e in _EFFORTS[: _EFFORTS.index(wanted)] if e in known and e != "none"]
    return below[-1] if below else None


def to_chat(source: str, body: Json, provider: str | None) -> tuple[Json, Bridge, str | None]:
    """The Chat request, what was changed, and the effort the caller asked for."""
    make = _from_messages if source == "messages" else _from_responses
    return make(body, provider)


def _function(tool: Json, parameters: Any) -> Json:
    made = {"name": tool.get("name"), "parameters": parameters or {}}
    if tool.get("description"):
        made["description"] = tool["description"]
    if tool.get("strict"):
        made["strict"] = True
    return {"type": "function", "function": made}


def _from_messages(body: Json, provider: str | None) -> tuple[Json, Bridge, str | None]:
    left: set[str] = set()
    messages: list[Json] = []
    system = body.get("system")
    if system:
        messages.append({"role": "system", "content": _joined(system, left)})
    for message in body["messages"]:
        role, content = message["role"], message.get("content")
        _hints(message, left)
        if isinstance(content, str) or content is None:
            messages.append({"role": role, "content": content or ""})
        elif role == "assistant":
            messages += _assistant(content, provider, left)
        elif role == "system":
            messages.append({"role": "system", "content": _joined(content, left)})
        else:
            messages += _user(content, left)
    chat: Json = {"model": body["model"], "messages": messages}
    for name in ("temperature", "top_p", "top_k", "stream"):
        if body.get(name) is not None:
            chat[name] = body[name]
    if body.get("stop_sequences"):
        chat["stop"] = body["stop_sequences"]
        left.add("stop_sequence in the reply")
    tools = []
    for tool in body.get("tools") or []:
        _hints(tool, left)
        if tool.get("eager_input_streaming") is not None:
            left.add("tools.eager_input_streaming")
        tools.append(_function(tool, tool.get("input_schema")))
    if tools:
        chat["tools"] = tools
        choice = body.get("tool_choice") or {}
        kind = choice.get("type")
        if kind == "tool":
            chat["tool_choice"] = {"type": "function", "function": {"name": choice.get("name")}}
        elif kind in ("auto", "none", "any"):
            chat["tool_choice"] = "required" if kind == "any" else kind
        if choice.get("disable_parallel_tool_use"):
            chat["parallel_tool_calls"] = False
    config = body.get("output_config") or {}
    shape = config.get("format")
    if shape is not None:
        if not isinstance(shape, dict) or shape.get("type") != "json_schema":
            raise invalid("output_config.format must be a json_schema")
        made = {"name": "reply", "schema": shape.get("schema"), "strict": True}
        chat["response_format"] = {"type": "json_schema", "json_schema": made}
    effort = config.get("effort")
    thinking = body.get("thinking")
    if isinstance(thinking, dict):
        if thinking.get("type") == "disabled":
            effort = "none"
        if thinking.get("type") != "adaptive":
            left.add("thinking")
    for name in ("context_management", "metadata", "cache_control", "service_tier", "session_id"):
        if body.get(name) is not None:
            left.add(name)
    effort = effort if isinstance(effort, str) else None
    return chat, Bridge("messages", tuple(sorted(left))), effort


def _hints(block: Json, left: set[str]) -> None:
    if block.get("cache_control") is not None:
        left.add("cache_control")


def _joined(content: Any, left: set[str]) -> str:
    if isinstance(content, str):
        return content
    for block in content:
        _hints(block, left)
    return "\n\n".join(str(b.get("text") or "") for b in content if b.get("type") == "text")


def _part(block: Json) -> Json:
    """One block of content a Chat model can be shown."""
    kind, source = block.get("type"), block.get("source") or {}
    if kind == "text":
        return {"type": "text", "text": block.get("text") or ""}
    address = source.get("url")
    if source.get("type") == "base64":
        address = f"data:{source.get('media_type')};base64,{source.get('data')}"
    if kind == "image":
        return {"type": "image_url", "image_url": {"url": address}}
    if source.get("type") == "text":
        return {"type": "text", "text": str(source.get("data") or "")}
    name = block.get("title") or "document.pdf"
    return {"type": "file", "file": {"filename": name, "file_data": address}}


def _parts(block: Json) -> list[Json]:
    part = _part(block)
    if block.get("type") != "document":
        return [part]
    # Chat has no document context field. Keep it beside the document it explains.
    lines = [f"{field}: {block[field]}" for field in ("title", "context") if block.get(field)]
    if not lines:
        return [part]
    if part["type"] == "text":
        return [{"type": "text", "text": "\n".join([*lines, part["text"]])}]
    return [{"type": "text", "text": "\n".join(lines)}, part]


def _content(parts: list[Json]) -> Any:
    if len(parts) == 1 and parts[0]["type"] == "text":
        return parts[0]["text"]
    return parts


def _user(content: list[Json], left: set[str]) -> list[Json]:
    """Tool results come first, as their own messages. Chat takes only text in them, so a
    picture or file a tool returned follows in a message from the user."""
    results: list[Json] = []
    parts: list[Json] = []
    shown: list[Json] = []
    for block in content:
        _hints(block, left)
        if block.get("type") != "tool_result":
            parts.extend(_parts(block))
            continue
        given = block.get("content")
        texts = [given] if isinstance(given, str) else []
        for inner in given if isinstance(given, list) else []:
            _hints(inner, left)
            made = _parts(inner)
            if made[-1]["type"] == "text":
                texts.append(made[-1]["text"])
            else:
                label = f"Returned by tool call {block['tool_use_id']}:"
                shown += [{"type": "text", "text": label}, *made]
        text = "\n".join(texts)
        if block.get("is_error") is True:
            text = f"Error: {text}"
        results.append({"role": "tool", "tool_call_id": block["tool_use_id"], "content": text})
    said = shown + parts
    return results + ([{"role": "user", "content": _content(said)}] if said else [])


def _assistant(content: list[Json], provider: str | None, left: set[str]) -> list[Json]:
    texts: list[str] = []
    made: list[Json] = []
    for block in content:
        _hints(block, left)
        kind = block.get("type")
        if kind == "text":
            texts.append(block.get("text") or "")
        elif kind == "tool_use":
            arguments = json.dumps(block.get("input") or {}, ensure_ascii=False)
            made.append(_call(block["id"], block.get("name"), arguments))
        else:  # Another model's private reasoning.
            left.add(f"messages.{kind}")
    if not texts and not made:
        return []
    return [_turn("".join(texts), made, provider, left)]


def _call(call_id: str, name: Any, arguments: str) -> Json:
    return {"id": call_id, "type": "function", "function": {"name": name, "arguments": arguments}}


def _turn(text: str, made: list[Json], provider: str | None, left: set[str]) -> Json:
    turn: Json = {"role": "assistant", "content": text or None}
    if made:
        if provider == "google-ai-studio":
            made[0]["extra_content"] = {"google": {"thought_signature": MISSING_SIGNATURE}}
            left.add("thought_signature")
        turn["tool_calls"] = made
    return turn


# --- Responses ---------------------------------------------------------------------------

_CALLS = ("function_call", "custom_tool_call")
_RESULTS = ("function_call_output", "custom_tool_call_output")


def _items(body: Json) -> list[Json]:
    given = body.get("input")
    return [{"role": "user", "content": given}] if isinstance(given, str) else given or []


def _responses_blocker(body: Json) -> str | None:
    if body.get("top_logprobs"):
        return "it cannot return token probabilities"
    called: set[Any] = set()
    for item in _items(body):
        kind = item.get("type", "message")
        if kind in _CALLS:
            called.add(item.get("call_id"))
        elif kind in _RESULTS and item.get("call_id") not in called:
            return "a tool result came without its call: send the whole conversation"
        for content in (item.get("content"), item.get("output")):
            for block in content if isinstance(content, list) else []:
                if block.get("type") == "input_file" and block.get("file_url"):
                    return "it cannot open a file from a web address"
    return None


def _shown(block: Json) -> Json:
    kind = block.get("type")
    if kind == "input_image":
        image = {"url": block.get("image_url")}
        if block.get("detail"):
            image["detail"] = block["detail"]
        return {"type": "image_url", "image_url": image}
    if kind == "input_file":
        name = block.get("filename") or "document.pdf"
        return {"type": "file", "file": {"filename": name, "file_data": block.get("file_data")}}
    return {"type": "text", "text": block.get("text") or block.get("refusal") or ""}


def _history(items: list[Json], provider: str | None, left: set[str]) -> list[Json]:
    messages: list[Json] = []
    made: list[Json] = []
    said = ""
    shown: list[Json] = []

    def flush() -> None:
        nonlocal said
        if said or made:
            messages.append(_turn(said, list(made), provider, left))
            made.clear()
            said = ""

    def show() -> None:
        if shown:
            messages.append({"role": "user", "content": list(shown)})
            shown.clear()

    for item in items:
        kind = item.get("type", "message")
        if kind in _CALLS:
            show()
            arguments = item.get("arguments") or "{}"
            if kind == "custom_tool_call":
                arguments = json.dumps({"input": item.get("input") or ""}, ensure_ascii=False)
            made.append(_call(item["call_id"], item.get("name"), arguments))
        elif kind in _RESULTS:
            flush()
            given = item.get("output")
            texts = [given] if isinstance(given, str) else []
            for block in given if isinstance(given, list) else []:
                part = _shown(block)
                if part["type"] == "text":
                    texts.append(part["text"])
                else:
                    label = f"Returned by tool call {item['call_id']}:"
                    shown.extend([{"type": "text", "text": label}, part])
            joined = "\n".join(texts)
            messages.append({"role": "tool", "tool_call_id": item["call_id"], "content": joined})
        elif kind == "message":
            flush()
            show()
            role = item.get("role")
            content = item.get("content")
            parts = [_shown(b) for b in content] if isinstance(content, list) else []
            text: str | None = content if isinstance(content, str) else None
            if role == "assistant":
                said = text if text is not None else "".join(p.get("text", "") for p in parts)
            elif role in ("system", "developer"):
                if text is None:
                    text = "\n\n".join(p.get("text", "") for p in parts)
                messages.append({"role": "system", "content": text})
            else:
                messages.append(
                    {"role": "user", "content": text if text is not None else _content(parts)}
                )
        else:  # Another model's private reasoning.
            left.add(f"input.{kind}")
    flush()
    show()
    return messages


def _plain_text_tool(tool: Json, left: set[str]) -> Json:
    about = [str(tool.get("description") or ""), "Put the whole text in `input`."]
    shape = tool.get("format") or {}
    if shape.get("definition"):
        left.add("tools.format is described, not enforced")
        about.append(f"It must follow this {shape.get('syntax')} grammar:\n{shape['definition']}")
    parameters = {
        "type": "object",
        "properties": {"input": {"type": "string"}},
        "required": ["input"],
    }
    text = "\n".join(filter(None, about))
    return _function({"name": tool.get("name"), "description": text}, parameters)


def _from_responses(body: Json, provider: str | None) -> tuple[Json, Bridge, str | None]:
    left: set[str] = set()
    messages: list[Json] = []
    if body.get("instructions"):
        messages.append({"role": "system", "content": body["instructions"]})
    messages += _history(_items(body), provider, left)
    chat: Json = {"model": body["model"], "messages": messages}
    same = ("temperature", "top_p", "top_k", "frequency_penalty", "presence_penalty", "stream")
    for name in same:
        if body.get(name) is not None:
            chat[name] = body[name]
    tools: list[Json] = []
    custom: set[str] = set()
    for tool in body.get("tools") or []:
        if tool.get("type") == "custom":
            custom.add(str(tool.get("name")))
            tools.append(_plain_text_tool(tool, left))
        else:
            tools.append(_function(tool, tool.get("parameters")))
    if tools:
        choice = body.get("tool_choice")
        if isinstance(choice, dict) and choice.get("type") == "allowed_tools":
            names = {t.get("name") for t in choice.get("tools") or []}
            tools = [t for t in tools if t["function"]["name"] in names]
            choice = choice.get("mode")
        if isinstance(choice, dict):
            choice = {"type": "function", "function": {"name": choice.get("name")}}
        chat["tools"] = tools
        if choice is not None:
            chat["tool_choice"] = choice
        if body.get("parallel_tool_calls") is False:
            chat["parallel_tool_calls"] = False
    text = body.get("text") or {}
    shape = text.get("format") or {}
    if shape.get("type") == "json_schema":
        made = {k: shape[k] for k in ("name", "schema", "strict", "description") if k in shape}
        chat["response_format"] = {"type": "json_schema", "json_schema": made}
    elif shape.get("type") == "json_object":
        chat["response_format"] = {"type": "json_object"}
    if text.get("verbosity") is not None:
        left.add("text.verbosity")
    asked = body.get("reasoning") or {}
    effort = "none" if asked.get("enabled") is False else asked.get("effort")
    for name in ("summary", "max_tokens"):
        if asked.get(name) is not None:
            left.add(f"reasoning.{name}")
    if body.get("truncation") == "auto":
        left.add("truncation")
    hints = "include metadata prompt_cache_key safety_identifier user session_id cache_control"
    for name in (*hints.split(), "service_tier"):
        if body.get(name):
            left.add(name)
    effort = effort if isinstance(effort, str) else None
    bridge = Bridge(
        "responses",
        tuple(sorted(left)),
        frozenset(custom),
        tools=tuple(body.get("tools") or ()),
        tool_choice=body.get("tool_choice") or "auto",
        parallel_tool_calls=body.get("parallel_tool_calls") is not False,
    )
    return chat, bridge, effort


# --- Replies -----------------------------------------------------------------------------


def _tokens(reply: Json, usage: Any) -> tuple[int, int, int, int]:
    """Use the receipt's token accounting, including thinking billed only in the total."""
    outcome = Outcome(
        served_model=clean_text(reply.get("model")), usage=usage if isinstance(usage, dict) else {}
    )
    given, made, read, written = Chat().token_usage(outcome) or (0, 0, 0, 0)
    return given or 0, made or 0, read or 0, written or 0


def _messages_usage(reply: Json, usage: Any) -> Json:
    given, made, read, written = _tokens(reply, usage)
    return {
        "input_tokens": max(given - read - written, 0),
        "output_tokens": made,
        "cache_read_input_tokens": read,
        "cache_creation_input_tokens": written,
    }


def _stop(finish: Any, called: bool, refused: bool) -> str:
    if refused or finish == "content_filter":
        return "refusal"
    if finish == "length":
        return "max_tokens"
    return "tool_use" if called or finish == "tool_calls" else "end_turn"


def _arguments(name: Any, text: Any) -> Json:
    if not isinstance(name, str) or not name or not isinstance(text, str):
        raise ValueError("invalid tool call")
    found = json.loads(text or "{}")
    if not isinstance(found, dict):
        raise ValueError("tool arguments must be an object")
    return found


def _tool_use(reply: Json, n: int, call_id: Any, name: Any, given: Json) -> Json:
    call_id = call_id or f"call_{reply.get('id')}_{n}"
    return {"type": "tool_use", "id": call_id, "name": name, "input": given}


def _message(reply: Json, content: list[Json], stop: str | None) -> Json:
    return {
        "id": f"msg_{reply.get('id')}",
        "type": "message",
        "role": "assistant",
        "model": reply.get("model"),
        "content": content,
        "stop_reason": stop,
        "stop_sequence": None,
        "usage": _messages_usage(reply, reply.get("usage")),
    }


def whole(bridge: Bridge, content: bytes) -> bytes:
    """Malformed upstream data must reach the same settlement path as invalid JSON."""
    try:
        return _whole(bridge, json.loads(content))
    except (AttributeError, TypeError, LookupError) as exc:
        raise ValueError("invalid Chat reply") from exc


def _whole(bridge: Bridge, reply: Json) -> bytes:
    """The caller's format of a Chat reply that has been found to be a normal one."""
    choice = reply["choices"][0]
    said = choice.get("message") or {}
    made = said.get("tool_calls") or []
    blocks: list[Json] = []
    text = said.get("content") or said.get("refusal")
    if (text and not isinstance(text, str)) or not isinstance(made, list):
        raise ValueError("invalid Chat message")
    if not text and not made and choice.get("finish_reason") not in ("length", "content_filter"):
        raise ValueError("empty Chat message")
    if bridge.source == "responses":
        return _whole_response(bridge, reply)
    if text:
        blocks.append({"type": "text", "text": text})
    for n, call in enumerate(made):
        asked = call.get("function") or {}
        given = _arguments(asked.get("name"), asked.get("arguments", ""))
        blocks.append(_tool_use(reply, n, call.get("id"), asked.get("name"), given))
    stop = _stop(choice.get("finish_reason"), bool(made), bool(said.get("refusal")))
    return json.dumps(_message(reply, blocks, stop)).encode()


def _response_usage(reply: Json, usage: Any) -> Json:
    given, made, cached, _ = _tokens(reply, usage)
    details = usage.get("completion_tokens_details") if isinstance(usage, dict) else None
    thought = count(details.get("reasoning_tokens")) if isinstance(details, dict) else None
    return {
        "input_tokens": given,
        "input_tokens_details": {"cached_tokens": cached},
        "output_tokens": made,
        "output_tokens_details": {"reasoning_tokens": thought or 0},
        "total_tokens": given + made,
    }


def _response(
    bridge: Bridge, reply: Json, output: list[Json], finish: Any, usage: Any, status: str = ""
) -> Json:
    why = {"length": "max_output_tokens", "content_filter": "content_filter"}.get(finish)
    return {
        "id": f"resp_{reply.get('id')}",
        "object": "response",
        "created_at": reply.get("created") or int(time.time()),
        "status": status or ("incomplete" if why else "completed"),
        "model": reply.get("model"),
        "output": output,
        "error": None,
        "incomplete_details": {"reason": why} if why else None,
        "parallel_tool_calls": bridge.parallel_tool_calls,
        "tool_choice": bridge.tool_choice,
        "tools": list(bridge.tools),
        "usage": None if status else _response_usage(reply, usage),
    }


def _text_part(text: str, refused: bool) -> Json:
    if refused:
        return {"type": "refusal", "refusal": text}
    return {"type": "output_text", "text": text, "annotations": []}


def _said_item(reply: Json, content: list[Json], status: str = "completed") -> Json:
    name = f"msg_{reply.get('id')}"
    return {
        "type": "message",
        "id": name,
        "role": "assistant",
        "status": status,
        "content": content,
    }


def _call_item(bridge: Bridge, reply: Json, n: int, call_id: Any, name: Any, text: str) -> Json:
    call_id = call_id or f"call_{reply.get('id')}_{n}"
    item = {"call_id": call_id, "name": name, "status": "completed"}
    given = _arguments(name, text)
    if name in bridge.custom:
        plain = given.get("input")
        if not isinstance(plain, str):
            raise ValueError("invalid custom tool input")
        return {"type": "custom_tool_call", "id": f"ctc_{call_id}", **item, "input": str(plain)}
    return {"type": "function_call", "id": f"fc_{call_id}", **item, "arguments": text or "{}"}


def _whole_response(bridge: Bridge, reply: Json) -> bytes:
    choice = reply["choices"][0]
    said = choice.get("message") or {}
    output: list[Json] = []
    if text := said.get("content") or said.get("refusal"):
        output.append(_said_item(reply, [_text_part(text, not said.get("content"))]))
    for n, call in enumerate(said.get("tool_calls") or []):
        asked = call.get("function") or {}
        arguments = asked.get("arguments", "")
        output.append(_call_item(bridge, reply, n, call.get("id"), asked.get("name"), arguments))
    finish = choice.get("finish_reason")
    return json.dumps(_response(bridge, reply, output, finish, reply.get("usage"))).encode()


def _event(kind: str, **fields: Any) -> bytes:
    body = json.dumps({"type": kind, **fields}, separators=(",", ":"))
    return f"event: {kind}\ndata: {body}\n\n".encode()


def events(bridge: Bridge) -> "Events":
    return _MessageEvents(bridge) if bridge.source == "messages" else _ResponseEvents(bridge)


class Events:
    """Turns the screened events of one Chat stream into the caller's events.

    Text is passed on as it arrives. Tool calls can arrive interleaved, so each is sent whole
    once the answer has ended.
    """

    _ping: bytes

    def __init__(self, bridge: Bridge) -> None:
        self._bridge = bridge
        self._started = False
        self._text_open = False
        self._blocks = 0
        self._calls: list[Json] = []
        self._by_index: dict[Any, Json] = {}
        self._by_id: dict[str, Json] = {}
        self._finish: Any = None
        self._refused = False
        self._usage: Any = None
        self._reply: Json = {}

    def feed(self, event: bytes) -> list[bytes]:
        data = data_of(event)
        if data is None:
            return [event]  # A comment that keeps the connection alive.
        if data == b"[DONE]":
            if (
                not self._text_open
                and not self._calls
                and self._finish not in ("length", "content_filter")
            ):
                raise ValueError("empty Chat stream")
            return self._end()
        chunk = json.loads(data)
        self._reply.setdefault("id", chunk.get("id"))
        self._reply["model"] = clean_text(chunk.get("model")) or self._reply.get("model")
        self._usage = chunk.get("usage") or self._usage
        out = self._begin()
        for choice in chunk.get("choices") or []:
            delta = choice.get("delta") or {}
            self._finish = choice.get("finish_reason") or self._finish
            self._refused |= bool(delta.get("refusal"))
            if text := delta.get("content") or delta.get("refusal"):
                if not isinstance(text, str):
                    raise ValueError("invalid text delta")
                out += self._text(text)
            for part in delta.get("tool_calls") or []:
                self._gather(part)
                out.append(self._ping)
        return out

    def _gather(self, part: Json) -> None:
        asked = part.get("function") or {}
        index, call_id = part.get("index"), part.get("id")
        call = self._by_index.get(index)
        if call is None and call_id:
            call = self._by_id.get(call_id)
        if index is None and not call_id and self._calls:
            call = self._calls[-1]
        if call is None:
            call = {"id": None, "name": "", "arguments": ""}
            self._calls.append(call)
        if index is not None:
            self._by_index[index] = call
        if call_id:
            self._by_id[call_id] = call
        call["id"] = call["id"] or call_id
        call["name"] = call["name"] or asked.get("name") or ""
        call["arguments"] += asked.get("arguments") or ""

    def _begin(self) -> list[bytes]:
        raise NotImplementedError

    def _text(self, text: str) -> list[bytes]:
        raise NotImplementedError

    def _end(self) -> list[bytes]:
        raise NotImplementedError


class _MessageEvents(Events):
    _ping = _event("ping")

    def _begin(self) -> list[bytes]:
        if self._started:
            return []
        self._started = True
        return [_event("message_start", message=_message(self._reply, [], None))]

    def _text(self, text: str) -> list[bytes]:
        out = []
        if not self._text_open:
            self._text_open = True
            block = {"type": "text", "text": ""}
            out.append(_event("content_block_start", index=self._blocks, content_block=block))
        delta = {"type": "text_delta", "text": text}
        return [*out, _event("content_block_delta", index=self._blocks, delta=delta)]

    def _end(self) -> list[bytes]:
        out = self._begin()
        if self._text_open:
            out.append(_event("content_block_stop", index=self._blocks))
            self._blocks += 1
        for n, call in enumerate(self._calls):
            _arguments(call["name"], call["arguments"])
            at = self._blocks + n
            block = _tool_use(self._reply, n, call["id"], call["name"], {})
            delta = {"type": "input_json_delta", "partial_json": call["arguments"] or "{}"}
            out += [
                _event("content_block_start", index=at, content_block=block),
                _event("content_block_delta", index=at, delta=delta),
                _event("content_block_stop", index=at),
            ]
        stop = _stop(self._finish, bool(self._calls), self._refused)
        ended = {"stop_reason": stop, "stop_sequence": None}
        out.append(
            _event("message_delta", delta=ended, usage=_messages_usage(self._reply, self._usage))
        )
        out.append(_event("message_stop"))
        return out


class _ResponseEvents(Events):
    _ping = b": keep-alive\n\n"

    def __init__(self, bridge: Bridge) -> None:
        super().__init__(bridge)
        self._sent = 0
        self._said: list[str] = []

    def _send(self, kind: str, **fields: Any) -> bytes:
        self._sent += 1
        return _event(kind, sequence_number=self._sent - 1, **fields)

    def _begin(self) -> list[bytes]:
        if self._started:
            return []
        self._started = True
        reply = _response(self._bridge, self._reply, [], None, None, "in_progress")
        return [
            self._send("response.created", response=reply),
            self._send("response.in_progress", response=reply),
        ]

    def _at(self) -> Json:
        return {"item_id": f"msg_{self._reply.get('id')}", "output_index": 0, "content_index": 0}

    def _text(self, text: str) -> list[bytes]:
        out = []
        if not self._text_open:
            self._text_open = True
            item = _said_item(self._reply, [], "in_progress")
            out = [
                self._send("response.output_item.added", output_index=0, item=item),
                self._send(
                    "response.content_part.added",
                    **self._at(),
                    part=_text_part("", self._refused),
                ),
            ]
        self._said.append(text)
        kind = "response.refusal.delta" if self._refused else "response.output_text.delta"
        extra: Json = {} if self._refused else {"logprobs": []}
        return [*out, self._send(kind, **self._at(), delta=text, **extra)]

    def _end(self) -> list[bytes]:
        out = self._begin()
        output: list[Json] = []
        if self._text_open:
            text = "".join(self._said)
            part = _text_part(text, self._refused)
            item = _said_item(self._reply, [part])
            if self._refused:
                done = self._send("response.refusal.done", **self._at(), refusal=text)
            else:
                done = self._send("response.output_text.done", **self._at(), text=text, logprobs=[])
            out += [
                done,
                self._send("response.content_part.done", **self._at(), part=part),
                self._send("response.output_item.done", output_index=0, item=item),
            ]
            output.append(item)
        for n, call in enumerate(self._calls):
            item = _call_item(
                self._bridge,
                self._reply,
                n,
                call["id"],
                call["name"],
                call["arguments"],
            )
            custom = item["type"] == "custom_tool_call"
            field = "input" if custom else "arguments"
            kind = (
                "response.custom_tool_call_input" if custom else "response.function_call_arguments"
            )
            at = {"item_id": item["id"], "output_index": len(output)}
            empty = {**item, field: "", "status": "in_progress"}
            out.append(
                self._send("response.output_item.added", output_index=len(output), item=empty)
            )
            out.append(self._send(f"{kind}.delta", **at, delta=item[field]))
            extra = {} if custom else {"name": item["name"]}
            out.append(self._send(f"{kind}.done", **at, **{field: item[field]}, **extra))
            out.append(self._send("response.output_item.done", output_index=len(output), item=item))
            output.append(item)
        reply = _response(self._bridge, self._reply, output, self._finish, self._usage)
        out.append(self._send(f"response.{reply['status']}", response=reply))
        return out
