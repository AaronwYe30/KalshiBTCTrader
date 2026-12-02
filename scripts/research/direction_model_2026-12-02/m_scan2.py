"""Where does the recorded-data result (edge >= 5c) come from? By minutes left and by day."""
import json, numpy as np, datetime
exec(open('m_scan.py').read().split("print('(A)")[0])
books = {}
for i in np.flatnonzero(te):
    top = np.load(f'mk/{tick[i]}.npz')['top']
    if len(top): books[i] = top[np.argsort(top[:,0], kind='stable')]
P = {j: dict(zip(np.flatnonzero(te & G[j]), model_p(j, np.flatnonzero(te & G[j])))) for j in range(len(taus))}
rows = []
for i, top in books.items():
    for j, tau in enumerate(taus):
        if i not in P[j]: continue
        p = P[j][i]; t0 = cl[i] - tau*1000
        q = np.searchsorted(top[:,0], t0, side='right') - 1; q2 = np.searchsorted(top[:,0], t0 + 250, side='right') - 1
        if q < 0: continue
        b, a = top[q,2]/1000, top[q,4]/1000; b2, a2 = top[q2,2]/1000, top[q2,4]/1000
        side = None
        if a >= 0 and p - a - fee(a) >= .05: side, px, pxL = 'yes', a, a2
        elif b >= 0 and (1-p) - (1-b) - fee(1-b) >= .05: side, px, pxL = 'no', 1-b, 1-b2
        if side:
            if (side == 'yes' and (a2 < 0 or pxL > px + 1e-9)) or (side == 'no' and (b2 < 0 or pxL > px + 1e-9)): break
            win = Y[i] if side == 'yes' else 1 - Y[i]
            rows.append((tau, datetime.datetime.utcfromtimestamp(cl[i]/1000).strftime('%m-%d'), pxL, win, win - pxL - fee(pxL))); break
import collections
for name, key in (('minutes left at the bet', lambda r: '15-12' if r[0] >= 720 else '11-6' if r[0] >= 360 else '5-0'), ('day (UTC)', lambda r: r[1])):
    g = collections.defaultdict(list)
    for r in rows: g[key(r)].append(r)
    print(name)
    for k in sorted(g):
        v = np.array([x[2:] for x in g[k]], float)
        print(f'  {k:<6} bets {len(v):>3}  price {v[:,0].mean():.2f}  won {v[:,1].mean():.2f}  profit/contract {100*v[:,2].mean():+6.2f}c  (SE {100*v[:,2].std(ddof=1)/np.sqrt(len(v)):.2f})')
pn = np.array([r[4] for r in rows]); srt = np.sort(pn)[::-1]
print('total bets', len(pn), ' total profit (1 contract each) $%.2f' % pn.sum(), ' without the best 5 bets $%.2f' % srt[5:].sum())
