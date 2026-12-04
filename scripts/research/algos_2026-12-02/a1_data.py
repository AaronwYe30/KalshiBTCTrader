"""Step 1: dataset. Windows closing Sep 23 - Nov 28 (labels reproduce Kalshi exactly), real Kalshi YES bid/ask from 1-minute
candles at 10/5/2 min left, BRTI (1 Hz) price just before each decision, Model 0 volatility, and the 1-minute BRTI return series."""
import json, numpy as np, pandas as pd
from common import W, REPO, CPS
P0, P1 = 1790121600, 1795910400          # closes 2026-09-23 .. 2026-11-29 UTC (research P + November, D-039)
a = np.load(f'{W}/../nov/brti_all.npy'); t = (a[:, 0] // 1000).astype(np.int64); v = a[:, 1]
t0 = int(t.min()); arr = np.full(int(t.max()) - t0 + 1, np.nan); arr[t - t0] = v
miss = np.isnan(arr).sum(); arr = pd.Series(arr).ffill().to_numpy()
L = np.log(arr); R = np.diff(L)                         # R[i] = L[i+1] - L[i]
cand = {}
for ln in open(f'{REPO}/data/derived/candles/btc15m_sep_nov.jsonl'):
    r = json.loads(ln); cand[r['k'].split('|')[1]] = r['v']
rows = []
for ln in open(f'{REPO}/data/derived/labels/KXBTC15M.jsonl'):
    r = json.loads(ln); T = r['close_ms'] // 1000
    if r['result'] not in ('yes', 'no') or not r.get('usable', True) or not (P0 <= T < P1): continue
    q = {}
    for cp in CPS:
        td = T - cp; best = None
        for c in cand.get(r['ticker'], []):
            if c[0] is not None and td - 120 <= c[0] <= td: best = c
        b, k = (best[1], best[2]) if best else (None, None)
        ok = b is not None and k is not None and 0 <= b < k <= 1 and k - b <= 0.05
        i = td - 1 - t0                                   # BRTI strictly before the decision time
        sig = R[i - 900:i].std()                          # Model 0: per-second log-return sd over the last 15 min
        q[cp] = (b if ok else np.nan, k if ok else np.nan, arr[i], sig)
    rows.append([T, float(r['target']), float(r['official_value']), r['result'] == 'yes'] +
                [x for cp in CPS for x in q[cp]])
D = np.array(rows, dtype=float)
# minute closes on epoch minute boundaries: price at the last second of each minute
mb0 = (t0 // 60 + 2) * 60; mb = np.arange(mb0, t0 + len(arr) - 1, 60)
mc = arr[mb - 1 - t0]; mr = np.diff(np.log(mc))         # mr[j] = return over the minute ending at mb[j+1]
np.savez(f'{W}/data.npz', D=D, mb=mb[1:], mr=mr, t0=t0)
print('windows', len(D), '| BRTI seconds missing (filled forward):', int(miss), '| minutes', len(mr))
for j, cp in enumerate(CPS):
    bid = D[:, 4 + 4 * j]; print(f'  quotes at {cp}s: {np.isfinite(bid).sum()} usable')
print('label check: A>=K matches result in', int(((D[:, 2] >= D[:, 1]) == (D[:, 3] == 1)).sum()), 'of', len(D))
