"""Check a trader's 'floor cushion' claims on the Nov 24 2:15-2:30 AM EST window (exploratory, 2026-12-02)."""
import numpy as np, datetime as dt
from decimal import Decimal, ROUND_HALF_UP
a = np.load('brti_all.npy'); t = a[:,0].astype(np.int64)//1000; v = a[:,1]
idx = {int(s): i for i, s in enumerate(t)}
UTC = dt.timezone.utc; ET = dt.timezone(dt.timedelta(hours=-5))
def A(close):
    vals = [v[idx[s]] for s in range(close-60, close) if s in idx]
    if len(vals) < 60: return None
    return float(Decimal(str(sum(vals)/60)).quantize(Decimal('0.01'), ROUND_HALF_UP))
def at(s): return v[idx[s]] if s in idx else None
T = int(dt.datetime(2026,11,24,7,30,tzinfo=UTC).timestamp())
print('Window 2:15-2:30 AM EST Nov 24: K (target) =', A(T-900), ' A (final) =', A(T), ' diff', round(A(T)-A(T-900),2))
print('Next window 2:30-2:45: K =', A(T), ' A =', A(T+900), ' diff', round(A(T+900)-A(T),2))
print('Path inside the window (BRTI at each minute, ET):')
for m in range(0, 16):
    s = T-900+60*m; x = at(s)
    print('  ', dt.datetime.fromtimestamp(s, ET).strftime('%H:%M'), None if x is None else round(x,2))
w = [v[idx[s]] for s in range(T-900, T) if s in idx]
print('  window low', round(min(w),2), 'high', round(max(w),2))
# month-to-date low and recent lows before the window opened
o = T-900
nov1 = int(dt.datetime(2026,11,1,5,0,tzinfo=UTC).timestamp())
def low(s0, s1):
    m = (t >= s0) & (t < s1); i = np.argmin(np.where(m, v, np.inf)); return v[i], dt.datetime.fromtimestamp(int(t[i]), ET).strftime('%b %d %H:%M:%S ET')
print('November low before the window:', *low(nov1, o))
for h in (6, 24, 72, 168):
    print(f'low in the {h} h before the window:', *low(o-3600*h, o))
# where was $59,160?
m = (t >= nov1) & (t < o)
near = t[m][np.abs(v[m]-59160) < 15]
print('times BRTI was within $15 of $59,160 in Nov before the window:', len(near), 'seconds;',
      sorted({dt.datetime.fromtimestamp(int(s), ET).strftime('%b %d %H:%M') for s in near[::30]})[:12])
# all windows Sep 23 - Nov 28 (closes), K and A from BRTI
start = int(dt.datetime(2026,9,23,tzinfo=UTC).timestamp()); end = int(dt.datetime(2026,11,29,tzinfo=UTC).timestamp())
rows = []
prev = A(start - 900)
for c in range(start, end, 900):
    x = A(c)
    if x is None or prev is None: prev = x; continue
    rows.append((c, prev, x)); prev = x
rows = np.array(rows)
c, K, X = rows[:,0], rows[:,1], rows[:,2]; up = X >= K
print(f'\nAll windows {len(rows)}: UP {up.mean():.3f}')
for lab, sel in [('target > $59,400 (all Sep 23-Nov 28)', K > 59400), ('target > $59,400, November', (K > 59400) & (c >= nov1)),
                 ('target > $59,400, Nov 21-24 before this window', (K > 59400) & (c >= o-3*86400) & (c < o))]:
    print(f'  {lab}: {sel.sum()} windows, UP {up[sel].mean():.3f}')
# 'floor cushion': target within $X above the lowest price so far this month (running low, known at the open)
run_low = np.full(len(c), np.nan); lo = np.inf; j = 0
order = np.argsort(t)
mlow = {}
for i, cc in enumerate(c):
    op = int(cc) - 900
    mo = dt.datetime.fromtimestamp(op, ET).strftime('%Y-%m')
    m0 = int(dt.datetime.strptime(mo+'-01', '%Y-%m-%d').replace(tzinfo=ET).timestamp())
    key = (mo,)
    sel = (t >= m0) & (t < op)
    run_low[i] = v[sel].min() if sel.any() else np.nan
gap = K - run_low
print('\nTarget minus the lowest BTC price so far this month (known at the open):')
for lo_, hi_ in [(0,100),(100,200),(200,300),(300,500),(500,1000),(1000,2500),(2500,1e9)]:
    s = (gap >= lo_) & (gap < hi_)
    if s.sum():
        se = (0.25/s.sum())**0.5
        print(f'  ${lo_:>5.0f}-{hi_ if hi_<1e9 else "inf":>5}: {s.sum():5d} windows, UP {up[s].mean():.3f} (+/- {1.96*se:.3f})')
