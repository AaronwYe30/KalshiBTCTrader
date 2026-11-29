"""Stage 0 / 03: record a short live sample from the production WebSocket.

v2: the read loop only enqueues raw frames (a slow reader got disconnected in run 2 when
traffic hit ~2,000 msg/s before a close); parsing and file writes happen in a separate task.
Reconnects automatically and records every disconnect.

Modes:
  --mode brti  : cfbenchmarks_value + cfbenchmarks_value_5hz + ticker (light; for the close window)
  --mode full  : also orderbook_delta, trade, market_lifecycle_v2 (heavy)

Run starting at :10/:25/:40/:55 so the sample spans a close:
    .venv/bin/python scripts/stage0/s03_ws_sample.py --mode brti --seconds 360
"""
from __future__ import annotations

import argparse
import asyncio
import json
import statistics
import time
from collections import Counter, defaultdict

import websockets

from common import HOSTS, OUT, current_market, report, signer_for

WS_PATH = "/trade-api/ws/v2"


def subscriptions(mode: str, ticker: str) -> list[dict]:
    subs = [
        {"channels": ["cfbenchmarks_value"], "index_ids": ["BRTI"]},
        {"channels": ["cfbenchmarks_value_5hz"], "index_ids": ["BRTI"]},
        {"channels": ["ticker"], "market_tickers": [ticker]},
    ]
    if mode == "full":
        subs += [
            {"channels": ["orderbook_delta"], "market_tickers": [ticker]},
            {"channels": ["trade"], "market_tickers": [ticker]},
            {"channels": ["market_lifecycle_v2"]},
        ]
    return subs


async def reader(queue: asyncio.Queue, mode: str, ticker: str, deadline: float, stats: dict) -> None:
    signer = signer_for("prod")
    while time.monotonic() < deadline:
        try:
            async with websockets.connect(HOSTS["prod"]["ws"],
                                          additional_headers=signer.headers("GET", WS_PATH),
                                          ping_interval=None, max_size=2**24, max_queue=None) as ws:
                stats["connects"] += 1
                await queue.put((time.time() * 1000, json.dumps({"type": "_connected"})))
                for i, params in enumerate(subscriptions(mode, ticker), start=1):
                    await ws.send(json.dumps({"id": i, "cmd": "subscribe", "params": params}))
                while time.monotonic() < deadline:
                    try:
                        raw = await asyncio.wait_for(ws.recv(), timeout=max(0.1, deadline - time.monotonic()))
                    except asyncio.TimeoutError:
                        return
                    queue.put_nowait((time.time() * 1000, raw))
        except (websockets.exceptions.ConnectionClosed, OSError) as e:
            stats["disconnects"].append((time.strftime("%H:%M:%S"), type(e).__name__, str(e)[:120]))
            await queue.put((time.time() * 1000, json.dumps({"type": "_disconnected"})))
            await asyncio.sleep(1.0)


async def writer(queue: asyncio.Queue, out_path, stats: dict) -> None:
    last_seq: dict[int, int] = {}
    sid_channel: dict[int, str] = {}
    with out_path.open("w") as f:
        while True:
            recv_ms, raw = await queue.get()
            if raw is None:
                return
            stats["max_queue"] = max(stats["max_queue"], queue.qsize())
            f.write(json.dumps({"recv_ms": recv_ms, "raw": raw}) + "\n")
            try:
                msg = json.loads(raw)
            except json.JSONDecodeError:
                stats["counts"]["malformed"] += 1
                continue
            typ = msg.get("type", "?")
            stats["counts"][typ] += 1
            if typ == "_connected":
                last_seq.clear()          # new connection: new sids/seqs
                continue
            if typ == "subscribed":
                sid_channel[msg["msg"]["sid"]] = msg["msg"]["channel"]
            if typ == "error":
                stats["errors"].append(msg)
            sid, seq = msg.get("sid"), msg.get("seq")
            if sid is not None and seq is not None:
                prev = last_seq.get(sid)
                if prev is not None:
                    if seq <= prev:
                        stats["dups"] += 1
                    elif seq != prev + 1:
                        stats["gaps"].append((sid_channel.get(sid, sid), prev, seq))
                last_seq[sid] = max(seq, prev or 0)
            if "sending_ts_ms" in msg:
                stats["lat"].append(recv_ms - msg["sending_ts_ms"])
            body = msg.get("msg") or {}
            if typ.startswith("cfbenchmarks") and isinstance(body, dict):
                stats["brti"][typ].append(recv_ms)
                fm = body.get("last_60s_windowed_average_15min")
                if fm:
                    stats["final_minute"].append(fm)
            stats["per_sec"][int(recv_ms // 1000)] += 1


async def run(seconds: int, mode: str) -> None:
    ticker = current_market("prod")["ticker"]
    out_path = OUT / f"ws_sample_{mode}_{int(time.time())}.jsonl"
    stats = {"connects": 0, "disconnects": [], "counts": Counter(), "gaps": [], "dups": 0,
             "errors": [], "lat": [], "brti": defaultdict(list), "final_minute": [],
             "per_sec": Counter(), "max_queue": 0}
    queue: asyncio.Queue = asyncio.Queue()
    deadline = time.monotonic() + seconds
    w = asyncio.create_task(writer(queue, out_path, stats))
    await reader(queue, mode, ticker, deadline, stats)
    await queue.put((0, None))
    await w

    rates = sorted(stats["per_sec"].values())
    lines = [f"mode={mode} market={ticker} seconds={seconds} raw file={out_path.name}",
             f"connects={stats['connects']} disconnects={stats['disconnects']}",
             f"message counts: {dict(stats['counts'])}",
             f"msgs/s median={rates[len(rates)//2] if rates else 0} max={rates[-1] if rates else 0} "
             f"max writer backlog={stats['max_queue']}",
             f"seq gaps: {len(stats['gaps'])} {stats['gaps'][:5]}  duplicates/out-of-order: {stats['dups']}"]
    for typ, ts in stats["brti"].items():
        if len(ts) > 2:
            d = [b - a for a, b in zip(ts, ts[1:])]
            lines.append(f"{typ}: n={len(ts)} inter-arrival median={statistics.median(d):.0f}ms max={max(d):.0f}ms")
    fm = stats["final_minute"]
    lines.append(f"final-minute messages: {len(fm)}")
    if fm:
        lines.append(f"final-minute first: {fm[0]}")
        lines.append(f"final-minute last:  {fm[-1]}")
    if stats["lat"]:
        lat = sorted(stats["lat"])
        lines.append(f"sending_ts->recv ms: median={statistics.median(lat):.0f} p90={lat[int(0.9*len(lat))-1]:.0f}")
    if stats["errors"]:
        lines.append(f"subscription errors: {stats['errors'][:5]}")
    report(f"s03 websocket sample v2 ({mode})", lines)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seconds", type=int, default=360)
    ap.add_argument("--mode", choices=["brti", "full"], default="brti")
    a = ap.parse_args()
    asyncio.run(run(a.seconds, a.mode))


if __name__ == "__main__":
    main()
