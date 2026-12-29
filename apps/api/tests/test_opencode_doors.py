"""OpenCode's lists say which request formats each model answers in. We must wire all of ours.

`recorded/opencode_*_doors.json` are copies of the public model lists (ids and addresses only),
taken 2026-12-27. Refresh them when OpenCode adds a model family.
"""

import json
from pathlib import Path

import httpx
import pytest

from heimdall_api.adapters import adapter_for, route_for
from heimdall_api.choosing import _base_url_matches
from heimdall_api.connections import BY_ID
from heimdall_api.formats import FORMATS
from heimdall_api.formats.base import Format, Outcome
from heimdall_api.sources.opencode import _doors

RECORDED = Path(__file__).parent / "recorded"
LISTS = {"opencode-go": "opencode_go_doors.json", "opencode-zen": "opencode_zen_doors.json"}
NAMES = {"chat": "chat_completions", "messages": "messages", "responses": "responses"}
# Formats Heimdall does not take from callers. Anything else on a list must be declared.
NOT_OURS = frozenset(
    "generate_content interactions systemone embeddings live images speech transcriptions"
    " videos".split()
)


def doors_of(provider: str) -> list[tuple[str, str, str]]:
    listed = json.loads((RECORDED / LISTS[provider]).read_text())["data"]
    return [(m["id"], door.format, door.base_url) for m in listed for door in _doors(m["api"])]


@pytest.mark.parametrize("provider", sorted(LISTS))
def test_every_listed_format_is_declared_at_its_listed_address(provider: str) -> None:
    ours = BY_ID[provider]
    for model, name, address in doors_of(provider):
        if name in NOT_OURS:
            continue
        assert name in ours.formats, f"{model} is offered in {name}, which is not wired"
        assert _base_url_matches(address, ours.url_for(name)), (model, name, address)


@pytest.mark.parametrize("provider", sorted(LISTS))
@pytest.mark.parametrize("fmt", FORMATS, ids=lambda f: f.name)
async def test_each_format_is_sent_to_the_listed_address(provider: str, fmt: Format) -> None:
    seen: list[httpx.Request] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, content=b"{}")

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    route = route_for(provider, "test-key-not-real-0001", session="conversation-1")
    upstream = await adapter_for(client, route, 30.0).open(
        fmt, b'{"model":"m","provider":{}}', stream=True, sent=None
    )
    await upstream.reply.aclose()
    listed = {address for _, name, address in doors_of(provider) if name == NAMES[fmt.name]}
    assert len(listed) == 1
    assert str(seen[0].url) == listed.pop() + fmt.path
    assert seen[0].headers["authorization"] == "Bearer test-key-not-real-0001"
    assert seen[0].headers["x-opencode-session"] == "conversation-1"
    # OpenCode's Go rules ask a client to name itself, not its HTTP library.
    assert seen[0].headers["user-agent"].startswith("heimdall")
    assert seen[0].content == b'{"model":"m"}'
    assert ("anthropic-version" in seen[0].headers) == (fmt.name == "messages")


SPENT = {"cost": 0, "opencode": {"billing_source": "go", "allowance": 0.001}}


@pytest.mark.parametrize(
    ("name", "events"),
    [
        (
            "messages",
            [
                {
                    "type": "message_start",
                    "message": {"model": "m", "usage": {"input_tokens": 10, "output_tokens": 1}},
                },
                {"type": "message_delta", "delta": {}, "usage": {"output_tokens": 5, **SPENT}},
                {"type": "message_stop"},
            ],
        ),
        (
            "responses",
            [
                {
                    "type": "response.completed",
                    "response": {
                        "model": "m",
                        "usage": {"input_tokens": 10, "output_tokens": 5, **SPENT},
                    },
                }
            ],
        ),
    ],
)
def test_usage_and_who_paid_are_read(name: str, events: list[dict[str, object]]) -> None:
    fmt = next(f for f in FORMATS if f.name == name)
    outcome = Outcome()
    for event in events:
        assert fmt.is_event(None, event)
        fmt.read_event(json.dumps(event).encode(), outcome)
    usage = fmt.usage(outcome)
    assert usage is not None
    assert (usage.cost_nanos, usage.input_tokens, usage.output_tokens) == (0, 10, 5)
    assert usage.billing_source == "go"
    assert outcome.finished
