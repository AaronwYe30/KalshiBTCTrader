"""H (check of D by a different method). Event study: BRTI ticks that move Model 0 fair value by >= 3c (tau 120-900 s).
How much of the Kalshi mid's move had already happened when we received the BRTI tick?"""
from lib import *
D = np.load('decisions.npz'); mlist = list(D['mlist'])
def step(tq, ts, vs):
    k = np.searchsorted(ts, tq, side='right') - 1; return np.where(k >= 0, vs[np.maximum(k,0)], np.nan)
OFF = [-2000, -1000, -500, -300, -200, -100, 0, 100, 200, 300, 500, 1000, 2000, 5000]
acc = []; dps = []
for mi, t in enumerate(mlist):
    s = D['mi'] == mi; r = D['r'][s]; p = D['p'][s]; tau = D['tau'][s]
    dp = np.diff(p); ev = np.flatnonzero((np.abs(dp) >= 0.03) & (tau[1:] > 120)) + 1
    if len(ev) == 0: continue
    top = load(t)['top']; o = np.argsort(top[:,1], kind='stable'); top = top[o]
    ok = (top[:,2] >= 0) & (top[:,4] >= 0); tr = top[ok,1]; mid = (top[ok,2] + top[ok,4]) / 2000.0
    M = np.stack([step(r[ev] + x, tr, mid) for x in OFF], 1)
    sg = np.sign(dp[ev-1])[:,None]
    acc.append(sg * (M - M[:, [0]])); dps.append(np.abs(dp[ev-1]))
A = np.concatenate(acc); A = A[~np.isnan(A).any(1)]
tot = A[:, OFF.index(5000)]
print('events', len(A), ' median fair-value jump', round(float(np.median(np.concatenate(dps)))*100, 2), 'c')
print('Kalshi mid move in the direction of the jump, measured from 2 s before we received the BRTI tick (cents, mean):')
for j, x in enumerate(OFF):
    print(f'  {x/1000:+5.1f}s  {100*A[:,j].mean():+.2f}c   share of the 5 s move {A[:,j].mean()/tot.mean():5.0%}')
