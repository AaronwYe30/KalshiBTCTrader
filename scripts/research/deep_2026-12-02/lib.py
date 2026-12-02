import json, numpy as np, math
from math import erf, sqrt

import os
W = os.environ.get('DEEP_WORK', os.path.expanduser('~/work'))
META = json.load(open(f'{W}/meta_ds.json'))
B1 = np.load(f'{W}/brti1.npy'); B5 = np.load(f'{W}/brti5.npy')
B1T = B1[:,0].astype(np.int64); B1V = B1[:,1]
B1MAP = dict(zip(B1T.tolist(), B1V.tolist()))
B5T = B5[:,0].astype(np.int64); B5V = B5[:,1]; B5R = B5[:,2].astype(np.int64)  # sorted by recv
def load(t): 
    z = np.load(f'{W}/mk/{t}.npz'); return {k: z[k] for k in z.files}
def fee(p): return 0.07 * p * (1 - p)
def phi(x): return 0.5 * (1 + np.vectorize(erf)(np.asarray(x) / sqrt(2)))
def window_ok(m):
    c = m['close']; return all((c - 60000 + 1000*k) in B1MAP for k in range(60))
def settle_A(m):
    c = m['close']; v = [B1MAP[c - 60000 + 1000*k] for k in range(60)]
    return math.floor(sum(v)/60*100 + 0.5)/100
