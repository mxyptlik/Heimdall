"""The three request formats: OpenAI Chat, Anthropic Messages and OpenAI Responses.

Requests and replies pass through unchanged, so tool-call ids, thinking blocks and cache
marks survive. This module only checks a request and reads what a reply says about itself.

A field is passed on only if it cannot make a call cost more than its hold. Agents send fields we
have never heard of, so an unknown one is left out and named in the reply, not refused. A request
is refused only when leaving something out would change what was asked for.
"""

import hashlib
import json
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, ClassVar, Literal, NoReturn

from . import signs
from .errors import Billed, invalid
from .ledger import Usage
from .money import usd_to_nanos
from .signs import Step

Json = dict[str, Any]


@dataclass
class Outcome:
    """What a reply has revealed so far."""

    finished: bool = False
    failed: bool = False
    cut_off: bool = False
    """The answer stopped at the output limit."""
    served_model: str | None = None
    usage: Json = field(default_factory=dict)


@dataclass(frozen=True)
class Turns:
    """The shape of a conversation. Only the texts hold content, and none is stored."""

    first_user_text: str
    """For telling conversations apart, as a hash."""
    assistant_turns: int
    tool_results: int
    tool_errors: int
    tool_result_last: bool
    """The model has not answered since a tool result. A reminder or picture may follow it."""
    tools: int
    json_schema: bool
    needs: frozenset[str] = frozenset()
    """What a model must be able to read besides text: `image`, `file` or `document`."""
    images: int = 0
    media_bytes: int = 0
    """Images and files sent inside the request. They are not billed by length."""
    last_user_text: str = ""
    """For recognising the task."""
    earlier: tuple[tuple[str, str], ...] = ()
    """What was said before that, as (role, text): the first message and the latest few."""
    first_user_media: str = ""
    """A hash of the images and files in the first message, for telling conversations apart."""
    first_reply: str = ""
    """A hash of the first answer to that message, for the same purpose."""
    steps: tuple[Step, ...] = ()
    """The latest calls, results and messages as hashes, for seeing trouble."""


@dataclass
class Media:
    needs: set[str] = field(default_factory=set)
    images: int = 0
    sent_bytes: int = 0

    def file(self, data: Any) -> None:
        """A file inside the request. Only a text file is billed by its length."""
        self.needs.add("file")
        if isinstance(data, str) and data.startswith("data:") and not data.startswith("data:text/"):
            self.sent_bytes += len(data)

    def image(self, url: Any, where: str) -> None:
        if not isinstance(url, str) or not url[:12].lower().startswith(
            ("https://", "http://", "data:image/")
        ):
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


EARLIER = 4
"""How many earlier messages help to recognise the task."""


def _plain(content: Any) -> str:
    """The text of a message, ignoring cache marks that move from turn to turn."""
    if isinstance(content, str):
        return content
    blocks = content if isinstance(content, list) else []
    return "\n".join(b["text"] for b in blocks if isinstance(b.get("text"), str))


def _earlier(messages: list[Json]) -> tuple[tuple[str, str], ...]:
    """The latest few messages before the user's last one. Tool output is left out."""
    said = [
        (str(m["role"]), text)
        for m in messages
        if m.get("role") in ("user", "assistant") and (text := _plain(m.get("content"))).strip()
    ]
    last = max((i for i, (role, _) in enumerate(said) if role == "user"), default=0)
    return tuple(said[:last][-EARLIER:])


MOST_MESSAGES = 200
"""How many of the latest messages are looked at for signs of trouble."""


def _said(role: str, content: Any) -> list[Step]:
    kinds: dict[str, Literal["user", "said"]] = {"user": "user", "assistant": "said"}
    return [Step(kinds[role])] if role in kinds and _plain(content).strip() else []


def _media_mark(messages: list[Json]) -> str:
    """A hash of what the first of these messages holds besides text, or nothing."""
    content = messages[0].get("content") if messages else None
    kinds = ("image_url", "file", "image", "document", "input_image", "input_file")
    found = [
        {k: v for k, v in b.items() if k != "cache_control"}
        for b in (content if isinstance(content, list) else [])
        if b.get("type") in kinds
    ]
    return hashlib.sha256(json.dumps(found, sort_keys=True).encode()).hexdigest() if found else ""


