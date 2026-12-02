"""First-90-second trend vs final result for KXBTC15M.
Research data only: windows closing 2026-11-01..2026-11-28 (Holdout P) are skipped and those BRTI days are never loaded.
Trend = BRTI(open+90s) - BRTI(open). Outcome = Kalshi result (yes = settles at/above target)."""
import json, gzip, glob, os, math, datetime, sys
import numpy as np
root = os.path.expanduser('~/mnt/KalshiBTCTrader/data')
px = {}
for d in sorted(glob.glob(f'{root}/cf/BRTI/*')):
    day = os.path.basename(d)
    if '2026-11-01' <= day <= '2026-11-28': continue
    for f in sorted(glob.glob(f'{d}/*.json.gz')):
        for r in json.load(gzip.open(f)):
            if r['time'] % 1000 == 0: px[r['time']] = float(r['value'])
# Optional: recorded BRTI (time_ms,value csv) and recorded market meta (markets.json from deep_2026-12-02/meta.py)
REC_BRTI, REC_MK = (sys.argv[1], sys.argv[2]) if len(sys.argv) > 2 else (None, None)
if REC_BRTI:
    for ln in open(REC_BRTI):
        t, v = ln.split(','); t = int(t)
        if t % 1000 == 0: px.setdefault(t, float(v))
def at(ms):
    return px.get(ms)
utc = lambda ms: datetime.datetime.fromtimestamp(ms/1000, datetime.timezone.utc)
rows = []; skipped = {'holdout':0,'unusable':0,'no_price':0}
labels = [json.loads(l) for l in open(f'{root}/derived/labels/KXBTC15M.jsonl')]
seen = {L['ticker'] for L in labels}
if REC_MK:
    for t, m in json.load(open(REC_MK)).items():
        if t in seen or m.get('result') not in ('yes','no') or 'K' not in m: continue
        labels.append(dict(ticker=t, open_ms=m['open'], close_ms=m['close'], target=m['K'], result=m['result'], usable=True))
for L in labels:
    cd = utc(L['close_ms']).strftime('%Y-%m-%d')
    if '2026-11-01' <= cd <= '2026-11-28': skipped['holdout'] += 1; continue
    if not L.get('usable') or L.get('result') not in ('yes','no'): skipped['unusable'] += 1; continue
    o = L['open_ms']; p0 = at(o); p90 = at(o+90000)
    # 15-min realised vol proxy: previous hour of 1 s changes
    prev = [at(o - k*1000) for k in range(0, 3601, 60)]
    if p0 is None or p90 is None: skipped['no_price'] += 1; continue
    prev = [p for p in prev if p is not None]
    vol = np.std(np.diff(np.log(prev))) * math.sqrt(1.5) if len(prev) > 30 else float('nan')  # 1-min sd scaled to 90 s
    tgt = float(L['target'])
    rows.append(dict(t=L['ticker'], per='recorded (Nov 29+)' if cd >= '2026-11-29' else 'history (Sep 23-Oct 31)',
                     d=p90-p0, z=math.log(p90/p0)/vol if vol and vol==vol and vol>0 else float('nan'),
                     above=p90 >= tgt, open_gap=p0-tgt, yes=L['result']=='yes'))
print('windows used', len(rows), 'skipped', skipped)
def ci(k, n):
    if n == 0: return '  n/a'
    p = k/n; z = 1.96; den = 1+z*z/n; c = (p+z*z/(2*n))/den; h = z*math.sqrt(p*(1-p)/n+z*z/(4*n*n))/den
    return f'{100*p:5.1f}%  [{100*(c-h):4.1f}-{100*(c+h):4.1f}]  ({k}/{n})'
def report(R, title):
    print(f'\n=== {title}: {len(R)} windows; base rate YES {ci(sum(r["yes"] for r in R), len(R))}')
    up = [r for r in R if r['d'] > 0]; dn = [r for r in R if r['d'] < 0]; fl = [r for r in R if r['d'] == 0]
    print(f'  Up in first 90 s   -> finished ABOVE target: {ci(sum(r["yes"] for r in up), len(up))}')
    print(f'  Down in first 90 s -> finished BELOW target: {ci(sum(not r["yes"] for r in dn), len(dn))}')
    print(f'  Flat: {len(fl)}')
    print(f'  Trend agreed with result overall: {ci(sum(r["yes"] for r in up)+sum(not r["yes"] for r in dn), len(up)+len(dn))}')
    ab = [r for r in R if r['above']]; be = [r for r in R if not r['above']]
    print(f'  Above target at 90 s -> finished above: {ci(sum(r["yes"] for r in ab), len(ab))}')
    print(f'  Below target at 90 s -> finished below: {ci(sum(not r["yes"] for r in be), len(be))}')
    print('  By size of the 90 s move ($):')
    for lo, hi in [(0,25),(25,50),(50,100),(100,200),(200,1e9)]:
        u = [r for r in R if lo < r['d'] <= hi]; v = [r for r in R if -hi <= r['d'] < -lo]
        print(f'    ${lo:>3}-{"" if hi>1e8 else hi:<4} up->above {ci(sum(r["yes"] for r in u), len(u))}   down->below {ci(sum(not r["yes"] for r in v), len(v))}')
    print('  By size of the move relative to recent volatility (z):')
    for lo, hi in [(0,0.5),(0.5,1),(1,1.5),(1.5,2),(2,99)]:
        u = [r for r in R if lo < r['z'] <= hi]; v = [r for r in R if -hi <= r['z'] < -lo]
        print(f'    z {lo}-{hi:<3} up->above {ci(sum(r["yes"] for r in u), len(u))}   down->below {ci(sum(not r["yes"] for r in v), len(v))}')
report(rows, 'ALL research windows')
for p in sorted(set(r['per'] for r in rows)):
    report([r for r in rows if r['per']==p], p)
