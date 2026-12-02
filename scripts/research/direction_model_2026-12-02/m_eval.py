"""(1) Can the model reach 75% at the START by only guessing when confident? Accuracy vs share of windows guessed,
out-of-sample (5 date-blocked folds over research P, plus the Nov 29-Dec 2 test).
(2) Does a 75%-accurate guess make money? Buy the model's pick at the real ask (recorded books) at each time, hold, pay fee."""
import json, numpy as np
exec(open('m_train.py').read().split("out = {")[0])     # reuse data + fit/pred helpers
def oos(j):
    Z = X[j]; p = np.full(len(Y), np.nan); g = G[j]
    Pidx = np.flatnonzero(allP & g); folds = np.array_split(Pidx, 5)
    lam = json.load(open('m_model.json'))['models'][str(int(taus[j]))]['lam']
    for f in folds:
        trn = np.setdiff1d(Pidx, f); mu = Z[trn].mean(0); sd = Z[trn].std(0)+1e-9
        w = fit((Z[trn]-mu)/sd, Y[trn], lam); p[f] = pred(w, (Z[f]-mu)/sd)
    mu = Z[Pidx].mean(0); sd = Z[Pidx].std(0)+1e-9; w = fit((Z[Pidx]-mu)/sd, Y[Pidx], lam)
    k = te & g; p[k] = pred(w, (Z[k]-mu)/sd)
    return p
print('(1) accuracy when guessing only the most confident windows (out-of-sample, research P folds + test, n~3,970)')
for tau in (900, 840, 780, 720, 600):
    j = taus.index(tau); p = oos(j); k = ~np.isnan(p); c = np.abs(p[k]-.5); y = Y[k]; pk = p[k]
    o = np.argsort(-c); line = []
    for share in (1.0, 0.5, 0.25, 0.10, 0.05):
        s = o[:max(int(len(o)*share), 1)]; line.append(f'{int(share*100):>3}%: {acc(pk[s], y[s]):.3f}')
    print(f'  {tau:>4}s before close ({(900-tau)//60:>2} min in)  ', '  '.join(line))
print('\n(2) buy the model\'s pick at the real ask on the recorded books (Nov 29-Dec 2), hold to settlement, taker fee paid')
M = json.load(open('m_model.json'))['models']; tick = F['tick']
for tau in (900, 720, 600, 480, 420, 360, 300, 180, 120, 60):
    j = taus.index(tau); m = M[str(tau)]; k = np.flatnonzero(te & G[j])
    p = pred(np.array(m['w']), (X[j][k]-np.array(m['mu']))/np.array(m['sd']))
    pnl = []; right = []; paid = []
    for ii, pi in zip(k, p):
        top = np.load(f'mk/{tick[ii]}.npz')['top']
        if len(top) == 0: continue
        top = top[np.argsort(top[:,0], kind='stable')]; q = np.searchsorted(top[:,0], cl[ii]-tau*1000, side='right')-1
        if q < 0: continue
        b, a = top[q,2]/1000, top[q,4]/1000
        yes = pi > .5; px = a if yes else 1-b
        if px <= 0 or px >= 1 or (yes and a < 0) or ((not yes) and b < 0): continue
        win = Y[ii] if yes else 1-Y[ii]; right.append(win); paid.append(px); pnl.append(win - px - 0.07*px*(1-px))
    pnl = np.array(pnl)
    print(f'  {tau:>4}s before close: trades {len(pnl):>3}  guessed right {np.mean(right):.1%}  avg price paid {np.mean(paid):.3f}', end='')
    print(f'  avg profit per $1 contract {100*pnl.mean():+.2f}c  (SE {100*pnl.std(ddof=1)/np.sqrt(len(pnl)):.2f}c)')
