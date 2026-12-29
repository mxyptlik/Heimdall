"""What the three request formats share: checking a request and reading what a reply says."""

import hashlib
import json
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, ClassVar, Literal, NoReturn

from ..errors import Billed, invalid
from ..ledger import Usage
from ..money import usd_to_nanos
from ..signs import Step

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
    untranslatable: str | None = None
    """Why a model that only speaks Chat cannot serve this, if one of another format could."""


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


def _dropped(tool: Json) -> str:
    """How the receipt names a tool that was left out: its kind, its name and what it grouped."""

    def clean(value: Any) -> str:
        return _NAME.sub("_", str(value))[:40]

    said = f"tools.{clean(tool.get('type'))}"
    if tool.get("name"):
        said += f":{clean(tool['name'])}"
    grouped = tool.get("tools")
    names = [clean(t["name"]) for t in grouped or [] if isinstance(t, dict) and t.get("name")]
    return f"{said}({','.join(names)})"[:300] if names else said


def keep(value: Any, allowed: Iterable[str], where: str, ignored: list[str]) -> Json:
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


def plain(content: Any) -> str:
    """The text of a message, ignoring cache marks that move from turn to turn."""
    if isinstance(content, str):
        return content
    blocks = content if isinstance(content, list) else []
    return "\n".join(b["text"] for b in blocks if isinstance(b.get("text"), str))


def earlier(messages: list[Json]) -> tuple[tuple[str, str], ...]:
    """The latest few messages before the user's last one. Tool output is left out."""
    said = [
        (str(m["role"]), text)
        for m in messages
        if m.get("role") in ("user", "assistant") and (text := plain(m.get("content"))).strip()
    ]
    last = max((i for i, (role, _) in enumerate(said) if role == "user"), default=0)
    return tuple(said[:last][-EARLIER:])


MOST_MESSAGES = 200
"""How many of the latest messages are looked at for signs of trouble."""


def said(role: str, content: Any) -> list[Step]:
    kinds: dict[str, Literal["user", "said"]] = {"user": "user", "assistant": "said"}
    return [Step(kinds[role])] if role in kinds and plain(content).strip() else []


def media_mark(messages: list[Json]) -> str:
    """A hash of what the first of these messages holds besides text, or nothing."""
    content = messages[0].get("content") if messages else None
    kinds = ("image_url", "file", "image", "document", "input_image", "input_file")
    found = [
        {k: v for k, v in b.items() if k != "cache_control"}
        for b in (content if isinstance(content, list) else [])
        if b.get("type") in kinds
    ]
    return hashlib.sha256(json.dumps(found, sort_keys=True).encode()).hexdigest() if found else ""


def reply_mark(items: list[Json], ids: Callable[[Json], list[Any]]) -> str:
    """A hash of the first answer after the first user message, or nothing.

    Only its text and the ids of its tool calls count. Agents may drop the rest later on.
    """
    asked = False
    for item in items:
        if item.get("role") == "user":
            asked = True
        elif asked:
            said = [plain(item.get("content")).strip(), *ids(item)]
            if any(said):
                return hashlib.sha256(json.dumps(said).encode()).hexdigest()
    return ""


def list_of(value: Any, where: str) -> list[Json]:
    if not isinstance(value, list) or not all(isinstance(v, dict) for v in value):
        raise invalid(f"{where} must be a list of objects")
    return value


def blocks(value: Any, allowed: tuple[str, ...], where: str) -> list[Json]:
    """Check content that may be plain text or a list of typed blocks."""
    if value is None or isinstance(value, str):
        return []
    blocks = list_of(value, where)
    for block in blocks:
        if block.get("type") not in allowed:
            raise invalid(f"{where}: content type '{str(block.get('type'))[:40]}' is not supported")
    return blocks


def clean_text(value: Any) -> str | None:
    """Text that PostgreSQL can hold: no NUL, and no half characters."""
    if not isinstance(value, str):
        return None
    return value[:300].replace("\x00", "").encode("utf-8", "replace").decode()


