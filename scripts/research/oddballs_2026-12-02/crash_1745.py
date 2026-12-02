import numpy as np, datetime, math, json
from math import erf, sqrt
UTC = datetime.timezone.utc
b1 = np.load('brti1.npy'); b5 = np.load('brti5.npy')     # b1: [ts, value, recv]; b5: [source_ts, value, recv]
B1T = b1[:, 0].astype(np.int64); B1V = b1[:, 1]
o5 = np.argsort(b5[:, 0]); B5T = b5[o5, 0].astype(np.int64); B5V = b5[o5, 1]
sp = np.loadtxt('spot.csv', delimiter=','); sp = sp[np.argsort(sp[:, 0])]
z = np.load('mk/KXBTC15M-26DEC011745-45.npz'); top = z['top'][np.argsort(z['top'][:, 0])]; tr = z['trade'][np.argsort(z['trade'][:, 0])]
z2 = np.load('mk/KXBTC15M-26DEC011800-00.npz'); top2 = z2['top'][np.argsort(z2['top'][:, 0])]
OPEN, CLOSE, K = 1796164200000, 1796165100000, 60219.63
def last(T, V, t):
    k = np.searchsorted(T, t, side='right') - 1; return V[k] if k >= 0 else np.nan
def sig15(t):
    m = (B1T > t - 900000) & (B1T <= t); v = B1V[m]; d = np.diff(v); return d.std(ddof=1)
def fair(t, S):
    tau = (CLOSE - t) / 1000
    if tau <= 60: return np.nan
    s = sig15(OPEN); return 0.5 * (1 + erf((S - K) / (s * sqrt(tau - 40)) / sqrt(2)))
et = lambda t: datetime.datetime.fromtimestamp(t / 1000 - 5 * 3600, UTC).strftime('%H:%M:%S')
print('target K', K, '| settlement A', 59681.96, '| A-K', round(59681.96 - K, 2), '| 15-min vol before open $/s', round(sig15(OPEN), 2))
print('time ET  | BRTI(5Hz) | Coinbase | CB-BRTI | Kalshi bid/ask | fair(Model0) | contracts traded last 10s (YES-taker %)')
for t in range(OPEN - 300000, CLOSE + 1, 15000):
    S = last(B5T, B5V, t); cb = last(sp[:, 0], sp[:, 1], t)
    k = np.searchsorted(top[:, 0], t, side='right') - 1
    bid, ask = (top[k, 2] / 1000, top[k, 4] / 1000) if k >= 0 else (np.nan, np.nan)
    m = (tr[:, 0] > t - 10000) & (tr[:, 0] <= t); vol = tr[m, 3].sum(); yes = tr[m & (tr[:, 4] == 1), 3].sum()
    f = fair(t, S) if t >= OPEN else np.nan
    print(f'{et(t)} | {S:9.2f} | {cb:9.2f} | {cb - S:+6.1f} | {bid:.2f}/{ask:.2f} | {f:5.2f} | {vol:8.0f} ({100 * yes / vol if vol else 0:3.0f}%)')
# biggest 60-s drop inside the window and who moved first
w = (B5T >= OPEN - 60000) & (B5T <= CLOSE); T = B5T[w]; V = B5V[w]
best = (0, 0, 0)
for i in range(len(T)):
    j = np.searchsorted(T, T[i] + 60000) - 1
    if V[j] - V[i] < best[0]: best = (V[j] - V[i], T[i], T[j])
print('\nsteepest 60-s fall in BRTI:', round(best[0], 2), 'from', et(best[1]), 'to', et(best[2]))
lo = np.argmin(V); print('BRTI low', round(V[lo], 2), 'at', et(T[lo]), '; BRTI at open', round(last(B5T, B5V, OPEN), 2), '; at close', round(last(B5T, B5V, CLOSE), 2))
print('next window (closes 18:00 ET): target 59681.96, settled 59799.66 (+117.70)')
for t in range(CLOSE, CLOSE + 900001, 60000):
    S = last(B5T, B5V, t); k = np.searchsorted(top2[:, 0], t, side='right') - 1
    print(f'  {et(t)} BRTI {S:9.2f}  Kalshi {top2[k,2]/1000 if k>=0 else float("nan"):.2f}/{top2[k,4]/1000 if k>=0 else float("nan"):.2f}')
