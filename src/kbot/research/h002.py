"""H-002 (docs/RESEARCH_LOG.md): Model 0 with a realistic distribution of the standardized error.

Model 0 gives the conditional mean m and sd s of the settlement average A. The standardized error is
z = (A - m) / s. Model 0 assumes z ~ N(0, 1). H-002 replaces that with a distribution learned on
research data, per checkpoint:
  A  Student-t (unit variance, nu by maximum likelihood)
  B  empirical CDF of z
  C  Platt recalibration of Model 0's P(YES)
P(YES) = 1 - F((K - 0.005 - m) / s) for A and B.

Pure Python (no scipy). Research data only: rows must come from holdout.research_split.
"""
from __future__ import annotations

import bisect
import math
from dataclasses import dataclass, field

from kbot.research.h001 import log_loss

CANDIDATES = ("A", "B", "C")
TIE_ORDER = ("B", "A", "C")          # registered tie-break: B, then A
NU_GRID = [2.1, 2.25, 2.5, 2.75, 3, 3.5, 4, 4.5, 5, 6, 7, 8, 10, 12, 15, 20, 30, 50, 100, 1000]


# --- Student-t CDF (regularized incomplete beta, Numerical Recipes continued fraction) ----------
def _betacf(a: float, b: float, x: float) -> float:
    qab, qap, qam = a + b, a + 1.0, a - 1.0
    c, d = 1.0, 1.0 - qab * x / qap
    d = 1.0 / (d if abs(d) > 1e-300 else 1e-300)
    h = d
    for m in range(1, 300):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        d = 1.0 / (d if abs(d) > 1e-300 else 1e-300)
        c = 1.0 + aa / c if abs(c) > 1e-300 else 1e300
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        d = 1.0 / (d if abs(d) > 1e-300 else 1e-300)
        c = 1.0 + aa / c if abs(c) > 1e-300 else 1e300
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < 3e-14:
            break
    return h


def _betai(a: float, b: float, x: float) -> float:
    if x <= 0:
        return 0.0
    if x >= 1:
        return 1.0
    lbt = math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b) + a * math.log(x) + b * math.log(1 - x)
    if x < (a + 1) / (a + b + 2):
        return math.exp(lbt) * _betacf(a, b, x) / a
    return 1.0 - math.exp(lbt) * _betacf(b, a, 1 - x) / b


def t_cdf(x: float, nu: float) -> float:
    """CDF of the standard Student-t with nu degrees of freedom."""
    ib = _betai(nu / 2.0, 0.5, nu / (nu + x * x))
    return 1.0 - 0.5 * ib if x >= 0 else 0.5 * ib


def t_unitvar_cdf(x: float, nu: float) -> float:
    """CDF of a Student-t rescaled to variance 1 (requires nu > 2)."""
    return t_cdf(x * math.sqrt(nu / (nu - 2.0)), nu)


def t_unitvar_logpdf(x: float, nu: float) -> float:
    k = math.sqrt(nu / (nu - 2.0))
    y = x * k
    return (math.lgamma((nu + 1) / 2) - math.lgamma(nu / 2) - 0.5 * math.log(nu * math.pi)
            - (nu + 1) / 2 * math.log1p(y * y / nu) + math.log(k))


def fit_nu(zs: list[float]) -> float:
    zs = [z for z in zs if math.isfinite(z)]
    return max(NU_GRID, key=lambda nu: sum(t_unitvar_logpdf(z, nu) for z in zs))


# --- empirical CDF ---------------------------------------------------------------------------------
@dataclass
class Empirical:
    zs: list[float]

    @classmethod
    def fit(cls, zs: list[float]) -> Empirical:
        return cls(sorted(z for z in zs if math.isfinite(z)))

    def cdf(self, x: float) -> float:
        n = len(self.zs)
        # mid-rank with linear interpolation; bounded away from 0 and 1
        i = bisect.bisect_right(self.zs, x)
        if i == 0:
            return 0.5 / (n + 1)
        if i == n:
            return 1 - 0.5 / (n + 1)
        lo, hi = self.zs[i - 1], self.zs[i]
        frac = (x - lo) / (hi - lo) if hi > lo else 0.0
        return (i + frac) / (n + 1)


# --- Platt recalibration ------------------------------------------------------------------------------
def _logit(p: float) -> float:
    p = min(max(p, 1e-6), 1 - 1e-6)
    return math.log(p / (1 - p))


