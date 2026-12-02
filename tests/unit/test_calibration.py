"""Market calibration study (D-033): buckets, fee, holdout exclusion, bias detection."""
import random

import pytest

from kbot.research.calibration import Obs, bucket_label, bucket_of, build_obs, calibrate, summary, taker_fee
from kbot.research.holdout import HoldoutViolation  # noqa: F401  (import check: guard module present)


def test_buckets_and_fee():
    assert bucket_of(0.0) == 0
    assert bucket_of(0.019) == 0
    assert bucket_of(0.02) == 1
    assert bucket_of(0.5) == 7
    assert bucket_of(0.999) == 13
    assert bucket_of(1.0) == 13
    assert bucket_label(7) == "0.50-0.60"
    assert taker_fee(0.5) == pytest.approx(0.0175)
    assert taker_fee(0.95) == pytest.approx(0.07 * 0.95 * 0.05)


def _market(ticker, close, result):
    return {"ticker": ticker, "close_time": close, "result": result}


def test_build_obs_uses_research_period_only():
    markets = [
        _market("A", "2026-10-15T12:00:00Z", "yes"),      # research P
        _market("B", "2026-11-10T12:00:00Z", "no"),       # Holdout P: must be excluded
        _market("C", "2027-01-05T12:00:00Z", "yes"),      # Holdout E: must be excluded
        _market("D", "2026-10-15T12:15:00Z", "void"),     # not settled yes/no
    ]
    trades = {(t, 600): {"yes_price": "0.6000"} for t in "ABCD"}
    obs, notes = build_obs(markets, trades, offsets=(600, 300))
    assert [o.ticker for o in obs] == ["A"]
    assert obs[0].y == 1 and obs[0].price == 0.6 and obs[0].day == "2026-10-15"
    assert notes["markets"] == 1 and notes["no_trade"] == 1      # A has no 300 s trade


def _synthetic(true_shift: float, n_days: int = 30, per_day: int = 60, seed: int = 1):
    rng = random.Random(seed)
    out = []
    for d in range(n_days):
        for _ in range(per_day):
            p = rng.uniform(0.90, 0.95)                # bucket 0.90-0.95
            y = 1 if rng.random() < p + true_shift else 0
            out.append(Obs("X", f"2026-10-{d + 1:02d}", 60, p, y))
    return out


def test_calibrated_market_is_not_flagged():
    cells = calibrate(_synthetic(0.0), resamples=500, offsets=(60,))
    assert len(cells) == 1 and not cells[0].significant


def test_biased_market_is_flagged_with_side_and_fee():
    cells = calibrate(_synthetic(-0.06), resamples=500, offsets=(60,))   # favourites win less than priced
    c = cells[0]
    assert c.significant and c.side == "NO" and c.gap < 0
    assert c.after_fee == pytest.approx(abs(c.gap) - c.fee)
    s = summary(cells, 0.99)
    assert s["significant"] == 1 and s["expected_by_chance"] == pytest.approx(0.01)


def test_small_cells_are_skipped():
    obs = _synthetic(0.0, n_days=2, per_day=5)
    assert calibrate(obs, resamples=100, min_n=30, offsets=(60,)) == []
