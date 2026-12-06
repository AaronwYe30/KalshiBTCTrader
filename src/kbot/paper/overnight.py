"""Paper trader for the overnight favourite (owner's request 2026-12-04, D-045). READ-ONLY.

It reads Kalshi market data and writes what it would have done to a local log. It cannot place orders: it is
handed a client with GET calls only (`kbot.kalshi.rest.ReadOnlyClient` has no other method), and this module
never builds an order.

For each KXBTC15M market whose decision time (close - 10 min) is between 00:00 and 05:59 ET:
  decision  at the decision time (at most GRACE_S late): order book -> rule -> a paper immediate-or-cancel buy of
            N contracts up to the best ask + 1c (at most 99.9c), walking the book; or the reason for no bet
  later     that side's ask 1 s and 5 s after the decision (what a slower order would have paid)
  settled   Kalshi's result and the paper P&L after the taker fee
  missed    the trader was running but got to the decision time more than GRACE_S late (sleep, network)
  wake      the computer slept or the loop stalled (gap in seconds)
Log: data/derived/paper_overnight/events.jsonl (append-only; a restart resumes from it). `--all-hours` writes to
events_allhours.jsonl instead, to test the plumbing in daytime without touching the real log.
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from collections import defaultdict
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

from kbot.strategy import overnight_fav as rule
from kbot.units import ZERO

log = logging.getLogger(__name__)

GRACE_S = 3.0                      # a decision more than 3 s late is recorded as missed, never placed late
LATER_S = (1, 5)                   # extra book reads after the decision
LIMIT_SLACK = Decimal("0.01")      # the paper order may pay up to 1c above the best ask ...
MAX_LIMIT = Decimal("0.999")       # ... never 100c
REFRESH_S = 30.0                   # market list refresh
SETTLE_POLL_S = 15.0
WAKE_GAP_S = 10.0
BOOK_DEPTH = 20


def iso_ms(s: str) -> int:
    return int(datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp() * 1000)


def iso(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, tz=UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _s(x: Decimal | None) -> str | None:
    return None if x is None else str(x)


def quote_fields(q: rule.Quote) -> dict:
    return {"yes_bid": _s(q.yes_bid), "yes_ask": _s(q.yes_ask), "no_bid": _s(q.no_bid), "no_ask": _s(q.no_ask),
            "spread": _s(q.spread), "yes_ask_size": _s(q.yes_ask_size), "no_ask_size": _s(q.no_ask_size)}


class OvernightPaper:
    def __init__(self, client, log_path: Path, *, contracts: Decimal = Decimal("100"), auth: bool = False,
                 all_hours: bool = False, now: Callable[[], float] = time.time,
                 sleep: Callable[[float], Awaitable[None]] = asyncio.sleep):
        self.client, self.log_path, self.contracts, self.auth = client, Path(log_path), Decimal(contracts), auth
        self.all_hours, self.now, self.sleep = all_hours, now, sleep
        self.started_ms = int(now() * 1000)
        self.markets: dict[str, int] = {}          # ticker -> close_ms
        self.done: set[str] = set()                # decision, no-bet or missed already recorded
        self.open_bets: dict[str, dict] = {}       # ticker -> decision event, until settled
        self._last_refresh = -1e18
        self._last_settle_poll = -1e18
        self._tasks: set[asyncio.Task] = set()
        self._load()

    # --- log ---------------------------------------------------------------------------------------
    def _load(self) -> None:
        if not self.log_path.exists():
            return
        settled = set()
        for ln in self.log_path.read_text().splitlines():
            if not ln.strip():
                continue
            ev = json.loads(ln)
            t = ev.get("ticker")
            if ev["type"] in ("decision", "missed"):
                self.done.add(t)
                if ev["type"] == "decision" and ev.get("bet"):
                    self.open_bets[t] = ev
            elif ev["type"] == "settled":
                settled.add(t)
        for t in settled:
            self.open_bets.pop(t, None)

    def write(self, ev: dict) -> dict:
        ev = {"logged_at": iso(int(self.now() * 1000)), **ev}
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        with self.log_path.open("a") as fh:
            fh.write(json.dumps(ev) + "\n")
        return ev

    # --- Kalshi reads (GET only) -------------------------------------------------------------------
    async def refresh_markets(self) -> None:
        ms = await self.client.markets(rule.SERIES, "open")
        for m in ms:
            try:
                self.markets[m["ticker"]] = iso_ms(m["close_time"])
            except (KeyError, ValueError):
                continue
        cutoff = int(self.now() * 1000) - 3600_000
        for t in [t for t, c in self.markets.items() if c < cutoff and t not in self.open_bets]:
            del self.markets[t]

    async def book(self, ticker: str) -> rule.Quote:
        body = await self.client.get(f"/markets/{ticker}/orderbook", params={"depth": BOOK_DEPTH}, auth=self.auth)
        return rule.parse_orderbook(body)

    # --- the three steps ---------------------------------------------------------------------------
    async def decide_market(self, ticker: str, close_ms: int) -> dict:
        d_ms = rule.decision_ms(close_ms)
        q = await self.book(ticker)
        book_ms = int(self.now() * 1000)
        ev = {"type": "decision", "ticker": ticker, "close": iso(close_ms), "decision_at": iso(d_ms),
              "book_at": iso(book_ms), "late_ms": book_ms - d_ms, "contracts": str(self.contracts),
              "hour_et": rule.decision_hour_et(close_ms), **quote_fields(q)}
        d = rule.decide(q)
        if d is None:
            ev.update(bet=False, reason=rule.no_bet_reason(q))
        else:
            limit = min(d.ask + LIMIT_SLACK, MAX_LIMIT)
            filled, avg = rule.fill(q, d.side, self.contracts, limit)
            fee = rule.taker_fee(filled, avg) if filled > 0 else ZERO
            ev.update(bet=filled > 0, side=d.side, ask=str(d.ask), size_at_ask=str(d.size_at_ask), limit=str(limit),
                      filled=str(filled), avg_price=str(avg.quantize(Decimal("0.0001"))) if filled > 0 else None,
                      fee=str(fee), reason=None if filled > 0 else "nothing to buy at the limit")
        ev = self.write(ev)
        self.done.add(ticker)
        if ev.get("bet"):
            self.open_bets[ticker] = ev
            for s in LATER_S:
                task = asyncio.ensure_future(self._later(ticker, ev["side"], d_ms, s))
                self._tasks.add(task)
                task.add_done_callback(self._tasks.discard)
        return ev

    async def _later(self, ticker: str, side: str, d_ms: int, after_s: int) -> None:
        wait = d_ms / 1000 + after_s - self.now()
        if wait > 0:
            await self.sleep(wait)
        try:
            q = await self.book(ticker)
            self.write({"type": "later", "ticker": ticker, "after_s": after_s, "side": side, "ask": _s(q.ask(side)),
                        "size_at_ask": _s(q.yes_ask_size if side == "yes" else q.no_ask_size)})
        except Exception as e:  # noqa: BLE001 - a missed extra read only loses a slippage sample
            log.warning("later read failed for %s (+%ss): %s", ticker, after_s, e)

    async def check_settlements(self) -> None:
        now_ms = int(self.now() * 1000)
        for ticker, ev in list(self.open_bets.items()):
            if now_ms < iso_ms(ev["close"]) + 2000:
                continue
            m = await self.client.market(ticker)
            res = m.get("result")
            if res not in ("yes", "no"):
                continue
            filled, avg, fee = Decimal(ev["filled"]), Decimal(ev["avg_price"]), Decimal(ev["fee"])
            pnl = rule.settle_pnl(ev["side"], filled, avg, fee, res)
            self.write({"type": "settled", "ticker": ticker, "result": res, "side": ev["side"], "won": res == ev["side"],
                        "filled": ev["filled"], "avg_price": ev["avg_price"], "fee": ev["fee"], "pnl": str(pnl),
                        "pnl_per_contract": str((pnl / filled).quantize(Decimal("0.0001"))) if filled > 0 else None})
            del self.open_bets[ticker]

    # --- loop --------------------------------------------------------------------------------------
    async def step(self) -> float:
        """One pass. Returns how long to sleep before the next pass."""
        now = self.now()
        if now - self._last_refresh >= REFRESH_S:
            await self.refresh_markets()
            self._last_refresh = now
        now_ms = int(self.now() * 1000)
        next_due = now + 1.0
        for ticker, close_ms in sorted(self.markets.items(), key=lambda kv: kv[1]):
            if ticker in self.done or not (self.all_hours or rule.in_window(close_ms)):
                continue
            d_ms = rule.decision_ms(close_ms)
            if d_ms < self.started_ms:                     # decided before we started: not ours, not a miss
                self.done.add(ticker)
                continue
            if now_ms < d_ms:
                next_due = min(next_due, d_ms / 1000)
                continue
            if now_ms - d_ms <= GRACE_S * 1000:
                ev = await self.decide_market(ticker, close_ms)
                log.info("%s %s: %s", ticker, "BET " + ev["side"] + " @ " + ev["avg_price"] if ev.get("bet") else "no bet",
                         ev.get("reason") or f"{ev['filled']} filled, fee {ev['fee']}")
            else:
                self.write({"type": "missed", "ticker": ticker, "close": iso(close_ms), "decision_at": iso(d_ms),
                            "late_ms": now_ms - d_ms, "hour_et": rule.decision_hour_et(close_ms)})
                self.done.add(ticker)
                log.warning("%s: missed the decision time by %.1f s", ticker, (now_ms - d_ms) / 1000)
        if now - self._last_settle_poll >= SETTLE_POLL_S and self.open_bets:
            await self.check_settlements()
            self._last_settle_poll = now
        return max(0.05, min(1.0, next_due - self.now()))

    async def run(self, minutes: float | None = None) -> None:
        end = None if minutes is None else self.now() + 60 * minutes
        last = self.now()
        log.info("overnight paper trader started: %s contracts per bet, log %s%s", self.contracts, self.log_path,
                 " (ALL HOURS test mode)" if self.all_hours else "")
        while end is None or self.now() < end:
            gap = self.now() - last
            if gap > WAKE_GAP_S:
                self.write({"type": "wake", "gap_s": round(gap, 1)})
                log.warning("woke after a %.0f s gap", gap)
            try:
                wait = await self.step()
            except Exception as e:  # noqa: BLE001 - keep running; the next pass retries
                log.warning("pass failed: %s", e)
                self.write({"type": "error", "error": f"{type(e).__name__}: {str(e)[:200]}"})
                wait = 5.0
            last = self.now() + wait
            await self.sleep(wait)
        for t in list(self._tasks):
            t.cancel()

    async def check_once(self) -> dict:
        """Connectivity check: the soonest-closing open market, its book now, and what the rule would do."""
        await self.refresh_markets()
        if not self.markets:
            return {"ok": False, "why": "no open KXBTC15M market"}
        ticker, close_ms = min(self.markets.items(), key=lambda kv: kv[1])
        q = await self.book(ticker)
        d = rule.decide(q)
        out = {"ok": True, "ticker": ticker, "close": iso(close_ms), "decision_at": iso(rule.decision_ms(close_ms)),
               "in_overnight_window": rule.in_window(close_ms), **quote_fields(q),
               "rule_now": "no bet: " + rule.no_bet_reason(q) if d is None else f"would buy {d.side} at {d.ask}"}
        if d is not None:
            filled, avg = rule.fill(q, d.side, self.contracts, min(d.ask + LIMIT_SLACK, MAX_LIMIT))
            out.update(paper_fill=str(filled), paper_avg=str(avg.quantize(Decimal("0.0001"))))
        return out


# --- report ----------------------------------------------------------------------------------------
def load_events(path: Path) -> list[dict]:
    if not Path(path).exists():
        return []
    return [json.loads(ln) for ln in Path(path).read_text().splitlines() if ln.strip()]


def report(events: list[dict]) -> str:
    """Month-by-month summary of the paper log (months of the market's close, Eastern time)."""
    by: dict[str, dict] = defaultdict(lambda: {"windows": 0, "bets": 0, "no_bet": 0, "missed": 0, "settled": 0, "won": 0,
                                                "pnl": ZERO, "contracts": ZERO, "price_sum": ZERO})
    later: dict[int, list[Decimal]] = defaultdict(list)
    decisions = {e["ticker"]: e for e in events if e["type"] == "decision"}
    month = lambda iso_s: datetime.fromtimestamp(iso_ms(iso_s) / 1000, tz=UTC).astimezone(rule.ET).strftime("%Y-%m")  # noqa: E731
    for e in events:
        if e["type"] == "decision":
            b = by[month(e["close"])]
            b["windows"] += 1
            b["bets" if e.get("bet") else "no_bet"] += 1
        elif e["type"] == "missed":
            by[month(e["close"])]["missed"] += 1
        elif e["type"] == "settled":
            d = decisions.get(e["ticker"])
            if not d:
                continue
            b = by[month(d["close"])]
            b["settled"] += 1
            b["won"] += int(bool(e["won"]))
            b["pnl"] += Decimal(e["pnl"])
            b["contracts"] += Decimal(e["filled"])
            b["price_sum"] += Decimal(e["avg_price"]) * Decimal(e["filled"])
        elif e["type"] == "later":
            d = decisions.get(e["ticker"])
            if d and d.get("ask") and e.get("ask"):
                later[int(e["after_s"])].append(Decimal(e["ask"]) - Decimal(d["ask"]))
    lines = ["Overnight favourite, paper (no orders). Months are Eastern time of the market's close.",
             f"{'month':<8} {'windows':>7} {'bets':>5} {'no bet':>6} {'missed':>6} {'settled':>7} {'won':>5} "
             f"{'avg price':>9} {'P&L $':>9} {'c/contract':>10}"]
    tot = {"windows": 0, "bets": 0, "no_bet": 0, "missed": 0, "settled": 0, "won": 0, "pnl": ZERO, "contracts": ZERO,
           "price_sum": ZERO}
    for m in sorted(by):
        b = by[m]
        for k in tot:
            tot[k] += b[k]
        lines.append(_row(m, b))
    if by:
        lines.append(_row("total", tot))
    else:
        lines.append("(no decisions logged yet)")
    for s in sorted(later):
        v = later[s]
        lines.append(f"ask {s} s after the decision: {len(v)} reads, average change {100 * sum(v) / len(v):+.2f}c "
                     f"(a slower order pays this)")
    return "\n".join(lines)


def _row(label: str, b: dict) -> str:
    avg = b["price_sum"] / b["contracts"] if b["contracts"] > 0 else None
    cpc = 100 * b["pnl"] / b["contracts"] if b["contracts"] > 0 else None
    return (f"{label:<8} {b['windows']:>7} {b['bets']:>5} {b['no_bet']:>6} {b['missed']:>6} {b['settled']:>7} {b['won']:>5} "
            f"{(f'{100 * avg:.1f}c' if avg is not None else '-'):>9} {b['pnl']:>+9.2f} "
            f"{(f'{cpc:+.2f}' if cpc is not None else '-'):>10}")


__all__ = ["OvernightPaper", "load_events", "report"]
