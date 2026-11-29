"""One WebSocket connection with automatic reconnect. The read loop only timestamps frames
and enqueues them (never parses or writes), so a burst cannot make us a slow consumer."""
from __future__ import annotations

import asyncio
import json
import logging
import random
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

import websockets

from kbot.kalshi.auth import Signer
from kbot.kalshi.hosts import WS_PATH
from kbot.recorder.storage import MetaLog

log = logging.getLogger(__name__)


@dataclass
class Frame:
    wall_ns: int
    mono_ns: int
    conn: str
    raw: str | None          # None for markers
    marker: str | None = None  # "connected" | "disconnected"


SubSpec = tuple[dict, Any]  # (subscribe params, caller tag)


class StaleStream(Exception):
    pass


class WSStream:
    def __init__(self, name: str, url: str, signer: Signer | None, queue: asyncio.Queue,
                 meta: MetaLog, on_connect_subs: Callable[[], list[SubSpec]], stale_after_s: float = 30.0,
                 after_connect: Callable[[], Awaitable[None]] | None = None):
        self.name = name
        self.url = url
        self.signer = signer
        self.queue = queue
        self.meta = meta
        self.on_connect_subs = on_connect_subs
        self.stale_after_s = stale_after_s  # no frames for this long => force reconnect
        self.after_connect = after_connect
        self._ws: Any = None
        self._next_id = 1
        self.tags: dict[int, Any] = {}   # command id -> caller tag
        self.connected = asyncio.Event()
        self.dropped = 0
        self._in_overflow = False
        self.connects = 0
        self.disconnects = 0

    async def send(self, cmd: str, params: dict, tag: Any = None) -> int | None:
        if self._ws is None:
            return None
        cid = self._next_id
        self._next_id += 1
        self.tags[cid] = tag
        await self._ws.send(json.dumps({"id": cid, "cmd": cmd, "params": params}))
        return cid

    async def subscribe(self, params: dict, tag: Any = None) -> int | None:
        return await self.send("subscribe", params, tag)

    async def unsubscribe(self, sids: list[int]) -> int | None:
        return await self.send("unsubscribe", {"sids": sids})

    def _put(self, frame: Frame) -> None:
        try:
            self.queue.put_nowait(frame)
            if self._in_overflow:
                self._in_overflow = False
                self.meta.event("queue_overflow_end", conn=self.name, dropped_total=self.dropped)
        except asyncio.QueueFull:
            self.dropped += 1
            if not self._in_overflow:
                self._in_overflow = True
                self.meta.event("queue_overflow_start", conn=self.name)
                log.error("%s: writer queue full; dropping frames (recorded as a gap)", self.name)

    def _marker(self, kind: str) -> None:
        self._put(Frame(time.time_ns(), time.monotonic_ns(), self.name, None, kind))

    async def run(self, stop: asyncio.Event) -> None:
        backoff = 1.0
        while not stop.is_set():
            headers = self.signer.headers("GET", WS_PATH) if self.signer else {}
            try:
                async with websockets.connect(self.url, additional_headers=headers, ping_interval=None,
                                              max_size=2**24, max_queue=None, open_timeout=15) as ws:
                    self._ws = ws
                    self.connects += 1
                    self.tags.clear()
                    self._marker("connected")
                    self.meta.event("ws_connected", conn=self.name, url=self.url)
                    log.info("%s: connected", self.name)
                    for params, tag in self.on_connect_subs():
                        await self.subscribe(params, tag)
                    self.connected.set()
                    if self.after_connect:
                        await self.after_connect()
                    backoff = 1.0
                    async for raw in self._iter(ws, stop, self.stale_after_s):
                        self._put(Frame(time.time_ns(), time.monotonic_ns(), self.name,
                                        raw if isinstance(raw, str) else raw.decode()))
                if stop.is_set():
                    return
                reason = "closed"
            except (TimeoutError, websockets.exceptions.WebSocketException, OSError, StaleStream) as e:
                reason = f"{type(e).__name__}: {str(e)[:200]}"
            finally:
                self._ws = None
                self.connected.clear()
            self.disconnects += 1
            self._marker("disconnected")
            self.meta.event("ws_disconnected", conn=self.name, reason=reason, retry_in_s=round(backoff, 1))
            log.warning("%s: disconnected (%s); reconnecting in %.1fs", self.name, reason, backoff)
            try:
                await asyncio.wait_for(stop.wait(), timeout=backoff * (0.5 + random.random()))
            except TimeoutError:
                pass
            backoff = min(30.0, backoff * 2)

    @staticmethod
    async def _iter(ws, stop: asyncio.Event, stale_after_s: float):
        # Cancelling recv() on timeout is safe in websockets' asyncio implementation.
        last = time.monotonic()
        while not stop.is_set():
            try:
                msg = await asyncio.wait_for(ws.recv(), timeout=1.0)
                last = time.monotonic()
                yield msg
            except TimeoutError:
                if time.monotonic() - last > stale_after_s:
                    raise StaleStream(f"no frames for {stale_after_s:.0f}s") from None
