"""Does Coinbase taker flow (buy vs sell market orders, i.e. taker ratio / CVD) predict BTC 5 or 15 minutes ahead,
and does it add anything to Kalshi's price? Data: every Coinbase BTC-USD trade Dec 1 13:18 -> Dec 2 19:00 UTC
(side checked: 92% of 'buy' trades print at the ask). BTC = the 1 Hz BRTI Kalshi settles on."""
import numpy as np, json, glob, os, datetime, math
from math import sqrt, erf
a = np.load('cb_trades.npy'); T = a[:, 0]; SG = a[:, 2]; SZ = a[:, 3]
b = np.load(os.path.expanduser('~/work/nov/brti_all.npy')); BT = b[:, 0].astype(np.int64); BV = b[:, 1]
def brti(t):
    k = np.searchsorted(BT, t, side='right') - 1; return BV[k]
cs = np.concatenate([[0], np.cumsum(SG * SZ)]); cv = np.concatenate([[0], np.cumsum(SZ)])
def flow(t, w):        # net taker buying (BTC) and imbalance over the last w seconds
    i = np.searchsorted(T, t - w * 1000); j = np.searchsorted(T, t)
    net = cs[j] - cs[i]; vol = cv[j] - cv[i]; return net, np.where(vol > 0, net / np.maximum(vol, 1e-9), 0)
t0 = int(T[0] // 60000 + 16) * 60000; t1 = int(T[-1] // 60000 - 16) * 60000
ts = np.arange(t0, t1, 60000)
S = brti(ts)
d1 = np.diff(BV); sig = np.array([np.std(np.diff(BV[(BT > t - 900000) & (BT <= t)])) for t in ts])
lines = []
def pr(*z): s = ' '.join(str(x) for x in z); print(s); lines.append(s)
pr(f'samples every minute: {len(ts)} ({datetime.datetime.utcfromtimestamp(ts[0]/1000):%m-%d %H:%M} -> {datetime.datetime.utcfromtimestamp(ts[-1]/1000):%m-%d %H:%M} UTC)')
pr('\nCorrelation of each signal with BTC\'s move over the NEXT 5 / 15 minutes (scaled by volatility). 0 = no use.')
pr('(rough SE: 5 min ~0.05, 15 min ~0.09, because overlapping samples share moves)')
fut = {h: (brti(ts + h * 1000) - S) / (sig * np.sqrt(h)) for h in (300, 900)}
feats = {}
for w in (60, 300, 900):
    net, imb = flow(ts, w); feats[f'taker imbalance, last {w//60} min'] = imb; feats[f'net taker BTC (CVD change), last {w//60} min'] = net
for w in (60, 300, 900):
    feats[f'price momentum, last {w//60} min'] = (S - brti(ts - w * 1000)) / (sig * np.sqrt(w))
pr(f'  {"signal":<40} {"next 5 min":>10} {"next 15 min":>11}')
for k, v in feats.items():
    pr(f'  {k:<40} {np.corrcoef(v, fut[300])[0,1]:+10.3f} {np.corrcoef(v, fut[900])[0,1]:+11.3f}')
pr('\nSame-minute link (how much flow explains the CURRENT move): corr(imbalance last 1 min, price change last 1 min) = '
   f'{np.corrcoef(flow(ts,60)[1], (S - brti(ts-60000)))[0,1]:+.3f}')
# ---- does flow add to Kalshi's price? recorded KXBTC15M windows in the same period
Q = {}
for d in sorted(glob.glob(os.path.expanduser('~/work/ext/2026-12-0[12]_*'))):
    for ln in open(f'{d}/tick.csv'):
        p = ln.rstrip().split(','); Q.setdefault(p[0], []).append((int(p[1]), float(p[3]), float(p[4])))
R = json.load(open(os.path.expanduser('~/work/amk/amk_rows.json')))
def fit(X, y, lam=1.0):
    Xb = np.column_stack([np.ones(len(X)), X]); w = np.zeros(Xb.shape[1]); Rg = lam * np.eye(len(w)); Rg[0, 0] = 0
    for _ in range(50):
        p = 1 / (1 + np.exp(-Xb @ w)); st = np.linalg.solve((Xb * (p * (1 - p))[:, None]).T @ Xb + Rg, Xb.T @ (p - y) + Rg @ w); w -= st
        if np.abs(st).max() < 1e-10: break
    return w
ll = lambda p, y: float(-np.mean(y * np.log(np.clip(p, 1e-4, 1 - 1e-4)) + (1 - y) * np.log(np.clip(1 - p, 1e-4, 1 - 1e-4))))
pr('\nDoes taker flow add anything to Kalshi\'s own price? (recorded windows in the same period; likelihood-ratio, 99% needs > 6.63)')
for tau in (600, 300):
    rows = []
    for r in R:
        if r['s'] != 'E' or r['t'] not in Q: continue
        t = r['cl'] - tau * 1000
        if t - 900000 < T[0] or t > T[-1]: continue
        q = np.array(sorted(Q[r['t']])); k = np.searchsorted(q[:, 0], t, side='right') - 1
        if k < 0 or q[k, 1] <= 0 or q[k, 2] <= 0: continue
        mid = min(max((q[k, 1] + q[k, 2]) / 2, .01), .99)
        rows.append((math.log(mid / (1 - mid)), float(flow(np.array([t]), 60)[1][0]), float(flow(np.array([t]), 300)[1][0]), float(r['A'] >= r['K'])))
    x = np.array(rows); y = x[:, 3]
    w0 = fit(x[:, :1], y); p0 = 1 / (1 + np.exp(-(w0[0] + w0[1] * x[:, 0])))
    for j, lab in ((1, 'imbalance last 1 min'), (2, 'imbalance last 5 min')):
        X2 = x[:, [0, j]]; mu, sd = X2.mean(0), X2.std(0) + 1e-9; w2 = fit((X2 - mu) / sd, y)
        p2 = 1 / (1 + np.exp(-(np.column_stack([np.ones(len(X2)), (X2 - mu) / sd]) @ w2)))
        pr(f'  {tau//60} min left: n {len(x)} windows; adding {lab}: LR {2*len(x)*(ll(p0,y)-ll(p2,y)):.2f}, weight {w2[2]:+.2f}')
open('flow_test.txt', 'w').write('\n'.join(lines) + '\n')
