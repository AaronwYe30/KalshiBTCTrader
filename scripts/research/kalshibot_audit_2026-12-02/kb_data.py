"""Data for replaying KalshiBot's rule. Read-only on both project folders. Holdout P (closes Nov 1-28) never loaded;
nothing from 2027 exists yet. Builds: BRTI 1 Hz series through the latest closed recorded hour, market list with labels,
Kalshi ticker quotes for recorded markets, last-trade prices for research P (600/300 s)."""
import json, glob, os, datetime, numpy as np
W = os.path.expanduser('~/work'); SRC = os.path.expanduser('~/mnt/KalshiBTCTrader/data')
UTC = datetime.timezone.utc
ms = lambda y, m, d, h=0, mi=0: int(datetime.datetime(y, m, d, h, mi, tzinfo=UTC).timestamp() * 1000)
H0, H1 = ms(2026, 11, 1), ms(2026, 11, 29)
# 1) BRTI 1 Hz
a = np.load(f'{W}/brti_1hz_all.npy')
extra = []
for d in sorted(glob.glob(f'{W}/ext/2026-12-02_*')):
    x = np.loadtxt(f'{d}/brti1.csv', delimiter=',', ndmin=2)
    if x.size: extra.append(x[:, :2])
a = np.concatenate([a] + extra); a = a[np.argsort(a[:, 0], kind='stable')]; _, u = np.unique(a[:, 0], return_index=True); a = a[u]
a = a[a[:, 0] % 1000 == 0]
assert not np.any((a[:, 0] >= H0) & (a[:, 0] < H1 - 7200000)), 'holdout P seconds present'
TS = a[:, 0].astype(np.int64); VS = a[:, 1]
np.save('brti.npy', a)
print('BRTI', len(a), datetime.datetime.fromtimestamp(TS[0]/1000, UTC), '->', datetime.datetime.fromtimestamp(TS[-1]/1000, UTC))
B = dict(zip(TS.tolist(), VS.tolist()))
def settle(c):
    v = [B.get(c - 60000 + 1000 * k) for k in range(60)]
    if any(x is None for x in v): return None
    import math; return math.floor(sum(v) / 60 * 100 + 0.5) / 100
# 2) markets
mk = []
for ln in open(f'{SRC}/derived/labels/KXBTC15M.jsonl'):
    r = json.loads(ln)
    if r['result'] not in ('yes', 'no') or not r.get('usable', True): continue
    if ms(2026, 9, 23) <= r['close_ms'] < H0:
        mk.append(dict(t=r['ticker'], cl=r['close_ms'], K=float(r['target']), y=int(r['result'] == 'yes'), s='P'))
first = (H1 // 900000 + 1) * 900000; last = (TS[-1] // 900000) * 900000
prevA = None; nE = 0
for c in range(first, last + 1, 900000):
    A = settle(c)
    if A is not None and prevA is not None and c >= H1 + 900000:
        et = datetime.datetime.fromtimestamp(c / 1000 - 5 * 3600, UTC)   # EST (no DST after Nov 1)
        t = 'KXBTC15M-26' + et.strftime('%b').upper() + et.strftime('%d%H%M') + '-' + et.strftime('%M')
        mk.append(dict(t=t, cl=c, K=prevA, y=int(A >= prevA), s='E', A=A)); nE += 1
    prevA = A
mk.sort(key=lambda m: m['cl'])
for i in range(len(mk)):
    mk[i]['prev'] = 0.0
    if i and mk[i]['cl'] - mk[i - 1]['cl'] == 900000: mk[i]['prev'] = 1.0 if mk[i - 1]['y'] else -1.0
# check recorded labels vs earlier pipeline (meta_ds) where both exist
meta = json.load(open(f'{W}/meta_ds.json')); chk = [(m['K'], meta[m['t']]['K'], m['y'], meta[m['t']]['result'] == 'yes') for m in mk if m['s'] == 'E' and m['t'] in meta]
print('markets P', sum(m['s'] == 'P' for m in mk), 'E', nE, '| E label check vs meta_ds:', len(chk), 'K match', sum(abs(a - b) < 0.006 for a, b, _, _ in chk), 'result match', sum(c == d for _, _, c, d in chk))
# 3) quotes
Q = {}
for d in sorted(glob.glob(f'{W}/ext/*')):
    for ln in open(f'{d}/tick.csv'):
        p = ln.rstrip().split(',')
        Q.setdefault(p[0], []).append((int(p[1]), int(p[2]), float(p[3]), float(p[4])))
Q = {t: np.array(sorted(v)) for t, v in Q.items()}
np.savez('quotes.npz', **{t: v for t, v in Q.items()})
# 4) research P last trades
LT = {}
for ln in open(f'{SRC}/kalshi/checkpoint_trades/KXBTC15M.jsonl'):
    r = json.loads(ln)
    if r.get('yes_price') is None or r['offset_s'] not in (600, 300): continue
    LT[(r['ticker'], r['offset_s'])] = float(r['yes_price'])
json.dump({'mk': mk, 'lt': {f'{k[0]}|{k[1]}': v for k, v in LT.items()}}, open('kb_mk.json', 'w'))
print('quotes for', len(Q), 'tickers; E markets with quotes', sum(m['t'] in Q for m in mk if m['s'] == 'E'), '; P last trades', len(LT))