def fit_platt(ps: list[float], ys: list[int], iters: int = 50) -> tuple[float, float]:
    """Logistic regression y ~ sigmoid(a + b*logit(p)) by Newton's method."""
    xs = [_logit(p) for p in ps]
    a, b = 0.0, 1.0
    for _ in range(iters):
        ga = gb = haa = hab = hbb = 0.0
        for x, y in zip(xs, ys, strict=True):
            q = 1.0 / (1.0 + math.exp(-(a + b * x)))
            r = q - y
            w = q * (1 - q)
            ga += r
            gb += r * x
            haa += w
            hab += w * x
            hbb += w * x * x
        det = haa * hbb - hab * hab
        if abs(det) < 1e-12:
            break
        da = (hbb * ga - hab * gb) / det
        db = (haa * gb - hab * ga) / det
        a, b = a - da, b - db
        if abs(da) < 1e-10 and abs(db) < 1e-10:
            break
    return a, b


def platt(p: float, a: float, b: float) -> float:
    return 1.0 / (1.0 + math.exp(-(a + b * _logit(p))))


# --- rows and fitted models --------------------------------------------------------------------------
@dataclass
class ZRow:
    ticker: str
    day: str
    close_ms: int
    offset_s: int
    y: int
    p_market: float | None
    p0: float          # Model 0 P(YES)
    x: float           # (K - 0.005 - m) / s : the standardized threshold
    z: float | None    # realized (A - m) / s, None if s == 0


@dataclass
class Fitted:
    candidate: str
    per_offset: dict[int, object] = field(default_factory=dict)

    def p_yes(self, r: ZRow) -> float:
        prm = self.per_offset[r.offset_s]
        if self.candidate == "C":
            a, b = prm
            return platt(r.p0, a, b)
        if not math.isfinite(r.x):
            return r.p0
        if self.candidate == "A":
            return 1.0 - t_unitvar_cdf(r.x, prm)
        return 1.0 - prm.cdf(r.x)

    def to_json(self) -> dict:
        """Exact, reloadable representation (used to freeze the model for the holdout)."""
        per = {}
        for off, prm in self.per_offset.items():
            if self.candidate == "A":
                per[str(off)] = {"nu": prm}
            elif self.candidate == "B":
                per[str(off)] = {"zs": prm.zs}
            else:
                per[str(off)] = {"a": prm[0], "b": prm[1]}
        return {"candidate": self.candidate, "per_offset": per}

    @classmethod
    def from_json(cls, d: dict) -> Fitted:
        f = cls(d["candidate"])
        for off, prm in d["per_offset"].items():
            if f.candidate == "A":
                f.per_offset[int(off)] = prm["nu"]
            elif f.candidate == "B":
                f.per_offset[int(off)] = Empirical(list(prm["zs"]))
            else:
                f.per_offset[int(off)] = (prm["a"], prm["b"])
        return f

    def params(self) -> dict:
        out = {}
        for off, prm in self.per_offset.items():
            if self.candidate == "A":
                out[off] = {"nu": prm}
            elif self.candidate == "B":
                out[off] = {"n": len(prm.zs), "q01": prm.zs[len(prm.zs) // 100], "q99": prm.zs[-len(prm.zs) // 100 - 1]}
            else:
                out[off] = {"a": prm[0], "b": prm[1]}
        return out


def fit(candidate: str, rows: list[ZRow]) -> Fitted:
    f = Fitted(candidate)
    for off in sorted({r.offset_s for r in rows}):
        rs = [r for r in rows if r.offset_s == off]
        if candidate == "A":
            f.per_offset[off] = fit_nu([r.z for r in rs if r.z is not None])
        elif candidate == "B":
            f.per_offset[off] = Empirical.fit([r.z for r in rs if r.z is not None])
        elif candidate == "C":
            f.per_offset[off] = fit_platt([r.p0 for r in rs], [r.y for r in rs])
        else:
            raise ValueError(candidate)
    return f


def mean_log_loss(f: Fitted, rows: list[ZRow]) -> float:
    return sum(log_loss(f.p_yes(r), r.y) for r in rows) / len(rows)


def select(train: list[ZRow], valid: list[ZRow]) -> tuple[str, dict[str, float]]:
    scores = {c: mean_log_loss(fit(c, train), valid) for c in CANDIDATES}
    best = min(scores.values())
    winners = [c for c in TIE_ORDER if math.isclose(scores[c], best, rel_tol=0, abs_tol=1e-12)]
    return winners[0], scores
