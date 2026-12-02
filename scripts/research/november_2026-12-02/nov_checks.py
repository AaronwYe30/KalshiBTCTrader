"""November checks (D-039: old Holdout P opened for exploratory research). Every open idea is re-checked on November
(closes 2026-11-01 -> 11-28 UTC, 2,656 windows), which was never used for any of them, next to Sep 23-Oct 31:
 (1) near-certain favourites at 10 / 5 min left (last trade + 0.2c);  (2) weekday YES rates (Saturday / Friday);
 (3) settlement minus target: same direction as last window, streaks, bounce after big moves;
 (4) first-90-second >= $50 moves: how often they held;  (5) H-005's frozen model with its rule (theta 5c) at
 600/300/120/60/30 s on last-trade prices (optimistic, as for research P). Holdout E (January) is not touched."""
import json, os, math, datetime, numpy as np
from math import erf, sqrt
SRC = os.path.expanduser('~/mnt/KalshiBTCTrader/data'); UTC = datetime.timezone.utc
ms = lambda y, m, d: int(datetime.datetime(y, m, d, tzinfo=UTC).timestamp() * 1000)
a = np.load('brti_all.npy'); TS = a[:, 0].astype(np.int64); VS = a[:, 1]; B = dict(zip(TS.tolist(), VS.tolist()))
mk = []
for ln in open(f'{SRC}/derived/labels/KXBTC15M.jsonl'):
    r = json.loads(ln)
    if r['result'] not in ('yes', 'no') or not r.get('usable', True): continue
    if ms(2026, 9, 23) <= r['close_ms'] < ms(2026, 11, 29):
        mk.append(dict(t=r['ticker'], cl=r['close_ms'], K=float(r['target']), A=float(r['official_value']), y=r['result'] == 'yes',
                       s='Nov' if r['close_ms'] >= ms(2026, 11, 1) else 'SepOct'))
assert max(m['cl'] for m in mk) < ms(2027, 1, 1)
mk.sort(key=lambda m: m['cl']); cl = np.array([m['cl'] for m in mk], np.int64); K = np.array([m['K'] for m in mk])
Y = np.array([m['y'] for m in mk], float); S = np.array([m['s'] for m in mk]); D = np.array([m['A'] - m['K'] for m in mk])
cons = np.r_[False, np.diff(cl) == 900000]; prev = np.zeros(len(mk))
for i in range(1, len(mk)):
    if cons[i]: prev[i] = 1.0 if Y[i - 1] else -1.0
LT = {}
for ln in open(f'{SRC}/kalshi/checkpoint_trades/KXBTC15M.jsonl'):
    x = json.loads(ln)
    if x.get('yes_price') is not None: LT[(x['ticker'], x['offset_s'])] = float(x['yes_price'])
out = []
def pr(*z): s = ' '.join(str(x) for x in z); print(s); out.append(s)
fee10 = lambda p: math.ceil(round(0.07 * 10 * p * (1 - p) * 100, 6)) / 100 / 10
fee = lambda p: 0.07 * p * (1 - p)
day = cl // 86400000
def boot(pnl, d, n=3000):
    u = np.unique(d); rng = np.random.default_rng(3); bs = []
    for _ in range(n):
        pick = rng.choice(u, len(u)); bs.append(np.concatenate([pnl[d == k] for k in pick]).mean())
    return np.percentile(bs, [0.5, 99.5])
pr('(1) near-certain favourites, last trade + 0.2c, one bet per window, fee for a 10-lot')
for sp in ('SepOct', 'Nov'):
    for off in (600, 300):
        for lo, hi in ((0.90, 0.94), (0.94, 0.97), (0.97, 0.99), (0.99, 1.0)):
            rows = []
            for i, m in enumerate(mk):
                if m['s'] != sp: continue
                p = LT.get((m['t'], off))
                if p is None: continue
                if lo <= p < hi: rows.append((min(p + .002, .999), Y[i], day[i]))
                elif lo <= 1 - p < hi: rows.append((min(1 - p + .002, .999), 1 - Y[i], day[i]))
            if not rows: pr(f'  {sp:<6} {off}s {lo:.2f}-{hi:.2f}: n 0'); continue
            r = np.array(rows); pnl = r[:, 1] - r[:, 0] - np.array([fee10(x) for x in r[:, 0]]); lo_, hi_ = boot(pnl, r[:, 2])
            pr(f'  {sp:<6} {off}s favourite {lo:.2f}-{hi:.2f}: n {len(r):>4}  losses {int((1-r[:,1]).sum()):>3} (price implies {np.sum(1-r[:,0]):5.1f})  P&L {100*pnl.mean():+.2f}c  99% CI {100*lo_:+.2f}..{100*hi_:+.2f}')
