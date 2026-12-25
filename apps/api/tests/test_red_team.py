"""What the red team broke on 2026-12-23, kept from breaking again.

Each test failed before its fix.
"""

import asyncio
import json
import uuid
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx
import pytest

from heimdall_api import db
from heimdall_api.access import Access, Limits
from heimdall_api.config import ConfigError, load_settings
from heimdall_api.effort import LONG_THINKING
from heimdall_api.errors import ApiError
from heimdall_api.formats import FORMATS, cost_nanos
from heimdall_api.guard import MOST_PARTS, refuse_too_many_parts
from heimdall_api.ledger import Hold, KeyRevoked, Ledger, Session
from heimdall_api.live import LiveRouter
from heimdall_api.preferences import Preferences, check
from heimdall_api.routing import Pin, session_keys
from heimdall_api.secret import make_secret
from heimdall_api.sse import Splitter

from .conftest import CHAT, Database, Gateway, Start, Upstream, launch, new_database
from .test_live import CHEAP, STRONG, catalog, router  # noqa: F401 - used as fixtures
from .test_step3 import asking
from .test_step4 import (  # noqa: F401 - some are used as fixtures
    SignIn,
    address,
    browser,
    gateway,
    new_key,
    new_workspace,
    signed_in,
)

type Json = dict[str, Any]
ANY = Preferences()
CHAT_FORM, MESSAGES_FORM, RESPONSES_FORM = (
    next(f for f in FORMATS if f.name == name) for name in ("chat", "messages", "responses")
)
TOOL = {"type": "function", "function": {"name": "sh", "parameters": {"type": "object"}}}
CALL = {
    "role": "assistant",
    "content": None,
    "tool_calls": [{"id": "c1", "type": "function", "function": {"name": "sh", "arguments": "{}"}}],
}
RESULT = {"role": "tool", "tool_call_id": "c1", "content": "ok"}


def user(content: Any) -> Json:
    return {"role": "user", "content": content}


def said(text: str) -> Json:
    return {"role": "assistant", "content": text}


# --- Staying on one model -----------------------------------------------------------------


def test_a_reminder_after_a_tool_result_is_still_the_middle_of_a_tool_call() -> None:
    chat = [user("go"), CALL, RESULT]
    use = {"role": "assistant", "content": [{"type": "tool_use", "id": "t", "name": "sh"}]}
    result = user([{"type": "tool_result", "tool_use_id": "t", "content": "ok"}])
    call = {"type": "function_call", "call_id": "c", "name": "sh", "arguments": "{}"}
    output = {"type": "function_call_output", "call_id": "c", "output": "ok"}
    for fmt, field, steps in (
        (CHAT_FORM, "messages", chat),
        (MESSAGES_FORM, "messages", [user("go"), use, result]),
        (RESPONSES_FORM, "input", [user("go"), call, output]),
    ):
        for more, inside in (
            ([], True),
            ([user("reminder: be brief")], True),
            ([said("done"), user("next")], False),
        ):
            assert fmt.turns({field: [*steps, *more]}).tool_result_last is inside, fmt.name


def test_conversations_that_open_alike_part_after_the_first_answer() -> None:
    def keys(*messages: Json, own: str | None = None) -> list[bytes]:
        return session_keys(own, None, CHAT_FORM.turns({"messages": list(messages)}))

    opening = keys(user("hi"))
    one, two = keys(user("hi"), said("Hello A")), keys(user("hi"), said("Hello B"))
    assert one[0] != two[0]
    assert one[1] == two[1] == opening[0]  # how the second request finds the first
    assert keys(user("hi"), said("Hello A"), user("more"))[0] == one[0]
    # A greeting comes before the first message, so it is not an answer to it.
    assert not CHAT_FORM.turns({"messages": [said("Welcome!"), user("hi")]}).first_reply
    # A conversation with a name of its own needs no message to be recognised by.
    assert keys(user("10:01 go"), own="a") == keys(user("later"), said("x"), own="a")


