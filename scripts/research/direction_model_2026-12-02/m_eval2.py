"""Confident early picks (1-3 minutes in, top 25% / 10% confidence): right how often, and what do they cost at the real ask?"""
import json, numpy as np
exec(open('m_train.py').read().split("out = {")[0])
M = json.load(open('m_model.json'))['models']; tick = F['tick']
for tau in (840, 780, 720):
    j = taus.index(tau); m = M[str(tau)]; k = np.flatnonzero(te & G[j])
    p = pred(np.array(m['w']), (X[j][k]-np.array(m['mu']))/np.array(m['sd']))
    rows = []
    for ii, pi in zip(k, p):
        top = np.load(f'mk/{tick[ii]}.npz')['top']
        if len(top) == 0: continue
        top = top[np.argsort(top[:,0], kind='stable')]; q = np.searchsorted(top[:,0], cl[ii]-tau*1000, side='right')-1
        if q < 0: continue
        b, a = top[q,2]/1000, top[q,4]/1000; yes = pi > .5; px = a if yes else 1-b
        if (yes and a < 0) or ((not yes) and b < 0): continue
        win = Y[ii] if yes else 1-Y[ii]; rows.append((abs(pi-.5), win, px, win - px - 0.07*px*(1-px), pi if yes else 1-pi))
    R = np.array(sorted(rows, key=lambda r: -r[0]))
    for share in (0.25, 0.10):
        s = R[:max(int(len(R)*share),1)]
        print(f'{tau}s before close ({(900-tau)//60} min in), top {int(share*100)}%: n {len(s)}  model says {s[:,4].mean():.3f}  right {s[:,1].mean():.3f}  price paid {s[:,2].mean():.3f}  profit {100*s[:,3].mean():+.2f}c/contract')