pr('\n(2) share settling YES by weekday (ET)')
off_et = np.where(cl < ms(2026, 11, 1) + 6 * 3600000, 4, 5) * 3600000
wd = ((cl - 900000 - off_et) // 86400000 + 3) % 7
for sp in ('SepOct', 'Nov'):
    s = []
    for k, nm in enumerate(['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']):
        sel = (S == sp) & (wd == k); z = (Y[sel].mean() - .5) / (.5 / sqrt(sel.sum()))
        s.append(f'{nm} {Y[sel].mean():.1%} (n {sel.sum()}, z {z:+.1f})')
    pr(f'  {sp:<6} ' + ' | '.join(s))
pr('\n(3) settlement minus target, November vs Sep-Oct')
for sp in ('SepOct', 'Nov'):
    m = S == sp; same = (Y == np.r_[np.nan, Y[:-1]]); c = m & cons
    pr(f'  {sp:<6} n {m.sum()}  YES {Y[m].mean():.1%}  mean |A-K| ${np.abs(D[m]).mean():.0f}  same direction as last window {same[c].mean():.1%} (n {c.sum()})')
    st = np.zeros(len(mk), int)
    for i in range(1, len(mk)):
        if not cons[i]: continue
        sgn = 1 if Y[i - 1] else -1
        st[i] = st[i - 1] + sgn if (cons[i - 1] and np.sign(st[i - 1]) == sgn) else sgn
    for k in (2, 3, 4, 5):
        sel = c & ((np.abs(st) == k) if k < 5 else (np.abs(st) >= 5)); cont = (np.sign(st) == np.where(Y == 1, 1, -1))
        pr(f'         after {k}{"+" if k == 5 else ""} in a row: continues {cont[sel].mean():.1%} (n {sel.sum()})')
pr('\n(4) first 90 s: windows with a >= $50 move, share where the move held to settlement')
for sp in ('SepOct', 'Nov'):
    h = []
    for i, m in enumerate(mk):
        if m['s'] != sp: continue
        o = m['cl'] - 900000; p0, p9 = B.get(o), B.get(o + 90000)
        if p0 is None or p9 is None or abs(p9 - p0) < 50: continue
        h.append((p9 > p0) == m['y'])
    pr(f'  {sp:<6} {len(h)} windows, held {np.mean(h):.1%}   (recordings Nov 29-Dec 2: 63.7%)')
# ---- (5) H-005 frozen model on November, last trade at the five research-P checkpoints
pr('\n(5) H-005 frozen model + rule (theta 5c, first signal, one bet per window), last-trade price at 600/300/120/60/30 s')
FZ = json.load(open(f'{SRC}/derived/h005/frozen_model_20261202.json'))
NAMES = FZ['features']
d1 = np.diff(VS); ok1 = np.diff(TS) == 1000
c1 = np.concatenate([[0], np.cumsum(np.where(ok1, d1, 0))]); c2 = np.concatenate([[0], np.cumsum(np.where(ok1, d1 * d1, 0))]); cn = np.concatenate([[0], np.cumsum(ok1)])
def val(t):
    k = np.searchsorted(TS, t, side='right') - 1; return VS[np.maximum(k, 0)], np.where(k >= 0, t - TS[np.maximum(k, 0)], 1e12)
def sig(t, w):
    j = np.searchsorted(TS, t, side='right') - 1; i = np.minimum(np.searchsorted(TS, t - w * 1000, side='left'), j)
    n = cn[j] - cn[i]; s1 = c1[j] - c1[i]; s2 = c2[j] - c2[i]
    return np.sqrt(np.maximum((s2 - s1 * s1 / np.maximum(n, 1)) / np.maximum(n - 1, 1), 1e-6)), n
def features(tau):                                   # identical to scripts/research/direction_model_2026-12-02/m_features.py
    t = cl - tau * 1000; Sx, age = val(t); s15, n15 = sig(t, 900); s60, n60 = sig(t, 3600)
    if tau > 60: z = (Sx - K + 0.005) / (s15 * np.sqrt(tau - 40))
    else:
        kk = np.arange(60); wt = cl[:, None] - 60000 + 1000 * kk[None, :]
        wv, wa = val(wt.ravel()); wv = wv.reshape(wt.shape); known = wt <= t[:, None]
        dd = np.maximum(0, (wt - t[:, None]) / 1000.0); npub = known.sum(1); mean = ((known * wv).sum(1) + (60 - npub) * Sx) / 60
        sd = s15 * np.sqrt(((~known) * dd * (2 * (60 - kk[None, :]) - 1)).sum(1)) / 60; z = (mean - K + 0.005) / np.maximum(sd, 1e-9)
    f = {'z': np.clip(z, -8, 8)}
    for h in (10, 30, 60, 300, 900, 3600):
        Sh, _ = val(t - h * 1000); f[f'r{h}'] = np.clip((Sx - Sh) / (s15 * np.sqrt(h)), -6, 6)
    So, _ = val(cl - 900000)
    f['since_open'] = np.clip((Sx - So) / (s15 * np.sqrt(max(900 - tau, 1))), -6, 6) if tau < 900 else np.zeros(len(cl))
    f['open_gap'] = np.clip((So - K) / (s15 * np.sqrt(860)), -6, 6); f['vol_ratio'] = np.log(s15 / s60); f['vol'] = np.log(s15)
    hr = ((cl - tau * 1000) // 3600000) % 24; f['hs'] = np.sin(2 * np.pi * hr / 24); f['hc'] = np.cos(2 * np.pi * hr / 24); f['prev'] = prev
    return np.stack([f[n] for n in NAMES], 1), (age <= 5000) & (n15 >= 600) & (n60 >= 2400)
PM = {}
for tau in (600, 300, 120, 60, 30):
    X, G = features(tau); m = FZ['models'][str(tau)]
    Z = (X - np.array(m['mu'])) / np.array(m['sd']); p = 1 / (1 + np.exp(-np.clip(np.column_stack([np.ones(len(Z)), Z]) @ np.array(m['w']), -30, 30)))
    p[~G] = np.nan; PM[tau] = p
for sp in ('SepOct', 'Nov'):
    for th in (0.05, 0.10):
        rows = []
        for i, mm in enumerate(mk):
            if mm['s'] != sp: continue
            for tau in (600, 300, 120, 60, 30):
                p = PM[tau][i]; q = LT.get((mm['t'], tau))
                if np.isnan(p) or q is None: continue
                if p - q - fee(q) >= th: rows.append((q, Y[i], day[i])); break
                if (1 - p) - (1 - q) - fee(1 - q) >= th: rows.append((1 - q, 1 - Y[i], day[i])); break
        r = np.array(rows); pnl = r[:, 1] - r[:, 0] - fee(r[:, 0]); lo_, hi_ = boot(pnl, r[:, 2])
        note = ' (Sep-Oct is in-sample for the frozen model; the exploration used 5-fold out-of-sample: -1.5c)' if sp == 'SepOct' else ''
        pr(f'  {sp:<6} theta {int(th*100)}c: {len(r)} bets, paid {r[:,0].mean():.2f}, won {r[:,1].mean():.2f}, P&L {100*pnl.mean():+.2f}c (SE {100*pnl.std(ddof=1)/sqrt(len(r)):.2f}; 99% CI {100*lo_:+.2f}..{100*hi_:+.2f}){note}')
open('nov_checks.txt', 'w').write('\n'.join(out) + '\n')
