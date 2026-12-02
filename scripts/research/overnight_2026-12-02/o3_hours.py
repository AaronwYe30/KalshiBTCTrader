"""O3. Is the market less accurate at certain times? Research P (3,696 markets, Sep 23-Oct 31), last trade at
600/300/120 s. For each ET time block x favourite/underdog: buy the cheaper side at the last trade, held to settlement,
taker fee; z = (wins - sum of prices)/sqrt(sum p(1-p)). Also weekday vs weekend."""
import numpy as np, datetime
exec(open('m_train.py').read().split("out = {")[0])
fee = lambda q: 0.07*q*(1-q)
def et(ms): return datetime.datetime.utcfromtimestamp(ms/1000) - datetime.timedelta(hours=5)
blocks = [('0-4 ET', 0, 4), ('4-8', 4, 8), ('8-12', 8, 12), ('12-16', 12, 16), ('16-20', 16, 20), ('20-24', 20, 24)]
ntests = 0; flagged = []
for cp in (600, 300, 120):
    j = taus.index(cp); print(f'\n== {cp}s before close: buy the UNDERDOG (price 5-45c) / the FAVOURITE (55-95c) at the last trade')
    for name, h0, h1 in blocks + [('weekend', None, None), ('weekday', None, None)]:
        line = f'  {name:<8}'
        for kind in ('underdog', 'favourite'):
            px, win = [], []
            for i in np.flatnonzero(allP):
                m = MP[j][i]
                if np.isnan(m): continue
                t = et(cl[i] - cp*1000)
                if h0 is not None and not (h0 <= t.hour < h1): continue
                if name == 'weekend' and t.weekday() < 5: continue
                if name == 'weekday' and t.weekday() >= 5: continue
                for side_px, side_win in ((m, Y[i]), (1-m, 1-Y[i])):
                    if kind == 'underdog' and .05 <= side_px < .45 or kind == 'favourite' and .55 <= side_px < .95:
                        px.append(side_px); win.append(side_win)
            px = np.array(px); win = np.array(win); n = len(px)
            z = (win.sum() - px.sum())/np.sqrt((px*(1-px)).sum()); net = (win - px - fee(px)).mean(); ntests += 1
            if abs(z) > 2.58: flagged.append((cp, name, kind, n, round(100*net, 2), round(z, 2)))
            line += f' | {kind:<9} n {n:>4} net {100*net:+6.2f}c z {z:+5.2f}'
        print(line)
print(f'\ncells tested {ntests}; |z| > 2.58 (99%): {len(flagged)}; expected by chance ~{ntests*0.01:.1f}', flagged)
