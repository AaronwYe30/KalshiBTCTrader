"""O1. Where do H-005-style bets win? Same rule as H-005 (theta = 5c, first signal, one per window).
Recordings: real ask, IOC at +250 ms (data through 2026-12-02 05:00 UTC). Research P: out-of-sample model (5 date folds),
last-trade price at 600/300/120/60/30 s. Then: does the model add anything beyond the price? (logistic blend)."""
import json, numpy as np, datetime
exec(open('m_train.py').read().split("out = {")[0])
M = json.load(open('m_model.json'))['models']; tick = F['tick']; fee = lambda q: 0.07*q*(1-q)
vi = names.index('vol')
def mp(j, idx):
    m = M[str(int(taus[j]))]; return pred(np.array(m['w']), (X[j][idx]-np.array(m['mu']))/np.array(m['sd']))
def et_hour(ms): return (datetime.datetime.utcfromtimestamp(ms/1000) - datetime.timedelta(hours=5)).hour
rows = {'REC': [], 'P': []}
for i in np.flatnonzero(te):
    top = np.load(f'mk/{tick[i]}.npz')['top']
    if not len(top): continue
    top = top[np.argsort(top[:,0], kind='stable')]
    for j, tau in enumerate(taus):
        if not G[j][i]: continue
        p = float(mp(j, [i])[0]); t0 = cl[i] - tau*1000
        q = np.searchsorted(top[:,0], t0, side='right') - 1; q2 = np.searchsorted(top[:,0], t0 + 250, side='right') - 1
        if q < 0: continue
        b, a = top[q,2]/1000, top[q,4]/1000; b2, a2 = top[q2,2]/1000, top[q2,4]/1000
        side = None
        if a >= 0 and p - a - fee(a) >= .05: side, px, pxL, ps = 'yes', a, a2, p
        elif b >= 0 and (1-p) - (1-b) - fee(1-b) >= .05: side, px, pxL, ps = 'no', 1-b, 1-b2, 1-p
        if side:
            if (side == 'yes' and (a2 < 0 or pxL > px + 1e-9)) or (side == 'no' and (b2 < 0 or pxL > px + 1e-9)): break
            win = Y[i] if side == 'yes' else 1 - Y[i]
            rows['REC'].append(dict(tau=tau, side=side, price=pxL, p=ps, edge=ps-pxL-fee(pxL), vol=X[j][i][vi], hr=et_hour(cl[i]-tau*1000), win=win, pnl=win-pxL-fee(pxL))); break
def oos(j):
    Z = X[j]; p = np.full(len(Y), np.nan); g = G[j]; Pidx = np.flatnonzero(allP & g); lam = M[str(int(taus[j]))]['lam']
    for f in np.array_split(Pidx, 5):
        trn = np.setdiff1d(Pidx, f); mu = Z[trn].mean(0); sd = Z[trn].std(0)+1e-9
        p[f] = pred(fit((Z[trn]-mu)/sd, Y[trn], lam), (Z[f]-mu)/sd)
    return p
CP = [taus.index(t) for t in (600, 300, 120, 60, 30)]; OP = {j: oos(j) for j in CP}
for i in np.flatnonzero(allP):
    for j in CP:
        p = OP[j][i]; m = MP[j][i]
        if np.isnan(p) or np.isnan(m): continue
        if p - m - fee(m) >= .05: side, px, ps, win = 'yes', m, p, Y[i]
        elif (1-p) - (1-m) - fee(1-m) >= .05: side, px, ps, win = 'no', 1-m, 1-p, 1-Y[i]
        else: continue
        rows['P'].append(dict(tau=taus[j], side=side, price=px, p=ps, edge=ps-px-fee(px), vol=X[j][i][vi], hr=et_hour(cl[i]-taus[j]*1000), win=win, pnl=win-px-fee(px))); break
volcut = np.quantile(X[taus.index(300)][allP][:, vi], [1/3, 2/3])
dims = {
 'price paid': lambda r: '<20c' if r['price'] < .2 else '20-40c' if r['price'] < .4 else '40-60c' if r['price'] < .6 else '>=60c',
 'time left': lambda r: '15-10 min' if r['tau'] >= 600 else '10-5 min' if r['tau'] >= 300 else '<5 min',
 'model edge': lambda r: '5-8c' if r['edge'] < .08 else '8-12c' if r['edge'] < .12 else '12c+',
 'volatility (15m)': lambda r: 'low' if r['vol'] < volcut[0] else 'mid' if r['vol'] < volcut[1] else 'high',
 'time of day (ET)': lambda r: '9:30-16 US' if 9 <= r['hr'] < 16 else '16-24' if r['hr'] >= 16 else '0-9',
 'side bought': lambda r: r['side'].upper(),
}
for name, f in dims.items():
    print(f'\n== {name}')
    keys = sorted(set(f(r) for k in rows for r in rows[k]))
    for k in keys:
        line = f'  {k:<12}'
        for ds in ('REC', 'P'):
            v = np.array([r['pnl'] for r in rows[ds] if f(r) == k])
            line += f' | {ds:<3} n {len(v):>4} ' + (f'{100*v.mean():+6.2f}c (SE {100*v.std(ddof=1)/np.sqrt(len(v)):4.1f})' if len(v) > 1 else ' ' * 18)
        print(line)
for ds in ('REC', 'P'):
    v = np.array([r['pnl'] for r in rows[ds]]); print(f'ALL {ds}: n {len(v)}  {100*v.mean():+.2f}c (SE {100*v.std(ddof=1)/np.sqrt(len(v)):.2f})  won {np.mean([r["win"] for r in rows[ds]]):.3f} model {np.mean([r["p"] for r in rows[ds]]):.3f} price {np.mean([r["price"] for r in rows[ds]]):.3f}')
# Blend: outcome ~ logit(market) + logit(model), research P checkpoints, day-block bootstrap of the model coefficient
print('\n== Does the model add information beyond the price? logit P(YES) = a + b*logit(price) + c*logit(model)  (research P, out-of-sample model)')
lg = lambda x: np.log(np.clip(x, .001, .999)/(1-np.clip(x, .001, .999)))
day = (cl // 86400000)
rng = np.random.default_rng(5)
for j in CP:
    k = allP & ~np.isnan(OP[j]) & ~np.isnan(MP[j]); Xb = np.column_stack([lg(MP[j][k]), lg(OP[j][k])]); y = Y[k]; d = day[k]
    w = fit(Xb, y, 1e-6); ud = np.unique(d); bs = []
    for _ in range(400):
        pick = rng.choice(ud, len(ud)); idx = np.concatenate([np.flatnonzero(d == x) for x in pick]); bs.append(fit(Xb[idx], y[idx], 1e-6)[2])
    lo, hi = np.percentile(bs, [0.5, 99.5])
    print(f'  {taus[j]:>3}s  n {k.sum()}  b(price) {w[1]:+.3f}  c(model) {w[2]:+.3f}  99% CI for c [{lo:+.3f}, {hi:+.3f}]')
json.dump({k: [{kk: (float(vv) if not isinstance(vv, str) else vv) for kk, vv in r.items()} for r in v] for k, v in rows.items()}, open('overnight/o1_bets.json', 'w'))
