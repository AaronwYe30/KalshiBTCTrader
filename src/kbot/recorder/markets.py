"""Market rollover for the recorder.

Kalshi WebSocket semantics (docs `websockets/websocket-connection`, verified 2026-11-28 and
observed live): a connection holds AT MOST ONE subscription per channel. A repeated `subscribe`
for a channel adds markets to the existing sid and replies `ok` (not `subscribed`). Markets are
removed with `update_subscription` + `delete_markets`; `unsubscribe` would drop every market on
that channel (that bug silenced an active market for 13 minutes in the first live trial).

So: one sid per channel, shared by all tracked markets; add/remove markets on it.
"""
from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime

from kbot.recorder.storage import MetaLog
from kbot.recorder.stream import SubSpec, WSStream

log = logging.getLogger(__name__)

PER_MARKET_CHANNELS = ("orderbook_delta", "trade", "ticker")


def parse_ts(iso: str) -> float:
    return datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp()


@dataclass
class Tracked:
    ticker: str
    open_ts: float
    close_ts: float
    sub_gen: int = -1  # stream.connects value when this market was last added


def desired(markets: list[dict], now: float, lead_s: float, after_s: float) -> dict[str, tuple[float, float]]:
    """Markets to be subscribed at `now`: from lead_s before open until after_s past close."""
    out = {}
    for m in markets:
        try:
            o, c = parse_ts(m["open_time"]), parse_ts(m["close_time"])
        except (KeyError, ValueError):
            continue
        if o - lead_s <= now <= c + after_s:
            out[m["ticker"]] = (o, c)
    return out


