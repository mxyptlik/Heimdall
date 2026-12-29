"""Phase 3: `auto` chooses by task from published evidence, within what the customer allows."""

import json
import os
import uuid
from collections.abc import AsyncIterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import httpx
import pytest

from heimdall_api.catalog import Catalog, load_catalog
from heimdall_api.errors import ApiError
from heimdall_api.live import AUTO_NAMES, LiveRouter
from heimdall_api.preferences import Preferences
from heimdall_api.routing import Pin

from .conftest import OPERATOR_KEY, Database, Gateway, Upstream, launch
from .test_step2 import FORMATS, ask, text_stream
from .test_step3 import asking, receipt, send

Json = dict[str, Any]
ANY = Preferences()
TOOLS = [{"type": "function", "function": {"name": "f", "parameters": {"type": "object"}}}]
LATER = {"assistant_turns": 1}
STRONG, CHEAP = "anthropic/claude-opus-5.6", "anthropic/claude-haiku-5.5"
DEAR = "openai/gpt-6.3-astra"
OPERATOR = {"Authorization": f"Bearer {OPERATOR_KEY}"}


@pytest.fixture(scope="session")
def catalog() -> Catalog:
    return load_catalog()


@pytest.fixture
def router(catalog: Catalog) -> LiveRouter:
    return LiveRouter(catalog)


# --- The rules on their own ---------------------------------------------------------------


def test_every_task_gets_a_choice_at_every_setting(catalog: Catalog, router: LiveRouter) -> None:
    for task in [*catalog.tasks, "unheard-of", None]:
        costs = []
        for setting in ("best", "balanced", "save"):
            found = router.decide(asking(task=task, tools=1), None, Preferences(setting=setting))
            assert found.session == "new"
            assert found.choice.model in catalog.models
            assert found.backups and found.backups[0].model != found.choice.model
            costs.append(float(found.record["expected_cost"]))
            efforts = catalog.models[found.choice.model].efforts
            assert found.choice.effort is None or found.choice.effort in efforts
        assert costs[2] <= costs[0], task


def test_only_the_customers_models_are_used_even_when_all_are_weak(router: LiveRouter) -> None:
    mine = Preferences(models=frozenset({CHEAP, "deepseek/deepseek-v4.1-flash"}))
    for task in ("change-codebase", "sql-hard", None):
        found = router.decide(asking(task=task, high_risk=True), None, mine)
        assert {found.choice.model, *(b.model for b in found.backups)} <= mine.models
        assert {c["model"] for c in found.record["considered"]} <= mine.models


def test_never_use_wins_over_the_list(router: LiveRouter) -> None:
    neon, flash = "google/gemini-4-neon", "google/gemini-3.8-flash"
    mine = Preferences(models=frozenset({CHEAP, neon, flash}), blocked=frozenset({neon}))
    allowed = router.allowed(mine.rules)
    assert set(allowed) == {CHEAP, flash}
    assert router.decide(asking(task="write"), None, mine).choice.model in allowed


def test_a_list_that_cannot_do_the_request_says_why(router: LiveRouter) -> None:
    mine = Preferences(models=frozenset({STRONG, CHEAP}))
    with pytest.raises(ApiError) as caught:
        router.decide(asking(input_bytes=40_000_000), None, mine)
    assert caught.value.code == "NO_SUITABLE_MODEL"
    assert "this workspace allows" in caught.value.message
    assert "too_long_for_it" in caught.value.message
    assert "customers_list" not in caught.value.message


def test_a_forbidden_model_cannot_be_named(router: LiveRouter) -> None:
    for rules in (
        Preferences(models=frozenset({CHEAP})),
        Preferences(blocked=frozenset({STRONG})),
    ):
        with pytest.raises(ApiError) as caught:
            router.decide(asking(model=STRONG), None, rules)
        assert (caught.value.status, caught.value.code) == (403, "MODEL_NOT_ALLOWED")
    assert router.decide(asking(model=STRONG), None, ANY).choice.model == STRONG
    with pytest.raises(ApiError) as caught:
        router.decide(asking(model="nobody/nothing"), None, ANY)
    assert caught.value.code == "MODEL_NOT_FOUND"


