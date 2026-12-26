"""Models that providers sell and the scorecard does not have yet."""

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from heimdall_api.catalog import Catalog, load_catalog
from heimdall_api.choosing import RequestFacts
from heimdall_api.connections import BY_ID, Connection
from heimdall_api.discovery import NEW_DAYS, Discovered, discover
from heimdall_api.errors import ApiError
from heimdall_api.formats import Turns
from heimdall_api.gates import find_replaced, line_of
from heimdall_api.live import LiveRouter
from heimdall_api.model_list import model_list_route
from heimdall_api.offer import Abilities, Door, Limits, Offer, Price, When
from heimdall_api.offer_catalog import build_offer_catalog
from heimdall_api.offer_matching import match_card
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
    """Every usable model that was found, listed or only reached through a connection."""
    return {c["model_id"] for c in result.matching if c.get("generated")}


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


def sent(result: Discovered, offers: list[Offer], model: str) -> list[str]:
    """The provider ids that can serve this model through a connection."""
    group = build_offer_catalog(offers, result.matching).models.get(model)
    return [] if group is None else [o.id for o in group.offers]


@pytest.mark.parametrize("own_price", ["0.0001", None])
def test_a_sibling_never_supplies_price_or_sent_name(base: Catalog, own_price: str | None) -> None:
    cheap = offer("acme/0-cheap", canonical_id="acme/a", price="0.000001")
    own = offer("acme/a", price=own_price)
    result = found(base, cheap, own)
    if own_price is None:
        assert "acme/a" not in result.routing.models
    else:
        assert result.routing.models["acme/a"].prices[0].input == 100_000_000_000
    assert "acme/0-cheap" not in sent(result, [cheap, own], "acme/a")


def test_an_unusable_sibling_is_set_apart_too(base: Catalog) -> None:
    other = offer("acme/0-cheap", canonical_id="acme/a", limits=Limits(context=1000))
    own = offer("acme/a")
    result = found(base, other, own)
    assert sent(result, [other, own], "acme/a") == ["acme/a"]
    assert match_card(other, result.matching) is None


@pytest.mark.parametrize("listed_price", ["0.000001", None])
def test_a_dated_name_does_not_take_the_listed_one(base: Catalog, listed_price: str | None) -> None:
    dated = "openai/gpt-99-2027-01-01"
    routed = offer("openai/gpt-99", maker="openai", canonical_id=dated, price=listed_price)
    direct = offer("gpt-99", "openai", "openai", sources={"prices": "model-prices"})
    snapshot = offer("gpt-99-2027-01-01", "openai", "openai")
    result = found(base, routed, direct, snapshot)
    assert "openai/gpt-99" in new_ids(base, result)
    assert "gpt-99" in sent(result, [routed, direct, snapshot], "openai/gpt-99")
    if listed_price:
        assert result.routing.models["openai/gpt-99"]
        assert dated not in new_ids(base, result)
    # An unpriced listing of the dated name takes nothing away either.
    bare = offer(dated, maker="openai", price=None)
    priced = offer("openai/gpt-99", maker="openai", canonical_id=dated)
    assert new_ids(base, found(base, priced, bare)) == {"openai/gpt-99"}
    alone = found(base, offer("openai/gpt-99", maker="openai", canonical_id=dated))
    assert new_ids(base, alone) == {"openai/gpt-99"}


def lines(input: str, output: str, above: int | None = None) -> tuple[Price, ...]:
    when = When(above_tokens=above)
    return (
        Price(what="input", usd=Decimal(input), when=when),
        Price(what="output", usd=Decimal(output), when=when),
    )


@pytest.mark.parametrize(
    "bad",
    [
        {"prices": lines("0", "0")},
        {"prices": lines("0", "2")},
        {"prices": lines("1", "2") + lines("0", "0", 200_000)},
        {"prices": lines("1e-30", "2")},
        {"prices": lines("1", "5000")},
        {"limits": Limits(context=10**15, output=100)},
        {"limits": Limits(context=1000, output=2000)},
    ],
)
def test_zero_and_absurd_values_are_never_used(base: Catalog, bad: dict[str, Any]) -> None:
    for offers in ([offer(**bad)], [offer(**bad), offer(connection="vercel")]):
        result = found(base, *offers)
        assert "acme/rocket-1" in result.routing.known
        assert "acme/rocket-1" not in result.routing.models
        assert not new_ids(base, result)


def test_only_a_free_name_may_cost_nothing(base: Catalog) -> None:
    result = found(base, offer("acme/rocket-1:free", price="0"))
    assert new_ids(base, result) == {"acme/rocket-1:free"}


