"""C1. Model 0 vs Kalshi book mid, log loss by time to close (all received BRTI ticks; market-cluster bootstrap)."""
import numpy as np
D = np.load('decisions.npz'); rng = np.random.default_rng(3)
mi = D['mi'].astype(int); tau = D['tau']; p = D['p']; y = D['y']
b, a = D['bid0'], D['ask0']; ok = (b >= 0) & (a <= 1) & (a > b)
mid = np.clip((b + a)/2, 1e-4, 1-1e-4); pc = np.clip(p, 1e-4, 1-1e-4)
ll = lambda q, yy=None: -((y if yy is None else yy)*np.log(q) + (1-(y if yy is None else yy))*np.log(1-q))
dif = ll(mid) - ll(pc)   # + = model better
nM = mi.max()+1
for lo, hi in [(600,900),(300,600),(120,300),(60,120),(30,60),(10,30),(0,10)]:
    s = ok & (tau >= lo) & (tau < hi)
    sm = np.bincount(mi[s], weights=dif[s], minlength=nM); cn = np.bincount(mi[s], minlength=nM)
    bs = [sm[i].sum()/cn[i].sum() for i in (rng.integers(0,nM,nM) for _ in range(2000))]
    lo_, hi_ = np.percentile(bs, [0.5, 99.5])
    print(f"tau {lo:>3}-{hi:<3}s  n {s.sum():>7}  LL mid {ll(mid[s],y[s]).mean():.4f}  LL model {ll(pc[s],y[s]).mean():.4f}  diff {sm.sum()/cn.sum():+.4f} [{lo_:+.4f},{hi_:+.4f}]")
