"""Google counts thinking tokens in total_tokens only; they are billed as output."""

import json
from typing import Any

import pytest

from heimdall_api.costs import TokenPrice, cost_of
from heimdall_api.formats.base import Outcome
from heimdall_api.formats.chat import Chat

PRICE = TokenPrice(input=1_000_000, output=10_000_000, cache_read=100_000, cache_write=1_000_000)


def usage(prompt: int, completion: int, total: int, cached: int = 0) -> dict[str, Any]:
    return {
        "prompt_tokens": prompt,
        "completion_tokens": completion,
        "total_tokens": total,
        "prompt_tokens_details": {"cached_tokens": cached},
    }


def read(model: str, used: dict[str, Any], *, stream: bool) -> Outcome:
    outcome = Outcome()
    choice = {"index": 0, "finish_reason": "stop"}
    reply: dict[str, Any] = {"model": model, "choices": [choice], "usage": used}
    if stream:
        reply["object"] = "chat.completion.chunk"
        Chat().read_event(json.dumps(reply).encode(), outcome)
        Chat().read_event(b"[DONE]", outcome)
    else:
        reply["object"] = "chat.completion"
        Chat().read(reply, outcome)
    assert outcome.finished
    return outcome


@pytest.mark.parametrize("stream", (False, True))
@pytest.mark.parametrize("model", ("gemini-2.5-flash", "models/gemini-2.5-flash"))
def test_thinking_only_in_the_total_is_billed_as_output(model: str, stream: bool) -> None:
    found = cost_of(Chat(), read(model, usage(100, 20, 620, cached=40), stream=stream), PRICE)
    assert found is not None
    assert (found.input_tokens, found.output_tokens, found.cache_read_tokens) == (100, 520, 40)
    assert found.cost_nanos == 60 * 1 + 520 * 10 + 4  # fresh, output, cached


@pytest.mark.parametrize("stream", (False, True))
@pytest.mark.parametrize(
    ("model", "used", "output"),
    (
        # Thinking already inside the completion count is not added again.
        ("gemini-2.5-flash", usage(100, 520, 620), 520),
        # A total smaller than its parts never lowers the bill.
        ("gemini-2.5-flash", usage(100, 520, 300), 520),
        # Other providers are read as before.
        ("google/gemini-2.5-flash", usage(100, 20, 620), 20),
        ("gpt-5", usage(100, 20, 620), 20),
    ),
)
def test_completion_count_is_otherwise_kept(
    model: str, used: dict[str, Any], output: int, stream: bool
) -> None:
    found = Chat().token_usage(read(model, used, stream=stream))
    assert found is not None
    assert found[1] == output