def test_photos_tell_conversations_apart() -> None:
    def key(data: str) -> bytes:
        photo = {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{data}"}}
        return session_keys(None, None, CHAT_FORM.turns({"messages": [user([photo])]}))[0]

    assert key("AAAA") == key("AAAA") != key("BBBB")


def test_money_held_for_a_moment_does_not_move_an_open_tool_call(
    router: LiveRouter,  # noqa: F811
) -> None:
    asked = asking(assistant_turns=1, tool_result_last=True, output_limit=8000)
    pin = Pin(STRONG, "low", None, 5)
    with pytest.raises(ApiError) as caught:
        router.decide(asked, pin, ANY, None, left_nanos=20_000_000, busy_nanos=10**12)
    assert (caught.value.status, caught.value.code) == (429, "BUDGET_BUSY")
    # Money that is really spent does not come back, so then it moves.
    found = router.decide(asked, pin, ANY, None, left_nanos=20_000_000, busy_nanos=0)
    assert found.session == "switched"


# --- Effort -------------------------------------------------------------------------------


@pytest.mark.parametrize("effort", ["none", "minimal", "medium", "max"])
@pytest.mark.parametrize("setting", ["best", "balanced", "save"])
def test_the_callers_effort_goes_to_a_model_that_accepts_it(
    router: LiveRouter,  # noqa: F811
    effort: str,
    setting: Any,
) -> None:
    found = router.decide(
        asking(task="write-code", effort=effort), None, Preferences(setting=setting)
    )
    accepts = router._catalog.models[found.choice.model].efforts
    assert found.choice.effort == effort and effort in accepts
    assert found.record["effort"] == effort


def test_a_short_answer_never_gets_long_or_unnamed_thinking(
    router: LiveRouter,  # noqa: F811
) -> None:
    for setting in ("best", "balanced", "save"):
        asked = asking(task="change-codebase", output_limit=4000)
        choice = router.decide(asked, None, Preferences(setting=setting)).choice
        assert choice.effort not in LONG_THINKING
        assert choice.effort is not None or not router._catalog.models[choice.model].efforts


def test_hiding_the_thinking_is_not_choosing_an_effort() -> None:
    for extra in ({"exclude": True}, {}, {"summary": "auto"}):
        body: Json = {"reasoning": extra}
        assert not CHAT_FORM.has_effort(body)
        CHAT_FORM.set_effort(body, "high")
        assert body["reasoning"] == {**extra, "effort": "high"}
    assert CHAT_FORM.has_effort({"reasoning": {"max_tokens": 5}})
    # It is stored, so only a plain word counts as the name of an effort.
    assert CHAT_FORM.effort({"reasoning_effort": "high"}) == "high"
    assert CHAT_FORM.effort({"reasoning_effort": "a\x00b"}) is None


def test_a_thinking_budget_stays_under_the_limit_that_is_sent() -> None:
    body: Json = {"thinking": {"type": "enabled", "budget_tokens": 100_000}}
    MESSAGES_FORM.fit_thinking(body, 64_000)
    assert body["thinking"]["budget_tokens"] < 64_000
    MESSAGES_FORM.fit_thinking(body, 128_000)
    assert body["thinking"]["budget_tokens"] < 64_000  # one that fits is left alone


# --- Odd input ----------------------------------------------------------------------------


def test_only_the_length_of_text_counts_as_text() -> None:
    def sent(kind: str) -> int:
        data = f"data:{kind};base64,{'x' * 1000}"
        block = {"type": "file", "file": {"filename": "a", "file_data": data}}
        return CHAT_FORM.turns({"messages": [user([block])]}).media_bytes

    assert sent("application/pdf") > 1000
    assert sent("text/plain") == 0


def test_a_request_cut_into_too_many_pieces_is_refused_quickly() -> None:
    refuse_too_many_parts(json.dumps({"text": "[,{" * MOST_PARTS}).encode())  # only text
    with pytest.raises(ApiError) as caught:
        refuse_too_many_parts(b"[" + b"[]," * MOST_PARTS + b"[]]")
    assert caught.value.status == 413


def test_streams_may_use_any_line_ending_and_lack_the_last_one() -> None:
    splitter = Splitter()
    assert splitter.feed(b"data: 1\r\rdata: 2\n\ndata: 3") == [b"data: 1\r\r", b"data: 2\n\n"]
    assert splitter.rest() == [b"data: 3"]
    assert splitter.rest() == []


def test_an_impossible_bill_is_not_believed() -> None:
    assert cost_nanos(2) == 2_000_000_000
    assert cost_nanos(9_223_372_036) is None


# --- What a customer never wants used -----------------------------------------------------


def test_what_can_be_blocked_and_what_counts_as_a_backup(router: LiveRouter) -> None:  # noqa: F811
    cards = router._catalog.cards
    reader = Preferences(blocked=frozenset({"maker/reader"}))
    with pytest.raises(ApiError):
        check(reader, cards)
    check(reader, cards, frozenset({"maker/reader"}))
    # A saved name that has since left the catalog may stay.
    check(Preferences(blocked=frozenset({"left/model", STRONG})), cards, saved=reader_with_left())


def reader_with_left() -> Preferences:
    return Preferences(blocked=frozenset({"left/model"}))


# --- Settings -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "change",
    [
        {"HEIMDALL_DATABASE_URL": "postgresql://u:pa/ss@db.example/x"},
        {"HEIMDALL_DATABASE_URL": "postgresql://u:pa#ss@db.example/x"},
        {"HEIMDALL_PROVIDER_URL": "http://provider.example/v1"},
        {"HEIMDALL_CAP_USD": "1000001"},
        {"OPENROUTER_API_KEY": "k" * 32},
    ],
)
def test_unsafe_settings_are_refused_without_quoting_secrets(change: dict[str, str]) -> None:
    good = {
        "HEIMDALL_DATABASE_URL": "postgresql://u:pass@db.example/x",
        "HEIMDALL_API_KEY": "k" * 32,
        "OPENROUTER_API_KEY": "provider-secret",
        "HEIMDALL_WORKSPACE_ID": "ws",
        "HEIMDALL_CAP_USD": "1",
    }
    load_settings(good)
    with pytest.raises(ConfigError) as caught:
        load_settings({**good, **change})
    assert "ss@db" not in str(caught.value) and "k" * 32 not in str(caught.value)


