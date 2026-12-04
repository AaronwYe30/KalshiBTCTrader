"""Hourly Bitcoin price ladders: are long shots overpriced? (2026-12-02, exploratory, read-only, research only)

Kalshi's hourly BTC events (KXBTCD "above $X", KXBTC price ranges) list dozens of strikes per hour. Outside research on
Kalshi (Burgi, Deng & Whelan 2025) finds a favourite-longshot bias: cheap contracts win less often than their price.
If so, buying the expensive side (selling the long shot) pays. This script measures it with real quotes:
  for every settled event with closes 2026-09-23 -> 11-28 (Sep-Oct to find, November to confirm; D-039 allows November),
  take each market's YES bid/ask from 1-minute candles at 60, 30, 15 and 5 minutes before close, and score
  "buy YES at the ask" and "buy NO at 1 - YES bid" against Kalshi's result, after the taker fee for a 100-lot.
  Results by price bucket of the side bought, day-clustered bootstrap SE (strikes in one hour share one BTC path).

  .venv/bin/python scripts/research/ladder_2026-12-02/ladder_scan.py --smoke        # ~2 min check, prints diagnostics
  .venv/bin/python scripts/research/ladder_2026-12-02/ladder_scan.py                # full: ~1-2 h at --rate 10
  .venv/bin/python scripts/research/ladder_2026-12-02/ladder_scan.py --hours-step 2 # every other hour: ~half the time
  python3 scripts/research/ladder_2026-12-02/ladder_scan.py --selftest              # offline logic check

Read-only GETs (kbot ReadOnlyClient, no key): GET /series/{s}; GET /markets (series_ticker, status=settled,
min/max_settled_ts, cursor, limit); GET /series/{s}/events/{event}/candlesticks (start_ts, end_ts, period_interval=1;
returns market_tickers + market_candlesticks, yes_bid/yes_ask with close_dollars, adjusted_end_ts when capped;
verified in docs.kalshi.com 2026-12-02). Only the live data tier is listed: events older than Kalshi's historical
cutoff are simply not found (coverage is printed). Never touches KXBTC15M. Caches in data/derived/ladder/ (resumable).
"""
from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import math
import os
import random
import sys
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "overnight_2026-12-02"))
from kalshi_scan import Cache, money  # noqa: E402  (verified candle price parsing)

UTC = dt.timezone.utc
TS = lambda y, m, d: int(dt.datetime(y, m, d, tzinfo=UTC).timestamp())  # noqa: E731
WINDOW = (TS(2026, 9, 23), TS(2026, 11, 29))     # closes Sep 23 .. Nov 28 (UTC)
SPLIT = TS(2026, 11, 1)                          # before: find (Sep-Oct); after: confirm (November)
CPS = (3600, 1800, 900, 300)                     # seconds before close
BUCKETS = [(0.01, 0.05), (0.05, 0.10), (0.10, 0.20), (0.20, 0.35), (0.35, 0.50), (0.50, 0.65), (0.65, 0.80),
           (0.80, 0.90), (0.90, 0.95), (0.95, 1.00)]
LOTS = 100
MAX_STALE = 300                                  # a quote older than 5 minutes is not used
MIN_N = 30                                       # smallest bucket reported


def fee_pc(p, mult, n=LOTS):
    """Taker fee per contract for one order of n contracts (0.07 x mult x n x p x (1-p), rounded up to the cent)."""
    return math.ceil(round(0.07 * mult * n * p * (1 - p) * 100, 6)) / 100.0 / n


def close_ts(m):
    return int(dt.datetime.fromisoformat(m["close_time"].replace("Z", "+00:00")).timestamp())


async def settled(c, cache, series, smoke):
    key = f"settled|{series}|{WINDOW[0]}|{WINDOW[1]}" + ("|smoke" if smoke else "")
    v = cache.get(key)
    if v is not None:
        return v
    out, cursor, pages = [], None, 0
    while pages < (2 if smoke else 1000):
        p = {"series_ticker": series, "status": "settled", "min_settled_ts": WINDOW[0],
             "max_settled_ts": WINDOW[1] + 86400, "limit": 1000}
        if cursor:
            p["cursor"] = cursor
        body = await c.get("/markets", params=p)
        for m in body.get("markets", []):
            out.append({k: m.get(k) for k in ("ticker", "event_ticker", "close_time", "result")})
        cursor = body.get("cursor"); pages += 1
        if not cursor:
            break
    cache.put(key, out)
    return out


