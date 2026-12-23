"""The three request formats: OpenAI Chat, Anthropic Messages and OpenAI Responses.

Requests and replies pass through unchanged, so tool-call ids, thinking blocks and cache
marks survive. This module only checks a request and reads what a reply says about itself.

A field is passed on only if it cannot make a call cost more than its hold. Agents send fields we
have never heard of, so an unknown one is left out and named in the reply, not refused. A request
is refused only when leaving something out would change what was asked for.
"""

import json
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, ClassVar, NoReturn

from .errors import Billed, invalid
from .ledger import Usage
from .money import usd_to_nanos

Json = dict[str, Any]


@dataclass
class Outcome:
    """What a reply has revealed so far."""

    finished: bool = False
    failed: bool = False
    served_model: str | None = None
    usage: Json = field(default_factory=dict)


@dataclass(frozen=True)
class Turns:
    """The shape of a conversation. Only `first_user_text` holds content, for its hash."""

    first_user_text: str
    assistant_turns: int
    tool_results: int
    tool_errors: int
    tool_result_last: bool
    tools: int
    json_schema: bool
    needs: frozenset[str] = frozenset()
    """What a model must be able to read besides text: `image`, `file` or `document`."""
    images: int = 0
    media_bytes: int = 0
    """Images sent inside the request. They are not billed by length."""


@dataclass
class Media:
    needs: set[str] = field(default_factory=set)
    images: int = 0
    sent_bytes: int = 0

    def image(self, url: Any, where: str) -> None:
        if not isinstance(url, str) or not url.startswith(("https://", "http://", "data:image/")):
            raise invalid(f"{where}: an image must be a web address or a data:image/ address")
        self.needs.add("image")
        self.images += 1
        self.sent_bytes += len(url) if url.startswith("data:") else 0


# Leaving these out would change the answer or its privacy, so the caller is told instead.
_REFUSED = {
    "n": "ask for one answer at a time",
    "models": "send one model, or 'auto'",
    "provider": "Heimdall sets the provider rules",
    "plugins": "provider plugins are not supported",
    "web_search_options": "the provider's own web search is not supported",
    "previous_response_id": "send the whole conversation; Heimdall does not store it",
    "conversation": "send the whole conversation; Heimdall does not store it",
    "prompt": "stored prompts are not supported",
    "background": "background replies are not supported",
    "mcp_servers": "connect MCP servers in the agent instead",
    "container": "provider containers are not supported",
    "audio": "audio is not supported",
    "functions": "use 'tools'",
}
_NAME = re.compile(r"[^A-Za-z0-9_.-]")


def _refuse(name: str) -> NoReturn:
    raise invalid(f"'{name}' is not supported: {_REFUSED[name]}")


def _keep(value: Any, allowed: Iterable[str], where: str, ignored: list[str]) -> Json:
    """Leave out the fields we do not know, and note their names."""
    if not isinstance(value, dict):
        raise invalid(f"{where} must be an object")
    prefix = "" if where == "body" else f"{where}."
    for name in [k for k in value if k not in allowed]:
        if value.pop(name) is not None:
            ignored.append(prefix + _NAME.sub("_", name)[:60])
    return value


def _plain(content: Any) -> str:
    """The text of a message, ignoring cache marks that move from turn to turn."""
    if isinstance(content, str):
        return content
    blocks = content if isinstance(content, list) else []
    return "\n".join(b["text"] for b in blocks if isinstance(b.get("text"), str))


def _items(value: Any, where: str) -> list[Json]:
    if not isinstance(value, list) or not all(isinstance(v, dict) for v in value):
        raise invalid(f"{where} must be a list of objects")
    return value


def _blocks(value: Any, allowed: tuple[str, ...], where: str) -> list[Json]:
    """Check content that may be plain text or a list of typed blocks."""
    if value is None or isinstance(value, str):
        return []
    blocks = _items(value, where)
    for block in blocks:
        if block.get("type") not in allowed:
            raise invalid(f"{where}: content type '{str(block.get('type'))[:40]}' is not supported")
    return blocks


