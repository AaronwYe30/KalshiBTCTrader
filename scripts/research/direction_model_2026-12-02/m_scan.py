"""Owner's strategy: scan through each window; bet only when the trained model's chance for a side beats that side's
price by at least THRESH (after fee); at most one bet per window (the first signal). 
(A) Recorded markets Nov 29-Dec 2: real ask from the order book, filled at the book 250 ms later (IOC, not worse).
(B) Research P Sep 23-Oct 31 (out-of-sample model via 5 date folds): last trade price at 600/300/120/60/30 s
    (no spread, so this is OPTIMISTIC)."""
import json, numpy as np
exec(open('m_train.py').read().split("out = {")[0])
M = json.load(open('m_model.json'))['models']; tick = F['tick']
fee = lambda q: 0.07*q*(1-q)
def model_p(j, idx):
    m = M[str(int(taus[j]))]; return pred(np.array(m['w']), (X[j][idx]-np.array(m['mu']))/np.array(m['sd']))
def report(label, rows):
    if not rows: print(f'  {label:<34} bets   0'); return
    r = np.array(rows); n = len(r); pnl = r[:,2]
    print(f'  {label:<34} bets {n:>4}  model said {r[:,3].mean():.2f}  price paid {r[:,0].mean():.2f}  won {r[:,1].mean():.2f}  profit/contract {100*pnl.mean():+6.2f}c (SE {100*pnl.std(ddof=1)/np.sqrt(n) if n>1 else 0:.2f})  longshots(<30c) {int((r[:,0]<.3).sum())} won {r[r[:,0]<.3,1].mean() if (r[:,0]<.3).any() else float("nan"):.2f}')
print('(A) recorded markets, real order book, scanning at', [int(t) for t in taus], 's before close')
books = {}
for i in np.flatnonzero(te):
    top = np.load(f'mk/{tick[i]}.npz')['top']
    if len(top): books[i] = top[np.argsort(top[:,0], kind='stable')]
P = {j: dict(zip(np.flatnonzero(te & G[j]), model_p(j, np.flatnonzero(te & G[j])))) for j in range(len(taus))}
for th in (0.05, 0.10, 0.15, 0.20):
    rows = []
    for i, top in books.items():
        for j, tau in enumerate(taus):
            if i not in P[j]: continue
            p = P[j][i]; t0 = cl[i] - tau*1000
            q = np.searchsorted(top[:,0], t0, side='right') - 1; q2 = np.searchsorted(top[:,0], t0 + 250, side='right') - 1
            if q < 0: continue
            b, a = top[q,2]/1000, top[q,4]/1000; b2, a2 = top[q2,2]/1000, top[q2,4]/1000
            cand = []
            if a >= 0 and p - a - fee(a) >= th: cand.append(('yes', a, a2, p))
            if b >= 0 and (1-p) - (1-b) - fee(1-b) >= th: cand.append(('no', 1-b, 1-b2, 1-p))
            if cand:
                side, px, pxL, ps = cand[0]
                if (side == 'yes' and (a2 < 0 or pxL > px + 1e-9)) or (side == 'no' and (b2 < 0 or pxL > px + 1e-9)): break  # price moved away: no fill, window skipped
                win = Y[i] if side == 'yes' else 1 - Y[i]
                rows.append((pxL, win, win - pxL - fee(pxL), ps)); break
    report(f'edge >= {int(th*100)}c', rows)
print('\n(B) research P Sep 23-Oct 31, out-of-sample model, last-trade price at 600/300/120/60/30 s (optimistic)')
def oos(j):
    Z = X[j]; p = np.full(len(Y), np.nan); g = G[j]; Pidx = np.flatnonzero(allP & g)
    lam = M[str(int(taus[j]))]['lam']
    for f in np.array_split(Pidx, 5):
        trn = np.setdiff1d(Pidx, f); mu = Z[trn].mean(0); sd = Z[trn].std(0)+1e-9
        p[f] = pred(fit((Z[trn]-mu)/sd, Y[trn], lam), (Z[f]-mu)/sd)
    return p
CP = [taus.index(t) for t in (600, 300, 120, 60, 30)]; OP = {j: oos(j) for j in CP}
for th in (0.05, 0.10, 0.15, 0.20):
    rows = []
    for i in np.flatnonzero(allP):
        for j in CP:
            p = OP[j][i]; m = MP[j][i]
            if np.isnan(p) or np.isnan(m): continue
            if p - m - fee(m) >= th: px, win, ps = m, Y[i], p
            elif (1-p) - (1-m) - fee(1-m) >= th: px, win, ps = 1-m, 1-Y[i], 1-p
            else: continue
            rows.append((px, win, win - px - fee(px), ps)); break
    report(f'edge >= {int(th*100)}c', rows)
