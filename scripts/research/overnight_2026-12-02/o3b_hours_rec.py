"""O3b. Check O3's 16-20 ET underdog pattern on the recordings with real asks (+250 ms IOC), and the other time blocks."""
import numpy as np, datetime
exec(open('m_train.py').read().split("out = {")[0])
tick = F['tick']; fee = lambda q: 0.07*q*(1-q)
def et(ms): return datetime.datetime.utcfromtimestamp(ms/1000) - datetime.timedelta(hours=5)
for cp in (600, 300, 120):
    res = {}
    for i in np.flatnonzero(te):
        top = np.load(f'mk/{tick[i]}.npz')['top']
        if not len(top): continue
        top = top[np.argsort(top[:,0], kind='stable')]; t0 = cl[i] - cp*1000
        q = np.searchsorted(top[:,0], t0, side='right') - 1; q2 = np.searchsorted(top[:,0], t0 + 250, side='right') - 1
        if q < 0: continue
        b, a = top[q,2]/1000, top[q,4]/1000; b2, a2 = top[q2,2]/1000, top[q2,4]/1000
        # underdog side = the cheaper side's ask in 5-45c
        cand = []
        if a >= 0 and .05 <= a < .45: cand.append((a, a2, Y[i]))
        if b >= 0 and .05 <= 1-b < .45: cand.append((1-b, 1-b2, 1-Y[i]))
        if not cand: continue
        px, pxL, win = cand[0]
        if pxL > px + 1e-9 or pxL <= 0: continue
        h = et(t0).hour; blk = '16-20 ET' if 16 <= h < 20 else 'other'
        res.setdefault(blk, []).append(win - pxL - fee(pxL))
    print(f'{cp}s: ' + '  '.join(f'{k}: n {len(v)} net {100*np.mean(v):+.2f}c (SE {100*np.std(v, ddof=1)/np.sqrt(len(v)):.1f})' for k, v in sorted(res.items())))
