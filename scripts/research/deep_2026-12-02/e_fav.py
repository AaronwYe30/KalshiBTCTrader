"""E. Late favourites, pooled. (1) recordings: first time per market the favourite's ask is in [0.80,0.95) for
tau in [30,90) s, fill at ask seen 50 ms later; (2) research P (Sep 23-Oct 31) last trade at the 60 s and 30 s checkpoints.
Test: observed wins vs the sum of prices paid (fair-price expectation), normal approx of the Poisson-binomial."""
from lib import *
import json
D = {k: v for k, v in np.load('decisions.npz').items()}
mi = D['mi'].astype(int); tau = D['tau']; y = D['y']
def test(label, px, win):
    px = np.asarray(px); win = np.asarray(win); n = len(px)
    exp = px.sum(); var = (px*(1-px)).sum(); z = (win.sum() - exp)/np.sqrt(var)
    net = (win - px - fee(px)).mean()
    print(f'{label:<58} n {n:>4} paid {px.mean():.3f} won {win.mean():.3f}  gross {100*(win.mean()-px.mean()):+5.2f}c net {100*net:+5.2f}c  z {z:+.2f}')
for lo_, hi_ in [(30,90),(30,60),(60,90),(90,150)]:
    w = (tau >= lo_) & (tau < hi_)
    for b0, b1 in [(.80,.95),(.80,.90),(.90,.95)]:
        out = {}
        for side in ('yes','no'):
            px0 = D['ask0'] if side == 'yes' else 1 - D['bid0']
            pxL = D['ask50'] if side == 'yes' else 1 - D['bid50']
            ok = w & (px0 >= b0) & (px0 < b1) & ((D['ask0'] <= 1) if side == 'yes' else (D['bid0'] >= 0))
            for i in np.flatnonzero(ok):
                if mi[i] in out and out[mi[i]][0] <= D['r'][i]: continue
                out[mi[i]] = (D['r'][i], px0[i], pxL[i], y[i] if side == 'yes' else 1 - y[i])
        px = [o[2] for o in out.values() if o[2] <= o[1] + 1e-9]; win = [o[3] for o in out.values() if o[2] <= o[1] + 1e-9]
        test(f'recorded tau {lo_}-{hi_}s ask {b0:.2f}-{b1:.2f} (fill at +50ms)', px, win)
# research P (historical, last trade at checkpoints) -- read from kbot data
root = os.environ.get('KBOT_DATA', os.path.expanduser('~/mnt/KalshiBTCTrader/data'))
lab = {}
for ln in open(f'{root}/derived/labels/KXBTC15M.jsonl'):
    r = json.loads(ln); lab[r.get('ticker') or r.get('market_ticker')] = r
ct = [json.loads(ln) for ln in open(f'{root}/kalshi/checkpoint_trades/KXBTC15M.jsonl')]
print('\nresearch P checkpoint rows', len(ct), 'example keys', list(ct[0].keys())[:12])
print('label keys', list(next(iter(lab.values())).keys())[:12])
import datetime
lo_ms = int(datetime.datetime(2026,9,23,tzinfo=datetime.timezone.utc).timestamp()*1000)
hi_ms = int(datetime.datetime(2026,11,1,tzinfo=datetime.timezone.utc).timestamp()*1000)   # research P only; Holdout P (Nov 1-28) excluded
print(f"research P window: close in [2026-09-23, 2026-11-01) UTC")
by = {}
for r in ct:
    L = lab.get(r['ticker'])
    if not L or not L.get('usable', True) or L['result'] not in ('yes','no'): continue
    if not (lo_ms <= L['close_ms'] < hi_ms): continue
    if r.get('yes_price') is None: continue
    by.setdefault(r['offset_s'], []).append((float(r['yes_price']), 1.0 if L['result']=='yes' else 0.0))
for cp in sorted(by, reverse=True):
    rows = np.array(by[cp])
    for b0, b1 in [(.80,.95),(.80,.90),(.90,.95),(.95,.99)]:
        fy = (rows[:,0] >= b0) & (rows[:,0] < b1); fn = (1-rows[:,0] >= b0) & (1-rows[:,0] < b1)
        px = np.concatenate([rows[fy,0], 1-rows[fn,0]]); win = np.concatenate([rows[fy,1], 1-rows[fn,1]])
        test(f'research P checkpoint {cp:>3}s fav price {b0:.2f}-{b1:.2f} (last trade)', px, win)
