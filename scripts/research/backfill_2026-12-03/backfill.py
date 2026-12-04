"""Backfill KXBTC15M from launch (first market 2025-12-10) to 2026-09-22: every settled market and its 1-minute YES bid/ask
candles, from Kalshi's own public API (2026-12-03, read-only, no key, research data only).

Why: our tests so far cover closes Sep 23 -> Dec 3 (6,804 windows). Kalshi's archive goes back to the series launch,
about 9.5 more months (26,685 markets) that no rule has been looked at on. The test on it is fixed BEFORE the
download (SPEC 7.8, D-041): the >= 90c favourite at exactly 10 min left, PASS if P&L > 0 with day-clustered t >= 2.58.

  .venv/bin/python scripts/research/backfill_2026-12-03/backfill.py --smoke    # list markets + 5 candle calls (~1 min)
  .venv/bin/python scripts/research/backfill_2026-12-03/backfill.py            # everything (2.5-8 h, depending on how often Kalshi says slow down; resumable)
  .venv/bin/python scripts/research/backfill_2026-12-03/backfill.py --recorded # candles for the recorded days Nov 29 -> Dec 4 (~10 min),
                                                                             # to check the archive against our own order-book recordings
  .venv/bin/kbot cf-download --days 362                                       # optional: BRTI 1-s history for model rules

GETs (verified in docs.kalshi.com, used by kalshi_scan.py since 2026-12-02): /markets (live tier, settled) and
/historical/markets (archived) with series_ticker=KXBTC15M; /historical/markets/{t}/candlesticks and /series/KXBTC15M/markets/{t}/candlesticks (start_ts, end_ts,
period_interval=1), archived address first for the backfill, live first for --recorded; signed with the read-only
production key when .env has it (same as cf-download). Failed fetches are never saved as 'no prices'. Cache: data/derived/backfill/backfill.jsonl.
Nothing from 2027 is requested. Does not touch KalshiBot or the recorder.
"""
from __future__ import annotations
import argparse, asyncio, datetime as dt, logging, os, sys, time
from collections import Counter
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "overnight_2026-12-02"))
from kalshi_scan import Cache, close_ts, money, settled_markets   # noqa: E402  (verified fetch code)
UTC = dt.timezone.utc
END = 1790121600            # 2026-09-23 00:00 UTC: everything before the data we already have
REC = (1795910400, 1796360400)   # --recorded: closes 2026-11-29 00:00 -> 2026-12-04 05:00 UTC (recorder days)
assert END < 1798761600     # never 2027


PATHS_OLD = ("/historical/markets/{t}/candlesticks", "/series/KXBTC15M/markets/{t}/candlesticks")   # archived markets
PATHS_REC = PATHS_OLD[::-1]                                                                         # recent markets
MIN_RATE = 5                 # tokens/s floor when Kalshi keeps saying "slow down" (0.5 request/s)


class CountRetries(logging.Handler):
    """counts the client's 'retrying after HTTP 429' warnings instead of printing each one"""
    def __init__(self):
        super().__init__(); self.n = 0

    def emit(self, record):
        self.n += 1


def make_client(rate):
    """signed with the read-only production key if .env has it (Kalshi's per-key limit, as cf-download uses); else anonymous"""
    from kbot.kalshi.rest import ReadOnlyClient
    signer = None
    try:
        from kbot.config import load_settings
        from kbot.kalshi.auth import Signer
        key_id, path = load_settings().key_for("prod")
        signer = Signer(key_id, path)
    except Exception as e:  # noqa: BLE001
        print(f"read-only key not loaded ({type(e).__name__}); using anonymous requests", flush=True)
    return ReadOnlyClient("prod", signer, tokens_per_s=rate), signer is not None


def saved(cache, t, start, end):
    v = cache.get(f"candles|{t}|{start}|{end}|1")
    return bool(v) or (v == [] and bool(cache.get(f"empty_ok|{t}")))


async def fetch(c, cache, t, start, end, order, auth):
    """1-minute candles for one market. Saves only real answers: a market is saved as 'no prices' only when every
    address answered and none had any; a give-up after repeated 429s raises and is NOT saved (retried later)."""
    from kbot.kalshi.rest import KalshiHTTPError
    key = f"candles|{t}|{start}|{end}|1"
    if saved(cache, t, start, end):
        return cache.get(key), order
    params = {"start_ts": start, "end_ts": end, "period_interval": 1}
    for path in order:
        try:
            body = await c.get(path.format(t=t), params=params, auth=auth)
        except KalshiHTTPError as e:
            if e.status in (400, 404):
                continue                      # not at this address: try the other one
            raise
        rows = [[k.get("end_period_ts"), money(k.get("yes_bid")), money(k.get("yes_ask")), money(k.get("price")),
                 k.get("volume_fp") or k.get("volume")] for k in body.get("candlesticks", []) or []]
        if rows:
            cache.put(key, rows)
            if path != order[0]:
                order = (path,) + tuple(x for x in order if x != path)   # ask the right address first from now on
            return rows, order
    cache.put(key, []); cache.put(f"empty_ok|{t}", 1)
    return [], order