def _text(value: Any) -> str | None:
    # PostgreSQL text cannot hold a NUL character.
    return value[:300].replace("\x00", "") if isinstance(value, str) else None


def _count(value: Any) -> int | None:
    return value if type(value) is int and 0 <= value < 2**62 else None


def cost_nanos(value: Any) -> int | None:
    if type(value) not in (int, Decimal):
        return None
    try:
        return usd_to_nanos(value, round_up=True)
    except ValueError:
        return None


class Format:
    name: ClassVar[str]
    path: ClassVar[str]
    limit_field: ClassVar[str]
    limit_aliases: ClassVar[tuple[str, ...]] = ()
    fields: ClassVar[frozenset[str]]
    tool_kinds: ClassVar[tuple[str | None, ...]]
    """The tools that the agent runs itself. The provider's own tools cost extra."""

    def check(self, body: Json) -> list[str]:
        """Refuse what cannot be sent, and leave out what need not be. Returns what was left out."""
        ignored: list[str] = []
        modalities = body.pop("modalities", None)
        if modalities not in (None, ["text"]):
            raise invalid("modalities: only text replies are supported")
        if body.get("n") == 1:
            del body["n"]
        for name in _REFUSED:
            if body.get(name):
                _refuse(name)
            body.pop(name, None)
        known = self.fields | {"model", "stream", self.limit_field, *self.limit_aliases}
        _keep(body, known, "body", ignored)
        if not isinstance(body.get("model"), str):
            raise invalid("model is required")
        if not isinstance(body.get("stream", False), bool):
            raise invalid("stream must be true or false")
        if body.get("service_tier") not in (None, "default"):
            del body["service_tier"]
            ignored.append("service_tier")
        if body.pop("store", None):
            ignored.append("store")
        for name in ("response_format", "output_config", "text", "metadata"):
            if body.get(name) is not None and not isinstance(body[name], dict):
                raise invalid(f"{name} must be an object")
        self._check_tools(body, ignored)
        self.check_input(body, ignored)
        return sorted(set(ignored))

    def _check_tools(self, body: Json, ignored: list[str]) -> None:
        tools = _items(body.get("tools") or [], "tools")
        kept = [t for t in tools if t.get("type") in self.tool_kinds]
        for tool in kept:
            self.check_tool(tool, ignored)
        if len(kept) == len(tools):
            return
        lost = [t for t in tools if t.get("type") not in self.tool_kinds]
        names = {str(t[k]) for t in lost for k in ("type", "name") if t.get(k)}
        choice = body.get("tool_choice")
        wanted = [choice] if isinstance(choice, dict) else []
        if wanted and isinstance(wanted[0].get("tools"), list):
            wanted = wanted[0]["tools"]
        chosen = {str(w.get(k)) for w in wanted if isinstance(w, dict) for k in ("type", "name")}
        if not kept or chosen & names:
            kind = _NAME.sub("_", str(lost[0].get("type")))[:40]
            raise invalid(f"tools: '{kind}' is not supported, only tools the agent runs itself")
        body["tools"] = kept
        ignored += [f"tools.{_NAME.sub('_', str(t.get('type')))[:40]}" for t in lost]

    def check_tool(self, tool: Json, ignored: list[str]) -> None:
        raise NotImplementedError

    def check_input(self, body: Json, ignored: list[str]) -> None:
        raise NotImplementedError

    def media(self, body: Json) -> Media:
        """The images and files in a request that has been checked."""
        raise NotImplementedError

    def prepare(self, body: Json, media: Media) -> None:
        """Last changes to what is sent, given what it contains."""
        if "file" in media.needs:
            # Otherwise a model that cannot read files gets them through a paid converter.
            body["plugins"] = [{"id": "file-parser", "pdf": {"engine": "native"}}]

    def turns(self, body: Json) -> Turns:
        raise NotImplementedError

    def has_effort(self, body: Json) -> bool:
        """Whether the caller already said how hard the model should think."""
        return body.get("reasoning") is not None

    def set_effort(self, body: Json, effort: str) -> None:
        body["reasoning"] = {"effort": effort}

    def session_id(self, body: Json) -> str | None:
        """The caller's own name for the conversation, if it sent one."""
        for name in ("session_id", "prompt_cache_key"):
            if isinstance(body.get(name), str) and body[name]:
                return str(body[name])
        return None

    def user_id(self, body: Json) -> str | None:
        """A weaker clue: names the user, who may have many conversations."""
        return None

    def take_limit(self, body: Json) -> int | None:
        """Remove the caller's output limit, whichever name it used, and return it."""
        found = None
        for name in (*self.limit_aliases, self.limit_field):
            value = body.pop(name, None)
            if value is None:
                continue
            if type(value) is not int or value < 1:
                raise invalid(f"{name} must be a positive whole number")
            found = value if found is None else min(found, value)
        return found

    def error_body(self, code: str, message: str, billed: Billed, status: int) -> Json:
        kind = "invalid_request_error" if status < 500 else "api_error"
        return {
            "error": {
                "message": message,
                "type": kind,
                "param": None,
                "code": code,
                "billed": billed,
            }
        }

    def error_event(self, code: str, message: str) -> bytes:
        raise NotImplementedError

    def read(self, data: Any, outcome: Outcome) -> None:
        """Note what one event, or a whole reply, says about cost and completion."""
        raise NotImplementedError

    def read_event(self, data: bytes, outcome: Outcome) -> None:
        self.read(json.loads(data, parse_float=Decimal), outcome)

    def usage(self, outcome: Outcome) -> Usage | None:
        """The recorded usage, or None if the reply gave no cost."""
        raise NotImplementedError