# --- The ledger ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
async def pool() -> AsyncIterator[db.Database]:
    async with new_database() as found:
        pool = await db.connect(found.url)
        await db.migrate(pool)
        yield pool
        await pool.close()


async def ready(pool: db.Database) -> tuple[Ledger, str, uuid.UUID]:
    """A workspace of its own, and the id of its key."""
    name = f"w-{uuid.uuid4().hex[:8]}"
    access = Access(pool)
    await access.set_environment(name, Limits(10**9, 1000, 1000), name * 4)
    return Ledger(pool, 60), name, (await access.key_for(name * 4)).id


async def test_a_revoked_key_cannot_hold_money(pool: db.Database) -> None:
    ledger, name, key = await ready(pool)
    rest: Any = ("m", 5, b"h", None, "chat", "m", {}, None)
    first = Hold(uuid.uuid4(), uuid.uuid4(), key)
    await ledger.reserve(name, *rest, hold=first)
    await pool.execute("UPDATE core.api_keys SET revoked_at = now() WHERE id = $1", key)
    with pytest.raises(KeyRevoked):
        await ledger.reserve(name, *rest, hold=Hold(uuid.uuid4(), uuid.uuid4(), key))
    # Nor can a backup be sent for a call that it began.
    fresh = Hold(first.request_id, uuid.uuid4(), key)
    with pytest.raises(KeyRevoked):
        await ledger.replace(first, "other", 5, {}, None, fresh=fresh)
    assert (await ledger.balance(name)).held_nanos == 5


async def test_a_model_that_never_answered_is_not_remembered(pool: db.Database) -> None:
    ledger, name, _ = await ready(pool)
    spot = b"s" * 32
    for before in (None, ("first", "low", "write")):
        session = Session(spot, "second", "high", "write", before)
        hold = Hold(uuid.uuid4(), uuid.uuid4())
        await ledger.reserve(name, "second", 5, b"h", None, "chat", "auto", {}, session, hold=hold)
        await ledger.undo(hold, session)
        found = await ledger.session(name, spot)
        assert (found and found["model"]) == (before and before[0])
    await ledger.undo(Hold(uuid.uuid4(), uuid.uuid4()), None)  # one that was never saved
    assert (await ledger.balance(name)).held_nanos == 0


