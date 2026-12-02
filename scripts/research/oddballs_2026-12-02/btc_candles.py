"""Odd-balls follow-up (2026-12-02, exploratory, research period only). Downloads Kalshi's 1-minute YES bid/ask candles
for every KXBTC15M window that closed Sep 23 - Nov 28 2026 (research P + November, opened by D-039; 6,352 windows)
and tests, with real quotes, separately for Sep-Oct and November:
  (1) favourites priced >= 90c with 5-10 minutes left ("selling lottery tickets"), per market, after fee;
  (2) the same at exactly 10 and 5 minutes left;
  (3) buying YES at the first-minute ask, by weekday (the Saturday / Friday lean);
Recordings (Nov 29 on) are not needed here; anything from 2027 is refused. Read-only public GETs (no key):
  GET /series/{s}/markets/{t}/candlesticks, falling back to GET /historical/markets/{t}/candlesticks
  (start_ts, end_ts, period_interval=1; verified in docs.kalshi.com 2026-12-02). Cached, so reruns resume.

  .venv/bin/python scripts/research/oddballs_2026-12-02/btc_candles.py --smoke      # ~1 minute check
  .venv/bin/python scripts/research/oddballs_2026-12-02/btc_candles.py              # full: ~35-40 min at --rate 30
"""
from __future__ import annotations
import argparse, asyncio, datetime as dt, json, math, os, sys
import numpy as np
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "overnight_2026-12-02"))
from kalshi_scan import Cache, candles, quote_at          # noqa: E402  (verified candle fetch with historical fallback)
UTC = dt.timezone.utc
P_START, P_END = 1790121600, 1795910400                   # closes 2026-09-23 00:00 UTC .. 2026-11-29 00:00 UTC (D-039)
BINS = [(0.90, 0.94), (0.94, 0.97), (0.97, 0.99), (0.99, 1.0)]
fee10 = lambda p: math.ceil(round(0.07 * 10 * p * (1 - p) * 100, 6)) / 100 / 10      # taker fee per contract, 10-lot