def test_a_conversation_stays_until_its_work_changes(router: LiveRouter) -> None:
    pin = Pin(CHEAP, "low", "write", 60)
    for asked in (asking(**LATER), asking(task="write", **LATER)):
        found = router.decide(asked, pin, ANY)
        assert (found.choice.model, found.session) == (CHEAP, "stayed")
    risky = router.decide(asking(task="write", high_risk=True, **LATER), pin, ANY)
    assert (risky.reason, risky.session, risky.record["setting"]) == (
        "high_risk",
        "switched",
        "best",
    )
    strong = risky.choice
    again = Pin(strong.model, strong.effort, "write", 60)
    kept = router.decide(asking(task="write", high_risk=True, **LATER), again, ANY)
    assert (kept.choice.model, kept.session) == (strong.model, "stayed")
    # Risk that comes and goes may bring it down once, to a model good enough for both.
    at, moves = strong, 0
    for turn in range(8):
        asked = asking(task="write", high_risk=turn % 2 == 1, **LATER)
        found = router.decide(asked, Pin(at.model, at.effort, "write", 60), ANY)
        moves, at = moves + (found.choice.model != at.model), found.choice
    assert moves <= 1


def test_a_model_too_weak_for_the_new_task_is_left(catalog: Catalog, router: LiveRouter) -> None:
    weak = "meta-llama/llama-3.1-8b-instruct"
    if weak not in catalog.models:
        pytest.skip("the scorecard no longer has this model")
    found = router.decide(asking(task="change-codebase", **LATER), Pin(weak, None, "write", 9), ANY)
    assert (found.reason, found.session) == ("task_changed", "switched")


def test_never_moves_inside_a_tool_call_unless_it_must(router: LiveRouter) -> None:
    pin = Pin(CHEAP, "low", "write", 9999)
    open_call = asking(task="change-codebase", high_risk=True, tool_result_last=True, **LATER)
    router.rest(CHEAP)
    found = router.decide(open_call, pin, ANY)
    assert (found.choice.model, found.session) == (CHEAP, "locked")
    # It is asked first. If it cannot answer, another model is better than a dead conversation.
    assert found.backups and found.backups[0].model != CHEAP
    # The customer's rule is stronger than keeping the conversation whole.
    found = router.decide(open_call, pin, Preferences(blocked=frozenset({CHEAP})))
    assert found.choice.model != CHEAP
    assert (found.reason, found.session) == ("blocked_by_the_customer", "switched")


def test_a_failing_model_goes_last_and_comes_back(catalog: Catalog) -> None:
    now = [0.0]
    router = LiveRouter(catalog, clock=lambda: now[0])
    first = router.decide(asking(task="write"), None, ANY).choice.model
    router.rest(first)
    assert router.decide(asking(task="write"), None, ANY).choice.model != first
    # Even when everything on the list is failing there is still a choice.
    mine = Preferences(models=frozenset({STRONG, CHEAP}))
    router.rest(STRONG)
    router.rest(CHEAP)
    assert router.decide(asking(task="write"), None, mine).choice.model in mine.models
    now[0] = 31
    assert router.decide(asking(task="write"), None, ANY).choice.model == first


def test_near_the_cap_a_model_that_fits_is_used(router: LiveRouter) -> None:
    mine = Preferences(setting="best", models=frozenset({STRONG, CHEAP}))
    small = asking(task="write", output_limit=1000)
    assert router.decide(small, None, mine, left_nanos=10**12).choice.model == STRONG
    # Enough for the cheap one's worst case, about $0.001, and not for the other's.
    assert router.decide(small, None, mine, left_nanos=5_000_000).choice.model == CHEAP
    with pytest.raises(ApiError) as caught:
        router.decide(small, None, mine, left_nanos=10)
    assert (caught.value.status, caught.value.code) == (402, "BUDGET_EXCEEDED")


