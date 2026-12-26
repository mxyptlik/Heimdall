"""A model released by a provider is used without anyone touching anything."""

import asyncio
import json
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest

from heimdall_api import rediscovery, score_fetch
from heimdall_api.catalog import SCORECARD, Catalog, load_catalog, read_cards
from heimdall_api.discovery import Discovered, discover
from heimdall_api.errors import ApiError
from heimdall_api.gates import (
    UNPROVEN,
    Needs,
    Reason,
    Rules,
    State,
    find_replaced,
    line_of,
    reasons,
)
from heimdall_api.model_list import is_estimated
from heimdall_api.offer import Offer
from heimdall_api.offer_card import as_card
from heimdall_api.ranking import Candidate, Estimate
from heimdall_api.refresh import Refresher
from heimdall_api.score_file import Entry, ScoreFile, apply
from heimdall_api.shortlist import Place
from heimdall_api.sources import BY_CONNECTION
from heimdall_api.value import make_field, pick_from

from .test_discovery import offer
from .test_integration_e2e import KEYS, Client, database_url, running_app
from .test_integration_e2e import offer as connected_offer

__all__ = ["database_url"]
OPERATOR = "rediscovery-operator-key-0001"
TODAY = datetime.now(UTC).date()


def hidden_model(tmp_path: Path) -> tuple[dict[str, Any], Catalog]:
    """A real priced card that has a scored relative, and the catalog without it."""
    full = load_catalog()
    for card in full.cards:
        name = card["model_id"]
        if name not in full.models or card["variant"] or card["is_router"]:
            continue
        kin = [
            c
            for c in full.cards
            if c is not card and line_of(c["model_id"]) == line_of(name) and c["scores"]
        ]
        if not kin or card["price_usd_per_million"]["input"] in (None, 0):
            continue
        data = json.loads(SCORECARD.read_text())
        data["models"] = [c for c in data["models"] if c["model_id"] != name]
        path = tmp_path / "scorecard.json"
        path.write_text(json.dumps(data))
        return dict(card), load_catalog(path)
    raise AssertionError("no card to hide")


def listed(card: dict[str, Any], *, priced: bool = True) -> dict[str, Any]:
    """The card's model as OpenRouter's own list would show it."""
    price = card["price_usd_per_million"]
    pricing = {
        "prompt": f"{price['input'] / 1e6:.12f}",
        "completion": f"{price['output'] / 1e6:.12f}",
    }
    return {
        "id": card["model_id"],
        "name": card["name"],
        "created": 1_790_000_000,
        "context_length": card["limits"]["context_window"],
        "architecture": {"input_modalities": ["text"], "output_modalities": ["text"]},
        "pricing": pricing if priced else {},
        "top_provider": {
            "context_length": card["limits"]["context_window"],
            "max_completion_tokens": card["limits"]["max_output"],
        },
        "supported_parameters": ["tools", "structured_outputs", "max_tokens"],
    }


async def release(world: Client, *models: dict[str, Any]) -> None:
    """One refresh of a stand-in provider."""
    transport = httpx.MockTransport(lambda _: httpx.Response(200, json={"data": list(models)}))
    async with httpx.AsyncClient(transport=transport) as client:
        refresher = Refresher(world.app.state.offers._pool, [BY_CONNECTION["openrouter"]], client)
        result = await refresher.refresh("openrouter")
    assert result.ok, result


async def until(true: Callable[[], Any]) -> None:
    for _ in range(200):
        if await true():
            return
        await asyncio.sleep(0.05)
    pytest.fail("it never happened")


def finders() -> list[asyncio.Task[Any]]:
    return [t for t in asyncio.all_tasks() if "Rediscovery.keep" in repr(t.get_coro())]


