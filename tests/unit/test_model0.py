import random
from decimal import Decimal as D

import pytest

from kbot.models.model0 import p_yes, realized_sigma, remaining_offsets, sum_min_matrix


def test_sum_min_matrix_matches_bruteforce():
    d = [0.5, 1.0, 3.0, 7.5]
    assert sum_min_matrix(d) == pytest.approx(sum(min(a, b) for a in d for b in d))


def test_offsets_before_and_during_window():
    assert remaining_offsets(600, 0)[0] == 540 and remaining_offsets(600, 0)[-1] == 599 and len(remaining_offsets(600, 0)) == 60
    r = remaining_offsets(30, 30)          # 30 s to close, 30 window values published
    assert len(r) == 30 and r[0] == 0 and r[-1] == 29


def test_at_the_money_is_near_half_and_ties_favor_yes():
    out = p_yes(D("60000.00"), D("60000.00"), 600, sigma=5.0)
    assert 0.5 < out.p_yes < 0.51            # threshold is K - 0.005, so slightly above 0.5


def test_monotonic_in_spot_and_time():
    lo = p_yes(D("59990"), D("60000"), 600, 5.0).p_yes
    hi = p_yes(D("60010"), D("60000"), 600, 5.0).p_yes
    near = p_yes(D("60010"), D("60000"), 90, 5.0).p_yes
    assert lo < 0.5 < hi < near              # less time left => more confident


def test_fully_published_window_is_certain():
    total = D("59240.67") * 60
    assert p_yes(D("1"), D("59240.67"), 0, 5.0, published_sum=total, published=60).p_yes == 1.0
    assert p_yes(D("1"), D("59240.68"), 0, 5.0, published_sum=total, published=60).p_yes == 0.0


def test_variance_matches_monte_carlo():
    random.seed(7)
    sigma, tau = 4.0, 75.0
    out = p_yes(D("60000"), D("60003"), tau, sigma)
    offs = remaining_offsets(tau, 0)
    hits = 0
    n = 20000
    for _ in range(n):
        s, t_prev, total = 60000.0, 0.0, 0.0
        for d in offs:
            s += random.gauss(0, sigma * (d - t_prev) ** 0.5)
            t_prev = d
            total += s
        hits += (total / 60) >= 60003 - 0.005
    assert hits / n == pytest.approx(out.p_yes, abs=0.015)


def test_realized_sigma():
    vals = [D(str(60000 + (i % 2) * 2)) for i in range(11)]   # +2, -2, +2 ...
    assert realized_sigma(vals) == pytest.approx(2.108, abs=0.01)