def _reply_mark(items: list[Json], ids: Callable[[Json], list[Any]]) -> str:
    """A hash of the first answer after the first user message, or nothing.

    Only its text and the ids of its tool calls count. Agents may drop the rest later on.
    """
    asked = False
    for item in items:
        if item.get("role") == "user":
            asked = True
        elif asked:
            said = [_plain(item.get("content")).strip(), *ids(item)]
            if any(said):
                return hashlib.sha256(json.dumps(said).encode()).hexdigest()
    return ""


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


def clean_text(value: Any) -> str | None:
    """Text that PostgreSQL can hold: no NUL, and no half characters."""
    if not isinstance(value, str):
        return None
    return value[:300].replace("\x00", "").encode("utf-8", "replace").decode()


def _count(value: Any) -> int | None:
    return value if type(value) is int and 0 <= value < 2**62 else None


MAX_COST_NANOS = usd_to_nanos("1000000")
"""No single call costs this much, so a higher bill is a mistake and is not believed."""


def cost_nanos(value: Any) -> int | None:
    if type(value) not in (int, Decimal):
        return None
    try:
        nanos = usd_to_nanos(value, round_up=True)
    except (ValueError, ArithmeticError):
        return None
    return nanos if nanos <= MAX_COST_NANOS else None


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
        if body.get("stream") is None:
            body.pop("stream", None)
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

    def effort(self, body: Json) -> str | None:
        """The effort the caller asked for by name."""
        return _effort_name((body.get("reasoning") or {}).get("effort"))

    def has_effort(self, body: Json) -> bool:
        """Whether the caller already said how hard the model should think, in any way."""
        asked = body.get("reasoning") or {}
        return any(asked.get(name) is not None for name in ("effort", "max_tokens", "enabled"))

    def set_effort(self, body: Json, effort: str) -> None:
        body["reasoning"] = {**(body.get("reasoning") or {}), "effort": effort}

    def fit_thinking(self, body: Json, limit: int) -> None:
        """Keep a thinking budget under the output limit, as every maker requires."""
        asked = body.get("reasoning") or {}
        if (fitted := _fitted(asked.get("max_tokens"), limit)) is not None:
            body["reasoning"] = {**asked, "max_tokens": fitted}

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


def _effort_name(value: Any) -> str | None:
    """Only a plain word, because it is stored. Anything else is the provider's to refuse."""
    return value if isinstance(value, str) and re.fullmatch(r"[a-z]{1,20}", value) else None


