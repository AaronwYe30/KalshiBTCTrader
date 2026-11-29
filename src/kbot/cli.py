"""Command line: `kbot <command>`.

    kbot config            show effective configuration (secrets redacted)
    kbot record            run the recorder until Ctrl+C (or --minutes N)
    kbot status            summarize recorded data, sessions and gaps
    kbot cf-depth          measure how far back CF Benchmarks BRTI history goes
    kbot db-import-meta    load recorder meta events into Postgres (idempotent)
"""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys
import time
from collections import Counter
from pathlib import Path

from kbot.config import Settings, load_settings
from kbot.logging_setup import setup_logging

log = logging.getLogger("kbot")


def _signer(s: Settings, env: str):
    from kbot.kalshi.auth import Signer
    key_id, path = s.key_for(env)  # type: ignore[arg-type]
    return Signer(key_id, path)


def cmd_config(s: Settings, _a) -> int:
    print(json.dumps(s.redacted(), indent=2))
    return 0


def cmd_record(s: Settings, a) -> int:
    from kbot.kalshi.rest import ReadOnlyClient
    from kbot.recorder.app import Recorder
    if a.no_orderbook:
        s.recorder_orderbook = False
    signer = _signer(s, s.recorder_env)
    rec = Recorder(s, signer=signer, rest=ReadOnlyClient(s.recorder_env, signer))
    summary = asyncio.run(rec.run(duration_s=a.minutes * 60 if a.minutes else None))
    print(json.dumps(summary, indent=2))
    return 0


def _iter_meta(data_dir: Path):
    for p in sorted((data_dir / "raw" / "meta").glob("*.jsonl")):
        with open(p) as f:
            for line in f:
                line = line.strip()
                if line:
                    try:
                        yield json.loads(line)
                    except json.JSONDecodeError:
                        continue


def cmd_status(s: Settings, a) -> int:
    raw = s.data_dir / "raw"
    if not raw.exists():
        print("No recorded data yet.")
        return 0
    files = [p for p in raw.rglob("*.jsonl.zst")]
    total = sum(p.stat().st_size for p in files)
    by_ch: Counter = Counter()
    for p in files:
        by_ch[p.name.split("__")[0]] += p.stat().st_size
    print(f"raw files: {len(files)}  compressed size: {total/1e9:.2f} GB")
    for ch, b in by_ch.most_common():
        print(f"  {ch:28s} {b/1e6:10.1f} MB")
    kinds: Counter = Counter()
    sessions: dict[str, dict] = {}
    recent: list[dict] = []
    for e in _iter_meta(s.data_dir):
        kinds[e["kind"]] += 1
        sid = e.get("session_id", "?")
        ss = sessions.setdefault(sid, {"start": None, "end": None})
        if e["kind"] == "session_start":
            ss["start"] = e["utc"]
        if e["kind"] == "session_end":
            ss["end"] = e["utc"]
        if e["kind"] in ("ws_disconnected", "seq_gap", "market_silent", "unexpected_second_sid",
                         "clock_sleep", "clock_stall", "queue_overflow_start",
                         "subscribe_error", "market_poll_error"):
            recent.append(e)
    print(f"\nsessions: {len(sessions)}")
    for sid, ss in list(sessions.items())[-a.sessions:]:
        print(f"  {sid}  start={ss['start']}  end={ss['end'] or '(running or crashed)'}")
    print("\nevent counts:", dict(kinds))
    if recent:
        print(f"\nlast {min(len(recent), a.events)} problem events:")
        for e in recent[-a.events:]:
            extra = {k: v for k, v in e.items() if k not in ("event_id", "session_id", "wall_ts", "utc", "kind")}
            print(f"  {e['utc']} {e['kind']} {json.dumps(extra, default=str)[:160]}")
    return 0


def cmd_cf_depth(s: Settings, a) -> int:
    """Binary-search the oldest hour for which CF history returns data (owner's account)."""
    from kbot.kalshi.rest import KalshiHTTPError, ReadOnlyClient

    async def run() -> dict:
        c = ReadOnlyClient("prod", _signer(s, "prod"), tokens_per_s=40)
        hour = 3_600_000
        now_h = (int(time.time() * 1000) // hour) * hour - 2 * hour

        async def has_data(h: int) -> bool:
            try:
                return len(await c.cf_history_hour(h)) > 0
            except KalshiHTTPError:
                return False

        try:
            if not await has_data(now_h):
                return {"error": "no data for a recent hour"}
            lo_days = 0
            hi_days = 1
            while hi_days <= a.max_days and await has_data(now_h - hi_days * 24 * hour):
                lo_days, hi_days = hi_days, hi_days * 2
            if hi_days > a.max_days:
                return {"oldest_with_data_days_ago": f">= {lo_days} (search capped at {a.max_days})"}
            while hi_days - lo_days > 1:
                mid = (lo_days + hi_days) // 2
                if await has_data(now_h - mid * 24 * hour):
                    lo_days = mid
                else:
                    hi_days = mid
            return {"oldest_with_data_days_ago": lo_days, "first_missing_days_ago": hi_days}
        finally:
            await c.aclose()

    print(json.dumps(asyncio.run(run()), indent=2))
    return 0


def cmd_db_import_meta(s: Settings, _a) -> int:
    from kbot.db import import_meta_events
    n = import_meta_events(s.database_url, _iter_meta(s.data_dir))
    print(f"imported {n} new events")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="kbot")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("config")
    r = sub.add_parser("record")
    r.add_argument("--minutes", type=float, default=None, help="stop after N minutes (default: run until Ctrl+C)")
    r.add_argument("--no-orderbook", action="store_true", help="record BRTI, trades and ticker only")
    st = sub.add_parser("status")
    st.add_argument("--sessions", type=int, default=10)
    st.add_argument("--events", type=int, default=15)
    cf = sub.add_parser("cf-depth")
    cf.add_argument("--max-days", type=int, default=2000)
    sub.add_parser("db-import-meta")
    a = ap.parse_args(argv)

    try:
        s = load_settings()
    except Exception as e:
        print(f"configuration error: {e}", file=sys.stderr)
        return 2
    setup_logging(s.log_dir, s.log_level, name=a.cmd)
    handlers = {"config": cmd_config, "record": cmd_record, "status": cmd_status,
                "cf-depth": cmd_cf_depth, "db-import-meta": cmd_db_import_meta}
    return handlers[a.cmd](s, a)


if __name__ == "__main__":
    raise SystemExit(main())