async def event_candles(c, cache, series, event, close):
    key = f"ev|{event}|{close}"
    v = cache.get(key)
    if v is not None:
        return v
    start, end = close - CPS[0] - 180, close
    rows, calls = defaultdict(dict), 0
    while start < end and calls < 10:
        body = await c.get(f"/series/{series}/events/{event}/candlesticks",
                           params={"start_ts": start, "end_ts": end, "period_interval": 1})
        calls += 1
        for t, cs in zip(body.get("market_tickers") or [], body.get("market_candlesticks") or []):
            for k in cs or []:
                ts_ = k.get("end_period_ts")
                if ts_ is not None:
                    rows[t][int(ts_)] = [int(ts_), money(k.get("yes_bid")), money(k.get("yes_ask"))]
        adj = body.get("adjusted_end_ts")
        if adj is not None and start < int(adj) < end:
            start = int(adj)                         # capped: continue from where this answer stopped
        else:
            break
    out = {"calls": calls, "rows": {t: [r[s] for s in sorted(r)] for t, r in rows.items()}}
    cache.put(key, out)
    return out


def quote(rows, t):
    best = None
    for r in rows:
        if r[0] <= t:
            best = r
        else:
            break
    if not best or t - best[0] > MAX_STALE:
        return None
    b, a = best[1], best[2]
    if b is None or a is None or not (0 <= b < a <= 1):
        return None
    return b, a


def cluster(vals, groups, n=2000, seed=7):
    """Mean and day-clustered bootstrap SE (floored at the plain SE)."""
    by = defaultdict(lambda: [0.0, 0])
    for v, g in zip(vals, groups):
        by[g][0] += v; by[g][1] += 1
    sums = list(by.values()); k = len(sums); N = len(vals)
    mu = sum(vals) / N
    rng = random.Random(seed); ms = []
    for _ in range(n):
        s = c = 0
        for _ in range(k):
            x = sums[rng.randrange(k)]; s += x[0]; c += x[1]
        ms.append(s / c)
    m = sum(ms) / n
    se = (sum((x - m) ** 2 for x in ms) / (n - 1)) ** 0.5
    iid = (sum((v - mu) ** 2 for v in vals) / max(1, N - 1) / N) ** 0.5
    return mu, max(se, iid)


def analyse(obs, mult, lines, label):
    """obs: (period, cp, price, win, day, event)."""
    cells = 0
    best = []
    for per, pname in ((0, "Sep 23-Oct 31 (find)"), (1, "Nov 1-28 (confirm)")):
        lines.append(f"\n  {label} — {pname}")
        for cp in CPS:
            o = [x for x in obs if x[0] == per and x[1] == cp]
            if not o:
                continue
            lines.append(f"    {cp // 60} min before close ({len(o)} side-quotes):")
            lines.append(f"      {'bucket':>11} {'n':>6} {'hours':>5} {'price':>6} {'won':>6} {'net c':>7} {'SE':>5} {'t':>6}")
            for lo, hi in BUCKETS:
                s = [x for x in o if lo <= x[2] < hi]
                if len(s) < MIN_N:
                    continue
                net = [x[3] - x[2] - fee_pc(x[2], mult) for x in s]
                mu, se = cluster(net, [x[4] for x in s])
                t = mu / se if se > 1e-9 else float("nan")
                cells += 1
                lines.append(f"      {lo:.2f}-{hi:.2f} {len(s):6d} {len({x[5] for x in s}):5d} {sum(x[2] for x in s)/len(s):6.3f} "
                             f"{sum(x[3] for x in s)/len(s):6.3f} {100*mu:+7.2f} {100*se:5.2f} {t:+6.2f}")
                best.append((per, cp, lo, hi, mu, se, len(s)))
    # the question asked: the expensive side (selling the long shot), both periods side by side
    lines.append(f"\n  {label} — buy the side priced 0.90-1.00 (sell the long shot), net c/contract after fee [t]:")
    for cp in CPS:
        parts = []
        for per in (0, 1):
            s = [b for b in best if b[0] == per and b[1] == cp and b[2] >= 0.90]
            if s:
                n = sum(b[6] for b in s)
                mu = sum(b[4] * b[6] for b in s) / n
                se = (sum((b[5] * b[6]) ** 2 for b in s)) ** 0.5 / n
                parts.append(f"{'Sep-Oct' if per == 0 else 'Nov'} {100*mu:+.2f}c [{mu/se if se else float('nan'):+.1f}] n={n}")
        lines.append(f"    {cp // 60:>2} min: " + "   ".join(parts))
    lines.append(f"  cells: {cells} (YES and NO of one contract appear in mirrored buckets); "
                 f"|t| > 2.58 expected by chance ~{0.01 * cells:.1f}")