async def test_a_dead_connection_is_replaced_without_an_error(pool: db.Database) -> None:
    await pool.fetchval("SELECT 1")
    async with pool.acquire() as conn:
        await conn.execute(
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity"
            " WHERE datname = current_database() AND pid <> pg_backend_pid()"
        )
    for _ in range(3):
        assert await pool.fetchval("SELECT 1") == 1


# --- A whole server -----------------------------------------------------------------------


@pytest.fixture(scope="module")
async def live(
    upstream_server: dict[str, Upstream],
    shared_database: Database,
    tmp_path_factory: pytest.TempPathFactory,
) -> AsyncIterator[Gateway]:
    extra = {"HEIMDALL_POOL_FILE": "", "HEIMDALL_CAP_USD": "1000"}
    name = f"red-{uuid.uuid4().hex[:8]}"
    folder = tmp_path_factory.mktemp("red")
    found = await launch(folder, shared_database, upstream_server["state"], name, extra)
    yield found
    await found.client.aclose()
    found.kill()


async def ask(live: Gateway, messages: list[Json], **headers: str) -> httpx.Response:
    body = {"model": "auto", "messages": messages, "tools": [TOOL]}
    named = {k.replace("_", "-"): v for k, v in headers.items()}
    return await live.client.post("/v1/chat/completions", json=body, headers=named)


async def test_a_named_conversation_stays_when_its_first_message_changes(
    live: Gateway, upstream: Upstream
) -> None:
    name = uuid.uuid4().hex
    web = {"Heimdall_Task": "web-interface", "Heimdall_Session": name}
    first = await ask(live, [user("Now: 10:01. Build it")], **web)
    later = await ask(live, [user("Now: 10:02. Build it"), CALL, RESULT], Heimdall_Session=name)
    assert first.headers["heimdall-model"] == later.headers["heimdall-model"]


async def test_a_key_is_kept_to_its_own_models_and_limit(
    live: Gateway, upstream: Upstream, shared_database: Database
) -> None:
    free = (await ask(live, [user("Hello")])).headers["heimdall-model"]
    names = [m["id"] for m in (await live.client.get("/v1/models")).json()["data"]]
    only = next(n for n in names if "/" in n and n != free and ":" not in n)
    secret = make_secret()
    own = live.client.headers["authorization"].removeprefix("Bearer ")
    made = await shared_database.rows(
        "INSERT INTO core.api_keys (workspace_id, name, digest, ending, models)"  # noqa: S608
        f" SELECT workspace_id, 'narrow', sha256('{secret}'), 'xxxx', ARRAY['{only}']"
        f" FROM core.api_keys WHERE digest = sha256('{own}') RETURNING id"
    )
    assert len(made) == 1
    mine = {"Authorization": f"Bearer {secret}"}

    async def send(model: str) -> httpx.Response:
        body = {"model": model, "messages": [user("Hello")]}
        return await live.client.post("/v1/chat/completions", json=body, headers=mine)

    first = await send("auto")
    assert first.status_code == 200, (only, first.text)
    assert first.headers["heimdall-model"] == only
    assert (await send(free)).status_code == 403
    shown = (await live.client.get("/v1/models", headers=mine)).json()["data"]
    assert [m["id"] for m in shown if "/" in m["id"]] == [only]
    await shared_database.rows("UPDATE core.api_keys SET limit_nanos = 0 WHERE name = 'narrow'")
    refused = await send("auto")
    assert (refused.status_code, refused.json()["error"]["code"]) == (402, "KEY_LIMIT_EXCEEDED")


@pytest.mark.parametrize("status", [404, 429, 502, 503])
async def test_a_tool_call_goes_on_elsewhere_when_its_model_is_gone(
    live: Gateway, upstream: Upstream, status: int
) -> None:
    opening = user(uuid.uuid4().hex)
    first = (await ask(live, [opening], Heimdall_Task="sql-hard")).headers["heimdall-model"]
    normal = upstream._serve

    async def broken(path: str, request: Json, send: Any) -> None:
        if request["model"] == first:
            error = {"error": {"code": status, "message": "unavailable"}}
            await upstream._reply(send, status, json.dumps(error).encode())
        else:
            await normal(path, request, send)

    upstream._serve = broken  # type: ignore[method-assign]
    reply = await ask(live, [opening, CALL, RESULT])
    assert reply.status_code == 200, reply.text
    assert reply.headers["heimdall-model"] != first


