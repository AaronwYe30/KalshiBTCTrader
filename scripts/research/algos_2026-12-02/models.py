"""Hand-written learners (numpy only): gradient-boosted trees (LightGBM-style histogram splits), isotonic calibration (PAV),
and a small neural net (MLP, Adam) used as the stand-in for PatchTST / N-HiTS / TFT on patch summaries of the last 30 minutes."""
import numpy as np

def sig(z): return 1 / (1 + np.exp(-np.clip(z, -30, 30)))

class GBDT:
    def __init__(self, rounds=200, lr=0.05, depth=3, bins=32, min_leaf=300, l2=1.0):
        self.__dict__.update(rounds=rounds, lr=lr, depth=depth, bins=bins, min_leaf=min_leaf, l2=l2)
    def _bin(self, X):
        return np.stack([np.searchsorted(e, X[:, f]) for f, e in enumerate(self.edges)], 1)
    def _build(self, B, g, h, idx, d):
        G, H = g[idx].sum(), h[idx].sum()
        if d == self.depth or len(idx) < 2 * self.min_leaf:
            return ('leaf', -G / (H + self.l2))
        best = None
        for f in range(B.shape[1]):
            nb = len(self.edges[f]) + 1; b = B[idx, f]
            cg = np.cumsum(np.bincount(b, g[idx], nb)); ch = np.cumsum(np.bincount(b, h[idx], nb)); cn = np.cumsum(np.bincount(b, None, nb))
            ok = (cn >= self.min_leaf) & (len(idx) - cn >= self.min_leaf)
            if not ok.any(): continue
            gain = cg ** 2 / (ch + self.l2) + (G - cg) ** 2 / (H - ch + self.l2) - G ** 2 / (H + self.l2)
            gain[~ok] = -np.inf; k = int(np.argmax(gain))
            if best is None or gain[k] > best[0]: best = (gain[k], f, k)
        if best is None or best[0] <= 0:
            return ('leaf', -G / (H + self.l2))
        _, f, k = best; L = idx[B[idx, f] <= k]; R = idx[B[idx, f] > k]
        return ('split', f, k, self._build(B, g, h, L, d + 1), self._build(B, g, h, R, d + 1))
    def _pred_tree(self, t, B, idx, out):
        if t[0] == 'leaf': out[idx] += t[1]; return
        m = B[idx, t[1]] <= t[2]; self._pred_tree(t[3], B, idx[m], out); self._pred_tree(t[4], B, idx[~m], out)
    def fit(self, X, y):
        self.edges = [np.unique(np.quantile(X[:, f], np.linspace(0, 1, self.bins + 1)[1:-1])) for f in range(X.shape[1])]
        B = self._bin(X); self.f0 = np.log(y.mean() / (1 - y.mean())); F = np.full(len(y), self.f0); self.trees = []
        allidx = np.arange(len(y))
        for _ in range(self.rounds):
            p = sig(F); t = self._build(B, p - y, p * (1 - p), allidx, 0); self.trees.append(t)
            inc = np.zeros(len(y)); self._pred_tree(t, B, allidx, inc); F += self.lr * inc
        return self
    def predict(self, X):
        B = self._bin(X); F = np.full(len(X), self.f0); idx = np.arange(len(X))
        for t in self.trees:
            inc = np.zeros(len(X)); self._pred_tree(t, B, idx, inc); F += self.lr * inc
        return sig(F)

class Isotonic:
    def fit(self, p, y):
        o = np.argsort(p); xs, ys = p[o], y[o].astype(float); v, wts, hi = [], [], []
        for x_, y_ in zip(xs, ys):
            v.append(y_); wts.append(1.0); hi.append(x_)
            while len(v) > 1 and v[-2] >= v[-1]:
                w2 = wts[-2] + wts[-1]; v[-2] = (v[-2] * wts[-2] + v[-1] * wts[-1]) / w2; wts[-2] = w2; hi[-2] = hi[-1]
                v.pop(); wts.pop(); hi.pop()
        self.hi, self.v = np.array(hi), np.clip(np.array(v), 0.005, 0.995); return self
    def predict(self, p):
        return self.v[np.minimum(np.searchsorted(self.hi, p), len(self.v) - 1)]

class MLP:
    def __init__(self, hidden=32, lr=1e-3, epochs=40, batch=512, l2=1e-4, seed=3):
        self.__dict__.update(hidden=hidden, lr=lr, epochs=epochs, batch=batch, l2=l2, rng=np.random.default_rng(seed))
    def _fwd(self, X):
        a = np.tanh(X @ self.W1 + self.b1); return a, sig(a @ self.W2 + self.b2).ravel()
    def fit(self, X, y, Xv, yv):
        self.mu, self.sd = X.mean(0), X.std(0) + 1e-9; X = (X - self.mu) / self.sd; Xv = (Xv - self.mu) / self.sd
        d = X.shape[1]; r = self.rng
        P = {'W1': r.normal(0, 1 / np.sqrt(d), (d, self.hidden)), 'b1': np.zeros(self.hidden),
             'W2': r.normal(0, 1 / np.sqrt(self.hidden), (self.hidden, 1)), 'b2': np.zeros(1)}
        self.__dict__.update(P); m = {k: 0 * v for k, v in P.items()}; s = {k: 0 * v for k, v in P.items()}; t = 0
        best, keep = 1e9, None
        for ep in range(self.epochs):
            for bi in np.array_split(r.permutation(len(y)), max(1, len(y) // self.batch)):
                a, p = self._fwd(X[bi]); e = (p - y[bi])[:, None] / len(bi)
                gr = {'W2': a.T @ e + self.l2 * self.W2, 'b2': e.sum(0)}
                da = (e @ self.W2.T) * (1 - a * a); gr['W1'] = X[bi].T @ da + self.l2 * self.W1; gr['b1'] = da.sum(0)
                t += 1
                for k in gr:
                    m[k] = 0.9 * m[k] + 0.1 * gr[k]; s[k] = 0.999 * s[k] + 0.001 * gr[k] ** 2
                    setattr(self, k, getattr(self, k) - self.lr * (m[k] / (1 - 0.9 ** t)) / (np.sqrt(s[k] / (1 - 0.999 ** t)) + 1e-8))
            pv = np.clip(self._fwd(Xv)[1], 1e-4, 1 - 1e-4); lv = -(yv * np.log(pv) + (1 - yv) * np.log(1 - pv)).mean()
            if lv < best: best, keep = lv, {k: getattr(self, k).copy() for k in ('W1', 'b1', 'W2', 'b2')}
        self.__dict__.update(keep); return self
    def predict(self, X):
        return self._fwd((X - self.mu) / self.sd)[1]
