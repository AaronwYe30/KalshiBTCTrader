"""Settlement minus target (A - K) for every KXBTC15M window available for research.
Research P: closes 2026-09-23 00:00 UTC (= Sep 22 8 pm ET) -> 2026-10-31, official values from the labels file.
Recorded: closes from 2026-11-29 on, computed from the recorded 1 Hz BRTI (rule verified 226/226 and 288/289 targets vs Kalshi).
Holdout P (closes 2026-11-01 -> 11-28) is never loaded. Read-only on the project folder."""
import json, glob, os, math, datetime, numpy as np
W = os.path.expanduser('~/work'); SRC = os.path.expanduser('~/mnt/KalshiBTCTrader/data')
UTC = datetime.timezone.utc
ms = lambda y, m, d: int(datetime.datetime(y, m, d, tzinfo=UTC).timestamp() * 1000)
H0, H1 = ms(2026, 11, 1), ms(2026, 11, 29)
a = np.load(f'{W}/brti_1hz_all.npy'); ex = []
for d in sorted(glob.glob(f'{W}/ext/2026-12-02_*')):
    x = np.loadtxt(f'{d}/brti1.csv', delimiter=',', ndmin=2)
    if x.size: ex.append(x[:, :2])
a = np.concatenate([a] + ex); a = a[np.argsort(a[:, 0], kind='stable')]; _, u = np.unique(a[:, 0], return_index=True); a = a[u]; a = a[a[:, 0] % 1000 == 0]
assert not np.any((a[:, 0] >= H0 + 7200000) & (a[:, 0] < H1 - 7200000)), 'holdout P seconds present'
np.save('brti.npy', a); TS = a[:, 0].astype(np.int64); VS = a[:, 1]; B = dict(zip(TS.tolist(), VS.tolist()))
def settle(c):
    v = [B.get(c - 60000 + 1000 * k) for k in range(60)]
    return None if any(x is None for x in v) else math.floor(sum(v) / 60 * 100 + 0.5) / 100
rows = []
for ln in open(f'{SRC}/derived/labels/KXBTC15M.jsonl'):
    r = json.loads(ln)
    if r['result'] not in ('yes', 'no') or not r.get('usable', True): continue
    if r['close_ms'] < H0:
        rows.append(dict(t=r['ticker'], cl=r['close_ms'], K=float(r['target']), A=float(r['official_value']), s='P', chain=r['target_chain']))
first = (H1 // 900000 + 1) * 900000; last = (TS[-1] // 900000) * 900000; prevA = None
for c in range(first, last + 1, 900000):
    A = settle(c)
    if A is not None and prevA is not None:
        et = datetime.datetime.fromtimestamp(c / 1000 - 5 * 3600, UTC)
        rows.append(dict(t='KXBTC15M-26' + et.strftime('%b').upper() + et.strftime('%d%H%M') + '-' + et.strftime('%M'), cl=c, K=prevA, A=A, s='E', chain='brti'))
    prevA = A
rows.sort(key=lambda r: r['cl'])
# BRTI at the open and volatility over the 15 / 60 minutes before the open
d1 = np.diff(VS); ok1 = np.diff(TS) == 1000
c1 = np.concatenate([[0], np.cumsum(np.where(ok1, d1, 0))]); c2 = np.concatenate([[0], np.cumsum(np.where(ok1, d1 * d1, 0))]); cn = np.concatenate([[0], np.cumsum(ok1)])
def sig(t, w):
    j = np.searchsorted(TS, t, side='right') - 1; i = min(np.searchsorted(TS, t - w * 1000, side='left'), j)
    n = cn[j] - cn[i]; s1 = c1[j] - c1[i]; s2 = c2[j] - c2[i]
    return (math.sqrt(max((s2 - s1 * s1 / max(n, 1)) / max(n - 1, 1), 1e-6)), int(n))
def val(t):
    k = np.searchsorted(TS, t, side='right') - 1
    return (VS[k], t - TS[k]) if k >= 0 else (np.nan, 10**12)
for r in rows:
    op = r['cl'] - 900000; S0, age = val(op); s15, n15 = sig(op, 900); s60, n60 = sig(op, 3600)
    r.update(S0=float(S0), s15=s15, s60=s60, okf=bool(age <= 5000 and n15 >= 600 and n60 >= 2400))
# Kalshi price at the open (recorded only; ticker, 5 s after open) and research-P last trades
Q = {}
for d in sorted(glob.glob(f'{W}/ext/*')):
    for ln in open(f'{d}/tick.csv'):
        p = ln.rstrip().split(',')
        Q.setdefault(p[0], []).append((int(p[1]), float(p[3]), float(p[4])))
for t in Q: Q[t].sort()
for r in rows:
    if r['s'] != 'E' or r['t'] not in Q: continue
    q = np.array(Q[r['t']]); 
    for lab, off in (('o', 5), ('m1', 60)):
        tt = r['cl'] - 900000 + off * 1000; k = np.searchsorted(q[:, 0], tt, side='right') - 1
        if k >= 0 and tt - q[k, 0] <= 30000 and q[k, 1] > 0 and q[k, 2] > 0: r[f'bid_{lab}'], r[f'ask_{lab}'] = float(q[k, 1]), float(q[k, 2])
LT = {}
PT = {r['t'] for r in rows if r['s'] == 'P'}                      # research-P tickers only
for ln in open(f'{SRC}/kalshi/checkpoint_trades/KXBTC15M.jsonl'):
    x = json.loads(ln)
    if x.get('yes_price') is not None and x['ticker'] in PT:
        LT[(x['ticker'], x['offset_s'])] = float(x['yes_price'])
for r in rows:
    if r['s'] == 'P':
        for off in (600, 300):
            if (r['t'], off) in LT: r[f'lt{off}'] = LT[(r['t'], off)]
json.dump(rows, open('amk_rows.json', 'w'))
P = [r for r in rows if r['s'] == 'P']; E = [r for r in rows if r['s'] == 'E']
f = lambda c: datetime.datetime.fromtimestamp(c / 1000, UTC).strftime('%Y-%m-%d %H:%M')
print('research P', len(P), f(P[0]['cl']), '->', f(P[-1]['cl']), '| recorded', len(E), f(E[0]['cl']), '->', f(E[-1]['cl']), 'UTC')
print('recorded with open price', sum('ask_o' in r for r in E), '| P with 600 s last trade', sum('lt600' in r for r in P))