async def test_a_text_longer_than_guessed_goes_to_another_model(
    live: Gateway, upstream: Upstream
) -> None:
    opening = user(uuid.uuid4().hex)
    first = (await ask(live, [opening], Heimdall_Task="chart")).headers["heimdall-model"]
    normal = upstream._serve

    async def full(path: str, request: Json, send: Any) -> None:
        if request["model"] == first:
            why = b'{"error":{"message":"maximum context length is 200000 tokens"}}'
            await upstream._reply(send, 400, why)
        else:
            await normal(path, request, send)

    upstream._serve = full  # type: ignore[method-assign]
    reply = await ask(live, [opening, CALL, RESULT])
    assert reply.status_code == 200 and reply.headers["heimdall-model"] != first


async def test_a_name_that_is_not_sent_on_is_named(live: Gateway, upstream: Upstream) -> None:
    upstream.raw = b'{"type":"message","model":"m","content":[],"usage":{"cost":0.0001}}'
    body = {"model": "auto", "max_tokens": 100, "messages": [user("q")]}
    head = {"anthropic-beta": "something-new"}
    reply = await live.client.post("/v1/messages", json=body, headers=head)
    assert "anthropic-beta" in reply.headers["heimdall-ignored"]


async def test_small_things_about_every_reply(live: Gateway) -> None:
    assert (await live.client.get("/openapi.json")).status_code == 404
    key = live.client.headers["Authorization"].removeprefix("Bearer ")
    reply = await live.client.get("/v1/usage", headers={"Authorization": f"bearer {key}"})
    assert reply.status_code == 200
    assert reply.headers["cache-control"] == "no-store"
    assert reply.headers["x-content-type-options"] == "nosniff"
    large = await live.client.post("/v1/operator/workspaces", content=b"[" * 200_000)
    assert large.status_code == 413  # before anyone is asked for a key
    assert large.elapsed.total_seconds() < 3


@pytest.mark.parametrize("extra", ['"temperature": 1e999', '"stop": "\\ud83d"'])
async def test_what_cannot_be_sent_on_is_the_callers_mistake(
    live: Gateway, upstream: Upstream, extra: str
) -> None:
    raw = json.dumps(CHAT)[:-1] + f', "model": "auto", {extra}}}'
    head = {"Content-Type": "application/json"}
    reply = await live.client.post("/v1/chat/completions", content=raw, headers=head)
    assert reply.status_code == 400, reply.text


async def test_two_admins_cannot_undo_each_others_choice(
    live: Gateway,
    upstream: Upstream,
) -> None:
    from .conftest import OPERATOR_KEY

    name = await new_workspace(live, address("owner"))
    path = f"/v1/operator/workspaces/{name}/routing"
    head = {"Authorization": f"Bearer {OPERATOR_KEY}"}
    seen = (await live.client.get(path, headers=head)).json()["version"]
    mine = {"blocked": [STRONG], "version": seen}
    assert (await live.client.put(path, json=mine, headers=head)).status_code == 200
    late = {"blocked": [CHEAP], "version": seen}
    reply = await live.client.put(path, json=late, headers=head)
    assert (reply.status_code, reply.json()["error"]["code"]) == (409, "CHANGED_MEANWHILE")
    # A server that uses a table refuses to start while anyone has a list.
    assert (await live.client.put(path, json={"blocked": []}, headers=head)).status_code == 200


# --- Money --------------------------------------------------------------------------------


async def test_an_error_with_an_id_is_looked_up(start: Start, upstream: Upstream) -> None:
    server = await start()
    upstream.status = 500
    upstream.headers = {"x-generation-id": "gen-red-1"}
    upstream.lookups = {"gen-red-1": {"total_cost": 0.000001}}
    reply = await server.chat()
    assert (reply.status_code, reply.json()["error"]["billed"]) == (502, "maybe")
    await server.settled("0.000001000")