async def run(c, a):
    cache = Cache(os.path.join(a.data, "derived", "ladder"), "ladder" + ("_smoke" if a.smoke else ""))
    lines = [f"ladder_scan {'(SMOKE) ' if a.smoke else ''}run {dt.datetime.now(UTC).isoformat()[:19]}Z, "
             f"closes {dt.datetime.fromtimestamp(WINDOW[0], UTC).date()} -> {dt.datetime.fromtimestamp(WINDOW[1] - 1, UTC).date()}"]
    for s in [x.strip() for x in a.series.split(",") if x.strip()]:
        try:
            info = (await c.get(f"/series/{s}")).get("series", {})
        except Exception as e:  # noqa: BLE001
            lines.append(f"\n{s}: not found ({str(e)[:80]})"); continue
        mult = float(info.get("fee_multiplier") or 1)
        ms = [m for m in await settled(c, cache, s, a.smoke)
              if m.get("result") in ("yes", "no") and m.get("close_time") and WINDOW[0] <= close_ts(m) < WINDOW[1]]
        ev = defaultdict(list)
        for m in ms:
            ev[(close_ts(m), m["event_ticker"])].append(m)
        keys = sorted(ev)
        if a.hours_step > 1:
            keys = keys[:: a.hours_step]
        if a.smoke:
            keys = [keys[i] for i in sorted({int(j * (len(keys) - 1) / 5) for j in range(6)})] if keys else []
        lines.append(f"\n{s} ({info.get('title', '')}; fee multiplier {mult:g}): {len(ms)} settled markets in {len(ev)} events"
                     + (f", first close {dt.datetime.fromtimestamp(keys[0][0], UTC).isoformat()[:16]}Z,"
                        f" last {dt.datetime.fromtimestamp(keys[-1][0], UTC).isoformat()[:16]}Z; using {len(keys)}" if keys else ""))
        obs, calls, failed, got = [], 0, 0, 0
        for i, (close, event) in enumerate(keys):
            try:
                d = await event_candles(c, cache, s, event, close)
            except Exception as e:  # noqa: BLE001
                failed += 1
                if failed <= 3:
                    lines.append(f"  candles failed for {event}: {str(e)[:100]}")
                continue
            calls += d["calls"]; got += bool(d["rows"])
            res = {m["ticker"]: m["result"] for m in ev[(close, event)]}
            day = dt.datetime.fromtimestamp(close, UTC).date().isoformat()
            per = 0 if close < SPLIT else 1
            for t, rows in d["rows"].items():
                if t not in res:
                    continue
                for cp in CPS:
                    q = quote(rows, close - cp)
                    if not q:
                        continue
                    b, aa = q
                    if 0 < aa < 1:
                        obs.append((per, cp, aa, 1 if res[t] == "yes" else 0, day, event))
                    if 0 < b < 1:
                        obs.append((per, cp, round(1 - b, 6), 1 if res[t] == "no" else 0, day, event))
            if a.smoke:
                n_m = len(d["rows"]); n_c = sum(len(r) for r in d["rows"].values())
                lines.append(f"  smoke {event}: {len(ev[(close, event)])} markets settled, candles for {n_m} "
                             f"({n_c} candles, {d['calls']} call(s))")
            elif (i + 1) % 100 == 0:
                print(f"  {s}: {i + 1}/{len(keys)} events, {len(obs)} side-quotes", flush=True)
        lines.append(f"  events with candles {got}/{len(keys)}, calls {calls}, failed {failed}, side-quotes {len(obs)}")
        if obs:
            analyse(obs, mult, lines, s)
    return lines