def test_every_choice_can_be_held_within_what_is_left(catalog: Catalog, router: LiveRouter) -> None:
    left = 20_000_000
    for task in catalog.tasks:
        found = router.decide(asking(task=task), None, ANY, left_nanos=left)
        model = catalog.models[found.choice.model]
        most = model.most_tokens(400 + 2048, 0, files=False)
        output = min(32_000, model.max_output_tokens)
        assert model.worst_case(most, output, hour_cache=False) <= left


def test_documents_only_go_where_that_form_is_read(catalog: Catalog, router: LiveRouter) -> None:
    plain = asking()
    asked = replace(plain, turns=replace(plain.turns, needs=frozenset({"document"})))
    found = router.decide(asked, None, ANY)
    assert "document" in catalog.models[found.choice.model].reads
    assert found.record["counts"]["ruled_out"]["cannot_read_document"] > 0


# --- Through the real server ---------------------------------------------------------------


@pytest.fixture(scope="module")
async def server(
    upstream_server: dict[str, Upstream],
    shared_database: Database,
    tmp_path_factory: pytest.TempPathFactory,
) -> AsyncIterator[Gateway]:
    """One server that chooses from the shipped scorecard, with a task reader that is broken."""
    extra = {
        "HEIMDALL_POOL_FILE": "",
        "HEIMDALL_CAP_USD": "1000",
        "HEIMDALL_TASK_READER": "nobody/reader",
        "HEIMDALL_TASK_READER_USD_PER_MILLION": "0.1",
    }
    folder = tmp_path_factory.mktemp("live")
    gateway = await launch(
        folder, shared_database, upstream_server["state"], f"live-{os.getpid()}", extra
    )
    yield gateway
    await gateway.client.aclose()
    gateway.kill()


async def prefer(gateway: Gateway, **wishes: Any) -> httpx.Response:
    path = f"/v1/operator/workspaces/live-{os.getpid()}/routing"
    body = {"setting": "balanced", "models": [], "blocked": [], "no_training": False, **wishes}
    return await gateway.client.put(path, json=body, headers=OPERATOR)


@pytest.mark.parametrize("fmt", FORMATS)
async def test_auto_chooses_in_every_format_with_the_reader_broken(
    server: Gateway, upstream: Upstream, fmt: str
) -> None:
    upstream.script = lambda *_: text_stream(fmt)
    reply = await send(server, fmt, stream=True)
    assert reply.status_code == 200, reply.text
    shown = (await receipt(server, reply))["decision"]
    assert shown["reader"] == "failed"
    assert (shown["chosen_from"], shown["setting"]) == ("no_task_given", "balanced")
    sent = [c for c in upstream.calls if c["model"] != "nobody/reader"]
    assert sent[-1]["model"] == shown["model"] == reply.headers["heimdall-model"]


async def test_a_named_task_and_the_auto_names_steer_the_choice(
    server: Gateway, upstream: Upstream
) -> None:
    cost = {}
    for name in ("auto:best", "auto:save"):
        reply = await send(server, headers={"Heimdall-Task": "change-codebase"}, model=name)
        assert reply.status_code == 200, reply.text
        shown = await receipt(server, reply)
        decision = shown["decision"]
        assert shown["requested_model"] == name
        assert (decision["chosen_from"], decision["task_from"]) == ("task", "caller")
        assert decision["setting"] == name.split(":")[1]
        assert decision["considered"][0]["model"] == decision["model"]
        cost[name] = float(decision["expected_cost"])
    assert cost["auto:save"] < cost["auto:best"]


async def test_a_workspace_list_holds_for_auto_names_and_the_model_list(
    server: Gateway, upstream: Upstream
) -> None:
    try:
        saved = await prefer(server, models=[STRONG, CHEAP], setting="best")
        assert saved.status_code == 200, saved.text
        reply = await send(server, headers={"Heimdall-Task": "write"})
        assert reply.headers["heimdall-model"] in (STRONG, CHEAP)
        listed = (await server.client.get("/v1/models")).json()["data"]
        assert [m["id"] for m in listed][: len(AUTO_NAMES)] == list(AUTO_NAMES)
        assert {m["id"] for m in listed} - set(AUTO_NAMES) == {STRONG, CHEAP}
        before = len(upstream.calls)
        named = await send(server, model="google/gemini-3.8-flash")
        assert (named.status_code, named.json()["error"]["code"]) == (403, "MODEL_NOT_ALLOWED")
        assert len(upstream.calls) == before
    finally:
        assert (await prefer(server)).status_code == 200


