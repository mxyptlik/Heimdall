"""The "Done when" proof of docs/new-models.md, through the running app.

A real model's card is hidden, then "released" by a stand-in provider.
"""

import json
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest

from heimdall_api import app as app_module
from heimdall_api import rediscovery, score_file
from heimdall_api.catalog import SCORECARD, Catalog, load_catalog, read_cards
from heimdall_api.discovery import discover
from heimdall_api.gates import line_of
from heimdall_api.offer import Offer
from heimdall_api.ranking import Candidate
from heimdall_api.score_fetch import ScoreFetch
from heimdall_api.sources import BY_CONNECTION

from .test_integration_e2e import Client, database_url, running_app
from .test_rediscovery import listed, release, until

__all__ = ["database_url"]
OPERATOR = "new-models-operator-key-0001"
AUTH = {"Authorization": f"Bearer {OPERATOR}"}
ENV = {"HEIMDALL_OPERATOR_KEY": OPERATOR}
TODAY = datetime.now(UTC).date()


def hidden_model(tmp_path: Path) -> tuple[dict[str, Any], Catalog]:
    """A real priced card whose family stays ranked without it, and the catalog without it."""
    full = load_catalog()
    path = tmp_path / "scorecard.json"
    for card in full.cards:
        name = card["model_id"]
        price = card["price_usd_per_million"]["input"]
        if name not in full.models or card["variant"] or card["is_router"] or not price:
            continue
        data = json.loads(SCORECARD.read_text())
        data["models"] = [c for c in data["models"] if c["model_id"] != name]
        path.write_text(json.dumps(data))
        catalog = load_catalog(path)
        task = next(iter(catalog.tasks.values()))
        for kin in catalog.cards:
            if line_of(kin["model_id"]) == line_of(name):
                found = catalog.ranker.estimate(Candidate(kin["model_id"], None), task)
                if found.evidence != "none":
                    return dict(card), catalog
    raise AssertionError("no card to hide")


def earlier_model() -> dict[str, Any]:
    """Something the provider already sold, so that the release is not its first reading."""
    return listed(
        {
            "model_id": "acme/earlier-1",
            "name": "Earlier",
            "price_usd_per_million": {"input": 1.0, "output": 2.0},
            "limits": {"context_window": 100_000, "max_output": 8_000},
        }
    )


async def first_reading(world: Client) -> None:
    await release(world, earlier_model())
    # A source is read at most once a minute, so age the first reading.
    await world.app.state.offers._pool.execute(
        "UPDATE core.offer_readings SET last_try = last_try - interval '2 minutes',"
        " last_success = last_success - interval '2 minutes'"
    )


async def entries(world: Client, name: str) -> list[dict[str, Any]]:
    found = await world.client.get("/v1/catalog", params={"search": name})
    return [m for m in found.json()["models"] if m["id"] == name]


def request(name: str) -> dict[str, Any]:
    return {"model": name, "max_tokens": 10, "messages": [{"role": "user", "content": "hi"}]}


def scores_for(name: str, day: date = TODAY) -> bytes:
    score = {
        "model_id": name,
        "area": "coding",
        "source": "stand-in",
        "effort": None,
        "value": 41.5,
    }
    return json.dumps({"version": 1, "date": day.isoformat(), "scores": [score]}).encode()


