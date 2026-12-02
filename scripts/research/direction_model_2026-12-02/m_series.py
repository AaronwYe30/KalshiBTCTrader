"""Build one 1 Hz BRTI series (whole-second values) from CF history + recordings. Research dates only:
Sep 22-Oct 31 and Nov 29 onward. Holdout P days (Nov 1-28) are skipped by design."""
import json, gzip, glob, os, numpy as np
root = os.environ.get('KBOT_DATA', os.path.expanduser('~/mnt/KalshiBTCTrader/data'))
T, V = [], []
for d in sorted(glob.glob(f'{root}/cf/BRTI/*')):
    day = os.path.basename(d)
    if '2026-11-01' <= day <= '2026-11-28' or day >= '2027-01-01': continue   # Holdouts P and E: never loaded
    for f in sorted(glob.glob(f'{d}/*.json.gz')):
        for r in json.load(gzip.open(f)):
            t = r['time']
            if t % 1000 == 0: T.append(t); V.append(float(r['value']))
cf = np.column_stack([T, V])
rec = np.load('brti1.npy')[:, :2]
a = np.concatenate([cf, rec]); a = a[np.argsort(a[:,0], kind='stable')]
_, u = np.unique(a[:,0], return_index=True); a = a[u]
np.save('brti_1hz_all.npy', a)
import datetime
f = lambda ms: datetime.datetime.utcfromtimestamp(ms/1000).strftime('%Y-%m-%d %H:%M')
print('seconds', len(a), 'from', f(a[0,0]), 'to', f(a[-1,0]))
gap = np.diff(a[:,0]); big = np.flatnonzero(gap > 60000)
print('gaps > 60 s:', len(big), [ (f(a[i,0]), int(gap[i]/1000)) for i in big[:12] ])