async def test_an_outage_moves_to_the_next_best_on_the_list(
    server: Gateway, upstream: Upstream
) -> None:
    try:
        await prefer(server, models=[STRONG, CHEAP], setting="best")
        upstream.down = {STRONG: 429}
        reply = await send(server, headers={"Heimdall-Task": "write"})
        assert (reply.status_code, reply.headers["heimdall-model"]) == (200, CHEAP)
        shown = await receipt(server, reply)
        assert (shown["decision"]["reason"], shown["decision"]["instead_of"]) == ("backup", STRONG)
    finally:
        await prefer(server)


async def test_no_request_text_is_stored(server: Gateway, shared_database: Database) -> None:
    path, body = ask("chat", model="auto", stream=False)
    body["messages"] = [{"role": "user", "content": "zebra-secret-7"}]
    assert (await server.client.post(path, json=body)).status_code == 200
    rows = await shared_database.rows("SELECT decision::text AS d FROM core.requests")
    assert rows and not any("zebra-secret" in json.dumps(r["d"]) for r in rows)


def test_the_file_is_beside_the_server() -> None:
    assert (Path(__file__).parents[1] / "src/heimdall_api/scorecard.json").is_file()


# --- Faults found by review ----------------------------------------------------------------


def test_blocking_covers_every_way_a_model_is_sold(router: LiveRouter) -> None:
    left = router.allowed(Preferences(blocked=frozenset({"z-ai/glm-5.3"})).rules)
    assert not [m for m in left if m.split(":")[0] == "z-ai/glm-5.3"]
    assert "z-ai/glm-5.3-flash" in left


def test_a_huge_output_limit_does_not_rule_models_out(router: LiveRouter) -> None:
    mine = Preferences(models=frozenset({STRONG, CHEAP}))
    pin = Pin(STRONG, "max", "game", 60)
    asked = asking(output_limit=200_000, tool_result_last=True, **LATER)
    assert router.decide(asking(output_limit=200_000), None, mine).choice.model in mine.models
    assert router.decide(asked, pin, ANY).choice.model == STRONG


def test_a_conversation_does_not_hop_when_the_reading_flips(router: LiveRouter) -> None:
    for tasks in (("write-code", "document"), ("write-code", "security"), ("game", None)):
        for high in (False, True):
            first = router.decide(asking(task=tasks[0], tools=1, high_risk=high), None, ANY)
            at, task, moves = first.choice, tasks[0], 0
            for turn in range(8):
                said = tasks[(turn + 1) % 2]
                asked = asking(
                    task=said, tools=1, high_risk=high, input_bytes=100_000 + turn * 8000, **LATER
                )
                found = router.decide(asked, Pin(at.model, at.effort, task, 60), ANY)
                moves += found.choice.model != at.model
                at, task = found.choice, said or task
            assert moves <= 1, (tasks, high)


def test_a_task_seen_twice_moves_to_a_much_cheaper_model(router: LiveRouter) -> None:
    asked = asking(task="document", input_bytes=100_000, **LATER)
    once = router.decide(asked, Pin(DEAR, "max", "game", 60), ANY)
    assert once.choice.model == DEAR
    twice = router.decide(asked, Pin(DEAR, "max", "document", 60), ANY)
    assert (twice.reason, twice.session) == ("cheaper_for_this_task", "switched")


def test_an_unread_turn_keeps_the_known_task(router: LiveRouter) -> None:
    found = router.decide(asking(**LATER), Pin(STRONG, None, "game", 60), ANY)
    assert (found.record["task"], found.record["task_from"]) == ("game", "earlier")


def test_a_listed_model_is_not_held_back_by_an_unlisted_newer_one(catalog: Catalog) -> None:
    old = next(m for m in catalog.replaced if m == "anthropic/claude-opus-5.5")
    router = LiveRouter(catalog)
    mine = Preferences(setting="best", models=frozenset({old, "openai/gpt-6.3-astra"}))
    assert router.decide(asking(task="spreadsheet"), None, mine).choice.model == old


