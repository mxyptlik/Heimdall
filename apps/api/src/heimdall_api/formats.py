"""The three request formats: OpenAI Chat, Anthropic Messages and OpenAI Responses.

Requests and replies pass through unchanged, so tool-call ids, thinking blocks and cache
marks survive. This module only checks a request and reads what a reply says about itself.

A field is accepted only if it cannot make a call cost more than its hold. Anything else is
refused by name, never silently dropped.
"""

import json
from collections.abc import Iterable
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, ClassVar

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


def _plain(content: Any) -> str:
    """The text of a message, ignoring cache marks that move from turn to turn."""
    if isinstance(content, str):
        return content
    blocks = content if isinstance(content, list) else []
    return "\n".join(b["text"] for b in blocks if isinstance(b.get("text"), str))


def _only(value: Any, allowed: Iterable[str], where: str) -> Json:
    if not isinstance(value, dict):
        raise invalid(f"{where} must be an object")
    extra = [k for k in value if k not in allowed and value[k] is not None]
    if extra:
        raise invalid(f"{where}: '{extra[0][:60]}' is not supported")
    return value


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

    def check(self, body: Json) -> None:
        _only(
            body, self.fields | {"model", "stream", self.limit_field, *self.limit_aliases}, "body"
        )
        if not isinstance(body.get("model"), str):
            raise invalid("model is required")
        if not isinstance(body.get("stream", False), bool):
            raise invalid("stream must be true or false")
        if body.get("service_tier") not in (None, "default"):
            raise invalid("service_tier: only 'default' is supported")
        for name in ("response_format", "output_config", "text", "metadata"):
            if body.get(name) is not None and not isinstance(body[name], dict):
                raise invalid(f"{name} must be an object")
        for tool in _items(body.get("tools") or [], "tools"):
            self.check_tool(tool)
        self.check_input(body)

    def check_tool(self, tool: Json) -> None:
        raise NotImplementedError

    def check_input(self, body: Json) -> None:
        raise NotImplementedError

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
        " session_id metadata prompt_cache_key cache_control store".split()
    )

    def check_tool(self, tool: Json) -> None:
        _only(tool, ("type", "function", "cache_control"), "tools")
        if tool.get("type") != "function":
            raise invalid("tools: only function tools are supported")
        _only(tool.get("function"), ("name", "description", "parameters", "strict"), "tools")

    def check_input(self, body: Json) -> None:
        messages = _items(body.get("messages"), "messages")
        if not messages:
            raise invalid("messages must not be empty")
        for message in messages:
            role = message.get("role")
            if role not in ("system", "developer", "user", "assistant", "tool"):
                raise invalid("messages: unknown role")
            _blocks(message.get("content"), ("text", "refusal"), "messages")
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
        if body.get("store"):
            raise invalid("store: only false is supported")
        _reasoning(body)

    def turns(self, body: Json) -> Turns:
        messages = body["messages"]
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


def _reasoning(body: Json) -> None:
    if body.get("reasoning") is not None:
        _only(
            body["reasoning"],
            ("effort", "max_tokens", "exclude", "enabled", "summary"),
            "reasoning",
        )


class Messages(Format):
    name = "messages"
    path = "/messages"
    limit_field = "max_tokens"
    fields = frozenset(
        "messages system temperature top_p top_k stop_sequences tools tool_choice thinking"
        " output_config context_management metadata cache_control service_tier session_id".split()
    )

    def check_tool(self, tool: Json) -> None:
        allowed = ("type", "name", "description", "input_schema", "strict", "cache_control")
        _only(tool, (*allowed, "eager_input_streaming"), "tools")
        if tool.get("type") not in (None, "custom"):
            raise invalid("tools: only custom tools are supported")

    def check_input(self, body: Json) -> None:
        _blocks(body.get("system"), ("text",), "system")
        messages = _items(body.get("messages"), "messages")
        if not messages:
            raise invalid("messages must not be empty")
        kinds = ("text", "thinking", "redacted_thinking", "tool_use", "tool_result")
        for message in messages:
            if message.get("role") not in ("user", "assistant", "system"):
                raise invalid("messages: unknown role")
            for block in _blocks(message.get("content"), kinds, "messages"):
                if block["type"] == "tool_use" and not isinstance(block.get("id"), str):
                    raise invalid("messages: a tool call needs its id")
                if block["type"] == "tool_result":
                    if not isinstance(block.get("tool_use_id"), str):
                        raise invalid("messages: a tool result needs its tool_use_id")
                    _blocks(block.get("content"), ("text",), "messages.tool_result")
        if body.get("output_config") is not None:
            _only(body["output_config"], ("effort", "format"), "output_config")
        if body.get("context_management") is not None:
            edits = _only(body["context_management"], ("edits",), "context_management")
            for edit in _items(edits.get("edits") or [], "context_management.edits"):
                # Clearing old turns is free; compaction runs an extra billed call.
                if not str(edit.get("type")).startswith("clear_"):
                    raise invalid("context_management: only clearing edits are supported")

    def turns(self, body: Json) -> Turns:
        messages = body["messages"]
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
        )

    def has_effort(self, body: Json) -> bool:
        config = body.get("output_config") or {}
        return body.get("thinking") is not None or config.get("effort") is not None

    def set_effort(self, body: Json, effort: str) -> None:
        body["output_config"] = {**(body.get("output_config") or {}), "effort": effort}

    def session_id(self, body: Json) -> str | None:
        metadata = body.get("metadata")
        user = metadata.get("user_id") if isinstance(metadata, dict) else None
        return super().session_id(body) or (user if isinstance(user, str) else None)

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
        " presence_penalty tools tool_choice parallel_tool_calls reasoning text include store"
        " truncation metadata prompt_cache_key safety_identifier service_tier user session_id"
        " cache_control".split()
    )

    def check_tool(self, tool: Json) -> None:
        _only(tool, ("type", "name", "description", "parameters", "strict", "format"), "tools")
        if tool.get("type") not in ("function", "custom"):
            raise invalid("tools: only function and custom tools are supported")

    def check_input(self, body: Json) -> None:
        if body.get("store"):
            raise invalid("store: only false is supported")
        if any(i != "reasoning.encrypted_content" for i in body.get("include") or []):
            raise invalid("include: only 'reasoning.encrypted_content' is supported")
        shape = (body.get("text") or {}).get("format")
        if shape is not None and not isinstance(shape, dict):
            raise invalid("text.format must be an object")
        if body.get("truncation") not in (None, "disabled", "auto"):
            raise invalid("truncation must be 'auto' or 'disabled'")
        _reasoning(body)
        if isinstance(body.get("input"), str):
            return
        items = _items(body.get("input"), "input")
        if not items:
            raise invalid("input must not be empty")
        texts = ("input_text", "output_text", "refusal")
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

    def turns(self, body: Json) -> Turns:
        given = body["input"]
        items = [{"role": "user", "content": given}] if isinstance(given, str) else given
        users = [_plain(i.get("content")) for i in items if i.get("role") == "user"]
        kinds = [i.get("type", "message") for i in items]
        outputs = ("function_call_output", "custom_tool_call_output")
        made = ("function_call", "custom_tool_call", "reasoning")
        shape = (body.get("text") or {}).get("format") or {}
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
