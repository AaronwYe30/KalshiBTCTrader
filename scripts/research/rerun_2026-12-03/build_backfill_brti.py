#!/usr/bin/env python3
"""Turn the hourly CF BRTI cache (data/cf/BRTI/YYYY-MM-DD/HH.json.gz, from `kbot cf-download --days 362`) into the
1 Hz array rerun_all.py reads for the backfill months: ~/work/backfill_brti.npy, columns [time_ms, value], times before
2026-09-23 00:00 UTC only (later seconds already come from ~/work/nov/brti_all.npy and the recordings).

  python3 build_backfill_brti.py 2026-03     # one month -> ~/work/bfb/2026-03.npy (split so each call stays short)
  python3 build_backfill_brti.py join        # all months -> ~/work/backfill_brti.npy, with a coverage summary
"""
import glob, gzip, json, os, sys
import numpy as np
REPO = os.path.expanduser('~/mnt/KalshiBTCTrader'); W = os.path.expanduser('~/work'); OUT = f'{W}/bfb'
CUT = 1790121600000          # 2026-09-23 00:00 UTC
os.makedirs(OUT, exist_ok=True)
arg = sys.argv[1]
if arg != 'join':
    rows = []
    for f in sorted(glob.glob(f'{REPO}/data/cf/BRTI/{arg}-*/*.json.gz')):
        for r in json.load(gzip.open(f, 'rt')):
            t = int(r['time'])
            if t < CUT and t % 1000 == 0: rows.append((t, float(r['value'])))
    a = np.array(rows, dtype=np.float64).reshape(-1, 2)
    np.save(f'{OUT}/{arg}.npy', a); print(arg, len(a), 'seconds')
else:
    a = np.concatenate([np.load(f) for f in sorted(glob.glob(f'{OUT}/*.npy'))])
    a = a[np.argsort(a[:, 0], kind='stable')]; _, u = np.unique(a[:, 0], return_index=True); a = a[u]
    np.save(f'{W}/backfill_brti.npy', a)
    d = np.diff(a[:, 0]); gaps = np.flatnonzero(d > 60000)
    print(f'{len(a)} seconds, {a[0,0]:.0f} -> {a[-1,0]:.0f}; expected {int((a[-1,0]-a[0,0])/1000)+1}; gaps > 1 min: {len(gaps)}, largest {d.max()/1000:.0f} s')
