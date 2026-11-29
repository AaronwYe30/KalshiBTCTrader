import math
import random

import pytest

from kbot.research.h002 import (
    Empirical,
    Fitted,
    ZRow,
    fit,
    fit_nu,
    fit_platt,
    platt,
    select,
    t_cdf,
    t_unitvar_cdf,
    t_unitvar_logpdf,
)
from kbot.research.h002_run import SPLIT_MS, split
from kbot.research.holdout import RESEARCH_P


def _phi(x):
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def test_t_cdf_known_values():
    assert t_cdf(0, 5) == pytest.approx(0.5)
    assert t_cdf(1.0, 1) == pytest.approx(0.5 + math.atan(1.0) / math.pi, abs=1e-9)   # Cauchy
    assert t_cdf(2.015, 5) == pytest.approx(0.95, abs=5e-4)                              # table value
    assert t_cdf(-2.015, 5) == pytest.approx(0.05, abs=5e-4)
    assert t_unitvar_cdf(1.3, 1000) == pytest.approx(_phi(1.3), abs=1e-3)               # large nu -> normal


def test_t_unitvar_density_integrates_to_one_and_has_fat_tails():
    xs = [i / 100 for i in range(-3000, 3001)]
    area = sum(math.exp(t_unitvar_logpdf(x, 4)) for x in xs) / 100
    assert area == pytest.approx(1.0, abs=2e-3)
    assert 1 - t_unitvar_cdf(3, 4) > 1 - _phi(3)        # more mass beyond 3 sd than a normal


def test_fit_nu_recovers_heavy_tails():
    rng = random.Random(5)
    heavy = []
    for _ in range(4000):                                # t(3) samples via normal / sqrt(chi2/3)
        z = rng.gauss(0, 1)
        c = sum(rng.gauss(0, 1) ** 2 for _ in range(3)) / 3
        heavy.append(z / math.sqrt(c) / math.sqrt(3))    # rescaled to unit variance
    normal = [rng.gauss(0, 1) for _ in range(4000)]
    assert fit_nu(heavy) <= 5 and fit_nu(normal) >= 20


def test_empirical_cdf_monotone_and_bounded():
    e = Empirical.fit([0.5, -1.0, 2.0, 0.0])
    vals = [e.cdf(x) for x in (-5, -1, -0.5, 0, 0.25, 2, 5)]
    assert vals == sorted(vals) and 0 < vals[0] and vals[-1] < 1


def test_platt_recovers_known_recalibration():
    rng = random.Random(9)
    ps, ys = [], []
    for _ in range(6000):
        p = rng.uniform(0.02, 0.98)
        true = platt(p, 0.2, 0.6)                        # overconfident raw p -> shrink
        ps.append(p)
        ys.append(1 if rng.random() < true else 0)
    a, b = fit_platt(ps, ys)
    assert a == pytest.approx(0.2, abs=0.1) and b == pytest.approx(0.6, abs=0.08)


def _zrows(n=3000, nu=3, seed=1, start=RESEARCH_P[0]):
    """Synthetic rows where the true error is fat-tailed: candidates A/B should beat a normal."""
    rng = random.Random(seed)
    rows = []
    for i in range(n):
        x = rng.uniform(-3, 3)
        z = rng.gauss(0, 1) / math.sqrt(sum(rng.gauss(0, 1) ** 2 for _ in range(nu)) / nu) / math.sqrt(nu / (nu - 2))
        y = 1 if z >= x else 0
        p0 = 1 - 0.5 * (1 + math.erf(x / math.sqrt(2)))
        rows.append(ZRow(f"T{i}", "d", start + i * 900_000, 30, y, 0.5, p0, x, z))
    return rows


def test_fat_tail_candidates_beat_normal_on_fat_tailed_data():
    rows = _zrows()
    train, valid = rows[:2000], rows[2000:]
    winner, scores = select(train, valid)
    base = sum(-math.log(max(min(r.p0 if r.y else 1 - r.p0, 0.999), 0.001)) for r in valid) / len(valid)
    assert min(scores["A"], scores["B"]) < base
    assert winner in ("A", "B", "C")


def test_tie_break_prefers_B_then_A(monkeypatch):
    import kbot.research.h002 as h
    monkeypatch.setattr(h, "mean_log_loss", lambda f, rows: 0.3)
    assert select(_zrows(50), _zrows(50))[0] == "B"


def test_infinite_threshold_falls_back_to_model0():
    f = fit("B", _zrows(200))
    r = ZRow("x", "d", 0, 30, 1, 0.5, 0.97, math.inf, None)
    assert f.p_yes(r) == 0.97
    assert isinstance(f, Fitted)


def test_split_is_inside_research_period_only():
    assert RESEARCH_P[0] < SPLIT_MS < RESEARCH_P[1]
    rows = _zrows(10, start=SPLIT_MS - 5 * 900_000)
    a, b = split(rows)
    assert len(a) == 5 and len(b) == 5
