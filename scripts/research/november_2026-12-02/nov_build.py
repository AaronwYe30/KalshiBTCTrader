"""D-039 (2026-12-02): November (old Holdout P, closes Nov 1-28) opened for exploratory research. Build a 1 Hz BRTI series
that includes November (CF history, whole seconds) next to the existing research series."""
import gzip, json, glob, os, numpy as np
SRC = os.path.expanduser('~/mnt/KalshiBTCTrader/data'); W = os.path.expanduser('~/work')
T, V = [], []
for d in sorted(glob.glob(f'{SRC}/cf/BRTI/2026-1[01]-*')):
    day = os.path.basename(d)
    if not ('2026-10-31' <= day <= '2026-11-29'): continue
    for f in sorted(glob.glob(f'{d}/*.json.gz')):
        for r in json.load(gzip.open(f)):
            if r['time'] % 1000 == 0: T.append(r['time']); V.append(float(r['value']))
a = np.concatenate([np.load(f'{W}/amk/brti.npy'), np.column_stack([T, V])])
a = a[np.argsort(a[:, 0], kind='stable')]; _, u = np.unique(a[:, 0], return_index=True); a = a[u]
np.save('brti_all.npy', a)
gap = np.diff(a[:, 0]); print('seconds', len(a), '| gaps > 60 s:', int((gap > 60000).sum()))
