"""OpenAI Chat."""

from typing import Any

from .. import signs
from ..errors import invalid
from ..ledger import Usage
from ..signs import Step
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
    effort_name,
    file,
    keep,
    list_of,
    media_mark,
    plain,
    reasoning,
    reply_mark,
    said,
)


def _normal(said: Json) -> bool:
    """No error beside the answer or inside a choice."""
    choices = said.get("choices")
    if said.get("error") is not None or not (choices is None or isinstance(choices, list)):
        return False
    return all(
        isinstance(c, dict) and c.get("error") is None and c.get("finish_reason") != "error"
        for c in choices or ()
    )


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
        if any(t.get("type") == "custom" for t in list_of(body.get("tools") or [], "tools")):
            raise invalid("tools: 'custom' tools work in /v1/responses; here, send functions")
        super()._check_tools(body, ignored)

    def check_tool(self, tool: Json, ignored: list[str]) -> None:
        keep(tool, ("type", "function", "cache_control"), "tools", ignored)
        inner = ("name", "description", "parameters", "strict")
        keep(tool.get("function"), inner, "tools", ignored)

    def check_input(self, body: Json, ignored: list[str]) -> None:
        messages = list_of(body.get("messages"), "messages")
        if not messages:
            raise invalid("messages must not be empty")
        for message in messages:
            role = message.get("role")
            if role not in ("system", "developer", "user", "assistant", "tool"):
                raise invalid("messages: unknown role")
            blocks(message.get("content"), ("text", "refusal", "image_url", "file"), "messages")
            # Notes from an earlier reply. They can carry whole files, and no model needs them.
            if message.pop("annotations", None):
                ignored.append("messages.annotations")
            for name in ("audio", "images", "function_call"):
                if message.get(name) is not None:
                    raise invalid(f"messages: '{name}' is not supported")
            for call in list_of(message.get("tool_calls") or [], "messages.tool_calls"):
                if not isinstance(call.get("id"), str) or not isinstance(
                    call.get("function"), dict
                ):
                    raise invalid("messages.tool_calls: each call needs an id and a function")
            if role == "tool" and not isinstance(message.get("tool_call_id"), str):
                raise invalid("messages: a tool result needs its tool_call_id")
        reasoning(body, ignored)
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
                    file(block.get("file"), "file_data", "messages")
                    found.file(block["file"].get("file_data"))
        return found

    def turns(self, body: Json) -> Turns:
        messages = body["messages"]
        media = self.media(body)
        asked = [m for m in messages if m["role"] == "user"]
        users = [plain(m.get("content")) for m in asked]
        results = sum(m["role"] == "tool" for m in messages)
        shape = body.get("response_format")
        return Turns(
            first_user_text=users[0] if users else "",
            first_user_media=media_mark(asked),
            last_user_text=next((t for t in reversed(users) if t.strip()), ""),
            earlier=earlier(messages),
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
            first_reply=reply_mark(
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
                found.append(signs.result(plain(m.get("content"))))
                continue
            found += said(m["role"], m.get("content"))
            for made in m.get("tool_calls") or []:
                asked = made.get("function") or {}
                found.append(signs.call(asked.get("name"), asked.get("arguments"), tools))
        return tuple(found)

    def effort(self, body: Json) -> str | None:
        return effort_name(body.get("reasoning_effort")) or super().effort(body)

    def has_effort(self, body: Json) -> bool:
        return super().has_effort(body) or body.get("reasoning_effort") is not None

    @staticmethod
    def for_openai(body: Json) -> bool:
        """Rename what OpenAI's own API calls differently. True if anything changed.

        The output limit keeps its value, so holds and billing still describe it.
        """
        changed = False
        if "max_tokens" in body:
            body["max_completion_tokens"] = body.pop("max_tokens")
            changed = True
        asked = body.get("reasoning")
        # Without an effort there is nothing to translate, so OpenAI gets to refuse it.
        if isinstance(asked, dict) and asked.get("effort") is not None:
            del body["reasoning"]
            if body.get("reasoning_effort") is None:
                body["reasoning_effort"] = asked["effort"]
            changed = True
        return changed

    def error_event(self, code: str, message: str) -> bytes:
        body = {
            "object": "chat.completion.chunk",
            "error": {"code": code, "message": message, "billed": "maybe"},
            "choices": [{"index": 0, "delta": {"content": ""}, "finish_reason": "error"}],
        }
        return b"data: " + dump(body) + b"\n\n"

    def is_reply(self, said: Any) -> bool:
        return isinstance(said, dict) and bool(said.get("choices")) and _normal(said)

    def is_event(self, name: bytes | None, said: Any) -> bool:
        if name not in (None, b"message") or not isinstance(said, dict):
            return False
        chunk = isinstance(said.get("choices"), list) or isinstance(said.get("usage"), dict)
        return chunk and _normal(said)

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
            outcome.finished = outcome.finished or bool(choices)

    def token_usage(
        self, outcome: Outcome
    ) -> tuple[int | None, int | None, int | None, int | None] | None:
        details = outcome.usage.get("prompt_tokens_details")
        details = details if isinstance(details, dict) else {}
        input_tokens = count(outcome.usage.get("prompt_tokens"))
        output_tokens = count(outcome.usage.get("completion_tokens"))
        cached = count(details.get("cached_tokens"))
        written = count(details.get("cache_write_tokens"))
        if input_tokens is None and output_tokens is None:
            return None
        total = count(outcome.usage.get("total_tokens"))
        if (
            input_tokens is not None
            and output_tokens is not None
            and total is not None
            and _google_direct(outcome.served_model)
        ):
            # Google can count thinking only in the total. Cached tokens are part of the
            # prompt, and thinking already in the completion makes the two numbers equal.
            output_tokens = max(output_tokens, total - input_tokens)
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


def _google_direct(model: str | None) -> bool:
    """A model named as Google's own endpoint names it. Routers write "google/..."."""
    return (model or "").removeprefix("models/").startswith(("gemini-", "gemma-"))
