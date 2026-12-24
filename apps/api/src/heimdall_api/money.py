"""Exact money. Every amount is an integer number of nano-dollars."""

from decimal import ROUND_CEILING, ROUND_HALF_UP, Decimal, InvalidOperation

NANOS = 1_000_000_000
MAX_NANOS = 2**63 - 1


def usd_to_nanos(amount: Decimal | str, *, round_up: bool = False) -> int:
    """Convert dollars to nanos. Rejects negative, non-finite and oversized amounts."""
    try:
        value = Decimal(amount)
    except InvalidOperation as exc:
        raise ValueError("not a decimal amount") from exc
    if not value.is_finite() or value < 0 or value > Decimal(MAX_NANOS) / NANOS:
        raise ValueError("amount out of range")
    rounding = ROUND_CEILING if round_up else ROUND_HALF_UP
    return int((value * NANOS).to_integral_value(rounding=rounding))


def nanos_to_usd(nanos: int) -> str:
    sign = "-" if nanos < 0 else ""
    whole, fraction = divmod(abs(nanos), NANOS)
    return f"{sign}{whole}.{fraction:09d}"


def token_cost_ceiling(tokens: int, nanos_per_million: int) -> int:
    """Cost of tokens at a per-million price, rounded up so a hold is never too small."""
    if tokens < 0 or nanos_per_million < 0:
        raise ValueError("tokens and price must not be negative")
    return -(-tokens * nanos_per_million // 1_000_000)


MAX_CAP_NANOS = usd_to_nanos("1000000")
