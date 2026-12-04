"""Step 2: Kalman filter on BTC's volatility (quasi-ML stochastic-volatility filter on log squared 1-minute returns, with an
hour-of-day x weekend profile as a known-in-advance input), fitted on Sep-Oct minutes only; plus the feature table for every
decision minute (14 -> 2 min left) of every window. EKF/UKF note: after the log-square transform the observation is linear, so
EKF = UKF = this Kalman filter; filtering r itself is uninformative (E[r] = 0), the classic reason SV is filtered this way."""
import numpy as np, pandas as pd
from common import W, SPLIT
d = np.load(f'{W}/data.npz'); D, mb, mr, t0 = d['D'], d['mb'], d['mr'], int(d['t0'])
M_LCHI, V_LCHI = -1.2704, np.pi ** 2 / 2
y = np.log(mr ** 2 + 1e-12)
et = pd.to_datetime(mb, unit='s', utc=True).tz_convert('America/New_York')
cell = et.hour.to_numpy() * 2 + (et.dayofweek.to_numpy() >= 5)
fit = mb < SPLIT
base = (y[fit] - M_LCHI).mean()
s = np.zeros(48)
for c in range(48):
    k = fit & (cell == c); s[c] = (y[k] - M_LCHI).mean() - base if k.sum() > 30 else 0.0
seas = s[cell]; ya = y - seas
grid = np.array([(phi, q) for phi in (0.90, 0.95, 0.97, 0.98, 0.99, 0.995) for q in (0.005, 0.01, 0.02, 0.05, 0.1, 0.2)])
phi, q = grid[:, 0], grid[:, 1]; mu = base
h = np.full(len(grid), mu); P = q / (1 - phi ** 2); ll = np.zeros(len(grid))
for j in np.flatnonzero(fit):
    hp = mu + phi * (h - mu); Pp = phi ** 2 * P + q
    v = ya[j] - (hp + M_LCHI); F = Pp + V_LCHI; K = Pp / F
    h = hp + K * v; P = Pp - K * Pp; ll += -0.5 * (np.log(F) + v * v / F)
b = int(np.argmax(ll)); PHI, Q = float(phi[b]), float(q[b])
print(f'KF fit on Sep-Oct minutes: phi {PHI}, q {Q}, mu {mu:.3f} (sd/min {np.exp(mu/2):.5f}); seasonal range {s.min():+.2f}..{s.max():+.2f}')
hf = np.empty(len(y)); Pf = np.empty(len(y)); h, P = mu, Q / (1 - PHI ** 2)
for j in range(len(y)):
    hp = mu + PHI * (h - mu); Pp = PHI ** 2 * P + Q
    F = Pp + V_LCHI; K = Pp / F; h = hp + K * (ya[j] - (hp + M_LCHI)); P = Pp - K * Pp
    hf[j], Pf[j] = h, P
np.savez(f'{W}/kf.npz', hf=hf, Pf=Pf, seas=seas, s=s, PHI=PHI, Q=Q, mu=mu)

def kf_var(j, n):
    """Expected variance of log(A/S) given the filter after minute j: n whole minutes, then the final minute averaged (1/3)."""
    k = np.arange(1, n + 2); mk = mu + PHI ** k * (hf[j] - mu)
    vk = PHI ** (2 * k) * Pf[j] + Q * (1 - PHI ** (2 * k)) / (1 - PHI ** 2)
    ev = np.exp(mk + 0.5 * vk + seas[np.minimum(j + k, len(seas) - 1)]); ev[-1] /= 3
    return ev.sum()

# BRTI 1 Hz for per-second features
a = np.load(f'{W}/../nov/brti_all.npy'); tt = (a[:, 0] // 1000).astype(np.int64)
arr = np.full(int(tt.max()) - t0 + 1, np.nan); arr[tt - t0] = a[:, 1]; arr = pd.Series(arr).ffill().to_numpy()
R = np.diff(np.log(arr)); csum = np.concatenate([[0], np.cumsum(R)]); csq = np.concatenate([[0], np.cumsum(R * R)])
def sd(i0, i1):
    n = i1 - i0; m = (csum[i1] - csum[i0]) / n; return np.sqrt(max((csq[i1] - csq[i0]) / n - m * m, 1e-18))
rows = []
for w, r in enumerate(D):
    T, K_, A_, yy = r[0], r[1], r[2], r[3]; T = int(T); op = T - 900
    So = arr[op - 1 - t0]
    for tau in range(120, 900, 60):
        td = T - tau; i = td - 1 - t0; S = arr[i]; j = (td - mb[0]) // 60
        sig = sd(i - 900, i)
        z0 = (S - K_) / (S * sig * np.sqrt(tau - 40))
        V = kf_var(j, (tau - 60) // 60); zk = np.log(S / K_) / np.sqrt(V)
        m1, m5, m15 = (np.log(S / arr[i - 60 * k]) / (sig * np.sqrt(60 * k)) for k in (1, 5, 15))
        vr = sd(i - 300, i) / max(sd(i - 3600, i), 1e-12)
        el = 900 - tau; mo = np.log(S / So) / (sig * np.sqrt(el))
        hr = pd.Timestamp(td, unit='s', tz='UTC').tz_convert('America/New_York')
        ang = 2 * np.pi * (hr.hour + hr.minute / 60) / 24
        rows.append([w, tau, T, yy, S, K_, sig, z0, zk, V, m1, m5, m15, vr, mo, np.sin(ang), np.cos(ang), hr.dayofweek >= 5, j])
X = np.array(rows, dtype=float)
np.save(f'{W}/feat.npy', X)
print('decision rows', len(X), '| columns: w tau T y S K sig z0 zk V m1 m5 m15 vr mo sin cos wkend j')
