"""O5. The first seconds of each window. When is the target (floor_strike) published relative to the open, what do
trades look like before and after, and who earns on trades in the first 0-5 s, 5-15 s, 15-60 s (held to settlement)?"""
import json, glob, numpy as np
from lib import *
rng = np.random.default_rng(3)
# target publication time from lifecycle metadata_updated (local receive time)
pub = {}
for f in glob.glob('ext/*/life.csv'):
    for ln in open(f):
        r = json.loads(ln)
        if r.get('event_type') == 'metadata_updated' and r.get('floor_strike') is not None and r['market_ticker'] not in pub:
            pub[r['market_ticker']] = r['recv_ms']
lag = [pub[t] - META[t]['open'] for t in META if t in pub]
print(f'target published after the open: median {np.median(lag)/1000:.2f} s, p10 {np.percentile(lag,10)/1000:.2f} s, p90 {np.percentile(lag,90)/1000:.2f} s  (n {len(lag)})')
bins = [(0, 2000), (2000, 5000), (5000, 15000), (15000, 60000)]
for lo, hi in bins:
    g, c, mk = [], [], []
    for mi, t in enumerate(sorted(META)):
        m = META[t]; tr = load(t)['trade']
        if not len(tr): continue
        s = tr[(tr[:,0] >= m['open'] + lo) & (tr[:,0] < m['open'] + hi)]
        if not len(s): continue
        y = 1.0 if m['result'] == 'yes' else 0.0
        paid = np.where(s[:,4] == 1, s[:,2], 1 - s[:,2]); win = np.where(s[:,4] == 1, y, 1 - y)
        g.append(((win - paid) * s[:,3]).sum()); c.append(s[:,3].sum()); mk.append(mi)
    g, c = np.array(g), np.array(c); n = len(g)
    bs = [g[k].sum()/c[k].sum() for k in (rng.integers(0, n, n) for _ in range(2000))]
    lo99, hi99 = np.percentile(bs, [0.5, 99.5])
    print(f'  trades {lo/1000:>4.0f}-{hi/1000:<3.0f}s after open: markets {n}  contracts {c.sum():>12,.0f}  taker gross {100*g.sum()/c.sum():+.2f}c [{100*lo99:+.2f}, {100*hi99:+.2f}]  (maker = minus that)')
