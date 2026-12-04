"""Shared helpers for the algorithm bake-off (2026-12-02, exploratory; research P Sep 23-Oct 31 to fit, November to test (D-039))."""
import math, os, numpy as np
W = os.path.expanduser('~/work/algo')
REPO = os.path.expanduser('~/mnt/KalshiBTCTrader')
CPS = (600, 300, 120)
SPLIT = 1793491200            # 2026-11-01 00:00 UTC: closes before = fit (Sep-Oct), after = test (November)

def erf(x):
    """Vectorized erf (Abramowitz-Stegun 7.1.26, |error| < 1.5e-7)."""
    x = np.asarray(x, dtype=float); s = np.sign(x); a = np.abs(x)
    t = 1.0 / (1.0 + 0.3275911 * a)
    y = 1 - (((((1.061405429 * t - 1.453152027) * t) + 1.421413741) * t - 0.284496736) * t + 0.254829592) * t * np.exp(-a * a)
    return s * y

def Phi(x):
    return 0.5 * (1 + erf(np.asarray(x) / math.sqrt(2)))

def fee10(p):
    p = np.asarray(p, dtype=float)
    return np.ceil(np.round(0.07 * 10 * p * (1 - p) * 100, 6)) / 100 / 10

def clip(p, e=0.005):
    return np.clip(p, e, 1 - e)

def logloss(p, y):
    p = clip(p); return -(y * np.log(p) + (1 - y) * np.log(1 - p))

def logit(p):
    p = clip(p); return np.log(p / (1 - p))

def fit_logistic(X, y, l2=1e-4, iters=50):
    """Newton-Raphson logistic regression with a small ridge; X includes the intercept column."""
    b = np.zeros(X.shape[1])
    for _ in range(iters):
        z = X @ b; p = 1 / (1 + np.exp(-z))
        g = X.T @ (p - y) + l2 * b; H = (X * (p * (1 - p))[:, None]).T @ X + l2 * np.eye(len(b))
        step = np.linalg.solve(H, g); b -= step
        if np.abs(step).max() < 1e-8: break
    return b

def day_boot(vals, days, n=2000, seed=1):
    """Mean and day-block bootstrap SE."""
    vals = np.asarray(vals, float); days = np.asarray(days)
    u, inv = np.unique(days, return_inverse=True)
    s = np.bincount(inv, weights=vals); c = np.bincount(inv)
    rng = np.random.default_rng(seed); ms = []
    for _ in range(n):
        k = rng.integers(0, len(u), len(u)); ms.append(s[k].sum() / c[k].sum())
    return vals.mean(), float(np.std(ms, ddof=1))