async def run(a):
    sys.path.insert(0, "src")
    c, auth = make_client(a.rate)
    cnt = CountRetries(); lg = logging.getLogger("kbot.kalshi.rest")
    lg.addHandler(cnt); lg.propagate = False; lg.setLevel(logging.WARNING)
    cache = Cache(os.path.join(a.data, "derived", "backfill"), "backfill")
    try:
        rec = getattr(a, "recorded", False)
        win = REC if rec else (0, END)
        ms = await settled_markets(c, cache, "KXBTC15M", win)
        ms = [m for m in ms if win[0] <= close_ts(m) < (REC[1] if rec else END)]
        if not ms:
            print("no settled KXBTC15M markets found in the window"); return
        months = Counter(dt.datetime.fromtimestamp(close_ts(m), UTC).strftime("%Y-%m") for m in ms)
        print(f"{len(ms)} settled KXBTC15M markets closing {ms[0]['close_time']} .. {ms[-1]['close_time']}")
        print("by month:", dict(sorted(months.items())))
        todo = ms[:: max(1, len(ms) // 5)][:5] if a.smoke else ms
        left = [m for m in todo if a.smoke or not saved(cache, m["ticker"], close_ts(m) - 900, close_ts(m))]
        print(f"candles: {len(todo)} markets, {len(todo) - len(left)} already saved, {len(left)} to fetch; "
              f"{'signed with the read-only key' if auth else 'anonymous'}; up to {a.rate:g} tokens/s = {a.rate / 10:g} requests/s, "
              f"slows itself down when Kalshi says so; a progress line every 100 markets", flush=True)
        order = PATHS_REC if rec else PATHS_OLD
        failed, done, last, t0 = [], 0, 0, time.monotonic()
        for rnd in (1, 2):
            batch = left if rnd == 1 else failed
            if rnd == 2:
                if not failed:
                    break
                print(f"retrying the {len(failed)} markets that failed, after a 60 s pause", flush=True)
                failed = []; c.bucket.rate = MIN_RATE; await asyncio.sleep(60)
            for i, m in enumerate(batch):
                T = close_ts(m)
                try:
                    rows, order = await fetch(c, cache, m["ticker"], T - 900, T, order, auth)
                except Exception as e:  # noqa: BLE001
                    failed.append(m); rows = None; err = f"{type(e).__name__}: {str(e)[:120]}"
                done += 1
                if a.smoke:
                    print(f"  {m['ticker']}: result {m['result']}, target {m.get('floor_strike')}, final {m.get('expiration_value')}, "
                          + (f"{len(rows)} candles, first {rows[:1]}" if rows is not None else f"FAILED {err}"))
                    continue
                if i % 25 == 24:              # adapt the speed: slower after 'slow down' replies, slowly faster again
                    c.bucket.rate = max(MIN_RATE, c.bucket.rate * 0.7) if cnt.n > last else min(a.rate, c.bucket.rate * 1.15)
                    last = cnt.n
                if (i + 1) % 100 == 0 or i + 1 == len(batch):
                    sp = done / max(time.monotonic() - t0, 1e-6)
                    print(f"  {i + 1}/{len(batch)} done, up to {m['close_time'][:10]} | {sp:.2f} markets/s | "
                          f"'slow down' replies so far {cnt.n} | failed {len(failed)} | about {(len(batch) - i - 1) / max(sp, 1e-6) / 3600:.1f} h left",
                          flush=True)
        print(f"done. {len(failed)} markets still failed" + (" (run the same command again; it only fetches what is missing)" if failed else "")
              + ". cache: " + os.path.join(a.data, "derived", "backfill", "backfill.jsonl"))
    finally:
        await c.aclose()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--smoke", action="store_true")
    ap.add_argument("--rate", type=float, default=30, help="top speed in read tokens/s (10 per request); slows itself down after 429s, floor 5")
    ap.add_argument("--recorded", action="store_true", help="candles for the recorder's days (Nov 29 -> Dec 4) instead of the backfill")
    ap.add_argument("--data", default="data")
    asyncio.run(run(ap.parse_args()))


if __name__ == "__main__":
    main()
