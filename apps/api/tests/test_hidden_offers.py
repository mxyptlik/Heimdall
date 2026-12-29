"""No model a provider lists is left unusable because two cards answer to it.

`recorded/offer_names.json` holds what the public lists of OpenCode Go and Zen, OpenRouter and
Vercel call each model: connection, id, canonical id and maker. Refresh it when they change.
"""

import json
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

from heimdall_api.catalog import load_catalog
from heimdall_api.discovery import discover
from heimdall_api.offer import Limits, Offer, Price
from heimdall_api.offer_matching import CardIndex, _candidate, _is_alias, match_card

READ_AT = datetime(2026, 12, 27, tzinfo=UTC)
ROWS = json.loads((Path(__file__).parent / "recorded" / "offer_names.json").read_text())


def listed(connection: str, offer_id: str, canonical: str | None, maker: str | None) -> Offer:
    """The listed names, with made-up prices and limits so that new cards are made as usual."""
    return Offer(
        connection=connection,
        id=offer_id,
        name=offer_id,
        kind="chat",
        read_at=READ_AT,
        canonical_id=canonical,
        maker=maker,
        limits=Limits(context=100_000, output=8_000),
        prices=(Price(what="input", usd=Decimal(1)), Price(what="output", usd=Decimal(2))),
    )


def match(offer: Offer, *names: str) -> str | None:
    cards = [{"model_id": name, "provider": name.partition("/")[0]} for name in names]
    card = match_card(offer, cards)
    return None if card is None else card["model_id"]


def test_no_listed_model_is_hidden_by_a_second_card() -> None:
    offers = [listed(*row) for row in ROWS]
    # The cards offers are matched with when serving: the scorecard's and the discovered ones.
    index = CardIndex(discover(load_catalog(), offers, READ_AT.date()).matching)
    hidden = []
    for offer in offers:
        near = {c["model_id"] for c in index.near(offer) if _candidate(offer, c)}
        if not _is_alias(offer) and len(near) > 1 and index.match(offer) is None:
            hidden.append((offer.connection, offer.id, sorted(near)))
    assert hidden == []


def test_the_more_exact_of_two_names_the_provider_gives_wins() -> None:
    plain, dated = "deepseek/deepseek-v4.1-flash", "deepseek/deepseek-v4.1-flash-1214"
    offer = listed("opencode-go", "deepseek-v4.1-flash", dated, "deepseek")
    assert match(offer, plain, dated) == dated
    model, fast = "zhipuai/glm-5.3", "zhipuai/glm-5.3-fast"
    offer = listed("opencode-go", "glm-5.3-fast", model, "zhipuai")
    assert match(offer, model, fast) == fast


def test_two_names_of_different_models_still_match_neither() -> None:
    mine, other = "deepseek/deepseek-v4.1-flash-1214", "deepseek/deepseek-v4.1-flash-1017"
    offer = listed("opencode-go", "deepseek-v4.1-flash-1214", other, "deepseek")
    assert match(offer, mine, other) is None
