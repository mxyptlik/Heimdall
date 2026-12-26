"""Models that providers sell and the scorecard does not have yet."""

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from heimdall_api.catalog import Catalog, load_catalog
from heimdall_api.connections import BY_ID
from heimdall_api.discovery import Discovered, discover
from heimdall_api.errors import ApiError
from heimdall_api.formats import Turns
from heimdall_api.gates import find_replaced, line_of
from heimdall_api.live import LiveRouter
from heimdall_api.model_list import model_list_route
from heimdall_api.offer import Abilities, Door, Limits, Offer, Price
from heimdall_api.offer_catalog import build_offer_catalog
from heimdall_api.people import Wishes, _CurrentCards, _CurrentNames
from heimdall_api.preferences import Preferences, policy_options
from heimdall_api.ranking import Candidate
from heimdall_api.routing import Ask

NOW = datetime.now(UTC)
TODAY = NOW.date()


@pytest.fixture(scope="module")
def base() -> Catalog:
    return load_catalog()


def offer(
    id: str = "acme/rocket-1",
    connection: str = "openrouter",
    maker: str | None = "acme",
    price: str | None = "0.000001",
    **over: Any,
) -> Offer:
    fields: dict[str, Any] = {
        "connection": connection,
        "id": id,
        "name": id,
        "kind": "chat",
        "read_at": NOW,
        "maker": maker,
        "reads": frozenset({"text"}),
        "writes": frozenset({"text"}),
        "limits": Limits(context=100_000, output=8_000),
        "can": Abilities(tools=True, structured_output=True),
        "doors": (Door(format="chat_completions", base_url=BY_ID["openrouter"].base_url),),
        "paid_by": "use",
        "prices": ()
        if price is None
        else (
            Price(what="input", usd=Decimal(price) * 1_000_000),
            Price(what="output", usd=Decimal(price) * 2_000_000),
        ),
    }
    return Offer(**{**fields, **over})


def found(base: Catalog, *offers: Offer) -> Discovered:
    return discover(base, offers, TODAY)


def new_ids(base: Catalog, result: Discovered) -> set[str]:
    return {c["model_id"] for c in result.listing} - {c["model_id"] for c in base.cards}


def test_a_new_model_gets_a_card_from_its_offer(base: Catalog) -> None:
    result = found(base, offer())
    card = result.listing[-1]
    assert card["model_id"] == "acme/rocket-1"
    assert card["generated"] and card["scores"] == []
    assert card["price_usd_per_million"]["input"] == 1.0
    assert "acme/rocket-1" in result.routing.models
    who = Candidate("acme/rocket-1", None)
    task = next(iter(base.tasks.values()))
    assert result.routing.ranker.estimate(who, task).evidence == "none"


@pytest.mark.parametrize(
    "bad",
    [
        offer(price=None),
        offer(limits=Limits(context=100_000)),
        offer(limits=Limits(output=8_000)),
        offer(writes=None),
    ],
)
def test_without_price_or_limits_it_is_only_known_by_name(base: Catalog, bad: Offer) -> None:
    result = found(base, bad)
    assert "acme/rocket-1" in result.routing.known
    assert "acme/rocket-1" not in result.routing.models
    assert not new_ids(base, result)
    assert len(result.matching) == len(base.cards)


@pytest.mark.parametrize(
    "bad",
    [
        offer(maker=None),
        offer(alias_of="acme/rocket-2"),
        offer(id="~acme/rocket-latest"),
        offer(kind="image"),
        offer(stage="retired"),
        offer(id="ft:gpt-x:me", maker="openai", connection="openai"),
        offer(id="auto-rocket"),
        offer(connection="models-dev"),
    ],
)
def test_offers_that_never_get_a_card(base: Catalog, bad: Offer) -> None:
    result = found(base, bad)
    assert result.routing.known == base.known
    assert not new_ids(base, result)


def test_a_scorecard_card_wins(base: Catalog) -> None:
    card = next(c for c in base.cards if ":" not in c["model_id"])
    same = offer(card["model_id"], maker=card["provider"])
    result = found(base, same)
    assert not new_ids(base, result)
    assert result.routing.models[card["model_id"]] is base.models[card["model_id"]]
    # A second name for it from a reseller must not make the match ambiguous.
    other = offer(f"{card['provider']}/rocket-fast", maker=card["provider"])
    other = other.model_copy(update={"canonical_id": card["model_id"]})
    assert not new_ids(base, found(base, other))