@pytest.mark.parametrize(
    "bad",
    [
        "acme/a\x07b",
        "acme/a\u202eb",
        "acme/",
        "acme/x:",
        "acme/..",
        "acme/a..b",
        "acme/a?b",
        "acme/a#b",
        "acme/a b",
    ],
)
def test_malformed_ids_are_refused(base: Catalog, bad: str) -> None:
    result = found(base, offer(bad))
    assert result.routing.known == base.known
    assert len(result.matching) == len(base.cards)


def listed(base: Catalog, result: Discovered) -> set[str]:
    """The new models on the public list."""
    return {c["model_id"] for c in result.public[len(base.cards) :]}


@pytest.mark.parametrize(
    "name",
    [
        "anthropic/claude-haiku-4.5-20251001",
        "anthropic/claude-haiku-4.5-latest",
        "anthropic/claude-haiku-4.5-preview",
        "anthropic/claude-haiku-4.5-highspeed",
        "anthropic/claude-haiku-4.5-ultrafast",
        "anthropic/claude-4.5-haiku",
        "anthropic/claude-4-5-haiku-20251001",
        "anthropic/claude-haiku-4.5:beta",
        "anthropic/claude-haiku-4.5:extended",
        "anthropic/claude-haiku-4.5:nitro",
        "openai/gpt-5-2025-08-07",
        "openai/gpt5",
        "google/gemini-3-flash-preview-05-20",
    ],
)
def test_another_spelling_of_a_scored_model_is_not_listed(base: Catalog, name: str) -> None:
    result = found(base, offer(name, maker=name.split("/")[0]))
    assert not listed(base, result)
    assert new_ids(base, result) == {name}


@pytest.mark.parametrize(
    "name",
    [
        "google/gemini-3-flash",  # only the preview is scored
        "openai/gpt-chat",  # only gpt-chat-latest is scored
        "morph/morph-v3",  # only the -fast one is scored
        "anthropic/claude-haiku-4.5-mini",
        "anthropic/claude-haiku-4.6",
        "openai/gpt-5:free",
    ],
)
def test_a_different_model_stays_listed(base: Catalog, name: str) -> None:
    offers = offer(name, maker=name.split("/")[0], price="0" if ":free" in name else "0.000001")
    assert listed(base, found(base, offers)) == {name}


@pytest.mark.parametrize("batch", ["-batch", ":batch", "-batch-v2"])
def test_batch_names_get_no_card(base: Catalog, batch: str) -> None:
    result = found(base, offer(f"acme/r-1{batch}"))
    assert result.routing.known == base.known
    assert not new_ids(base, result)


@pytest.mark.parametrize(
    "names, kept",
    [
        (["rocket-1-latest", "rocket.1", "rocket-1", "rocket1"], "rocket-1"),
        (["rocket-1-preview", "rocket-1-latest"], "rocket-1-latest"),
        (["rocket-1-20250101", "rocket-1-20250601"], "rocket-1-20250601"),
    ],
)
def test_newcomers_are_listed_once(base: Catalog, names: list[str], kept: str) -> None:
    offers = [offer(f"acme/{n}") for n in names]
    for order in (offers, offers[::-1]):
        result = found(base, *order)
        assert listed(base, result) == {f"acme/{kept}"}
        assert {f"acme/{n}" for n in names} <= set(result.routing.models)
        assert new_ids(base, result) == {f"acme/{n}" for n in names}


@pytest.mark.parametrize(
    "names, kept",
    [
        (["x-preview-05-20", "x-preview-06-05", "x-preview-03-01"], {"x-preview-06-05"}),
        (["x-thinking", "x-preview", "x-fast"], {"x-thinking", "x-preview", "x-fast"}),
        (["x-thinking", "x-preview", "x-fast", "x"], {"x"}),
        (["x-fast", "x-fast-20250101"], {"x-fast"}),
    ],
)
def test_which_newcomers_are_offered(base: Catalog, names: list[str], kept: set[str]) -> None:
    result = found(base, *(offer(f"acme/{n}") for n in names))
    assert listed(base, result) == {f"acme/{n}" for n in kept}


def test_a_repeat_is_left_off_the_public_list_only(base: Catalog) -> None:
    name = "acme/rocket-1-20250101"
    result = found(base, offer(), offer(name, price="0.0000001"))
    assert listed(base, result) == {"acme/rocket-1"}
    wishes = Wishes(lambda: None, base.cards, base.known)  # type: ignore[arg-type, return-value]
    wishes.reload(result.listing, result.routing.known, result.public)
    app = FastAPI()
    app.include_router(model_list_route(wishes.shown))
    page = TestClient(app).get("/v1/catalog", params={"search": "acme/"}).json()
    assert [m["id"] for m in page["models"]] == ["acme/rocket-1"]
    # Saving, keys and routing screens see it.
    assert name in _CurrentNames(wishes)
    assert name in policy_options(Preferences(), wishes.cards)["allowed_models"]
    router = LiveRouter(result.routing)
    assert name in router.allowed(Preferences().rules)
    assert router.decide(ask(name), None, Preferences()).choice.model == name


