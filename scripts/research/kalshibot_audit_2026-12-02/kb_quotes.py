import csv, os, datetime, numpy as np
UTC = datetime.timezone.utc
QZ = np.load('quotes.npz'); Q = {t: QZ[t] for t in QZ.files}
rows = list(csv.DictReader(open(os.path.expanduser('~/mnt/KalshiBot/btc15_predictions.csv'))))
def tms(s): return int((datetime.datetime.strptime(s, '%Y-%m-%d %H:%M:%S') + datetime.timedelta(hours=5)).replace(tzinfo=UTC).timestamp() * 1000)
def mid_at(q, t):
    k = np.searchsorted(q[:, 0], t, side='right') - 1
    return None if k < 0 else (q[k, 2] + q[k, 3]) / 2
diffs = []; lags = []; out = []
for r in rows:
    if not r['kalshi_yes_ask'] or float(r['kalshi_yes_ask']) <= 0: continue
    q = Q.get(r['ticker']); 
    if q is None: continue
    t = tms(r['predicted_at_et']); bm = (float(r['kalshi_yes_bid']) + float(r['kalshi_yes_ask'])) / 2
    m0 = mid_at(q, t)
    if m0 is None: continue
    d = [(abs((mid_at(q, t - 1000 * L) or 9) - bm), L) for L in range(0, 301)]
    best = min(d); diffs.append(bm - m0); lags.append(best[1] if best[0] <= 0.005 else -1)
    out.append((r['predicted_at_et'][5:], r['checkpoint'], round(bm, 3), round(m0, 3), best[1] if best[0] <= 0.005 else None, 'BET' if r['bet_side'] else ''))
diffs = np.array(diffs); lags = np.array(lags)
print('rows compared', len(diffs))
print('|bot mid - recorded mid| at the logged second: median %.3f, mean %.3f, share > 2c %.0f%%, share > 10c %.0f%%' % (np.median(np.abs(diffs)), np.abs(diffs).mean(), 100*np.mean(np.abs(diffs) > .02), 100*np.mean(np.abs(diffs) > .10)))
ok = lags >= 0
print('rows where the bot quote matches some recorded quote 0-300 s earlier (within 0.5c):', int(ok.sum()), '; lag median %s s, quartiles %s' % (np.median(lags[ok]) if ok.any() else '-', np.percentile(lags[ok], [25, 75]) if ok.any() else '-'))
print('lag histogram (s):', np.histogram(lags[ok], bins=[0, 1, 3, 10, 30, 60, 120, 301])[0].tolist(), 'bins [0,1,3,10,30,60,120,300]')
print('by session start time of the row:')
for o in out[:6] + out[-6:]: print('  ', o)
bets = [o for o in out if o[5]]
print('bets: bot mid vs recorded mid, best-matching lag (s):'); [print('  ', o) for o in bets]