def test_direct_prices_come_only_from_the_price_list(base: Catalog) -> None:
    direct = offer(
        "claude-rocket-9-1",
        connection="anthropic",
        maker="anthropic",
        sources={"prices": "models-dev"},
    )
    assert not new_ids(base, found(base, direct))
    priced = direct.model_copy(update={"sources": {"prices": "model-prices"}})
    result = found(base, priced)
    name = "anthropic/claude-rocket-9.1"
    assert new_ids(base, result) == {name}
    # Only a direct connection sells it, so the router without one does not have it.
    assert name not in result.routing.models and name in result.routing.known
    assert name in build_offer_catalog([priced], result.matching).models


def test_one_card_for_the_same_model_and_the_makers_name_first(base: Catalog) -> None:
    direct = offer("claude-rocket-9-1", "anthropic", "anthropic", name="Claude Rocket")
    resold = offer("anthropic/claude-rocket-9.1", maker="anthropic", name="Resold")
    result = found(base, resold, direct)
    assert new_ids(base, result) == {"anthropic/claude-rocket-9.1"}
    assert result.listing[-1]["name"] == "Claude Rocket"
    free = found(base, offer(), offer("acme/rocket-1:free", price="0"))
    assert new_ids(base, free) == {"acme/rocket-1", "acme/rocket-1:free"}


def test_a_newcomer_takes_its_line_s_family_and_replaces_nothing(base: Catalog) -> None:
    old = next(
        c
        for c in base.cards
        if c["provider"] == "anthropic" and c["released"] and "sonnet" in c["model_id"]
    )
    name = "anthropic/claude-sonnet-99"
    assert line_of(name) == line_of(old["model_id"])
    result = found(base, offer(name, maker="anthropic", released="2099-01-01"))
    assert result.listing[-1]["released"] == "2099-01-01"
    assert result.listing[-1]["family"] == old["family"]
    assert find_replaced(result.matching) == find_replaced(base.cards)
    assert result.routing.replaced == base.replaced
    task = next(iter(base.tasks.values()))
    ranker = result.routing.ranker
    assert ranker.estimate(Candidate(name, None), task).evidence == "family"
    proven = Candidate(old["model_id"], None)
    assert ranker.estimate(proven, task) == base.ranker.estimate(proven, task)


def ask(model: str) -> Ask:
    return Ask(model, None, False, 400, 500, Turns("hi", 0, 0, 0, False, 0, False))


def test_reload_takes_the_new_model_and_keeps_resting(base: Catalog) -> None:
    router = LiveRouter(base)
    rested = next(iter(base.models))
    router.rest(rested)
    with pytest.raises(ApiError):
        router.decide(ask("acme/rocket-1"), None, Preferences())
    router.reload(found(base, offer()).routing)
    decision = router.decide(ask("acme/rocket-1"), None, Preferences())
    assert decision.choice.model == "acme/rocket-1"
    assert rested in router._resting_now(False)
    assert router.decide(ask("auto"), None, Preferences()).choice.model != "acme/rocket-1"
    own = frozenset({"acme/rocket-1"})
    assert router.decide(ask("auto"), None, Preferences(models=own)).choice.model in own
    # A request that chose it before it vanished can still be priced.
    router.reload(base)
    assert router.expected_cost(decision.choice, ask("acme/rocket-1"))
    with pytest.raises(ApiError):
        router.decide(ask("acme/rocket-1"), None, Preferences())


def test_a_person_s_own_list_does_not_grow(base: Catalog) -> None:
    result = found(base, offer())
    own = frozenset(list(base.models)[:3])
    shown = policy_options(Preferences(models=own), result.listing)
    assert shown["models"] == sorted(own)
    assert "acme/rocket-1" not in shown["allowed_models"]
    unlimited = policy_options(Preferences(), result.listing)
    assert "acme/rocket-1" in unlimited["allowed_models"]


def test_readers_see_reloaded_cards(base: Catalog) -> None:
    result = found(base, offer(), offer("acme/pending-1", price=None))
    wishes = Wishes(lambda: None, base.cards, base.known)  # type: ignore[arg-type, return-value]
    cards, names = _CurrentCards(wishes), _CurrentNames(wishes)
    app = FastAPI()
    app.include_router(model_list_route(lambda: wishes.cards))
    client = TestClient(app)

    def listed() -> list[str]:
        page = client.get("/v1/catalog", params={"search": "acme/"}).json()
        return [m["id"] for m in page["models"]]

    assert listed() == [] and "acme/rocket-1" not in names
    wishes.reload(result.listing, result.routing.known)
    assert listed() == ["acme/rocket-1"]
    assert "acme/rocket-1" in names and "acme/pending-1" not in names
    assert "acme/pending-1" in wishes.others
    assert len(cards) == len(result.listing) and cards[-1]["model_id"] == "acme/rocket-1"
    assert {"acme/rocket-1", "x"} - names == {"x"}
