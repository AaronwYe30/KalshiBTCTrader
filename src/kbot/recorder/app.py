"""Recorder process: two WebSocket streams -> queue -> processor -> compressed raw files.

    reference stream: cfbenchmarks_value, cfbenchmarks_value_5hz (light; settlement-critical)
    market stream:    market_lifecycle_v2 + per-market orderbook_delta, trade, ticker (heavy)

Read-only by construction: it only subscribes to WebSocket channels and sends GET requests.
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import signal
import time
import uuid
from collections import Counter
from collections.abc import Awaitable, Callable

from kbot import __version__
from kbot.config import Settings
from kbot.kalshi.auth import Signer
from kbot.kalshi.hosts import HOSTS
from kbot.kalshi.rest import ReadOnlyClient
from kbot.recorder.core import ClockWatch, SeqTracker, channel_for
from kbot.recorder.markets import MarketManager
from kbot.recorder.storage import MetaLog, RawWriter
from kbot.recorder.stream import Frame, WSStream

log = logging.getLogger(__name__)

REFERENCE_SUBS = [
    ({"channels": ["cfbenchmarks_value"], "index_ids": ["BRTI"]}, ("cfbenchmarks_value", None)),
    ({"channels": ["cfbenchmarks_value_5hz"], "index_ids": ["BRTI"]}, ("cfbenchmarks_value_5hz", None)),
]


def new_session_id() -> str:
    return time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()) + "-" + uuid.uuid4().hex[:6]


class Recorder:
    def __init__(self, settings: Settings, *, signer: Signer | None,
                 ref_url: str | None = None, market_url: str | None = None,
                 fetch_markets: Callable[[], Awaitable[list[dict]]] | None = None,
                 fetch_market: Callable[[str], Awaitable[dict]] | None = None,
                 rest: ReadOnlyClient | None = None):
        self.s = settings
        self.session_id = new_session_id()
        self.meta = MetaLog(settings.data_dir, self.session_id)
        self.writer = RawWriter(settings.data_dir, self.session_id)
        self.queue: asyncio.Queue[Frame] = asyncio.Queue(maxsize=settings.recorder_queue_max)
        self.stop = asyncio.Event()
        hosts = HOSTS[settings.recorder_env]
        self.rest = rest
        series = settings.recorder_series

        async def _default_fetch_markets() -> list[dict]:
            assert self.rest is not None
            out: list[dict] = []
            for sr in series:
                out += await self.rest.markets(sr, "open")
                out += await self.rest.markets(sr, "unopened")
            return out

        async def _default_fetch_market(ticker: str) -> dict:
            assert self.rest is not None
            return await self.rest.market(ticker)

        self.ref = WSStream("reference", ref_url or hosts.ws_market, signer, self.queue, self.meta,
                            lambda: list(REFERENCE_SUBS), stale_after_s=15.0)
        self.mkt = WSStream("market", market_url or hosts.ws_market, signer, self.queue, self.meta,
                            lambda: self.markets.on_connect_subs(), stale_after_s=60.0,
                            after_connect=lambda: self.markets.reconcile())
        self.markets = MarketManager(
            self.mkt, self.meta, fetch_markets or _default_fetch_markets, fetch_market or _default_fetch_market,
            orderbook=settings.recorder_orderbook, use_yes_price=settings.recorder_use_yes_price,
            lead_s=settings.recorder_subscribe_lead_seconds, after_s=settings.recorder_unsubscribe_after_seconds,
            poll_s=settings.recorder_market_poll_seconds)
        self.seq = {"reference": SeqTracker(), "market": SeqTracker()}
        self.sid_channel: dict[tuple[str, int], str] = {}
        self.counts: Counter = Counter()
        self.gaps = 0
        self.dups = 0
        self.sleep_events = 0
        self.last_seen: dict[str, float] = {}     # market ticker -> wall time of last market-data frame
        self.silent_events = 0
        self.started_at = time.time()

    # --- processing ----------------------------------------------------------------------------
    async def _process(self) -> None:
        while True:
            f = await self.queue.get()
            if f is None:  # type: ignore[comparison-overlap]
                return
            if f.marker:
                if f.marker == "connected":
                    self.seq[f.conn].reset()
                    self.sid_channel = {k: v for k, v in self.sid_channel.items() if k[0] != f.conn}
                continue
            raw = f.raw or ""
            try:
                msg = json.loads(raw)
            except json.JSONDecodeError:
                msg = {}
            mtype = msg.get("type") if isinstance(msg, dict) else None
            channel = channel_for(mtype) if msg else "malformed"
            self.counts[channel] += 1
            line = json.dumps({"recv_wall_ns": f.wall_ns, "recv_mono_ns": f.mono_ns, "conn": f.conn,
                               "session_id": self.session_id, "raw": raw}).encode() + b"\n"
            self.writer.write(channel, f.wall_ns, line)
            if not msg:
                continue
            if f.conn == "market" and channel in ("orderbook_delta", "trade", "ticker"):
                body = msg.get("msg")
                if isinstance(body, dict) and body.get("market_ticker"):
                    self.last_seen[body["market_ticker"]] = f.wall_ns / 1e9
            await self._handle_control(f.conn, mtype, msg)
            sid, seq = msg.get("sid"), msg.get("seq")
            if isinstance(sid, int) and isinstance(seq, int):
                ev = self.seq[f.conn].observe(sid, seq, is_snapshot=(mtype == "orderbook_snapshot"))
                if ev:
                    ch = self.sid_channel.get((f.conn, sid), "?")
                    if ev.kind == "gap":
                        self.gaps += 1
                        self.meta.event("seq_gap", conn=f.conn, sid=sid, channel=ch, prev=ev.prev, seq=ev.seq)
                        log.warning("seq gap on %s/%s sid=%s %s->%s", f.conn, ch, sid, ev.prev, ev.seq)
                        if ch == "orderbook_delta":
                            await self.markets.on_book_gap(sid)
                    else:
                        self.dups += 1

    async def _handle_control(self, conn: str, mtype: str | None, msg: dict) -> None:
        if mtype == "subscribed":
            body = msg.get("msg", {})
            sid, cid = body.get("sid"), msg.get("id")
            stream = self.ref if conn == "reference" else self.mkt
            tag = stream.tags.get(cid)
            if isinstance(sid, int):
                self.sid_channel[(conn, sid)] = body.get("channel", "?")
                self.seq[conn].forget(sid)
            if conn == "market":
                self.markets.on_subscribed(tag, sid)
        elif mtype == "ok" and conn == "market":
            # Reply to a repeated subscribe (markets added to the channel's existing sid) or to
            # update_subscription. The sid is top-level on `ok` messages.
            tag = self.mkt.tags.get(msg.get("id"))
            sid = msg.get("sid")
            self.markets.on_subscribed(tag, sid if isinstance(sid, int) else None)
        elif mtype == "error":
            stream = self.ref if conn == "reference" else self.mkt
            tag = stream.tags.get(msg.get("id"))
            if conn == "market":
                await self.markets.on_error(tag, msg)
            else:
                self.meta.event("subscribe_error", conn=conn, tag=tag, msg=msg)
                log.error("reference subscription error: %s", msg)

    # --- housekeeping --------------------------------------------------------------------------
    async def _flusher(self) -> None:
        while not self.stop.is_set():
            await asyncio.sleep(self.s.recorder_flush_seconds)
            self.writer.flush()

    async def _clock(self) -> None:
        cw = ClockWatch()
        while not self.stop.is_set():
            ev = cw.tick(time.time(), time.monotonic())
            if ev:
                self.sleep_events += 1
                self.meta.event(f"clock_{ev.kind}", wall_gap_s=round(ev.wall_gap_s, 3),
                                mono_gap_s=round(ev.mono_gap_s, 3))
                log.warning("clock %s detected: wall gap %.1fs, monotonic gap %.1fs (data gap recorded)",
                            ev.kind, ev.wall_gap_s, ev.mono_gap_s)
            await asyncio.sleep(1.0)

    async def _watchdog(self) -> None:
        """An open market that sends no order-book/trade/ticker frames for silent_after_s is
        logged as a gap and re-added. Catches silent subscription loss (it happened once)."""
        every_s, silent_after_s = self.s.recorder_watchdog_every_seconds, self.s.recorder_silent_after_seconds
        last_recover: dict[str, float] = {}
        while not self.stop.is_set():
            await asyncio.sleep(every_s)
            if not self.mkt.connected.is_set():
                continue
            now = time.time()
            for tk in self.markets.active_tickers(now):
                t = self.markets.tracked[tk]
                seen = self.last_seen.get(tk, max(t.open_ts, self.started_at))
                if now - seen > silent_after_s and now - last_recover.get(tk, 0) > silent_after_s:
                    last_recover[tk] = now
                    self.silent_events += 1
                    self.meta.event("market_silent", ticker=tk, silent_s=round(now - seen, 1))
                    log.error("market %s silent for %.0fs while open; re-adding (data gap recorded)", tk, now - seen)
                    await self.markets.recover(tk)

    async def _status(self, every_s: float = 60.0) -> None:
        last = Counter()
        n = 0
        while not self.stop.is_set():
            await asyncio.sleep(every_s)
            n += 1
            delta = {k: round((v - last.get(k, 0)) / every_s, 1) for k, v in self.counts.items()}
            last = self.counts.copy()
            data = {"msgs_per_s": delta, "queue": self.queue.qsize(),
                    "dropped": self.ref.dropped + self.mkt.dropped, "gaps": self.gaps, "dups": self.dups,
                    "raw_mb": round(self.writer.total_raw_bytes / 1e6, 1),
                    "compressed_open_mb": round(self.writer.compressed_bytes_open() / 1e6, 1),
                    "markets": sorted(self.markets.tracked)}
            log.info("status %s", json.dumps(data))
            if n % 5 == 0:
                self.meta.event("status", **data)

    # --- lifecycle -----------------------------------------------------------------------------
    def request_stop(self) -> None:
        self.stop.set()

    async def run(self, duration_s: float | None = None) -> dict:
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            with contextlib.suppress(NotImplementedError, RuntimeError):
                loop.add_signal_handler(sig, self.request_stop)
        self.meta.event("session_start", version=__version__, settings=self.s.redacted())
        log.info("recorder session %s starting (data dir %s)", self.session_id, self.s.data_dir)
        processor = asyncio.create_task(self._process())
        tasks = [asyncio.create_task(c) for c in (
            self.ref.run(self.stop), self.mkt.run(self.stop), self.markets.run(self.stop),
            self._flusher(), self._clock(), self._status(), self._watchdog())]
        try:
            if duration_s:
                with contextlib.suppress(asyncio.TimeoutError):
                    await asyncio.wait_for(self.stop.wait(), timeout=duration_s)
            else:
                await self.stop.wait()
        finally:
            self.stop.set()
            for t in tasks:
                t.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            await self.queue.put(None)  # type: ignore[arg-type]
            await processor
            self.writer.close_all()
            summary = {"lines": self.writer.total_lines, "raw_mb": round(self.writer.total_raw_bytes / 1e6, 2),
                       "counts": dict(self.counts), "gaps": self.gaps, "dups": self.dups,
                       "dropped": self.ref.dropped + self.mkt.dropped, "sleep_or_stall_events": self.sleep_events,
                       "market_silent_events": self.silent_events,
                       "connects": {"reference": self.ref.connects, "market": self.mkt.connects},
                       "disconnects": {"reference": self.ref.disconnects, "market": self.mkt.disconnects}}
            self.meta.event("session_end", **summary)
            if self.rest:
                await self.rest.aclose()
            log.info("recorder session %s ended: %s", self.session_id, json.dumps(summary))
        return summary
