"""A long-prompt price starts where the provider says, at exactly the boundary."""

from datetime import UTC, datetime
from decimal import Decimal

import pytest

from heimdall_api.catalog import make_prices
from heimdall_api.choosing import price_for_request
from heimdall_api.costs import price_from_offer
from heimdall_api.gates import Needs, most_it_could_cost
from heimdall_api.offer import Offer, Price, When
from heimdall_api.offer_card import as_card
from heimdall_api.pool import load_pool

NOW = datetime(2026, 12, 25, tzinfo=UTC)
AT = 200_000

# The connection, and the first prompt length that pays the dearer price.
CASES = [("openrouter", AT), ("vercel", AT), ("opencode-zen", AT + 1), ("opencode-go", AT + 1)]


def offer(connection: str) -> Offer:
    long = When(above_tokens=AT)
    return Offer(
        connection=connection,
        id="maker/model",
        name="Model",
        kind="chat",
        read_at=NOW,
        prices=(
            Price(what="input", usd=Decimal("1")),
            Price(what="output", usd=Decimal("2")),
            Price(what="input", usd=Decimal("3"), when=long),
            Price(what="output", usd=Decimal("4"), when=long),
            Price(
                what="cache_write", usd=Decimal("5"), when=When(above_tokens=AT, kept_minutes=60)
            ),
        ),
    )


@pytest.mark.parametrize(("connection", "first"), CASES)
def test_every_reader_of_a_stored_offer_agrees(connection: str, first: int) -> None:
    stored = Offer.model_validate_json(offer(connection).model_dump_json())
    card = as_card(stored, None)
    tiers = make_prices(card["price_usd_per_million"])
    assert tiers[1].above_tokens == first - 1
    for tokens, dear in ((first - 1, False), (first, True)):
        chosen = price_for_request(stored, tokens, 0, NOW)
        assert chosen is not None
        assert chosen.input_usd_per_million == (3 if dear else 1)
        standard = price_from_offer(stored, tokens)
        assert standard is not None
        assert standard.input == (3 if dear else 1) * 10**9
        assert standard.cache_write_1h == (5 if dear else 2) * 10**9
        needs = Needs(input_tokens=tokens, output_tokens=0, reads=frozenset())
        held = most_it_could_cost(card, needs)
        assert held == pytest.approx(tokens * (3 if dear else 1) / 1e6)


@pytest.mark.parametrize(
    ("model", "first"),
    [("openai/gpt-6.2-sol", 272_000), ("anthropic/claude-haiku-5.5", 100_000)],
)
def test_the_shipped_pool_charges_the_long_price_from_openrouters_number(
    model: str, first: int
) -> None:
    priced = load_pool().models[model]
    assert priced.price_at(first - 1) == priced.prices[0]
    assert priced.price_at(first) == priced.prices[1]