def _dump(event: Json) -> bytes:
    return json.dumps(event, separators=(",", ":")).encode()


class Chat(Format):
    name = "chat"
    path = "/chat/completions"
    limit_field = "max_tokens"
    limit_aliases = ("max_completion_tokens",)
    fields = frozenset(
        "messages temperature top_p top_k min_p stop seed frequency_penalty presence_penalty"
        " repetition_penalty logit_bias logprobs top_logprobs response_format tools tool_choice"
        " parallel_tool_calls reasoning reasoning_effort stream_options service_tier user"
        " session_id metadata prompt_cache_key cache_control verbosity".split()
    )
    tool_kinds = ("function",)

    def check_tool(self, tool: Json, ignored: list[str]) -> None:
        _keep(tool, ("type", "function", "cache_control"), "tools", ignored)
        inner = ("name", "description", "parameters", "strict")
        _keep(tool.get("function"), inner, "tools", ignored)

    def check_input(self, body: Json, ignored: list[str]) -> None:
        messages = _items(body.get("messages"), "messages")
        if not messages:
            raise invalid("messages must not be empty")
        for message in messages:
            role = message.get("role")
            if role not in ("system", "developer", "user", "assistant", "tool"):
                raise invalid("messages: unknown role")
            _blocks(message.get("content"), ("text", "refusal", "image_url", "file"), "messages")
            for name in ("audio", "images", "function_call"):
                if message.get(name) is not None:
                    raise invalid(f"messages: '{name}' is not supported")
            for call in _items(message.get("tool_calls") or [], "messages.tool_calls"):
                if not isinstance(call.get("id"), str) or not isinstance(
                    call.get("function"), dict
                ):
                    raise invalid("messages.tool_calls: each call needs an id and a function")
            if role == "tool" and not isinstance(message.get("tool_call_id"), str):
                raise invalid("messages: a tool result needs its tool_call_id")
        _reasoning(body, ignored)
        self.media(body)

    def media(self, body: Json) -> Media:
        found = Media()
        for message in body["messages"]:
            content = message.get("content")
            for block in content if isinstance(content, list) else []:
                if block["type"] == "image_url":
                    image = block.get("image_url")
                    found.image(image.get("url") if isinstance(image, dict) else None, "messages")
                elif block["type"] == "file":
                    _file(block.get("file"), "file_data", "messages")
                    found.needs.add("file")
        return found

    def turns(self, body: Json) -> Turns:
        messages = body["messages"]
        media = self.media(body)
        users = [_plain(m.get("content")) for m in messages if m["role"] == "user"]
        results = sum(m["role"] == "tool" for m in messages)
        shape = body.get("response_format")
        return Turns(
            first_user_text=users[0] if users else "",
            assistant_turns=sum(m["role"] == "assistant" for m in messages),
            tool_results=results,
            tool_errors=0,  # this format does not mark them
            tool_result_last=messages[-1]["role"] == "tool",
            tools=len(body.get("tools") or []),
            json_schema=isinstance(shape, dict) and shape.get("type") == "json_schema",
            needs=frozenset(media.needs),
            images=media.images,
            media_bytes=media.sent_bytes,
        )

    def has_effort(self, body: Json) -> bool:
        return super().has_effort(body) or body.get("reasoning_effort") is not None

    def error_event(self, code: str, message: str) -> bytes:
        body = {
            "object": "chat.completion.chunk",
            "error": {"code": code, "message": message, "billed": "maybe"},
            "choices": [{"index": 0, "delta": {"content": ""}, "finish_reason": "error"}],
        }
        return b"data: " + _dump(body) + b"\n\n"

    def read_event(self, data: bytes, outcome: Outcome) -> None:
        if data == b"[DONE]":
            outcome.finished = True
        else:
            super().read_event(data, outcome)

    def read(self, data: Any, outcome: Outcome) -> None:
        if not isinstance(data, dict):
            outcome.failed = True
            return
        outcome.served_model = _text(data.get("model")) or outcome.served_model
        if isinstance(data.get("usage"), dict):
            outcome.usage = data["usage"]
        choices = data.get("choices")
        broken = isinstance(choices, list) and any(
            isinstance(c, dict) and (c.get("error") or c.get("finish_reason") == "error")
            for c in choices
        )
        if data.get("error") or broken:
            outcome.failed = True
        elif data.get("object") != "chat.completion.chunk":
            outcome.finished = bool(choices)

    def usage(self, outcome: Outcome) -> Usage | None:
        cost = cost_nanos(outcome.usage.get("cost"))
        if cost is None:
            return None
        details = outcome.usage.get("prompt_tokens_details")
        details = details if isinstance(details, dict) else {}
        return Usage(
            cost_nanos=cost,
            served_model=outcome.served_model,
            input_tokens=_count(outcome.usage.get("prompt_tokens")),
            output_tokens=_count(outcome.usage.get("completion_tokens")),
            cache_read_tokens=_count(details.get("cached_tokens")),
            cache_write_tokens=_count(details.get("cache_write_tokens")),
        )


