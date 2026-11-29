"""Order-book reconstruction from Kalshi `orderbook_snapshot` / `orderbook_delta` messages.

Kalshi sends BID levels only, for both sides (VERIFIED_FACTS 2.5, 2.9):
  snapshot: msg.yes_dollars_fp / msg.no_dollars_fp = [[price, size], ...]
  delta:    msg.price_dollars, msg.delta_fp (signed size change), msg.side ("yes" | "no")
NO levels are in NO-leg pricing by default (`use_yes_price` false). With `use_yes_price`
true they arrive in YES-leg pricing; we normalise to NO-leg internally either way.

Derived quotes (one contract pays $1):
  YES ask = 1 - best NO bid        NO ask = 1 - best YES bid

A book is VALID only after a snapshot, and becomes invalid on a sequence gap on its sid or
on a negative level size. A crossed book (YES bid >= YES ask) is counted and exposed as
`crossed` rather than invalidating: message ordering can cross a book for an instant.
Invalid or crossed books must not be used for trading or execution-realistic research.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal

from kbot.recorder.core import SeqTracker
from kbot.units import ONE, ZERO, complement, dec, price


@dataclass
class Quote:
    yes_bid: Decimal | None
    yes_bid_size: Decimal | None
    yes_ask: Decimal | None
    yes_ask_size: Decimal | None

    @property
    def no_bid(self) -> Decimal | None:
        return None if self.yes_ask is None else complement(self.yes_ask)

    @property
    def no_ask(self) -> Decimal | None:
        return None if self.yes_bid is None else complement(self.yes_bid)


@dataclass
class OrderBook:
    ticker: str
    use_yes_price: bool = False
    yes: dict[Decimal, Decimal] = field(default_factory=dict)  # YES bids: price -> size
    no: dict[Decimal, Decimal] = field(default_factory=dict)   # NO bids (NO-leg pricing): price -> size
    valid: bool = False
    invalid_reason: str | None = "no snapshot yet"
    sid: int | None = None
    updates: int = 0
    crossed_events: int = 0
    issues: list[str] = field(default_factory=list)

    def _no_price(self, raw: str) -> Decimal:
        p = price(raw)
        return complement(p) if self.use_yes_price else p

    def apply_snapshot(self, msg: dict, sid: int | None = None) -> None:
        self.yes = {price(p): dec(s) for p, s in msg.get("yes_dollars_fp") or [] if dec(s) > 0}
        self.no = {self._no_price(p): dec(s) for p, s in msg.get("no_dollars_fp") or [] if dec(s) > 0}
        self.sid = sid
        self.valid, self.invalid_reason = True, None
        self._check_crossed()

    def apply_delta(self, msg: dict) -> None:
        side = msg.get("side")
        if side not in ("yes", "no"):
            self.invalidate(f"unknown side {side!r}")
            return
        book = self.yes if side == "yes" else self.no
        p = price(msg["price_dollars"]) if side == "yes" else self._no_price(msg["price_dollars"])
        new = book.get(p, ZERO) + dec(msg["delta_fp"])
        self.updates += 1
        if new > 0:
            book[p] = new
        else:
            book.pop(p, None)
            if new < 0 and self.valid:
                self.invalidate(f"negative size {new} at {side} {p}")
                return
        self._check_crossed()

    def invalidate(self, reason: str) -> None:
        if self.valid:
            self.issues.append(reason)
        self.valid, self.invalid_reason = False, reason

    @property
    def crossed(self) -> bool:
        q = self.quote()
        return q.yes_bid is not None and q.yes_ask is not None and q.yes_bid >= q.yes_ask

    @property
    def usable(self) -> bool:
        """Valid and not crossed: the only state in which quotes may be used."""
        return self.valid and not self.crossed

    def _check_crossed(self) -> None:
        if self.crossed:
            self.crossed_events += 1

    def quote_kalshi(self) -> tuple[Decimal, Decimal]:
        """Best YES bid/ask in Kalshi's `ticker` convention: an empty side is bid 0 / ask 1."""
        q = self.quote()
        return (q.yes_bid if q.yes_bid is not None else ZERO, q.yes_ask if q.yes_ask is not None else ONE)

    def quote(self) -> Quote:
        yb = max(self.yes) if self.yes else None
        nb = max(self.no) if self.no else None
        return Quote(
            yes_bid=yb, yes_bid_size=self.yes.get(yb) if yb is not None else None,
            yes_ask=(ONE - nb) if nb is not None else None, yes_ask_size=self.no.get(nb) if nb is not None else None,
        )

    def depth(self, side: str, levels: int = 5) -> list[tuple[Decimal, Decimal]]:
        """Top bid levels for 'yes' or 'no' (NO-leg prices), best first."""
        book = self.yes if side == "yes" else self.no
        return sorted(book.items(), reverse=True)[:levels]


class BookSet:
    """All books on one connection. Kalshi shares ONE order-book sid across markets (D-018),
    so a sequence gap invalidates every book on that sid until each gets a fresh snapshot."""

    def __init__(self, use_yes_price: bool = False):
        self.use_yes_price = use_yes_price
        self.books: dict[str, OrderBook] = {}
        self.seq = SeqTracker()
        self.book_sids: set[int] = set()   # only order-book sids are sequence-checked here
        self.gaps = 0
        self.dups = 0

    def reset_connection(self) -> None:
        """Call on (re)connect: sids/seqs restart, and books must be re-snapshotted."""
        self.seq.reset()
        self.book_sids.clear()
        for b in self.books.values():
            b.invalidate("reconnect")

    def book(self, ticker: str) -> OrderBook:
        if ticker not in self.books:
            self.books[ticker] = OrderBook(ticker, self.use_yes_price)
        return self.books[ticker]

    def on_message(self, m: dict) -> OrderBook | None:
        """Feed any market-connection message; returns the affected book, if any."""
        t = m.get("type")
        sid, seq = m.get("sid"), m.get("seq")
        if t in ("orderbook_snapshot", "orderbook_delta") and isinstance(sid, int):
            self.book_sids.add(sid)
        if isinstance(sid, int) and isinstance(seq, int) and sid in self.book_sids:
            ev = self.seq.observe(sid, seq, is_snapshot=(t == "orderbook_snapshot"))
            if ev is not None:
                if ev.kind == "dup":
                    self.dups += 1
                    return None  # already applied
                self.gaps += 1
                for b in self.books.values():
                    if b.sid == sid or b.sid is None:
                        b.invalidate(f"seq gap {ev.prev}->{ev.seq} on sid {sid}")
        if t not in ("orderbook_snapshot", "orderbook_delta"):
            return None
        body = m.get("msg") or {}
        tk = body.get("market_ticker")
        if not tk:
            return None
        b = self.book(tk)
        if t == "orderbook_snapshot":
            b.apply_snapshot(body, sid if isinstance(sid, int) else None)
        elif b.valid:
            b.apply_delta(body)
        else:
            b.updates += 1  # deltas on an invalid book are ignored until the next snapshot
        return b
