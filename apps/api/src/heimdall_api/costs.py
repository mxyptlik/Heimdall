"""Exact token-based cost calculation for providers that do not return a dollar cost.

Prices are always in nano-dollars per million tokens. A model from the pool already stores
them that way. An offer from a provider gives decimal US dollars per million tokens, which are
converted exactly with Decimal and rounded up, so a calculated cost is never too small.
"""

from dataclasses import dataclass
from decimal import Decimal

from .formats.base import Format, Outcome, billing_source
from .ledger import Usage
from .money import token_cost_ceiling, usd_to_nanos
from .offer import Offer, Price, shortest_long_prompt
from .pool import Model

_CORE_PRICES = ("input", "output", "cache_read", "cache_write")
_STANDARD_CACHE_MINUTES = 5
_HOUR_CACHE_MINUTES = 60
"""The default cache lifetime, which is what a standard on-demand call writes."""


@dataclass(frozen=True)
class TokenPrice:
    """Four standard prices plus the optional one-hour cache-write price, in nanos per million."""

    input: int
    output: int
    cache_read: int
    cache_write: int
    cache_write_1h: int | None = None

    def __post_init__(self) -> None:
        values: tuple[int, ...] = (self.input, self.output, self.cache_read, self.cache_write)
        if self.cache_write_1h is not None:
            values += (self.cache_write_1h,)
        if min(values) < 0:
            raise ValueError("token prices must not be negative")


def price_from_model(model: Model, input_tokens: int) -> TokenPrice | None:
    """The price of `model` for a prompt of `input_tokens` tokens, or None if none applies.

    The model's prices are already nanos per million tokens. The longest matching prompt
    length wins, using the same strict `input_tokens > above_tokens` rule as `Model.price_at`.
    """
    if input_tokens < 0 or not model.prices:
        return None
    applicable = [
        price
        for price in model.prices
        if price.above_tokens == 0 or input_tokens > price.above_tokens
    ]
    if not applicable:
        return None
    price = max(applicable, key=lambda p: p.above_tokens)
    return TokenPrice(
        input=price.input,
        output=price.output,
        cache_read=price.cache_read,
        cache_write=price.cache_write,
    )


def _is_standard_base(price: Price) -> bool:
    if price.per != "million_tokens" or price.what not in _CORE_PRICES:
        return False
    when = price.when
    return not (
        when.tier is not None
        or when.batch is True
        or when.region is not None
        or when.detail is not None
        or when.hours
    )


def _is_standard(price: Price) -> bool:
    """Whether a price line applies to a standard on-demand call.

    Tiers, batch jobs, regions, other details, time-of-day prices and non-standard cache
    lifetimes are not what an ordinary call buys, so they are left out. A cache write with no
    lifetime named, or with the default 5-minute lifetime, is standard.
    """
    if not _is_standard_base(price):
        return False
    if price.when.kept_minutes is not None:
        return price.what == "cache_write" and price.when.kept_minutes == _STANDARD_CACHE_MINUTES
    return True


def _is_hour_cache_write(price: Price) -> bool:
    return (
        _is_standard_base(price)
        and price.what == "cache_write"
        and price.when.kept_minutes == _HOUR_CACHE_MINUTES
    )


def _offer_usd(offer: Offer, what: str, input_tokens: int) -> Decimal | None:
    """The applicable standard price line for `what`, or None if there is none.

    A line applies when its `above_tokens` is unset, or `input_tokens` is long enough for the
    offer's connection (`shortest_long_prompt`). Among
    applicable lines, the longest prompt length wins.
    """
    best: tuple[tuple[int, int], Decimal] | None = None
    for price in offer.prices:
        if price.what != what or not _is_standard(price):
            continue
        above = price.when.above_tokens
        if above is not None and input_tokens < shortest_long_prompt(offer.connection, above):
            continue
        rank = (above or 0, 1 if price.when.kept_minutes == _STANDARD_CACHE_MINUTES else 0)
        if best is None or rank > best[0]:
            best = (rank, price.usd)
    return None if best is None else best[1]


def _offer_hour_cache_usd(offer: Offer, input_tokens: int) -> Decimal | None:
    """The applicable 60-minute cache-write price line, or None if there is none."""
    best: tuple[int, Decimal] | None = None
    for price in offer.prices:
        if not _is_hour_cache_write(price):
            continue
        above = price.when.above_tokens
        if above is not None and input_tokens < shortest_long_prompt(offer.connection, above):
            continue
        rank = above or 0
        if best is None or rank > best[0]:
            best = (rank, price.usd)
    return None if best is None else best[1]