def _reasoning(body: Json, ignored: list[str]) -> None:
    if body.get("reasoning") is not None:
        allowed = ("effort", "max_tokens", "exclude", "enabled", "summary")
        _keep(body["reasoning"], allowed, "reasoning", ignored)


def _file(value: Any, name: str, where: str) -> None:
    if not isinstance(value, dict) or not isinstance(value.get(name), str):
        raise invalid(f"{where}: send the file itself as '{name}'; stored files are not supported")


class Messages(Format):
    name = "messages"
    path = "/messages"
    limit_field = "max_tokens"
    fields = frozenset(
        "messages system temperature top_p top_k stop_sequences tools tool_choice thinking"
        " output_config context_management metadata cache_control service_tier session_id".split()
    )
    tool_kinds = (None, "custom")

    def check_tool(self, tool: Json, ignored: list[str]) -> None:
        allowed = ("type", "name", "description", "input_schema", "strict", "cache_control")
        _keep(tool, (*allowed, "eager_input_streaming"), "tools", ignored)

    def check_input(self, body: Json, ignored: list[str]) -> None:
        _blocks(body.get("system"), ("text",), "system")
        messages = _items(body.get("messages"), "messages")
        if not messages:
            raise invalid("messages must not be empty")
        media = ("text", "image", "document")
        kinds = (*media, "thinking", "redacted_thinking", "tool_use", "tool_result")
        for message in messages:
            if message.get("role") not in ("user", "assistant", "system"):
                raise invalid("messages: unknown role")
            for block in _blocks(message.get("content"), kinds, "messages"):
                if block["type"] == "tool_use" and not isinstance(block.get("id"), str):
                    raise invalid("messages: a tool call needs its id")
                if block["type"] == "tool_result":
                    if not isinstance(block.get("tool_use_id"), str):
                        raise invalid("messages: a tool result needs its tool_use_id")
                    _blocks(block.get("content"), media, "messages.tool_result")
        if body.get("output_config") is not None:
            _keep(body["output_config"], ("effort", "format"), "output_config", ignored)
        if body.get("context_management") is not None:
            edits = _keep(body["context_management"], ("edits",), "context_management", ignored)
            listed = _items(edits.get("edits") or [], "context_management.edits")
            # Clearing old turns is free; compaction runs an extra billed call.
            kept = [e for e in listed if str(e.get("type")).startswith("clear_")]
            if len(kept) != len(listed):
                ignored.append("context_management.edits")
                edits["edits"] = kept
            if not kept:
                del body["context_management"]
        self.media(body)

    def media(self, body: Json) -> Media:
        found = Media()
        for message in body["messages"]:
            content = message.get("content")
            waiting = list(content) if isinstance(content, list) else []
            while waiting:
                block = waiting.pop()
                if block["type"] == "tool_result" and isinstance(block.get("content"), list):
                    waiting += block["content"]
                if block["type"] in ("image", "document"):
                    self._source(block, found)
        return found

    @staticmethod
    def _source(block: Json, found: Media) -> None:
        source = block.get("source")
        source = source if isinstance(source, dict) else {}
        kind, where = source.get("type"), f"messages.{block['type']}"
        if kind not in ("base64", "url") and not (block["type"] == "document" and kind == "text"):
            raise invalid(f"{where}: send it as base64 or a web address")
        if block["type"] == "document":
            if kind != "text":  # plain text is billed by length, like any other text
                found.needs.add("document")
        elif kind == "url":
            found.image(source.get("url"), where)
        else:
            found.image(f"data:{source.get('media_type')};base64,", where)
            data = source.get("data")
            if not isinstance(data, str):
                raise invalid(f"{where}: the image has no data")
            found.sent_bytes += len(data)

    def turns(self, body: Json) -> Turns:
        messages = body["messages"]
        media = self.media(body)
        users = [_plain(m.get("content")) for m in messages if m["role"] == "user"]
        blocks = [
            [b for b in m["content"] if b["type"] == "tool_result"]
            if isinstance(m.get("content"), list)
            else []
            for m in messages
        ]
        results = [b for found in blocks for b in found]
        config = body.get("output_config") or {}
        return Turns(
            first_user_text=users[0] if users else "",
            assistant_turns=sum(m["role"] == "assistant" for m in messages),
            tool_results=len(results),
            tool_errors=sum(b.get("is_error") is True for b in results),
            tool_result_last=bool(blocks[-1]),
            tools=len(body.get("tools") or []),
            json_schema=config.get("format") is not None,
            needs=frozenset(media.needs),
            images=media.images,
            media_bytes=media.sent_bytes,
        )

    def has_effort(self, body: Json) -> bool:
        config = body.get("output_config") or {}
        return body.get("thinking") is not None or config.get("effort") is not None

    def set_effort(self, body: Json, effort: str) -> None:
        body["output_config"] = {**(body.get("output_config") or {}), "effort": effort}

    def user_id(self, body: Json) -> str | None:
        metadata = body.get("metadata")
        user = metadata.get("user_id") if isinstance(metadata, dict) else None
        return user if isinstance(user, str) else None

    def error_body(self, code: str, message: str, billed: Billed, status: int) -> Json:
        kinds = {
            400: "invalid_request_error",
            401: "authentication_error",
            402: "billing_error",
            404: "not_found_error",
            413: "request_too_large",
            429: "rate_limit_error",
        }
        kind = kinds.get(status, "invalid_request_error" if status < 500 else "api_error")
        error = {"type": kind, "message": message, "code": code, "billed": billed}
        return {"type": "error", "error": error}

    def error_event(self, code: str, message: str) -> bytes:
        body = self.error_body(code, message, "maybe", 502)
        return b"event: error\ndata: " + _dump(body) + b"\n\n"

    def read(self, data: Any, outcome: Outcome) -> None:
        kind = data.get("type") if isinstance(data, dict) else None
        if kind is None or kind == "error":
            outcome.failed = True
            return
        source = data.get("message") if kind == "message_start" else data
        if isinstance(source, dict):
            outcome.served_model = _text(source.get("model")) or outcome.served_model
            if isinstance(source.get("usage"), dict):
                found = {k: v for k, v in source["usage"].items() if v is not None}
                outcome.usage = {**outcome.usage, **found}
        if kind in ("message_stop", "message"):
            outcome.finished = True

    def usage(self, outcome: Outcome) -> Usage | None:
        cost = cost_nanos(outcome.usage.get("cost"))
        if cost is None:
            return None
        read = _count(outcome.usage.get("cache_read_input_tokens"))
        write = _count(outcome.usage.get("cache_creation_input_tokens"))
        fresh = _count(outcome.usage.get("input_tokens"))
        return Usage(
            cost_nanos=cost,
            served_model=outcome.served_model,
            input_tokens=None if fresh is None else fresh + (read or 0) + (write or 0),
            output_tokens=_count(outcome.usage.get("output_tokens")),
            cache_read_tokens=read,
            cache_write_tokens=write,
        )