async def test_a_released_model_appears_can_be_ticked_and_answers(
    database_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(rediscovery, "CHECK_SECONDS", 0.05)
    card, catalog = hidden_model(tmp_path)
    name = card["model_id"]
    env = {"HEIMDALL_OPERATOR_KEY": OPERATOR}
    ask = {"model": name, "max_tokens": 10, "messages": [{"role": "user", "content": "hi"}]}
    operator = {"Authorization": f"Bearer {OPERATOR}"}
    async with running_app(
        database_url, tmp_path, pool_file=False, env=env, catalog=catalog
    ) as one:
        routing = f"/v1/operator/workspaces/{one.workspace}/routing"

        async def shown() -> list[dict[str, Any]]:
            found = await one.client.get("/v1/catalog", params={"search": name})
            return [m for m in found.json()["models"] if m["id"] == name]

        assert not await shown()
        assert (await one.client.post("/v1/chat/completions", json=ask)).status_code == 404

        # A person's own list is a limit they set.
        others = sorted(catalog.models)[:2]  # A list needs a backup.
        saved = await one.client.put(routing, json={"models": others}, headers=operator)
        assert saved.status_code == 200, saved.text

        await release(one, listed(card))
        await until(shown)
        (entry,) = await shown()
        price = card["price_usd_per_million"]
        assert entry["input_usd_per_million"] == pytest.approx(price["input"])
        assert entry["output_usd_per_million"] == pytest.approx(price["output"])
        assert entry["context_tokens"] == card["limits"]["context_window"]
        kept = await one.client.get(routing, headers=operator)
        assert kept.json()["models"] == others

        mine = [name, others[0]]
        ticked = await one.client.put(routing, json={"models": mine}, headers=operator)
        assert ticked.status_code == 200, ticked.text
        answered = await one.client.post("/v1/chat/completions", json=ask)
        assert answered.status_code == 200, answered.text
        assert one.upstream.bodies[-1]["model"] == name
        # Auto may pick it when the person's list leaves nothing proven that is as good.
        chosen = await one.client.post("/v1/chat/completions", json={**ask, "model": "auto"})
        assert chosen.status_code == 200, chosen.text
        assert one.upstream.bodies[-1]["model"] in mine

        # Another worker, started later, has it from its first request.
        same = {**env, "HEIMDALL_WORKSPACE_ID": one.workspace}
        async with running_app(
            database_url, tmp_path, pool_file=False, env=same, catalog=catalog
        ) as two:
            assert (await two.client.post("/v1/chat/completions", json=ask)).status_code == 200
            assert len(finders()) == 2
        assert len(finders()) == 1
    assert not finders()


async def test_without_a_price_a_released_model_is_not_used(
    database_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(rediscovery, "CHECK_SECONDS", 0.05)
    card, catalog = hidden_model(tmp_path)
    name = card["model_id"]
    ask = {"model": name, "max_tokens": 10, "messages": [{"role": "user", "content": "hi"}]}
    async with running_app(database_url, tmp_path, pool_file=False, catalog=catalog) as world:
        await release(world, listed(card, priced=False))

        async def known() -> bool:
            return (await world.client.post("/v1/chat/completions", json=ask)).status_code == 503

        await until(known)
        found = await world.client.get("/v1/catalog", params={"search": name})
        shown = [m for m in found.json()["models"] if m["id"] == name]
        assert [(m["pending"], m["input_usd_per_million"], m["can"]) for m in shown] == [
            (True, None, [])
        ]
        assert not world.upstream.requests


class Store:
    """Offer lists as a test sets them."""

    def __init__(self) -> None:
        self.offers: list[Offer] = []
        self.at = 0
        self.broken = False

    async def readings(self) -> list[Any]:
        self.at += 1
        return [type("Read", (), {"connection": "openrouter", "last_success": self.at})()]

    async def present(self, connection: str) -> list[Offer]:
        if self.broken:
            raise OSError("no database")
        return self.offers if connection == "openrouter" else []

    async def first_sightings(self) -> dict[tuple[str, str], tuple[datetime, bool]]:
        return {}


async def test_a_failed_or_empty_read_changes_nothing() -> None:
    applied: list[Discovered] = []
    store = Store()
    finder = rediscovery.Rediscovery(load_catalog(), store, applied.append)  # type: ignore[arg-type]
    store.offers = [offer()]
    await finder.try_check()
    store.broken = True
    await finder.try_check()
    assert len(applied) == 1
    store.broken, store.offers = False, []
    await finder.try_check()
    assert "acme/rocket-1" in applied[-1].routing.models


def test_a_found_model_is_not_held_back_and_replaces_nothing() -> None:
    base = load_catalog()
    result = discover(base, [offer()], TODAY)
    card = result.routing.cards[-1]
    state = State(TODAY, replaced=result.routing.replaced)
    found = reasons(card, Needs(), Rules(), state)
    assert [(r.name, r.strength) for r in found] == [(UNPROVEN, "note")]
    # The view made for a connection builds its cards again.
    assert as_card(offer(), card)["generated"]
    newer = {**card, "model_id": "acme/rocket-2", "released": TODAY.isoformat()}
    older = {**newer, "model_id": "acme/rocket-1", "released": "2020-01-01", "generated": False}
    assert find_replaced([older, newer]) == {}
    assert find_replaced([older, {**newer, "generated": False}]) == {
        "acme/rocket-1": "acme/rocket-2"
    }


def place(name: str, strength: float, *, unproven: bool = False) -> Place:
    against = (Reason(UNPROVEN, "note"),) if unproven else ()
    return Place(Candidate(name, None), Estimate(strength, 0.0, "family", ()), against, None)


@pytest.mark.parametrize(
    ("strength", "chosen"), [(1.8, "old/model"), (2.0, "old/model"), (2.1, "new/model")]
)
def test_price_alone_never_picks_an_untested_model(strength: float, chosen: str) -> None:
    order = [place("old/model", 2.0), place("new/model", strength, unproven=True)]
    best = pick_from(make_field(order, "save"), lambda p: 1 if p.who.model == "new/model" else 9)
    assert best is not None and best.place.who.model == chosen


def test_an_objection_does_not_hide_a_better_tested_model_from_a_newcomer() -> None:
    doubted = replace(place("old/best", 2.0), against=(Reason("preview_release", "rather_not"),))
    weaker = place("old/plain", 1.2)
    new = place("new/model", 1.5, unproven=True)

    def cost(p: Place) -> float:
        return {"new/model": 1, "old/plain": 5, "old/best": 9}[p.who.model]

    for setting in ("best", "balanced", "save"):
        without = pick_from(make_field([weaker, doubted], setting), cost)
        with_it = pick_from(make_field([weaker, new, doubted], setting), cost)
        assert without is not None and with_it is not None
        assert with_it.place == without.place


@pytest.mark.parametrize(
    ("id", "maker"),
    [
        ("anthropic/claude-haiku-4-5", "anthropic"),
        ("alibaba/qwen3.7-max", "alibaba"),
        ("anthropic/claude-haiku-4.5-fast", "anthropic"),
        ("anthropic/claude-haiku-4.5-thinking", "anthropic"),
    ],
)
def test_a_lookalike_is_not_listed_and_borrows_nothing(id: str, maker: str) -> None:
    base = load_catalog()
    result = discover(base, [offer(id, maker=maker)], TODAY)
    assert list(result.listing) == list(base.cards)
    assert result.routing.models == base.models
    # It can still be named through a connection, as itself.
    assert result.matching[-1]["model_id"] == id
    assert result.matching[-1]["scores"] == []


@pytest.mark.parametrize("id", ["acme/rocket-1-batch", "acme/rocket-1:batch"])
def test_a_batch_model_is_not_found_at_all(id: str) -> None:
    base = load_catalog()
    for connection in ("openrouter", "vercel"):
        result = discover(base, [offer(id, connection)], TODAY)
        assert result.routing.known == base.known
        assert len(result.matching) == len(base.cards)


async def test_a_connection_only_model_is_named_and_saved_but_not_listed(
    database_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(rediscovery, "CHECK_SECONDS", 0.05)
    name = "anthropic/claude-rocket-1"
    env = {"HEIMDALL_OPERATOR_KEY": OPERATOR}
    ask = {"model": name, "max_tokens": 10, "messages": [{"role": "user", "content": "hi"}]}
    operator = {"Authorization": f"Bearer {OPERATOR}"}
    async with running_app(database_url, tmp_path, pool_file=False, env=env) as world:
        await world.connect(
            "anthropic",
            KEYS["anthropic"],
            offers=[connected_offer("anthropic", model="claude-rocket-1", maker="anthropic")],
        )

        async def answers() -> bool:
            return (await world.client.post("/v1/messages", json=ask)).status_code == 200

        await until(answers)
        found = await world.client.get("/v1/catalog", params={"search": "rocket"})
        assert found.json()["models"] == []
        routing = f"/v1/operator/workspaces/{world.workspace}/routing"
        others = sorted(load_catalog().models)[:2]
        saved = await world.client.put(routing, json={"models": [name, *others]}, headers=operator)
        assert saved.status_code == 200, saved.text
        assert saved.json()["no_longer_available"] == []


def test_pricing_a_model_that_only_a_gone_connection_had_is_refused() -> None:
    with pytest.raises(ApiError) as refused:
        rediscovery.Priced()["acme/rocket-1"]
    assert refused.value.code == "NO_SUITABLE_CONNECTION"


async def test_unchanged_lists_are_not_applied_again() -> None:
    applied: list[Discovered] = []
    store = Store()
    finder = rediscovery.Rediscovery(load_catalog(), store, applied.append)  # type: ignore[arg-type]
    store.offers = [offer()]
    await finder.check()
    await finder.check()
    assert len(applied) == 1
    store.offers = [offer(), offer("acme/rocket-2")]
    await finder.check()
    assert len(applied) == 2


async def test_what_the_store_saw_first_lately_is_marked_new() -> None:
    class Seen(Store):
        async def first_sightings(self) -> dict[tuple[str, str], tuple[datetime, bool]]:
            return {("openrouter", offer().id): (datetime.now(UTC), False)}

    applied: list[Discovered] = []
    store = Seen()
    store.offers = [offer()]
    await rediscovery.Rediscovery(load_catalog(), store, applied.append).check()  # type: ignore[arg-type]
    assert [c["model_id"] for c in applied[-1].public if c.get("new")] == [offer().id]


async def test_a_slow_first_check_does_not_hold_up_the_start(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(rediscovery, "STARTUP_SECONDS", 0.05)

    class Stuck(Store):
        async def readings(self) -> list[Any]:
            await asyncio.sleep(60)
            return []

    finder = rediscovery.Rediscovery(load_catalog(), Stuck(), lambda _: None)  # type: ignore[arg-type]
    async with asyncio.timeout(5):
        await finder.first_check()


def test_an_untested_model_alone_can_be_chosen() -> None:
    best = pick_from(make_field([place("new/model", 1.5, unproven=True)], "balanced"), lambda _: 1)
    assert best is not None and best.reason == "best_value"


async def test_only_what_appears_after_a_first_reading_is_marked_new(
    database_url: str, tmp_path: Path
) -> None:
    def sold(name: str) -> dict[str, Any]:
        price = {"input": 1.0, "output": 2.0}
        limits = {"context_window": 100_000, "max_output": 8_000}
        card = {"model_id": name, "name": name, "price_usd_per_million": price, "limits": limits}
        return listed(card)

    async with running_app(database_url, tmp_path, pool_file=False) as world:
        applied: list[Discovered] = []
        store = world.app.state.offers
        finder = rediscovery.Rediscovery(load_catalog(), store, applied.append)
        await release(world, sold("acme/rocket-1"))
        await finder.check()
        # A source is read at most once a minute, so age the first reading.
        await world.app.state.offers._pool.execute(
            "UPDATE core.offer_readings SET last_try = last_try - interval '2 minutes',"
            " last_success = last_success - interval '2 minutes'"
        )
        await release(world, sold("acme/rocket-1"), sold("acme/rocket-2"))
        await finder.check()
        assert [c["model_id"] for c in applied[-1].public if c.get("new")] == ["acme/rocket-2"]


def score_file_for(*names: str, value: float = 90.0) -> ScoreFile:
    entries = tuple(Entry(n, "coding", "a-site", None, None, None, value) for n in names)
    return ScoreFile(TODAY, entries)


def test_scores_reach_new_and_listed_cards() -> None:
    base = load_catalog()
    cards = read_cards(SCORECARD)
    plain = discover(base, [offer()], TODAY)
    name = "acme/rocket-1"
    assert is_estimated(next(c for c in plain.public if c["model_id"] == name))
    found = discover(apply(base, score_file_for(name), cards), [offer()], TODAY)
    for listing in (found.public, found.listing, found.routing.cards, found.matching):
        card = next(c for c in listing if c["model_id"] == name)
        assert not is_estimated(card)
        assert card["family"] == "acme"
    assert found.routing.version != base.version
    assert len(found.listing) == len(plain.listing)


async def test_scores_apply_without_offers_and_a_new_file_is_applied_again() -> None:
    applied: list[Discovered] = []
    base = load_catalog()
    name = next(c["model_id"] for c in base.cards if is_estimated(c) and c["variant"] is None)
    finder = rediscovery.Rediscovery(
        base,
        Store(),  # type: ignore[arg-type]
        applied.append,
        cards=read_cards(SCORECARD),
    )
    await finder.check()
    assert not applied
    finder.set_scores(score_file_for(name))
    await finder.check()
    assert not is_estimated(next(c for c in applied[-1].public if c["model_id"] == name))
    finder.set_scores(score_file_for(name, value=10.0))
    await finder.check()
    assert len(applied) == 2


async def test_a_file_that_arrives_during_a_rebuild_is_not_lost(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    applied: list[Discovered] = []
    store = Store()
    finder = rediscovery.Rediscovery(
        load_catalog(),
        store,  # type: ignore[arg-type]
        applied.append,
        cards=read_cards(SCORECARD),
    )
    present = store.present

    async def arrives(connection: str) -> list[Offer]:
        finder.set_scores(score_file_for("acme/rocket-1"))
        return await present(connection)

    store.offers = [offer()]
    monkeypatch.setattr(store, "present", arrives)
    await finder.check()
    monkeypatch.setattr(store, "present", present)
    await finder.check()
    assert [is_estimated(a.public[-1]) for a in applied] == [True, False]


async def test_a_running_server_takes_the_score_file(
    database_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    name = next(
        c["model_id"] for c in load_catalog().cards if is_estimated(c) and c["variant"] is None
    )
    body = {
        "version": 1,
        "date": TODAY.isoformat(),
        "scores": [
            {"model_id": name, "area": "coding", "source": "a-site", "effort": None, "value": 9}
        ],
    }
    ready = asyncio.Event()

    async def download(*_: object) -> bytes:
        await ready.wait()
        return json.dumps(body).encode()

    monkeypatch.setattr(score_fetch, "_download", download)
    env = {
        "HEIMDALL_SCORES_URL": "https://scores.example/scores.json",
        "HEIMDALL_SCORES_FILE": str(tmp_path / "kept.json"),
    }
    async with running_app(database_url, tmp_path, pool_file=False, env=env) as world:

        async def estimated() -> bool:
            found = await world.client.get("/v1/catalog", params={"search": name, "limit": 100})
            return bool(next(m for m in found.json()["models"] if m["id"] == name)["estimated"])

        async def scored() -> bool:
            return not await estimated()

        assert await estimated()
        ready.set()
        await until(scored)
    assert (tmp_path / "kept.json").exists()