async def test_a_release_appears_new_and_estimated_is_ticked_and_answers(
    database_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(rediscovery, "CHECK_SECONDS", 0.05)
    card, catalog = hidden_model(tmp_path)
    name = card["model_id"]
    async with running_app(
        database_url, tmp_path, pool_file=False, env=ENV, catalog=catalog
    ) as world:
        routing = f"/v1/operator/workspaces/{world.workspace}/routing"
        await first_reading(world)
        assert not await entries(world, name)
        before = await world.client.post("/v1/chat/completions", json=request(name))
        assert before.status_code == 404
        # A person's own list is a limit they set.
        others = sorted(catalog.models)[:2]  # A list needs a backup.
        saved = await world.client.put(routing, json={"models": others}, headers=AUTH)
        assert saved.status_code == 200, saved.text

        await release(world, earlier_model(), listed(card))  # The one refresh.

        async def shown() -> bool:
            return bool(await entries(world, name))

        await until(shown)
        (entry,) = await entries(world, name)
        price = card["price_usd_per_million"]
        assert entry["input_usd_per_million"] == pytest.approx(price["input"])
        assert entry["output_usd_per_million"] == pytest.approx(price["output"])
        assert entry["context_tokens"] == card["limits"]["context_window"]
        assert "tools" in entry["can"]
        assert (entry["new"], entry["estimated"], entry["pending"]) == (True, True, False)

        # The estimate is its family's.
        offers = await world.app.state.offers.present("openrouter")
        found = discover(catalog, offers, TODAY).routing
        estimate = found.ranker.estimate(Candidate(name, None), next(iter(catalog.tasks.values())))
        assert estimate.evidence == "family"

        # The saved list did not grow.
        kept = await world.client.get(routing, headers=AUTH)
        assert kept.json()["models"] == others

        ticked = await world.client.put(routing, json={"models": [name, *others]}, headers=AUTH)
        assert ticked.status_code == 200, ticked.text
        answered = await world.client.post("/v1/chat/completions", json=request(name))
        assert answered.status_code == 200, answered.text
        assert world.upstream.bodies[-1]["model"] == name


async def test_a_missing_price_keeps_it_unused(
    database_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(rediscovery, "CHECK_SECONDS", 0.05)
    card, catalog = hidden_model(tmp_path)
    name = card["model_id"]
    async with running_app(database_url, tmp_path, pool_file=False, catalog=catalog) as world:
        await release(world, listed(card, priced=False))

        async def known() -> bool:
            reply = await world.client.post("/v1/chat/completions", json=request(name))
            return reply.status_code == 503

        await until(known)
        (entry,) = await entries(world, name)
        assert (entry["pending"], entry["input_usd_per_million"], entry["can"]) == (True, None, [])
        auto = await world.client.post("/v1/chat/completions", json=request("auto"))
        assert auto.status_code == 200, auto.text
        assert world.upstream.bodies[-1]["model"] != name
        assert len(world.upstream.requests) == 1


async def test_a_broken_score_file_changes_nothing(tmp_path: Path) -> None:
    good = scores_for("maker/one")
    reply = [good]
    taken: list[score_file.ScoreFile] = []
    path = tmp_path / "scores.json"
    transport = httpx.MockTransport(
        lambda _: httpx.Response(200, stream=httpx.ByteStream(reply[0]))
    )
    async with httpx.AsyncClient(transport=transport) as client:
        fetch = ScoreFetch("https://stand-in/scores.json", path, client, taken.append)
        assert await fetch.fetch()
        kept = fetch.current
        for broken in (b"{", b"[]", good[:-10], scores_for("maker/one").replace(b"41.5", b"NaN")):
            reply[0] = broken
            assert not await fetch.fetch()
            assert fetch.current == kept
            assert path.read_bytes() == good
    assert taken == [kept]


@pytest.mark.xfail(
    strict=True,
    reason="score_file.apply ignores a model with no scorecard card, and discovery builds"
    " a found model with no scores, so real scores never replace its estimate",
)
def test_real_scores_replace_the_estimate(tmp_path: Path) -> None:
    card, catalog = hidden_model(tmp_path)
    name = card["model_id"]
    scores = score_file.parse(scores_for(name), TODAY)
    ranked: Catalog = score_file.apply(catalog, scores, read_cards(tmp_path / "scorecard.json"))
    offer = _offer(card)
    found = discover(ranked, [offer], TODAY).routing
    (new,) = [c for c in found.cards if c["model_id"] == name]
    assert [s["value"] for s in new["scores"]] == [41.5]


def _offer(card: dict[str, Any]) -> Offer:
    """The released model as the app's own OpenRouter reader gives it."""
    return BY_CONNECTION["openrouter"].read({"data": [listed(card)]}, datetime.now(UTC)).offers[0]


@pytest.mark.xfail(
    strict=True,
    reason="the running app never fetches or applies the score file: nothing in it uses"
    " ScoreFetch or score_file",
)
def test_the_app_takes_the_daily_score_file() -> None:
    assert hasattr(app_module, "ScoreFetch")