class MarketManager:
    def __init__(self, stream: WSStream, meta: MetaLog,
                 fetch_markets: Callable[[], Awaitable[list[dict]]],
                 fetch_market: Callable[[str], Awaitable[dict]],
                 *, orderbook: bool, use_yes_price: bool, lead_s: float, after_s: float,
                 poll_s: float, settle_poll_s: float = 15.0, settle_timeout_s: float = 3 * 3600):
        self.stream = stream
        self.meta = meta
        self.fetch_markets = fetch_markets
        self.fetch_market = fetch_market
        self.channels = PER_MARKET_CHANNELS if orderbook else tuple(c for c in PER_MARKET_CHANNELS
                                                                     if c != "orderbook_delta")
        self.use_yes_price = use_yes_price
        self.use_yes_price_supported = True
        self.lead_s, self.after_s, self.poll_s = lead_s, after_s, poll_s
        self.settle_poll_s, self.settle_timeout_s = settle_poll_s, settle_timeout_s
        self.tracked: dict[str, Tracked] = {}
        self.seen: set[str] = set()
        self.channel_sid: dict[str, int] = {}            # channel -> shared sid on current connection
        self.pending_removals: dict[str, set[str]] = {}  # channel -> tickers to delete once sid known
        self.lifecycle_sid: int | None = None
        self._settle_tasks: set[asyncio.Task] = set()

    # --- subscription commands ------------------------------------------------------------------
    def _params(self, channel: str, tickers: list[str]) -> dict:
        p: dict = {"channels": [channel], "market_tickers": sorted(tickers)}
        if channel == "orderbook_delta" and self.use_yes_price_supported:
            p["use_yes_price"] = self.use_yes_price  # D-007: explicit
        return p

    def on_connect_subs(self) -> list[SubSpec]:
        """Called by the stream on every (re)connect: sids from the old connection are void."""
        self.channel_sid.clear()
        self.pending_removals.clear()
        self.lifecycle_sid = None
        specs: list[SubSpec] = [({"channels": ["market_lifecycle_v2"]}, ("lifecycle", None))]
        tickers = list(self.tracked)
        for t in self.tracked.values():
            t.sub_gen = self.stream.connects
        if tickers:
            specs += [(self._params(ch, tickers), ("channel", ch)) for ch in self.channels]
        return specs

    async def _add(self, tickers: list[str]) -> None:
        # A repeated subscribe on a held channel adds markets to its sid (server replies `ok`).
        for ch in self.channels:
            await self.stream.subscribe(self._params(ch, tickers), ("channel", ch))

    async def _delete(self, ch: str, sid: int, tickers: list[str]) -> None:
        await self.stream.send("update_subscription",
                               {"sid": sid, "market_tickers": sorted(tickers), "action": "delete_markets"},
                               ("delete", ch))

    async def _remove(self, ticker: str) -> None:
        for ch in self.channels:
            sid = self.channel_sid.get(ch)
            if sid is None:
                self.pending_removals.setdefault(ch, set()).add(ticker)
            else:
                await self._delete(ch, sid, [ticker])

    async def reconcile(self) -> None:
        """Add tracked markets not yet added on this connection; apply deferred removals."""
        if not self.stream.connected.is_set():
            return
        new = [t for t in self.tracked.values() if t.sub_gen != self.stream.connects]
        if new:
            for t in new:
                t.sub_gen = self.stream.connects
            await self._add([t.ticker for t in new])
        for ch, tickers in list(self.pending_removals.items()):
            sid = self.channel_sid.get(ch)
            if sid is not None:
                if tickers:
                    await self._delete(ch, sid, list(tickers))
                del self.pending_removals[ch]

    # --- server responses (called by the processor) ----------------------------------------------
    def on_subscribed(self, tag, sid: int | None) -> None:
        """For `subscribed` and `ok` replies to our subscribe commands."""
        if not tag or sid is None:
            return
        kind, ch = tag
        if kind == "lifecycle":
            self.lifecycle_sid = sid
        elif kind == "channel":
            prev = self.channel_sid.get(ch)
            if prev is not None and prev != sid:
                self.meta.event("unexpected_second_sid", channel=ch, prev=prev, sid=sid)
            self.channel_sid[ch] = sid

    async def on_error(self, tag, msg: dict) -> None:
        self.meta.event("subscribe_error", tag=tag, msg=msg)
        log.error("subscription error for %s: %s", tag, msg)
        if tag == ("channel", "orderbook_delta") and self.use_yes_price_supported:
            # Fall back to the server default once, and record that we did (D-007).
            self.use_yes_price_supported = False
            self.meta.event("use_yes_price_unsupported", note="retrying orderbook subscription without it")
            if self.tracked:
                await self.stream.subscribe(self._params("orderbook_delta", list(self.tracked)),
                                            ("channel", "orderbook_delta"))

    async def on_book_gap(self, sid: int) -> None:
        """A seq gap on the shared order-book sid: ask for fresh snapshots of all its markets."""
        if self.channel_sid.get("orderbook_delta") != sid or not self.tracked:
            return
        tickers = sorted(self.tracked)
        self.meta.event("orderbook_resnapshot", sid=sid, tickers=tickers)
        await self.stream.send("update_subscription",
                               {"sid": sid, "market_tickers": tickers, "action": "get_snapshot"},
                               ("snapshot", "orderbook_delta"))

    async def recover(self, ticker: str) -> None:
        """Re-add a market that went silent (server-side markets are a set, so this is idempotent)."""
        if ticker not in self.tracked or not self.stream.connected.is_set():
            return
        await self._add([ticker])
        sid = self.channel_sid.get("orderbook_delta")
        if "orderbook_delta" in self.channels and sid is not None:
            await self.stream.send("update_subscription",
                                   {"sid": sid, "market_tickers": [ticker], "action": "get_snapshot"},
                                   ("snapshot", "orderbook_delta"))

    def active_tickers(self, now: float) -> list[str]:
        return [t.ticker for t in self.tracked.values() if t.open_ts <= now < t.close_ts]

    # --- polling loop ----------------------------------------------------------------------------
    async def run(self, stop: asyncio.Event) -> None:
        while not stop.is_set():
            try:
                await self.refresh(time.time())
            except Exception as e:  # keep recording BRTI even if REST hiccups
                self.meta.event("market_poll_error", error=f"{type(e).__name__}: {str(e)[:200]}")
                log.warning("market poll failed: %s", e)
            try:
                await asyncio.wait_for(stop.wait(), timeout=self.poll_s)
            except TimeoutError:
                pass
        for task in self._settle_tasks:
            task.cancel()

    async def refresh(self, now: float) -> None:
        markets = await self.fetch_markets()
        for m in markets:
            if m.get("ticker") and m["ticker"] not in self.seen:
                self.seen.add(m["ticker"])
                self.meta.event("market_snapshot", phase="first_seen", market=m)
        want = desired(markets, now, self.lead_s, self.after_s)
        # Keep tracked markets until after_s past close even if the API stops listing them.
        for tk, t in list(self.tracked.items()):
            if tk not in want and now <= t.close_ts + self.after_s:
                want[tk] = (t.open_ts, t.close_ts)
        for tk, (o, c) in want.items():
            if tk not in self.tracked:
                self.tracked[tk] = Tracked(tk, o, c)
                self.meta.event("market_subscribe", ticker=tk)
                log.info("subscribing %s", tk)
        await self.reconcile()
        for tk in [tk for tk in self.tracked if tk not in want]:
            self.tracked.pop(tk)
            if self.stream.connected.is_set():
                await self._remove(tk)
            self.meta.event("market_unsubscribe", ticker=tk)
            log.info("removed %s from subscriptions; watching for settlement", tk)
            task = asyncio.get_running_loop().create_task(self._await_settlement(tk))
            self._settle_tasks.add(task)
            task.add_done_callback(self._settle_tasks.discard)

    async def _await_settlement(self, ticker: str) -> None:
        deadline = time.time() + self.settle_timeout_s
        while time.time() < deadline:
            try:
                m = await self.fetch_market(ticker)
                if m.get("result") and m.get("expiration_value") not in (None, ""):
                    self.meta.event("market_snapshot", phase="settled", market=m)
                    return
            except Exception as e:
                log.debug("settlement poll %s: %s", ticker, e)
            await asyncio.sleep(self.settle_poll_s)
        self.meta.event("settlement_watch_timeout", ticker=ticker)