async def test_no_provider_available_costs_nothing(start: Start, upstream: Upstream) -> None:
    server = await start()
    upstream.status = 503
    assert (await server.chat()).json()["error"]["billed"] == "no"
    await server.settled("0.000000000")


async def test_a_zero_so_far_is_not_the_bill(start: Start, upstream: Upstream) -> None:
    from .conftest import CUT

    server = await start()
    begun = {"type": "message_start", "message": {"id": "m", "model": "x", "usage": {"cost": 0}}}
    event = f"event: message_start\ndata: {json.dumps(begun)}\n\n".encode()
    upstream.script = lambda *_: [event, CUT]
    body = {"model": "test/model", "max_tokens": 1000, "stream": True, "messages": [user("hi")]}
    await server.client.post("/v1/messages", json=body)
    await asyncio.sleep(0.5)
    usage = await server.usage()
    assert float(usage["spent"]) + float(usage["held"]) > 0


async def test_never_reaching_the_provider_costs_nothing(
    upstream: Upstream, shared_database: Database, tmp_path: Path
) -> None:
    from .conftest import free_port

    nobody = {"HEIMDALL_PROVIDER_URL": f"http://127.0.0.1:{free_port()}"}
    name = f"far-{uuid.uuid4().hex[:8]}"
    server = await launch(tmp_path, shared_database, upstream, name, nobody)
    try:
        reply = await server.chat()
        assert reply.json()["error"]["billed"] == "no"
        await server.settled("0.000000000")
    finally:
        await server.client.aclose()
        server.kill()


# --- People -------------------------------------------------------------------------------


async def test_a_demoted_owner_cannot_return_through_an_invitation(
    gateway: Gateway,  # noqa: F811
    signed_in: SignIn,  # noqa: F811
) -> None:
    first, second, spare = address("owner"), address("second"), address("spare")
    base = f"/v1/workspaces/{await new_workspace(gateway, first)}"
    one, _ = await signed_in(first)
    await one.post(f"{base}/invitations", json={"email": second, "role": "owner"})
    two, two_id = await signed_in(second)
    await two.post(f"{base}/invitations", json={"email": spare, "role": "owner"})
    lowered = await one.patch(f"{base}/members/{two_id}", json={"role": "admin"})
    assert lowered.status_code == 204
    left = (await one.get(f"{base}/invitations")).text
    assert spare not in left


async def test_a_key_revoked_while_a_request_arrives_spends_nothing(
    gateway: Gateway,  # noqa: F811
    signed_in: SignIn,  # noqa: F811
    upstream: Upstream,
) -> None:
    email = address("owner")
    workspace = await new_workspace(gateway, email)
    owner, _ = await signed_in(email)
    key = await new_key(owner, workspace)
    go, raw = asyncio.Event(), json.dumps(CHAT).encode()

    async def slowly() -> AsyncIterator[bytes]:
        yield raw[:10]
        await go.wait()
        yield raw[10:]

    head = {"Authorization": f"Bearer {key['key']}", "Content-Type": "application/json"}
    post = gateway.client.post("/v1/chat/completions", content=slowly(), headers=head)
    waiting = asyncio.create_task(post)
    await asyncio.sleep(1)
    await owner.delete(f"/v1/workspaces/{workspace}/keys/{key['id']}")
    go.set()
    assert (await waiting).status_code == 401
    assert upstream.calls == []


@pytest.mark.parametrize(
    "odd", ["=?utf-8?q?a=40b.example=2Cc?=@d.example", "a,b@c.example", "a@[", '"a b"@c.example']
)
async def test_an_invitation_goes_to_one_plain_address(
    gateway: Gateway,  # noqa: F811
    signed_in: SignIn,  # noqa: F811
    odd: str,
) -> None:
    email = address("owner")
    base = f"/v1/workspaces/{await new_workspace(gateway, email)}"
    owner, _ = await signed_in(email)
    reply = await owner.post(f"{base}/invitations", json={"email": odd, "role": "viewer"})
    assert reply.status_code == 400
