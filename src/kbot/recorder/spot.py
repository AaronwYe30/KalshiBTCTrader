"""Exchange spot-price recorder (D-031): Coinbase Exchange public market-data WebSocket.

A SEPARATE process from the Kalshi recorder (`kbot record`), so a problem here can never
affect Kalshi capture. It shares only the raw-file writer. Everything is stored under
`data/spot/` (raw files, manifest, meta log), which no Kalshi tool reads.

Verified from Coinbase's official docs on 2026-11-30 (see VERIFIED_FACTS §10):
  * endpoint wss://ws-feed.exchange.coinbase.com, market data needs no authentication
  * a `subscribe` must arrive within 5 s of connecting or the server disconnects
  * `ticker`: one message per match (cascading matches batched), with `sequence`, `time`,
    `price`, `best_bid`, `best_ask`, `trade_id`, `last_size`
  * `heartbeat`: once per second per product, with `sequence`, `last_trade_id`, `time`
  * sequence numbers are per product and shared across channels, so ticker sequences
    jump by design; messages can be dropped and can arrive out of order

Gap detection: heartbeats arrive every second, so a connection with no message for
`stale_after_s` is treated as dead and reconnected; disconnect/reconnect times are logged
to the meta log. Out-of-order tickers are counted. Spot is a feature only, never a label.
Read-only by construction: it sends nothing but the subscribe message.
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import random
import signal
import time
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

import websockets

from kbot import __version__
from kbot.recorder.core import ClockWatch
from kbot.recorder.storage import MetaLog, RawWriter

log = logging.getLogger(__name__)

COINBASE_WS = "wss://ws-feed.exchange.coinbase.com"
DEFAULT_PRODUCTS = ("BTC-USD",)

_TYPE_TO_FILE = {
    "ticker": "coinbase_ticker",
    "heartbeat": "coinbase_heartbeat",
    "subscriptions": "coinbase_control",
    "error": "coinbase_control",
}


def spot_channel_for(msg_type: str | None) -> str:
    """Message type -> raw file channel. Unknown types are kept in `coinbase_other`."""
    return _TYPE_TO_FILE.get(msg_type or "", "coinbase_other")


def subscribe_message(products: tuple[str, ...] | list[str]) -> dict:
    """Coinbase Exchange subscribe request for ticker + heartbeat (documented object form)."""
    ids = list(products)
    return {"type": "subscribe",
            "channels": [{"name": "ticker", "product_ids": ids},
                         {"name": "heartbeat", "product_ids": ids}]}


@dataclass
class TickerOrder:
    """Per-product ticker sequence check. Sequences are shared with other channels, so jumps
    are normal; only a sequence at or below the last one is flagged (duplicate/out of order)."""
    last: dict[str, int] = field(default_factory=dict)

    def reset(self) -> None:
        self.last.clear()

    def observe(self, product: str, seq: int) -> bool:
        """Return True if this ticker is out of order (seq <= last seen)."""
        prev = self.last.get(product)
        if prev is not None and seq <= prev:
            return True
        self.last[product] = seq
        return False


class SpotRecorder:
    def __init__(self, data_dir: Path, *, url: str = COINBASE_WS,
                 products: tuple[str, ...] = DEFAULT_PRODUCTS, flush_s: float = 5.0,
                 stale_after_s: float = 10.0, status_every_s: float = 60.0):
        self.root = Path(data_dir) / "spot"
        self.url = url
        self.products = tuple(products)
        self.flush_s = flush_s
        self.stale_after_s = stale_after_s
        self.status_every_s = status_every_s
        self.session_id = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()) + "-spot"
        self.writer = RawWriter(self.root, self.session_id)
        self.meta = MetaLog(self.root, self.session_id)
        self.counts: Counter[str] = Counter()
        self.order = TickerOrder()
        self.out_of_order = 0
        self.connects = 0
        self.disconnects = 0
        self.last_price: dict[str, str] = {}
        self.last_ticker_mono: float | None = None
        self.failed = False
        self._stop = asyncio.Event()

    # ---- message handling (sync, no awaits: cheap at a few messages per second) ----
    def handle(self, raw: str, wall_ns: int, mono_ns: int) -> None:
        try:
            msg = json.loads(raw)
        except json.JSONDecodeError:
            msg = None
        mtype = msg.get("type") if isinstance(msg, dict) else None
        channel = spot_channel_for(mtype) if isinstance(msg, dict) else "coinbase_malformed"
        self.counts[channel] += 1
        line = json.dumps({"recv_wall_ns": wall_ns, "recv_mono_ns": mono_ns, "conn": "coinbase",
                           "session_id": self.session_id, "raw": raw}).encode() + b"\n"
        self.writer.write(channel, wall_ns, line)
        if mtype == "ticker":
            product = str(msg.get("product_id", ""))
            seq = msg.get("sequence")
            if isinstance(seq, int) and self.order.observe(product, seq):
                self.out_of_order += 1
            if "price" in msg:
                self.last_price[product] = str(msg["price"])
            self.last_ticker_mono = mono_ns / 1e9
        elif mtype == "error":
            self.meta.event("spot_error", message=msg.get("message"), reason=msg.get("reason"))
            log.error("coinbase error: %s %s", msg.get("message"), msg.get("reason"))
        elif mtype == "subscriptions":
            self.meta.event("spot_subscribed", channels=msg.get("channels"))

    # ---- tasks ----
    async def _connection(self) -> None:
        backoff = 1.0
        while not self._stop.is_set():
            reason = "closed"
            try:
                async with websockets.connect(self.url, ping_interval=20, ping_timeout=20,
                                              open_timeout=15, max_size=2**22) as ws:
                    await ws.send(json.dumps(subscribe_message(self.products)))  # within 5 s
                    self.connects += 1
                    self.order.reset()
                    self.meta.event("ws_connected", conn="coinbase", url=self.url, products=list(self.products))
                    log.info("coinbase: connected and subscribed to %s", ",".join(self.products))
                    backoff = 1.0
                    last = time.monotonic()
                    while not self._stop.is_set():
                        try:
                            raw = await asyncio.wait_for(ws.recv(), timeout=1.0)
                        except TimeoutError:
                            if time.monotonic() - last > self.stale_after_s:
                                reason = f"stale: no messages for {self.stale_after_s:.0f}s"
                                break
                            continue
                        last = time.monotonic()
                        self.handle(raw if isinstance(raw, str) else raw.decode(),
                                    time.time_ns(), time.monotonic_ns())
                if self._stop.is_set():
                    return
            except (TimeoutError, websockets.exceptions.WebSocketException, OSError) as e:
                reason = f"{type(e).__name__}: {str(e)[:200]}"
            self.disconnects += 1
            self.meta.event("ws_disconnected", conn="coinbase", reason=reason, retry_in_s=round(backoff, 1))
            log.warning("coinbase: disconnected (%s); reconnecting in %.1fs", reason, backoff)
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._stop.wait(), timeout=backoff * (0.5 + random.random()))
            backoff = min(30.0, backoff * 2)

    async def _flusher(self) -> None:
        while not self._stop.is_set():
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._stop.wait(), timeout=self.flush_s)
            self.writer.flush()

    async def _clock(self) -> None:
        cw = ClockWatch()
        while not self._stop.is_set():
            ev = cw.tick(time.time(), time.monotonic())
            if ev:
                self.meta.event(f"clock_{ev.kind}", wall_gap_s=round(ev.wall_gap_s, 3),
                                mono_gap_s=round(ev.mono_gap_s, 3))
                log.warning("clock %s: wall %.1fs, monotonic %.1fs", ev.kind, ev.wall_gap_s, ev.mono_gap_s)
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._stop.wait(), timeout=1.0)

    def status(self) -> dict:
        age = None if self.last_ticker_mono is None else round(time.monotonic() - self.last_ticker_mono, 1)
        return {"counts": dict(self.counts), "last_price": self.last_price, "ticker_age_s": age,
                "out_of_order": self.out_of_order, "connects": self.connects,
                "disconnects": self.disconnects, "raw_mb": round(self.writer.total_raw_bytes / 1e6, 2)}

    async def _status(self) -> None:
        while not self._stop.is_set():
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._stop.wait(), timeout=self.status_every_s)
            if not self._stop.is_set():
                log.info("spot status %s", json.dumps(self.status()))

    def request_stop(self) -> None:
        self._stop.set()

    def _task_done(self, t: asyncio.Task) -> None:
        """Fail loudly: if any task dies with an error (e.g. disk full), stop the whole
        process instead of idling with no data."""
        if not t.cancelled() and t.exception() is not None:
            self.meta.event("task_failed", error=repr(t.exception())[:300])
            log.error("spot recorder task failed: %r; stopping", t.exception())
            self.failed = True
            self._stop.set()

    async def run(self, duration_s: float | None = None) -> dict:
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            with contextlib.suppress(NotImplementedError, RuntimeError):
                loop.add_signal_handler(sig, self.request_stop)
        self.meta.event("session_start", version=__version__, url=self.url, products=list(self.products))
        log.info("spot recorder session %s started (%s)", self.session_id, ",".join(self.products))
        tasks = [asyncio.create_task(c) for c in (self._connection(), self._flusher(), self._clock(), self._status())]
        for t in tasks:
            t.add_done_callback(self._task_done)
        if duration_s is not None:
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._stop.wait(), timeout=duration_s)
            self._stop.set()
        else:
            await self._stop.wait()
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        self.writer.close_all()
        summary = {"session_id": self.session_id, "failed": self.failed, **self.status()}
        self.meta.event("session_end", **summary)
        log.info("spot recorder session %s ended: %s", self.session_id, json.dumps(summary))
        return summary