def count(value: Any) -> int | None:
    return value if type(value) is int and 0 <= value < 2**62 else None


MAX_COST_NANOS = usd_to_nanos("1000000")
"""No single call costs this much, so a higher bill is a mistake and is not believed."""


def billing_source(usage: dict[str, Any]) -> str | None:
    """Who OpenCode says paid for a call: "go", "go-plus", "free", "balance" or "byok"."""
    said = usage.get("opencode")
    source = said.get("billing_source") if isinstance(said, dict) else None
    return source.strip()[:40].replace("\x00", "") or None if isinstance(source, str) else None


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
        keep(body, known, "body", ignored)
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
        # A null optional field means it was not sent. Keep nested nulls, which can be data.
        for name in [name for name, value in body.items() if value is None]:
            del body[name]
        return sorted(set(ignored))

    def _check_tools(self, body: Json, ignored: list[str]) -> None:
        tools = list_of(body.get("tools") or [], "tools")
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
        ignored += [_dropped(t) for t in lost]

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
        return effort_name((body.get("reasoning") or {}).get("effort"))

    def has_effort(self, body: Json) -> bool:
        """Whether the caller already said how hard the model should think, in any way."""
        asked = body.get("reasoning") or {}
        return any(asked.get(name) is not None for name in ("effort", "max_tokens", "enabled"))

    def set_effort(self, body: Json, effort: str) -> None:
        body["reasoning"] = {**(body.get("reasoning") or {}), "effort": effort}

    def fit_thinking(self, body: Json, limit: int) -> None:
        """Keep a thinking budget under the output limit, as every maker requires."""
        asked = body.get("reasoning") or {}
        if (smaller := smaller_budget(asked.get("max_tokens"), limit)) is not None:
            body["reasoning"] = {**asked, "max_tokens": smaller}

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

    # What may be passed on to the caller. Whatever these do not recognise is taken to be a
    # provider's error, which may name an account.
    def is_reply(self, said: Any) -> bool:
        """Whether a whole reply is a normal one, with no error in it."""
        raise NotImplementedError

    def is_event(self, name: bytes | None, said: Any) -> bool:
        """Whether one event's data, under this event name, is part of a normal stream."""
        raise NotImplementedError

    def read_event(self, data: bytes, outcome: Outcome) -> None:
        if data != b"[DONE]":  # Only Chat ends with it; elsewhere it says nothing.
            self.read(json.loads(data, parse_float=Decimal), outcome)

    def token_usage(
        self, outcome: Outcome
    ) -> tuple[int | None, int | None, int | None, int | None] | None:
        """Input, output, cache-read and cache-write tokens, when the reply states them."""
        return None

    def cache_write_lifetimes(self, outcome: Outcome) -> tuple[int | None, int | None] | None:
        """(five-minute, one-hour) cache-write tokens when the reply splits them, else None."""
        return None

    def usage(self, outcome: Outcome) -> Usage | None:
        """The recorded usage, or None if the reply gave no cost."""
        raise NotImplementedError


def effort_name(value: Any) -> str | None:
    """Only a plain word, because it is stored. Anything else is the provider's to refuse."""
    return value if isinstance(value, str) and re.fullmatch(r"[a-z]{1,20}", value) else None


def smaller_budget(budget: Any, limit: int) -> int | None:
    """A smaller budget that leaves room for an answer, or None if this one is fine."""
    if type(budget) is not int or budget < limit:
        return None
    return limit - 1000 if limit > 2100 else max(1, limit - 1)


def dump(event: Json) -> bytes:
    return json.dumps(event, separators=(",", ":")).encode()


def reasoning(body: Json, ignored: list[str]) -> None:
    if body.get("reasoning") is not None:
        allowed = ("effort", "max_tokens", "exclude", "enabled", "summary")
        keep(body["reasoning"], allowed, "reasoning", ignored)


def file(value: Any, name: str, where: str) -> None:
    if not isinstance(value, dict) or not isinstance(value.get(name), str):
        raise invalid(f"{where}: send the file itself as '{name}'; stored files are not supported")