# ---------------------------------------------------------------------------------------------- offline self-test
class FakeClient:
    """Two hourly events with 5 strikes each; the first candle answer is capped (adjusted_end_ts) to test paging."""
    def __init__(self):
        self.capped = set()
        self.ev = {}
        for e, close in (("KXBTCD-26OCT0517", TS(2026, 10, 5) + 21 * 3600), ("KXBTCD-26NOV0912", TS(2026, 11, 9) + 17 * 3600)):
            ms = []
            for j, (bid, ask, res) in enumerate([(.00, .02, "no"), (.03, .05, "no"), (.48, .50, "yes"), (.95, .97, "yes"), (.98, .99, "yes")]):
                ms.append({"ticker": f"{e}-T{j}", "event_ticker": e, "close_time": dt.datetime.fromtimestamp(close, UTC).isoformat().replace("+00:00", "Z"),
                           "result": res, "_q": (bid, ask)})
            self.ev[e] = (close, ms)

    async def get(self, path, params=None):
        if path.startswith("/series/") and path.count("/") == 2:
            return {"series": {"ticker": path.split("/")[2], "title": "fake", "fee_multiplier": 1}}
        if path == "/markets":
            return {"markets": [{k: v for k, v in m.items() if k != "_q"} for _, ms in self.ev.values() for m in ms], "cursor": ""}
        if path.endswith("/candlesticks"):
            e = path.split("/")[4]; close, ms = self.ev[e]
            s, end = params["start_ts"], params["end_ts"]
            adj = end
            if e not in self.capped:
                self.capped.add(e); adj = s + 1200          # first answer covers only 20 minutes
            out = []
            for m in ms:
                b, a = m["_q"]
                out.append([{"end_period_ts": t, "yes_bid": {"close_dollars": f"{b:.4f}"}, "yes_ask": {"close_dollars": f"{a:.4f}"}}
                            for t in range(s - s % 60 + 60, adj + 1, 60)])
            return {"market_tickers": [m["ticker"] for m in ms], "market_candlesticks": out, "adjusted_end_ts": adj}
        raise KeyError(path)

    async def aclose(self):
        pass


def selftest():
    import tempfile
    global MIN_N
    MIN_N = 1                                    # tiny fake sample: report every bucket
    a = argparse.Namespace(series="KXBTCD", smoke=False, rate=10, hours_step=1, data=tempfile.mkdtemp())
    lines = asyncio.run(run(FakeClient(), a))
    print("\n".join(lines))
    txt = "\n".join(lines)
    assert "events with candles 2/2" in txt, "paging or event grouping failed"
    assert "side-quotes 72" in txt, "expected 2 events x 4 checkpoints x 9 tradeable sides"   # the 0.00 bid gives no NO side
    # 0.95-1.00 bucket per period and checkpoint: NO at 0.97 (result no: won), YES at 0.97 (won), YES at 0.99 (won)
    row = [ln for ln in lines if ln.strip().startswith("0.95-1.00")][0].split()
    assert row[1] == "3" and abs(float(row[3]) - (0.97 + 0.97 + 0.99) / 3) < 1e-3 and float(row[4]) == 1.0, row
    exp = 100 * (1 - (0.97 + 0.97 + 0.99) / 3 - (2 * fee_pc(0.97, 1) + fee_pc(0.99, 1)) / 3)
    assert abs(float(row[5]) - exp) < 0.01, (row, exp)
    assert abs(fee_pc(0.97, 1) - 0.0021) < 1e-9 and abs(fee_pc(0.5, 1) - 0.0175) < 1e-9
    assert quote([[100, .1, .2]], 100 + MAX_STALE + 1) is None and quote([[100, .1, .2]], 160) == (.1, .2)
    print("\nSELFTEST OK")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--series", default="KXBTCD,KXBTC", help="comma-separated hourly series")
    ap.add_argument("--smoke", action="store_true", help="6 events per series with diagnostics (~2 min)")
    ap.add_argument("--rate", type=float, default=10, help="read tokens/s (10 per request); 10 leaves room for the recorder")
    ap.add_argument("--hours-step", type=int, default=1, help="use every Nth hourly event (2 = half the downloads)")
    ap.add_argument("--data", default="data")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    sys.path.insert(0, "src")
    from kbot.kalshi.rest import ReadOnlyClient

    async def go():
        c = ReadOnlyClient("prod", None, tokens_per_s=a.rate)
        try:
            lines = await run(c, a)
        finally:
            await c.aclose()
        out = os.path.join(a.data, "derived", "ladder", f"ladder_{'smoke_' if a.smoke else ''}report.txt")
        open(out, "w").write("\n".join(lines) + "\n")
        print("\n".join(lines)); print(f"\nreport: {out}")
    asyncio.run(go())


if __name__ == "__main__":
    main()