def test_a_short_answer_is_not_spent_on_thinking(catalog: Catalog, router: LiveRouter) -> None:
    for task in catalog.tasks:
        found = router.decide(asking(task=task, output_limit=300), None, ANY)
        assert found.choice.effort not in ("max", "xhigh", "high")


async def test_a_customers_list_does_not_switch_heimdalls_own_reader_off(server: Gateway) -> None:
    try:
        assert (await prefer(server, models=[STRONG, CHEAP])).status_code == 200
        reply = await send(server)
        shown = (await receipt(server, reply))["decision"]
        assert shown["reader"] == "failed"  # Not skipped: this server's reader is broken.
        assert shown["model"] in (STRONG, CHEAP)
        assert (await prefer(server, blocked=["nobody/reader"])).status_code == 400
    finally:
        await prefer(server)


async def test_a_hand_written_table_cannot_switch_a_saved_list_off(
    shared_database: Database, upstream: Upstream, tmp_path: Path
) -> None:
    name = f"kept-{os.getpid()}"
    await shared_database.rows(
        f"WITH w AS (INSERT INTO core.workspaces (id, cap_nanos) VALUES ('{name}', 0) RETURNING id)"
        " INSERT INTO core.preferences (workspace_id, setting, blocked)"
        " SELECT id, 'balanced', '{openai}' FROM w"
    )
    try:
        with pytest.raises(pytest.fail.Exception, match="own model list"):
            await launch(tmp_path, shared_database, upstream, "table", {})
    finally:
        await shared_database.rows(f"DELETE FROM core.preferences WHERE workspace_id = '{name}'")


async def test_the_task_is_remembered_through_a_long_run_of_tools(server: Gateway) -> None:
    """A real agent names nothing, so its conversation gets a better key after the first reply."""
    said: list[Any] = [{"role": "user", "content": f"Fix the basket tests {uuid.uuid4()}"}]
    for turn in range(4):
        body = {"model": "auto", "messages": said, "tools": TOOLS}
        headers = {} if turn else {"Heimdall-Task": "change-codebase"}
        reply = await server.client.post("/v1/chat/completions", json=body, headers=headers)
        assert reply.status_code == 200, reply.text
        shown = (await receipt(server, reply))["decision"]
        assert shown["task"] == "change-codebase", turn
        call = {"id": f"c{turn}", "type": "function", "function": {"name": "f", "arguments": "{}"}}
        said += [
            {"role": "assistant", "content": None, "tool_calls": [call]},
            {"role": "tool", "tool_call_id": f"c{turn}", "content": "done"},
        ]


# --- The customer's choice about training ---------------------------------------------------


async def test_each_customer_decides_about_hosts_that_train_on_prompts(
    server: Gateway, upstream: Upstream
) -> None:
    async def rules_sent() -> set[str]:
        upstream.calls.clear()
        reply = await send(server)
        assert reply.status_code == 200, reply.text
        shown = (await receipt(server, reply))["decision"]["data_collection"]
        sent = {c["model"]: c["provider"]["data_collection"] for c in upstream.calls}
        # Heimdall's own decision model is not one that answers the customer.
        assert sent.pop("nobody/reader", "allow") == "allow"
        return {shown, *sent.values()}

    try:
        assert await rules_sent() == {"allow"}
        assert (await prefer(server, no_training=True)).json()["no_training"] is True
        assert await rules_sent() == {"deny"}
    finally:
        assert (await prefer(server)).json()["no_training"] is False


