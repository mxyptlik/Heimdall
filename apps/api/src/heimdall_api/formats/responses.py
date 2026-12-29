"""OpenAI Responses."""

from typing import Any

from .. import signs
from ..errors import invalid
from ..ledger import Usage
from ..signs import Step
from . import bridge
from .base import (
    MOST_MESSAGES,
    Format,
    Json,
    Media,
    Outcome,
    Turns,
    billing_source,
    blocks,
    clean_text,
    cost_nanos,
    count,
    dump,
    earlier,
    file,
    keep,
    list_of,
    media_mark,
    plain,
    reasoning,
    reply_mark,
    said,
)


def _normal(reply: Json) -> bool:
    return reply.get("error") is None and reply.get("status") != "failed"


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
        keep(tool, allowed, "tools", ignored)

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
        reasoning(body, ignored)
        if isinstance(body.get("input"), str):
            return
        items = list_of(body.get("input"), "input")
        if not items:
            raise invalid("input must not be empty")
        texts = ("input_text", "output_text", "refusal", "input_image", "input_file")
        for item in items:
            kind = item.get("type", "message")
            if kind == "message":
                blocks(item.get("content"), texts, "input")
            elif kind in ("function_call", "custom_tool_call"):
                if not isinstance(item.get("call_id"), str):
                    raise invalid("input: a tool call needs its call_id")
            elif kind in ("function_call_output", "custom_tool_call_output"):
                if not isinstance(item.get("call_id"), str):
                    raise invalid("input: a tool result needs its call_id")
                blocks(item.get("output"), texts, "input")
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
                        file(block, "file_url" if block.get("file_url") else "file_data", "input")
                        found.file(block.get("file_data"))
        return found

    def turns(self, body: Json) -> Turns:
        given = body["input"]
        items = [{"role": "user", "content": given}] if isinstance(given, str) else given
        kinds = [i.get("type", "message") for i in items]
        asked = [i for i in items if i.get("type", "message") == "message"]
        asked = [i for i in asked if i.get("role") == "user"]
        users = [plain(i.get("content")) for i in asked]
        outputs = ("function_call_output", "custom_tool_call_output")
        calls = ("function_call", "custom_tool_call")
        made = (*calls, "reasoning")
        talk = ("user", "assistant")
        pairs = list(zip(kinds, items, strict=True))
        shape = (body.get("text") or {}).get("format") or {}
        media = self.media(body)
        return Turns(
            first_user_text=users[0] if users else "",
            first_user_media=media_mark(asked),
            last_user_text=next((t for t in reversed(users) if t.strip()), ""),
            earlier=earlier([i for k, i in pairs if k == "message"]),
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
            first_reply=reply_mark(
                [i for k, i in pairs if k in calls or (k == "message" and i.get("role") in talk)],
                lambda i: [i.get("call_id")] if i.get("type") in calls else [],
            ),
            steps=self._steps(items, [t.get("name") for t in body.get("tools") or []]),
            tools=len(body.get("tools") or []),
            json_schema=shape.get("type") == "json_schema",
            needs=frozenset(media.needs),
            images=media.images,
            media_bytes=media.sent_bytes,
            untranslatable=bridge.blocker("responses", body),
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
                found.append(signs.result(plain(i.get("output"))))
            elif kind == "message":
                found += said(str(i.get("role")), i.get("content"))
        return tuple(found)

    def error_event(self, code: str, message: str) -> bytes:
        error = {"code": code, "message": message, "billed": "maybe"}
        body = {"type": "response.failed", "response": {"status": "failed", "error": error}}
        return b"event: response.failed\ndata: " + dump(body) + b"\n\n"

    def is_reply(self, said: Any) -> bool:
        return isinstance(said, dict) and said.get("object") == "response" and _normal(said)

    def is_event(self, name: bytes | None, said: Any) -> bool:
        kind = said.get("type") if isinstance(said, dict) else None
        if not isinstance(kind, str) or name not in (None, kind.encode()):
            return False
        typed = kind.startswith("response.") and not kind.endswith((".failed", ".error"))
        if not (typed or kind in ("keepalive", "ping")):
            return False
        reply = said.get("response")
        return said.get("error") is None and (not isinstance(reply, dict) or _normal(reply))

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

    def token_usage(
        self, outcome: Outcome
    ) -> tuple[int | None, int | None, int | None, int | None] | None:
        details = outcome.usage.get("input_tokens_details")
        details = details if isinstance(details, dict) else {}
        input_tokens = count(outcome.usage.get("input_tokens"))
        output_tokens = count(outcome.usage.get("output_tokens"))
        cached = count(details.get("cached_tokens"))
        written = count(details.get("cache_write_tokens"))
        if input_tokens is None and output_tokens is None:
            return None
        return (input_tokens, output_tokens, cached, written)

    def usage(self, outcome: Outcome) -> Usage | None:
        cost = cost_nanos(outcome.usage.get("cost"))
        if cost is None:
            return None
        tokens = self.token_usage(outcome)
        if tokens is None:
            return None
        return Usage(
            cost_nanos=cost,
            served_model=outcome.served_model,
            input_tokens=tokens[0],
            output_tokens=tokens[1],
            cache_read_tokens=tokens[2],
            cache_write_tokens=tokens[3],
            billing_source=billing_source(outcome.usage),
        )
