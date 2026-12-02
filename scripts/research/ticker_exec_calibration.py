"""Exploratory (2026-12-01): taker P&L per contract buying YES at the ask / NO at 1-bid at each checkpoint, by price, on recorded December markets (research period E).
Run from data/raw:  python3 ../../scripts/research/ticker_exec_calibration.py .   (needs the zstd command)"""
import json, sys, glob, subprocess, collections, datetime, bisect, math
root = sys.argv[1]
close, result = {}, {}
for mf in glob.glob(root + "/meta/*.jsonl"):
    for ln in open(mf):
        if '"market_snapshot"' not in ln: continue
        m = json.loads(ln).get("market") or {}
        t, c = m.get("ticker"), m.get("close_time")
        if t and c:
            close[t] = int(datetime.datetime.fromisoformat(c.replace("Z", "+00:00")).timestamp() * 1000)
        if t and m.get("result") in ("yes", "no"):
            result[t] = 1 if m["result"] == "yes" else 0
OFFS = (600, 300, 120, 60, 30)
series = collections.defaultdict(list)   # ticker -> [(ts_ms, bid, ask)]
for f in sorted(glob.glob(root + "/2026-1*/*/ticker__*.zst")):
    p = subprocess.Popen(["zstd", "-dc", f], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    for ln in p.stdout:
        try:
            msg = json.loads(json.loads(ln)["raw"]).get("msg") or {}
            t = msg["market_ticker"]
            if t in result:
                series[t].append((int(msg["ts_ms"]), float(msg["yes_bid_dollars"]), float(msg["yes_ask_dollars"])))
        except Exception:
            pass
    p.wait()
def fee(p): return 0.07 * p * (1 - p)
PB = [(0, .02), (.02, .10), (.10, .30), (.30, .50), (.50, .70), (.70, .90), (.90, .95), (.95, .98), (.98, 1.01)]
acc = collections.defaultdict(lambda: {"n": 0, "yes_pnl": 0.0, "no_pnl": 0.0, "win": 0, "ask": 0.0})
days = set()
for t, s in series.items():
    s.sort(); ts = [x[0] for x in s]; c = close[t]; y = result[t]
    days.add(datetime.datetime.utcfromtimestamp(c / 1000).date())
    for off in OFFS:
        i = bisect.bisect_left(ts, c - off * 1000) - 1
        if i < 0 or (c - off * 1000) - ts[i] > 5000: continue   # need a quote within 5 s before the checkpoint
        _, b, a = s[i]
        if b <= 0 or a >= 1: continue
        mid = (a + b) / 2
        pb = next((x for x in PB if x[0] <= mid < x[1]), None)
        if not pb: continue
        d = acc[(off, pb)]
        d["n"] += 1; d["win"] += y; d["ask"] += a
        d["yes_pnl"] += y - a - fee(a)                      # buy YES at the ask, taker
        d["no_pnl"] += (1 - y) - (1 - b) - fee(1 - b)       # buy NO at 1 - yes_bid, taker
print(f"markets settled with quotes: {len(series)}  days: {sorted(days)[0]}..{sorted(days)[-1]}")
print("off  mid bucket     n   win%   avgask  buyYES ¢/contract  buyNO ¢/contract   (taker, after spread and fee)")
for off in OFFS:
    for pb in PB:
        d = acc.get((off, pb))
        if not d or d["n"] < 15: continue
        n = d["n"]; w = d["win"] / n
        se = math.sqrt(max(w * (1 - w), 1e-9) / n) * 100
        print(f"{off:>4} {pb[0]:.2f}-{pb[1]:.2f} {n:>5} {w*100:6.1f} {d['ask']/n:8.3f} {d['yes_pnl']/n*100:+10.2f} {d['no_pnl']/n*100:+16.2f}    (±{2*se:.1f}¢ ≈ 2 s.e.)")