def _fitted(budget: Any, limit: int) -> int | None:
    """A smaller budget that leaves room for an answer, or None if this one is fine."""
    if type(budget) is not int or budget < limit:
        return None
    return limit - 1000 if limit > 2100 else max(1, limit - 1)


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

    def _check_tools(self, body: Json, ignored: list[str]) -> None:
        # The agent would run this itself and expects it to be called, so do not just drop it.
        if any(t.get("type") == "custom" for t in _items(body.get("tools") or [], "tools")):
            raise invalid("tools: 'custom' tools work in /v1/responses; here, send functions")
        super()._check_tools(body, ignored)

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
            # Notes from an earlier reply. They can carry whole files, and no model needs them.
            if message.pop("annotations", None):
                ignored.append("messages.annotations")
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
                    found.file(block["file"].get("file_data"))
        return found

    def turns(self, body: Json) -> Turns:
        messages = body["messages"]
        media = self.media(body)
        asked = [m for m in messages if m["role"] == "user"]
        users = [_plain(m.get("content")) for m in asked]
        results = sum(m["role"] == "tool" for m in messages)
        shape = body.get("response_format")
        return Turns(
            first_user_text=users[0] if users else "",
            first_user_media=_media_mark(asked),
            last_user_text=next((t for t in reversed(users) if t.strip()), ""),
            earlier=_earlier(messages),
            assistant_turns=sum(m["role"] == "assistant" for m in messages),
            tool_results=results,
            tool_errors=0,  # this format does not mark them
            tool_result_last=next(
                (
                    m["role"] == "tool"
                    for m in reversed(messages)
                    if m["role"] not in ("user", "system", "developer")
                ),
                False,
            ),
            first_reply=_reply_mark(
                [m for m in messages if m["role"] in ("user", "assistant")],
                lambda m: [c.get("id") for c in m.get("tool_calls") or []],
            ),
            steps=self._steps(body),
            tools=len(body.get("tools") or []),
            json_schema=isinstance(shape, dict) and shape.get("type") == "json_schema",
            needs=frozenset(media.needs),
            images=media.images,
            media_bytes=media.sent_bytes,
        )

    @staticmethod
    def _steps(body: Json) -> tuple[Step, ...]:
        tools = [t["function"].get("name") for t in body.get("tools") or []]
        found: list[Step] = []
        for m in body["messages"][-MOST_MESSAGES:]:
            if m["role"] == "tool":
                found.append(signs.result(_plain(m.get("content"))))
                continue
            found += _said(m["role"], m.get("content"))
            for made in m.get("tool_calls") or []:
                asked = made.get("function") or {}
                found.append(signs.call(asked.get("name"), asked.get("arguments"), tools))
        return tuple(found)

    def effort(self, body: Json) -> str | None:
        return _effort_name(body.get("reasoning_effort")) or super().effort(body)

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
        outcome.served_model = clean_text(data.get("model")) or outcome.served_model
        if isinstance(data.get("usage"), dict):
            outcome.usage = data["usage"]
        choices = data.get("choices")
        broken = isinstance(choices, list) and any(
            isinstance(c, dict) and (c.get("error") or c.get("finish_reason") == "error")
            for c in choices
        )
        if isinstance(choices, list):
            outcome.cut_off |= any(
                isinstance(c, dict) and c.get("finish_reason") == "length" for c in choices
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
        media = ("text", "image", "document", "search_result")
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
                elif block["type"] == "search_result":
                    _blocks(block.get("content"), ("text",), "messages.search_result")
                    found.needs.add("document")  # only Claude takes these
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
                data = source.get("data")
                found.sent_bytes += len(data) if isinstance(data, str) else 0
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
        asked = [m for m in messages if m["role"] == "user"]
        users = [_plain(m.get("content")) for m in asked]
        blocks = [
            [b for b in m["content"] if b["type"] == "tool_result"]
            if isinstance(m.get("content"), list)
            else []
            for m in messages
        ]
        results = [b for found in blocks for b in found]
        last = max((i for i, m in enumerate(messages) if m["role"] == "assistant"), default=-1)
        config = body.get("output_config") or {}
        return Turns(
            first_user_text=users[0] if users else "",
            first_user_media=_media_mark(asked),
            last_user_text=next((t for t in reversed(users) if t.strip()), ""),
            earlier=_earlier(messages),
            assistant_turns=sum(m["role"] == "assistant" for m in messages),
            tool_results=len(results),
            tool_errors=sum(b.get("is_error") is True for b in results),
            tool_result_last=any(blocks[last + 1 :]),
            first_reply=_reply_mark(
                [m for m in messages if m["role"] in ("user", "assistant")],
                lambda m: [
                    b.get("id")
                    for b in (m["content"] if isinstance(m.get("content"), list) else [])
                    if b["type"] == "tool_use"
                ],
            ),
            steps=self._steps(body),
            tools=len(body.get("tools") or []),
            json_schema=config.get("format") is not None,
            needs=frozenset(media.needs),
            images=media.images,
            media_bytes=media.sent_bytes,
        )

    @staticmethod
    def _steps(body: Json) -> tuple[Step, ...]:
        tools = [t.get("name") for t in body.get("tools") or []]
        found: list[Step] = []
        for m in body["messages"][-MOST_MESSAGES:]:
            blocks = m["content"] if isinstance(m.get("content"), list) else []
            for b in blocks:
                if b["type"] == "tool_result":
                    marked = True if b.get("is_error") is True else None
                    found.append(signs.result(_plain(b.get("content")), marked))
            found += _said(m["role"], m.get("content"))
            for b in blocks:
                if b["type"] == "tool_use":
                    found.append(signs.call(b.get("name"), b.get("input"), tools))
        return tuple(found)

    def has_effort(self, body: Json) -> bool:
        thinking = body.get("thinking")
        # "adaptive" lets the model decide within an effort, so it still needs one.
        decided = isinstance(thinking, dict) and thinking.get("type") != "adaptive"
        return decided or self.effort(body) is not None

    def effort(self, body: Json) -> str | None:
        return _effort_name((body.get("output_config") or {}).get("effort"))

    def fit_thinking(self, body: Json, limit: int) -> None:
        thinking = body.get("thinking")
        budget = thinking.get("budget_tokens") if isinstance(thinking, dict) else None
        if (fitted := _fitted(budget, limit)) is not None:
            body["thinking"] = {**body["thinking"], "budget_tokens": fitted}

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
            outcome.served_model = clean_text(source.get("model")) or outcome.served_model
            if isinstance(source.get("usage"), dict):
                found = {k: v for k, v in source["usage"].items() if v is not None}
                outcome.usage = {**outcome.usage, **found}
            outcome.cut_off |= source.get("stop_reason") == "max_tokens"
        delta = data.get("delta") if kind == "message_delta" else None
        if isinstance(delta, dict):
            outcome.cut_off |= delta.get("stop_reason") == "max_tokens"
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
                        found.file(block.get("file_data"))
        return found

    def turns(self, body: Json) -> Turns:
        given = body["input"]
        items = [{"role": "user", "content": given}] if isinstance(given, str) else given
        kinds = [i.get("type", "message") for i in items]
        asked = [i for i in items if i.get("type", "message") == "message"]
        asked = [i for i in asked if i.get("role") == "user"]
        users = [_plain(i.get("content")) for i in asked]
        outputs = ("function_call_output", "custom_tool_call_output")
        calls = ("function_call", "custom_tool_call")
        made = (*calls, "reasoning")
        talk = ("user", "assistant")
        pairs = list(zip(kinds, items, strict=True))
        shape = (body.get("text") or {}).get("format") or {}
        media = self.media(body)
        return Turns(
            first_user_text=users[0] if users else "",
            first_user_media=_media_mark(asked),
            last_user_text=next((t for t in reversed(users) if t.strip()), ""),
            earlier=_earlier([i for k, i in pairs if k == "message"]),
            assistant_turns=sum(
                k in made or i.get("role") == "assistant" for k, i in zip(kinds, items, strict=True)
            ),
            tool_results=sum(k in outputs for k in kinds),
            tool_errors=0,  # this format does not mark them
            tool_result_last=next(
                (
                    k in outputs
                    for k, i in reversed(pairs)
                    if k != "message" or i.get("role") == "assistant"
                ),
                False,
            ),
            first_reply=_reply_mark(
                [i for k, i in pairs if k in calls or (k == "message" and i.get("role") in talk)],
                lambda i: [i.get("call_id")] if i.get("type") in calls else [],
            ),
            steps=self._steps(items, [t.get("name") for t in body.get("tools") or []]),
            tools=len(body.get("tools") or []),
            json_schema=shape.get("type") == "json_schema",
            needs=frozenset(media.needs),
            images=media.images,
            media_bytes=media.sent_bytes,
        )

    @staticmethod
    def _steps(items: list[Json], tools: list[Any]) -> tuple[Step, ...]:
        found: list[Step] = []
        for i in items[-MOST_MESSAGES:]:
            kind = i.get("type", "message")
            if kind == "function_call":
                found.append(signs.call(i.get("name"), i.get("arguments"), tools))
            elif kind == "custom_tool_call":
                found.append(signs.call(i.get("name"), i.get("input"), tools, is_json=False))
            elif kind in ("function_call_output", "custom_tool_call_output"):
                found.append(signs.result(_plain(i.get("output"))))
            elif kind == "message":
                found += _said(str(i.get("role")), i.get("content"))
        return tuple(found)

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
            outcome.served_model = clean_text(reply.get("model")) or outcome.served_model
            if isinstance(reply.get("usage"), dict):
                outcome.usage = reply["usage"]
            why = reply.get("incomplete_details")
            outcome.cut_off |= isinstance(why, dict) and why.get("reason") == "max_output_tokens"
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