@pytest.mark.parametrize("batch", ["_batch", ".batch", "-batches", "-batch.v2"])
def test_other_batch_spellings_are_only_hidden(base: Catalog, batch: str) -> None:
    name = f"acme/r-1{batch}"
    for offers in ([offer(name)], [offer("acme/r-1"), offer(name, price="0.0000001")]):
        result = found(base, *offers)
        assert (name in listed(base, result)) == (len(offers) == 1)
        router = LiveRouter(result.routing)
        assert name in router.allowed(Preferences().rules)
        assert router.decide(ask(name), None, Preferences()).choice.model == name
        pinned = Preferences(pinned_model=name)
        assert router.decide(ask("auto"), None, pinned).choice.model == name
        saved = Preferences(models=frozenset({name}))
        assert router.decide(ask("auto"), None, saved).choice.model == name


@pytest.mark.parametrize(
    "plain, repeat",
    [
        ("acme/rocket-1", "acme/rocket-1-20250101"),
        ("acme/rocket-1", "acme/rocket-1.batch"),
        ("openai/gpt-5", "openai/gpt-5-2025-08-07"),
    ],
)
@pytest.mark.parametrize("why", ["blocked", "too_dear"])
def test_a_repeat_serves_when_its_plain_model_cannot(
    base: Catalog, plain: str, repeat: str, why: str
) -> None:
    maker = plain.split("/")[0]
    sold = [
        offer(plain, maker=maker, price="0.0001"),
        offer(repeat, maker=maker, price="0.000001"),
    ]
    result = found(base, *sold)
    facts = RequestFacts(
        format="chat_completions",
        now=NOW,
        input_tokens=100,
        output_tokens=100,
        reads=frozenset({"text"}),
        writes=frozenset({"text"}),
    )
    connection = Connection(
        id=uuid.uuid4(),
        workspace="workspace",
        provider="openrouter",
        label="",
        ending="0001",
        auto_switch=True,
        enabled=True,
        position=0,
        created_at=NOW,
    )
    view = LiveRouter(result.routing).with_offers(
        build_offer_catalog(sold, result.matching), request=facts, connections=[connection]
    )
    chosen = Preferences(blocked=frozenset({plain}) if why == "blocked" else frozenset())
    # A tenth of a dollar covers the repeat's hold and not the plain model's.
    left = 100_000_000 if why == "too_dear" else None
    assert view.decide(ask("auto"), None, chosen, left_nanos=left).choice.model == repeat
    assert repeat in view.allowed(chosen.rules)


def test_new_is_what_was_first_seen_lately_but_not_in_a_first_reading(base: Catalog) -> None:
    offers = [offer(f"acme/{n}") for n in ("fresh", "old", "baseline", "unseen")]
    offers.append(offer("acme/old", "vercel"))
    lately = NOW - timedelta(days=1)
    seen = {
        ("openrouter", "acme/fresh"): (lately, False),
        ("openrouter", "acme/old"): (lately, False),
        ("vercel", "acme/old"): (NOW - timedelta(days=NEW_DAYS), False),
        ("openrouter", "acme/baseline"): (lately, True),
    }
    result = discover(base, offers, TODAY, seen)
    for cards in (result.listing, result.public):
        assert {c["model_id"] for c in cards if c.get("new")} == {"acme/fresh"}
    assert not any(c.get("new") for c in discover(base, offers, TODAY).listing)


def test_a_model_without_a_price_or_limit_is_shown_as_pending_and_never_free(
    base: Catalog,
) -> None:
    result = found(
        base,
        offer("acme/no-price", price=None),
        offer("acme/no-limit", limits=Limits()),
        offer("acme/rocket-1"),
    )
    assert new_ids(base, result) == {"acme/rocket-1"}
    assert not any(c.get("pending") for c in (*result.listing, *result.routing.cards))
    app = FastAPI()
    app.include_router(model_list_route(result.public))
    client = TestClient(app)

    def listed(**params: str) -> list[dict[str, Any]]:
        params = {"search": "acme/", **params}
        models: list[dict[str, Any]] = client.get("/v1/catalog", params=params).json()["models"]
        return models

    shown = {m["id"]: m for m in listed(sort="cheapest")}
    assert list(shown)[0] == "acme/rocket-1" and len(shown) == 3
    assert shown["acme/rocket-1"]["estimated"] and not shown["acme/rocket-1"]["pending"]
    for name in ("acme/no-price", "acme/no-limit"):
        assert shown[name]["pending"] and shown[name]["input_usd_per_million"] is None
        assert shown[name]["can"] == []
    assert listed(can="free") == []