class Responses(Format):
    name = "responses"
    path = "/responses"
    limit_field = "max_output_tokens"
    fields = frozenset(
        "input instructions temperature top_p top_k top_logprobs frequency_penalty"
        " presence_penalty tools tool_choice parallel_tool_calls reasoning text include"
        " truncation metadata prompt_cache_key safety_identifier service_tier user session_id"
        " cache_control".split()
    )
    tool_kinds = ("function", "custom")

    def check_tool(self, tool: Json, ignored: list[str]) -> None:
        allowed = ("type", "name", "description", "parameters", "strict", "format")
        _keep(tool, allowed, "tools", ignored)

    def check_input(self, body: Json, ignored: list[str]) -> None:
        include = body.get("include") or []
        if not isinstance(include, list):
            raise invalid("include must be a list")
        if any(i != "reasoning.encrypted_content" for i in include):
            ignored.append("include")
            body["include"] = [i for i in include if i == "reasoning.encrypted_content"]
        shape = (body.get("text") or {}).get("format")
        if shape is not None and not isinstance(shape, dict):
            raise invalid("text.format must be an object")
        if body.get("truncation") not in (None, "disabled", "auto"):
            raise invalid("truncation must be 'auto' or 'disabled'")
        _reasoning(body, ignored)
        if isinstance(body.get("input"), str):
            return
        items = _items(body.get("input"), "input")
        if not items:
            raise invalid("input must not be empty")
        texts = ("input_text", "output_text", "refusal", "input_image", "input_file")
        for item in items:
            kind = item.get("type", "message")
            if kind == "message":
                _blocks(item.get("content"), texts, "input")
            elif kind in ("function_call", "custom_tool_call"):
                if not isinstance(item.get("call_id"), str):
                    raise invalid("input: a tool call needs its call_id")
            elif kind in ("function_call_output", "custom_tool_call_output"):
                if not isinstance(item.get("call_id"), str):
                    raise invalid("input: a tool result needs its call_id")
                _blocks(item.get("output"), texts, "input")
            elif kind != "reasoning":
                raise invalid(f"input: item type '{str(kind)[:40]}' is not supported")
        self.media(body)

    def media(self, body: Json) -> Media:
        found = Media()
        items = body["input"] if isinstance(body["input"], list) else []
        for item in items:
            for content in (item.get("content"), item.get("output")):
                blocks = content if isinstance(content, list) else []
                for block in [b for b in blocks if isinstance(b, dict)]:
                    if block.get("type") == "input_image":
                        found.image(block.get("image_url"), "input")
                    elif block.get("type") == "input_file":
                        _file(block, "file_url" if block.get("file_url") else "file_data", "input")
                        found.needs.add("file")
        return found

    def turns(self, body: Json) -> Turns:
        given = body["input"]
        items = [{"role": "user", "content": given}] if isinstance(given, str) else given
        users = [_plain(i.get("content")) for i in items if i.get("role") == "user"]
        kinds = [i.get("type", "message") for i in items]
        outputs = ("function_call_output", "custom_tool_call_output")
        made = ("function_call", "custom_tool_call", "reasoning")
        shape = (body.get("text") or {}).get("format") or {}
        media = self.media(body)
        return Turns(
            first_user_text=users[0] if users else "",
            assistant_turns=sum(
                k in made or i.get("role") == "assistant" for k, i in zip(kinds, items, strict=True)
            ),
            tool_results=sum(k in outputs for k in kinds),
            tool_errors=0,  # this format does not mark them
            tool_result_last=kinds[-1] in outputs,
            tools=len(body.get("tools") or []),
            json_schema=shape.get("type") == "json_schema",
            needs=frozenset(media.needs),
            images=media.images,
            media_bytes=media.sent_bytes,
        )

    def error_event(self, code: str, message: str) -> bytes:
        error = {"code": code, "message": message, "billed": "maybe"}
        body = {"type": "response.failed", "response": {"status": "failed", "error": error}}
        return b"event: response.failed\ndata: " + _dump(body) + b"\n\n"

    def read(self, data: Any, outcome: Outcome) -> None:
        if not isinstance(data, dict):
            outcome.failed = True
            return
        kind = data.get("type")
        whole = data.get("object") == "response"
        reply = data if whole else data.get("response")
        if isinstance(reply, dict):
            outcome.served_model = _text(reply.get("model")) or outcome.served_model
            if isinstance(reply.get("usage"), dict):
                outcome.usage = reply["usage"]
        status = data.get("status") if whole else None
        if (
            kind in ("response.failed", "error")
            or status == "failed"
            or (kind is None and not whole)
        ):
            outcome.failed = True
        elif kind in ("response.completed", "response.incomplete") or whole:
            outcome.finished = True

    def usage(self, outcome: Outcome) -> Usage | None:
        cost = cost_nanos(outcome.usage.get("cost"))
        if cost is None:
            return None
        details = outcome.usage.get("input_tokens_details")
        details = details if isinstance(details, dict) else {}
        return Usage(
            cost_nanos=cost,
            served_model=outcome.served_model,
            input_tokens=_count(outcome.usage.get("input_tokens")),
            output_tokens=_count(outcome.usage.get("output_tokens")),
            cache_read_tokens=_count(details.get("cached_tokens")),
            cache_write_tokens=_count(details.get("cache_write_tokens")),
        )


FORMATS: tuple[Format, ...] = (Chat(), Messages(), Responses())
