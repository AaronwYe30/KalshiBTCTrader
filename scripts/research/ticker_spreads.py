"""Exploratory (2026-12-01): bid-ask spread and top-of-book size by time-to-close and price, from recorded ticker files.
Run from data/raw:  python3 ../../scripts/research/ticker_spreads.py .   (needs the zstd command)"""
import json, sys, glob, subprocess, collections, datetime, statistics
root = sys.argv[1]
close = {}
for mf in glob.glob(root + "/meta/*.jsonl"):
    for ln in open(mf):
        if '"market_snapshot"' not in ln: continue
        m = json.loads(ln).get("market") or {}
        t, c = m.get("ticker"), m.get("close_time")
        if t and c:
            close[t] = int(datetime.datetime.fromisoformat(c.replace("Z", "+00:00")).timestamp() * 1000)
TTC = [(600, 900), (300, 600), (120, 300), (60, 120), (30, 60), (0, 30)]
PB = [(0, .02), (.02, .10), (.10, .30), (.30, .70), (.70, .90), (.90, .98), (.98, 1.01)]
spread = collections.defaultdict(list); bsz = collections.defaultdict(list)
finalvol = {}
files = sorted(glob.glob(root + "/2026-1*/*/ticker__*.zst"))
for f in files:
    p = subprocess.Popen(["zstd", "-dc", f], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    for ln in p.stdout:
        try:
            r = json.loads(ln); msg = json.loads(r["raw"]).get("msg") or {}
        except Exception:
            continue
        t = msg.get("market_ticker"); c = close.get(t)
        if not c: continue
        try:
            b = float(msg["yes_bid_dollars"]); a = float(msg["yes_ask_dollars"])
        except Exception:
            continue
        if b <= 0 or a >= 1 or a <= b:  # empty side or bad
            continue
        ttc = (c - int(msg["ts_ms"])) / 1000
        if ttc < 0: continue
        mid = (a + b) / 2
        tb = next((x for x in TTC if x[0] <= ttc < x[1]), None)
        pb = next((x for x in PB if x[0] <= mid < x[1]), None)
        if tb and pb:
            spread[(tb, pb)].append(round((a - b) * 100, 2))
            bsz[(tb, pb)].append(min(float(msg.get("yes_bid_size_fp") or 0), float(msg.get("yes_ask_size_fp") or 0)))
        finalvol[t] = float(msg.get("volume_fp") or 0)
    p.wait()
print("ticker files:", len(files), "markets with close times:", len(close))
print("spread in cents (ask - bid), sampled ~1/s; both sides non-empty only")
print("ttc_s      mid        n     median  p75   p90   %at_min_tick  median_min_side_size")
for tb in TTC:
    for pb in PB:
        s = spread.get((tb, pb))
        if not s or len(s) < 100: continue
        s.sort(); n = len(s)
        tick = 0.1 if (pb[1] <= .10 or pb[0] >= .90) else 1.0
        atmin = sum(1 for x in s if x <= tick + 1e-9) / n
        sz = sorted(bsz[(tb, pb)])
        print(f"{tb[0]:>4}-{tb[1]:<4} {pb[0]:.2f}-{pb[1]:.2f} {n:>7} {s[n//2]:>6} {s[int(n*.75)]:>5} {s[int(n*.9)]:>5} {atmin:>10.0%} {sz[len(sz)//2]:>14.0f}")
v = sorted(finalvol.values())
if v:
    print(f"\ncontracts traded per market (last seen): n={len(v)} median {v[len(v)//2]:,.0f}  p25 {v[len(v)//4]:,.0f}  p75 {v[3*len(v)//4]:,.0f}")
