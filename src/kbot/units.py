"""Money, price and quantity units. The single place for YES/NO price conversions.

Rules (VERIFIED_FACTS §2):
  * prices are fixed-point dollar strings ("0.5600"); counts are strings with up to 2 decimals
  * always Decimal, never float
  * a contract pays $1; YES price p  <=>  NO price 1 - p
"""
from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

ONE = Decimal("1")
ZERO = Decimal("0")
CENT = Decimal("0.01")


class UnitError(ValueError):
    pass


def dec(x: str | int | Decimal) -> Decimal:
    """Parse a Kalshi fixed-point string (or int) to Decimal. Floats are refused."""
    if isinstance(x, float):
        raise UnitError("floats are not allowed for prices or quantities")
    try:
        d = Decimal(str(x))
    except (InvalidOperation, ValueError):
        raise UnitError(f"not a decimal: {x!r}") from None
    if not d.is_finite():
        raise UnitError(f"not finite: {x!r}")
    return d


def price(x: str | Decimal) -> Decimal:
    p = dec(x)
    if not (ZERO <= p <= ONE):
        raise UnitError(f"price out of [0, 1]: {x!r}")
    return p


def complement(p: Decimal) -> Decimal:
    """YES price <-> NO price for the same contract."""
    return ONE - p


def round2(x: Decimal) -> Decimal:
    """Round half-up to 2 decimals (settlement rounding, SETTLEMENT_SPEC §3)."""
    return x.quantize(CENT, rounding=ROUND_HALF_UP)


def on_grid(p: Decimal, price_ranges: list[dict]) -> bool:
    """True if p is a valid price under a market's `price_ranges`
    ([{"start": "0.0000", "end": "0.1000", "step": "0.0010"}, ...]). Boundaries belong to the
    range that starts there; the final end is inclusive."""
    for i, r in enumerate(price_ranges):
        start, end, step = dec(r["start"]), dec(r["end"]), dec(r["step"])
        last = i == len(price_ranges) - 1
        if start <= p < end or (last and p == end):
            return (p - start) % step == 0
    return False