def _to_nanos_per_million(usd: Decimal) -> int | None:
    """Convert decimal USD per million tokens to nanos per million, rounded up."""
    try:
        return usd_to_nanos(usd, round_up=True)
    except (ValueError, ArithmeticError):
        return None


def price_from_offer(offer: Offer, input_tokens: int) -> TokenPrice | None:
    """The standard on-demand price of `offer` for a prompt of `input_tokens` tokens.

    Returns None when the input or output price is unavailable or cannot be represented.
    A missing cache-read or cache-write price falls back to the input price, as in `pool.py`.
    A one-hour cache write uses the offer's 60-minute price, or twice the input price when the
    offer has none, never the standard five-minute cache-write price. If an explicit
    60-minute price exists but cannot be represented in nanos, the offer price is unavailable
    (None) rather than silently falling back to twice the input price.
    """
    if input_tokens < 0:
        return None
    rates: dict[str, int] = {}
    for what in _CORE_PRICES:
        usd = _offer_usd(offer, what, input_tokens)
        if usd is None:
            if what in ("input", "output"):
                return None
            continue
        nanos = _to_nanos_per_million(usd)
        if nanos is None:
            return None
        rates[what] = nanos
    if "input" not in rates or "output" not in rates:
        return None
    hour_usd = _offer_hour_cache_usd(offer, input_tokens)
    if hour_usd is None:
        hour_write = 2 * rates["input"]
    else:
        hour_nanos = _to_nanos_per_million(hour_usd)
        if hour_nanos is None:
            return None
        hour_write = hour_nanos
    return TokenPrice(
        input=rates["input"],
        output=rates["output"],
        cache_read=rates.get("cache_read", rates["input"]),
        cache_write=rates.get("cache_write", rates["input"]),
        cache_write_1h=hour_write,
    )


def _token_count(value: int | None) -> int | None:
    """Only a true, non-negative integer token count is believed."""
    if value is None or type(value) is not int or value < 0:
        return None
    return value


def cost_of(
    fmt: Format,
    outcome: Outcome,
    prices: TokenPrice | Model | Offer | None,
) -> Usage | None:
    """Calculate the exact `Usage` of `outcome`, or None when the answer is uncertain.

    The format's `token_usage` returns `(input_total, output, cache_read, cache_write)`. For
    OpenAI formats `input_total` already includes cached tokens; for Anthropic Messages it is
    fresh plus cache-read plus cache-write. In every case the costed fresh input is
    `max(input_total - cache_read - cache_write, 0)`, and each component is rounded up
    separately with `token_cost_ceiling`. When a format splits cache writes by lifetime, the
    five-minute count uses the standard cache-write price and the one-hour count uses the
    one-hour price (or twice the input price), so one-hour writes are never charged as
    five-minute writes.

    `prices` may be a ready `TokenPrice`, or a `pool.Model` or `Offer` to price for the
    reported total input token count. Missing input or output tokens, or missing prices, give
    None rather than a guess. A true zero-token usage is allowed and costs zero.
    """
    used = fmt.token_usage(outcome)
    if used is None:
        return None
    total = _token_count(used[0])
    output = _token_count(used[1])
    if total is None or output is None:
        return None
    read = 0 if used[2] is None else _token_count(used[2])
    write = 0 if used[3] is None else _token_count(used[3])
    if read is None or write is None:
        return None
    cache_read = None if used[2] is None else read
    cache_write = None if used[3] is None else write
    split = fmt.cache_write_lifetimes(outcome)
    if split is None:
        write_five = write
        write_hour = 0
    else:
        five = 0 if split[0] is None else _token_count(split[0])
        hour = 0 if split[1] is None else _token_count(split[1])
        if five is None or hour is None:
            return None
        write_five = five
        write_hour = hour
        write = five + hour
        cache_write = write
    if isinstance(prices, Model):
        prices = price_from_model(prices, total)
    elif isinstance(prices, Offer):
        prices = price_from_offer(prices, total)
    if prices is None:
        return None
    hour_write_price = prices.cache_write_1h
    if hour_write_price is None:
        hour_write_price = 2 * prices.input
    fresh = max(total - read - write, 0)
    cost = (
        token_cost_ceiling(fresh, prices.input)
        + token_cost_ceiling(output, prices.output)
        + token_cost_ceiling(read, prices.cache_read)
        + token_cost_ceiling(write_five, prices.cache_write)
        + token_cost_ceiling(write_hour, hour_write_price)
    )
    return Usage(
        cost_nanos=cost,
        served_model=outcome.served_model,
        input_tokens=total,
        output_tokens=output,
        cache_read_tokens=cache_read,
        cache_write_tokens=cache_write,
        billing_source=billing_source(outcome.usage),
    )