def windows(data):
    out = []
    for ln in open(os.path.join(data, "derived", "labels", "KXBTC15M.jsonl")):
        r = json.loads(ln)
        c = r["close_ms"] // 1000
        if r["result"] not in ("yes", "no") or not r.get("usable", True) or not (P_START <= c < P_END):
            continue
        out.append(dict(t=r["ticker"], open=r["open_ms"] // 1000, close=c, y=r["result"] == "yes"))
    assert all(P_START <= w["close"] < P_END for w in out) and P_END <= 1798761600, "outside Sep 23 - Nov 28"
    return out

def summ(lab, rows, lines):
    if not rows:
        lines.append(f"  {lab:<44} n    0"); return
    r = np.array(rows, dtype=float); px, win, day = r[:, 0], r[:, 1], r[:, 2]
    pnl = win - px - np.array([fee10(p) for p in px])
    days = np.unique(day); rng = np.random.default_rng(1); bs = []
    for _ in range(4000):
        pick = rng.choice(days, len(days)); bs.append(np.concatenate([pnl[day == d] for d in pick]).mean())
    lo, hi = np.percentile(bs, [0.5, 99.5])
    lines.append(f"  {lab:<44} n {len(r):>4}  paid {px.mean():.3f}  won {win.mean():.3f}  P&L/contract {100*pnl.mean():+.2f}c "
                 f"(SE {100*pnl.std(ddof=1)/math.sqrt(len(r)) if len(r) > 1 else 0:.2f}; 99% day CI {100*lo:+.2f}..{100*hi:+.2f})")

def fav_entry(rows, w, t_from, t_to, lo, hi):
    """First minute-candle end in (t_from, t_to] where the favourite's ask is in [lo, hi) and the spread is <= 2c."""
    for r in rows:
        if r[0] is None or not (t_from < r[0] <= t_to):
            continue
        q = quote_at(rows, r[0])
        if not q or q[1] - q[0] > 0.02:
            continue
        b, a = q
        if lo <= a < hi: return (a, w["y"])
        if lo <= 1 - b < hi: return (1 - b, not w["y"])
    return None

def analyze(ws, rowsets, lines):
    day = lambda w: w["close"] // 86400
    lines.append(f"\nwindows with candles: {sum(1 for w in ws if rowsets.get(w['t']))} of {len(ws)}")
    lines.append("\n(1) favourite (>= 90c), first entry with 5-10 min left, real ask, one bet per market")
    for lo, hi in BINS:
        rows = []
        for w in ws:
            e = fav_entry(rowsets.get(w["t"]) or [], w, w["close"] - 600, w["close"] - 300, lo, hi)
            if e: rows.append((e[0], e[1], day(w)))
        summ(f"favourite {lo:.2f}-{hi:.2f}", rows, lines)
    lines.append("\n(2) favourite at exactly 10 / 5 min left (quote from the candle ending then)")
    for left in (600, 300):
        for lo, hi in BINS:
            rows = []
            for w in ws:
                e = fav_entry(rowsets.get(w["t"]) or [], w, w["close"] - left - 1, w["close"] - left, lo, hi)
                if e: rows.append((e[0], e[1], day(w)))
            summ(f"{left//60} min left, favourite {lo:.2f}-{hi:.2f}", rows, lines)
    lines.append("\n(3) buy YES at the ask after the first minute, by weekday (ET)")
    names = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]; allrows = []
    for k, nm in enumerate(names):
        rows = []
        for w in ws:
            q = quote_at(rowsets.get(w["t"]) or [], w["open"] + 60)
            if not q or q[1] - q[0] > 0.02: continue
            wd = dt.datetime.fromtimestamp(w["open"] - (4 if w["open"] < 1793512800 else 5) * 3600, UTC).weekday()   # EDT, then EST from Nov 1
            if wd == k: rows.append((q[1], w["y"], day(w)))
        allrows += rows; summ(f"{nm} YES at the 1-minute ask", rows, lines)
    summ("all days YES at the 1-minute ask", allrows, lines)

async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--smoke", action="store_true"); ap.add_argument("--rate", type=float, default=30)
    ap.add_argument("--data", default="data")
    a = ap.parse_args()
    ws = windows(a.data)
    if a.smoke: ws = ws[:: max(1, len(ws) // 5)][:5]
    sys.path.insert(0, "src")
    from kbot.kalshi.rest import ReadOnlyClient
    c = ReadOnlyClient("prod", None, tokens_per_s=a.rate)
    cache = Cache(os.path.join(a.data, "derived", "candles"), "btc15m_sep_nov" + ("_smoke" if a.smoke else ""))
    rowsets = {}
    try:
        for i, w in enumerate(ws):
            rowsets[w["t"]] = await candles(c, cache, "KXBTC15M", w["t"], w["open"], w["close"], 1)
            if i % 200 == 0: print(f"  {i}/{len(ws)} {w['t']} candles {len(rowsets[w['t']])}", flush=True)
    finally:
        await c.aclose()
    lines = [f"btc_candles {'(SMOKE) ' if a.smoke else ''}run {dt.datetime.now(UTC).isoformat()[:19]}Z"]
    if a.smoke:
        for w in ws: lines.append(f"  {w['t']}: {len(rowsets[w['t']])} candles; first {rowsets[w['t']][:1]}")
    else:
        for lab, part in (("SEP 23 - OCT 31", [w for w in ws if w["close"] < 1793491200]), ("NOVEMBER 1 - 28", [w for w in ws if w["close"] >= 1793491200])):
            lines.append(f"\n===== {lab} ====="); analyze(part, rowsets, lines)
    out = os.path.join(a.data, "derived", "candles", f"oddballs_report{'_smoke' if a.smoke else ''}.txt")
    open(out, "w").write("\n".join(lines) + "\n"); print("\n".join(lines)); print(f"\nreport: {out}")

if __name__ == "__main__":
    asyncio.run(main())