async def test_a_busy_model_is_followed_by_up_to_three_others(
    server: Gateway, upstream: Upstream
) -> None:
    five = [STRONG, CHEAP, DEAR, "z-ai/glm-5.3", "google/gemini-3.8-flash"]
    try:
        await prefer(server, models=five, setting="best")
        upstream.down = dict.fromkeys(five, 429)
        reply = await send(server, headers={"Heimdall-Task": "write"})
        assert reply.status_code == 429
        tried = [c["model"] for c in upstream.calls if c["model"] != "nobody/reader"]
        assert len(tried) == len(set(tried)) == 4
        [last] = set(five) - set(tried)
        upstream.down = {}
        reply = await send(server, headers={"Heimdall-Task": "write"})
        assert (reply.status_code, reply.headers["heimdall-model"]) == (200, last)
    finally:
        await prefer(server)


def test_a_model_without_a_private_host_goes_last_only_for_those_who_asked(
    router: LiveRouter,
) -> None:
    mine = frozenset({STRONG, CHEAP})
    router.rest(STRONG, not_private=True)
    asked = asking(task="write")
    private = router.decide(asked, None, Preferences("best", mine, no_training=True))
    anyone = router.decide(asked, None, Preferences("best", mine))
    assert (private.choice.model, anyone.choice.model) == (CHEAP, STRONG)
    # Which models have such a host is only found by asking, so more of them are asked.
    private = router.decide(asked, None, Preferences(no_training=True))
    anyone = router.decide(asked, None, ANY)
    assert (len(private.backups), len(anyone.backups)) == (10, 3)


async def test_the_record_says_when_new_work_starts(server: Gateway) -> None:
    said: list[Any] = []
    found = []
    for task in ("write", "write", "sql-simple", None):
        said.append({"role": "user", "content": f"Please go on {uuid.uuid4()}"})
        body = {"model": "auto", "messages": said}
        headers = {} if task is None else {"Heimdall-Task": task}
        reply = await server.client.post("/v1/chat/completions", json=body, headers=headers)
        assert reply.status_code == 200, reply.text
        shown = (await receipt(server, reply))["decision"]
        found.append((shown["task"], shown.get("new_task"), shown.get("task_before")))
        said.append(reply.json()["choices"][0]["message"])
    assert found == [
        ("write", True, None),
        ("write", False, "write"),
        ("sql-simple", True, "write"),
        ("sql-simple", None, None),  # Not named, and the reader is broken: nobody can tell.
    ]


async def test_a_follow_up_keeps_the_task_and_only_new_work_changes_it(
    tmp_path: Path, shared_database: Database, upstream: Upstream
) -> None:
    answers = {
        "fix the tests": ("new", "change-codebase"),
        "bigger letters": ("same", "web-interface"),  # Looks like other work, but is not.
        "now an email": ("new", "write"),
        "hm": ("same", "other"),
        "another email": ("new", "write"),
    }
    seen = []

    def decide(state: str) -> dict[str, Any]:
        seen.append(state)
        change, task = answers[state.rsplit("user: ", 1)[-1]]
        kind = {"type": "choice", "choice": task, "probabilities": {task: 0.9}}
        return {"change": {"type": "choice", "choice": change}, "task": kind}

    upstream.decide = decide
    extra = {
        "HEIMDALL_POOL_FILE": "",
        "HEIMDALL_CAP_USD": "1000",
        "HEIMDALL_TASK_READER": "maker/decider-1",
        "HEIMDALL_TASK_READER_USD_PER_MILLION": "0",
    }
    gateway = await launch(tmp_path, shared_database, upstream, f"ws-{uuid.uuid4().hex[:8]}", extra)
    said: list[Any] = []
    found = []
    for text in answers:
        said.append({"role": "user", "content": text})
        body = {"model": "auto", "messages": said}
        reply = await gateway.client.post("/v1/chat/completions", json=body)
        assert reply.status_code == 200, reply.text
        shown = (await receipt(gateway, reply))["decision"]
        found.append((shown["task"], shown["new_task"], shown["task_before"]))
        said.append(reply.json()["choices"][0]["message"])
    await gateway.client.aclose()
    gateway.kill()
    assert found == [
        ("change-codebase", True, None),
        ("change-codebase", False, "change-codebase"),
        ("write", True, "change-codebase"),
        ("write", False, "write"),
        ("write", True, "write"),
    ]
    assert seen[0] == "fix the tests"
    assert all(s.startswith("The work so far was: ") for s in seen[1:])
