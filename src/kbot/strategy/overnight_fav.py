"""The overnight favourite rule: the one candidate left after the 12-month search (SPEC §7.8, D-045).

At exactly 10 minutes before a KXBTC15M market closes, if that moment is between 00:00 and 05:59
America/New_York and one side's ask is 90c to 99.9c with the YES spread at most 5c, buy that side and hold
it to settlement.

Pure logic, Decimal throughout, no I/O. Used by the paper trader (`kbot overnight-paper`) and its report.

Order book (docs.kalshi.com `api-reference/market/get-market-orderbook` and
`getting_started/orderbook_responses`, read 2026-12-04; VERIFIED_FACTS 2.12): `GET /markets/{ticker}/orderbook`
returns `{"orderbook_fp": {"yes_dollars": [[price, count], ...], "no_dollars": [...]}}`, bids only, each level a
pair of fixed-point strings, ascending by price (best bid last). YES ask = 1 - best NO bid, with the size of that
NO bid; NO ask = 1 - best YES bid.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import ROUND_CEILING, Decimal
from zoneinfo import ZoneInfo

from kbot.units import ONE, ZERO, dec

ET = ZoneInfo("America/New_York")
SERIES = "KXBTC15M"
DECISION_BEFORE_CLOSE_S = 600          # exactly 10:00 before the close
HOURS_ET = (0, 6)                      # decision hour h in ET with 0 <= h < 6
LOW = Decimal("0.90")                  # the side's ask must be >= 90c ...
HIGH = ONE                             # ... and < $1
MAX_SPREAD = Decimal("0.05")           # YES ask - YES bid
FEE_RATE = Decimal("0.07")             # taker fee 0.07 x C x P x (1 - P), rounded up to the cent (VERIFIED_FACTS 7.2)
CENT = Decimal("0.01")

Level = tuple[Decimal, Decimal]        # (price, contracts)


def decision_ms(close_ms: int) -> int:
    return close_ms - DECISION_BEFORE_CLOSE_S * 1000


def decision_hour_et(close_ms: int) -> int:
    return datetime.fromtimestamp(decision_ms(close_ms) / 1000, tz=UTC).astimezone(ET).hour


def in_window(close_ms: int) -> bool:
    """True if the market's decision time (close - 10 min) falls between 00:00 and 05:59 ET."""
    return HOURS_ET[0] <= decision_hour_et(close_ms) < HOURS_ET[1]


@dataclass(frozen=True)
class Quote:
    yes_bids: tuple[Level, ...]        # best (highest) first
    no_bids: tuple[Level, ...]

    @property
    def yes_bid(self) -> Decimal | None:
        return self.yes_bids[0][0] if self.yes_bids else None

    @property
    def no_bid(self) -> Decimal | None:
        return self.no_bids[0][0] if self.no_bids else None

    @property
    def yes_ask(self) -> Decimal | None:
        return ONE - self.no_bids[0][0] if self.no_bids else None

    @property
    def no_ask(self) -> Decimal | None:
        return ONE - self.yes_bids[0][0] if self.yes_bids else None

    @property
    def yes_ask_size(self) -> Decimal:
        return self.no_bids[0][1] if self.no_bids else ZERO

    @property
    def no_ask_size(self) -> Decimal:
        return self.yes_bids[0][1] if self.yes_bids else ZERO

    @property
    def spread(self) -> Decimal | None:
        if self.yes_bid is None or self.yes_ask is None:
            return None
        return self.yes_ask - self.yes_bid

    def ask(self, side: str) -> Decimal | None:
        return self.yes_ask if side == "yes" else self.no_ask


def parse_orderbook(body: dict) -> Quote:
    """Order book response -> Quote. Levels with no contracts are dropped; sorted best first whatever order came."""
    ob = body.get("orderbook_fp") or {}

    def side(key: str) -> tuple[Level, ...]:
        levels = [(dec(p), dec(c)) for p, c in (ob.get(key) or [])]
        return tuple(sorted(((p, c) for p, c in levels if c > 0), key=lambda x: x[0], reverse=True))

    return Quote(side("yes_dollars"), side("no_dollars"))


@dataclass(frozen=True)
class Decision:
    side: str                          # "yes" or "no"
    ask: Decimal                       # that side's best ask
    size_at_ask: Decimal


def decide(q: Quote) -> Decision | None:
    """The rule. None = no bet (no favourite in 90-99.9c, or the spread is over 5c, or a side of the book is empty)."""
    if q.spread is None or q.spread > MAX_SPREAD:
        return None
    if q.yes_ask is not None and LOW <= q.yes_ask < HIGH:
        return Decision("yes", q.yes_ask, q.yes_ask_size)
    if q.no_ask is not None and LOW <= q.no_ask < HIGH:
        return Decision("no", q.no_ask, q.no_ask_size)
    return None


def no_bet_reason(q: Quote) -> str:
    if q.spread is None:
        return "empty book side"
    if q.spread > MAX_SPREAD:
        return f"spread {q.spread} > {MAX_SPREAD}"
    return "no side priced 90-99.9c"


def fill(q: Quote, side: str, contracts: Decimal, limit: Decimal) -> tuple[Decimal, Decimal]:
    """Paper immediate-or-cancel buy of `contracts` of `side` at prices up to `limit`, walking the book.
    Buying YES takes NO bids (a NO bid at b is a YES ask at 1 - b) and vice versa. Returns (filled, average price)."""
    levels = q.no_bids if side == "yes" else q.yes_bids
    left, cost = contracts, ZERO
    for b, size in levels:
        p = ONE - b
        if p > limit or left <= 0:
            break
        take = min(left, size)
        cost += take * p
        left -= take
    filled = contracts - left
    return filled, (cost / filled if filled > 0 else ZERO)


def taker_fee(contracts: Decimal, price: Decimal) -> Decimal:
    """Kalshi taker fee for one order: 0.07 x C x P x (1 - P), rounded up to the cent."""
    if contracts <= 0:
        return ZERO
    return (FEE_RATE * contracts * price * (ONE - price)).quantize(CENT, rounding=ROUND_CEILING)


def settle_pnl(side: str, filled: Decimal, avg_price: Decimal, fee: Decimal, result: str) -> Decimal:
    """Dollars made or lost when the market settles `result` ("yes" or "no")."""
    won = result == side
    return (filled * (ONE - avg_price) if won else -filled * avg_price) - fee
