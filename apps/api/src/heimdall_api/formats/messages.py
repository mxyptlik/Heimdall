"""Anthropic Messages."""

from dataclasses import dataclass
from typing import Any

from .. import signs
from ..errors import Billed, invalid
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
    effort_name,
    keep,
    list_of,
    media_mark,
    plain,
    reply_mark,
    said,
    smaller_budget,
)


@dataclass(frozen=True)
class _WriteCounts:
    total: int | None
    five: int | None
    hour: int | None
    malformed: bool = False


_EVENTS = (
    "message_start",
    "content_block_start",
    "content_block_delta",
    "content_block_stop",
    "message_delta",
    "message_stop",
    "ping",
)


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
        keep(tool, (*allowed, "eager_input_streaming"), "tools", ignored)

    def check_input(self, body: Json, ignored: list[str]) -> None:
        blocks(body.get("system"), ("text",), "system")
        messages = list_of(body.get("messages"), "messages")
        if not messages:
            raise invalid("messages must not be empty")
        media = ("text", "image", "document", "search_result")
        kinds = (*media, "thinking", "redacted_thinking", "tool_use", "tool_result")
        for message in messages:
            if message.get("role") not in ("user", "assistant", "system"):
                raise invalid("messages: unknown role")
            for block in blocks(message.get("content"), kinds, "messages"):
                if block["type"] == "tool_use" and not isinstance(block.get("id"), str):
                    raise invalid("messages: a tool call needs its id")
                if block["type"] == "tool_result":
                    if not isinstance(block.get("tool_use_id"), str):
                        raise invalid("messages: a tool result needs its tool_use_id")
                    blocks(block.get("content"), media, "messages.tool_result")
        if body.get("output_config") is None:
            body.pop("output_config", None)
        else:
            keep(body["output_config"], ("effort", "format"), "output_config", ignored)
        if body.get("context_management") is not None:
            edits = keep(body["context_management"], ("edits",), "context_management", ignored)
            listed = list_of(edits.get("edits") or [], "context_management.edits")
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
                    blocks(block.get("content"), ("text",), "messages.search_result")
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
        users = [plain(m.get("content")) for m in asked]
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
            first_user_media=media_mark(asked),
            last_user_text=next((t for t in reversed(users) if t.strip()), ""),
            earlier=earlier(messages),
            assistant_turns=sum(m["role"] == "assistant" for m in messages),
            tool_results=len(results),
            tool_errors=sum(b.get("is_error") is True for b in results),
            tool_result_last=any(blocks[last + 1 :]),
            first_reply=reply_mark(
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
            untranslatable=bridge.blocker("messages", body),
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
                    found.append(signs.result(plain(b.get("content")), marked))
            found += said(m["role"], m.get("content"))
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
        return effort_name((body.get("output_config") or {}).get("effort"))

    def fit_thinking(self, body: Json, limit: int) -> None:
        thinking = body.get("thinking")
        budget = thinking.get("budget_tokens") if isinstance(thinking, dict) else None
        if (smaller := smaller_budget(budget, limit)) is not None:
            body["thinking"] = {**body["thinking"], "budget_tokens": smaller}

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
        return b"event: error\ndata: " + dump(body) + b"\n\n"

    def is_reply(self, said: Any) -> bool:
        return (
            isinstance(said, dict) and said.get("type") == "message" and said.get("error") is None
        )

    def is_event(self, name: bytes | None, said: Any) -> bool:
        if not isinstance(said, dict) or said.get("error") is not None:
            return False
        kind, message = said.get("type"), said.get("message")
        if kind not in _EVENTS or name not in (None, str(kind).encode()):
            return False
        return not isinstance(message, dict) or message.get("error") is None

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
                if kind == "message_start":  # a delta that came first stays the later report
                    outcome.usage = self._merge_usage(found, outcome.usage)
                else:
                    outcome.usage = self._merge_usage(outcome.usage, found)
            outcome.cut_off |= source.get("stop_reason") == "max_tokens"
        delta = data.get("delta") if kind == "message_delta" else None
        if isinstance(delta, dict):
            outcome.cut_off |= delta.get("stop_reason") == "max_tokens"
        if kind in ("message_stop", "message"):
            outcome.finished = True

    @staticmethod
    def _merge_usage(earlier: Json, later: Json) -> Json:
        """Fold a later stream report into an earlier one.

        Counts are replaced, never maximised, so tokens revised downwards or moved between
        fields are not billed twice. A malformed or absent count replaces nothing. A zero is
        taken as a placeholder unless the other input counts rose, which shows that the tokens
        moved. Output never drops to zero.
        """
        if not earlier:
            return dict(later)
        merged = {**earlier, **later}
        inputs = ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")

        def rose(but: tuple[str, ...]) -> bool:
            pairs = [(count(earlier.get(k)), count(later.get(k))) for k in inputs if k not in but]
            gained = [new - (old or 0) for old, new in pairs if new is not None]
            return sum(gained) > 0

        for key in (*inputs[:2], "output_tokens"):
            old, new = count(earlier.get(key)), count(later.get(key))
            if key in earlier and old is not None:
                if new is None or (new == 0 < old and (key == "output_tokens" or not rose((key,)))):
                    merged[key] = earlier[key]
        Messages._merge_writes(earlier, later, merged, rose(inputs[2:]))
        return merged

    @staticmethod
    def _merge_writes(earlier: Json, later: Json, merged: Json, moved: bool) -> None:
        """Merge the cache-write total and its lifetime breakdown as one report."""
        total_key, split_key = "cache_creation_input_tokens", "cache_creation"
        keys = ("ephemeral_5m_input_tokens", "ephemeral_1h_input_tokens")
        known = Messages._write_counts(earlier)
        total = count(later.get(total_key))
        split = later.get(split_key)
        before = earlier.get(split_key)

        def keep_earlier(key: str) -> None:
            if key in earlier:
                merged[key] = earlier[key]
            else:
                merged.pop(key, None)

        if total is None and count(earlier.get(total_key)) is not None:
            keep_earlier(total_key)
        given = [later[total_key]] if total_key in later else []
        if isinstance(split, dict):
            given += [split[k] for k in keys if k in split]
        zero_only = (split is None or isinstance(split, dict)) and all(count(v) == 0 for v in given)
        if given and zero_only and (known.total or 0) > 0:
            if moved:
                merged[total_key] = 0
                merged.pop(split_key, None)
            else:
                keep_earlier(total_key)
                keep_earlier(split_key)
            return

        if split is None:
            keep_earlier(split_key)
            # A revised total without a breakdown: one-hour writes are the last to shrink.
            if total is not None and known.five is not None and known.hour is not None:
                if total != known.total:
                    grew = total > (known.total or 0)
                    hour = total - known.five if grew else min(known.hour, total)
                    merged[split_key] = dict(zip(keys, (total - hour, hour), strict=True))
            return
        old = before if isinstance(before, dict) else {}
        old_hour = count(old.get(keys[1])) or 0
        if not isinstance(split, dict):
            if old_hour > 0:
                keep_earlier(split_key)
            return

        # A malformed value yields to an earlier positive count, and to nothing weaker.
        found = {
            k: old[k] if count(v) is None and (count(old.get(k)) or 0) > 0 else v
            for k, v in split.items()
        }
        unreadable = any(k in found and count(found[k]) is None for k in keys)
        explicit = sum(count(found.get(k)) or 0 for k in keys)
        limit = total if total is not None else known.total
        for key in keys:
            if key in found or key not in old:
                continue
            value = count(old[key])
            # Never fill a five-minute count beside an unreadable one-hour count.
            if unreadable and key == keys[0]:
                continue
            if value is not None and limit is not None:
                found[key] = min(value, max(limit - explicit, 0))
                explicit += found[key]
            else:
                found[key] = old[key]
        merged[split_key] = found
        if total is None and all(count(split.get(k)) is not None for k in keys):
            merged[total_key] = explicit

    @staticmethod
    def _write_counts(usage: Json) -> _WriteCounts:
        """Total, five-minute and one-hour cache-write tokens.

        An explicit `cache_creation` breakdown wins over its top-level total. If both explicit
        fields are present and sum to less than the top-level total, the unexplained residual
        is billed as one-hour writes, the more expensive lifetime. If only one field is
        present, the remaining reported tokens belong to the missing lifetime. A malformed
        explicit breakdown never falls back to pricing the whole total at the five-minute
        price: valid siblings are kept and unresolved tokens are billed as one-hour writes.
        A malformed breakdown with no reported total makes the cost unknown. Without any
        breakdown, the top-level total remains a standard five-minute write.
        """
        reported = count(usage.get("cache_creation_input_tokens"))
        breakdown = usage.get("cache_creation")
        if breakdown is None:
            return _WriteCounts(reported, None, None)
        if not isinstance(breakdown, dict):
            if reported is None:
                return _WriteCounts(None, None, None, malformed=True)
            return _WriteCounts(reported, 0, reported)
        five_present = "ephemeral_5m_input_tokens" in breakdown
        hour_present = "ephemeral_1h_input_tokens" in breakdown
        if not five_present and not hour_present:
            return _WriteCounts(reported, None, None)
        five = count(breakdown.get("ephemeral_5m_input_tokens")) if five_present else None
        hour = count(breakdown.get("ephemeral_1h_input_tokens")) if hour_present else None
        five_invalid = five_present and five is None
        hour_invalid = hour_present and hour is None
        if five_invalid or hour_invalid:
            if reported is None:
                return _WriteCounts(None, None, None, malformed=True)
            known_five = five or 0
            known_hour = hour or 0
            total = max(reported, known_five + known_hour)
            residual = total - known_five - known_hour
            return _WriteCounts(total, known_five, known_hour + residual)
        if five_present and hour_present:
            explicit_five = five or 0
            explicit_hour = hour or 0
            total = explicit_five + explicit_hour
            if reported is not None and reported > total:
                explicit_hour += reported - total
                total = reported
            return _WriteCounts(total, explicit_five, explicit_hour)
        if five_present:
            explicit_five = five or 0
            explicit_hour = 0
            if reported is not None and reported > explicit_five:
                explicit_hour = reported - explicit_five
                total = reported
            else:
                total = explicit_five
            return _WriteCounts(total, explicit_five, explicit_hour)
        explicit_hour = hour or 0
        explicit_five = 0
        if reported is not None and reported > explicit_hour:
            explicit_five = reported - explicit_hour
            total = reported
        else:
            total = explicit_hour
        return _WriteCounts(total, explicit_five, explicit_hour)

    def cache_write_lifetimes(self, outcome: Outcome) -> tuple[int | None, int | None] | None:
        counts = self._write_counts(outcome.usage)
        if counts.malformed or counts.five is None or counts.hour is None:
            return None
        return (counts.five, counts.hour)

    def token_usage(
        self, outcome: Outcome
    ) -> tuple[int | None, int | None, int | None, int | None] | None:
        counts = self._write_counts(outcome.usage)
        if counts.malformed:
            return None
        read = count(outcome.usage.get("cache_read_input_tokens"))
        write = counts.total
        fresh = count(outcome.usage.get("input_tokens"))
        output_tokens = count(outcome.usage.get("output_tokens"))
        if fresh is None and output_tokens is None:
            return None
        total = None if fresh is None else fresh + (read or 0) + (write or 0)
        return (total, output_tokens, read, write)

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
