import json
import random
from decimal import Decimal as D

import pytest

from kbot.research.h001 import Row, day_block_bootstrap, features_at, log_loss, select_window
from kbot.research.h001_run import research_markets
from kbot.research.holdout import (
    HOLDOUT_P,
    RESEARCH_E,
    RESEARCH_P,
    HoldoutViolation,
    assert_not_holdout,
    is_holdout,
    research_split,
)
from kbot.research.trades import endpoint_for

CLOSE = 1_790_179_200_000      # 2026-09-23T16:00:00Z, research period


# --- holdout guard ---------------------------------------------------------------------------
def test_holdout_boundaries():
    assert not is_holdout(RESEARCH_P[1] - 1)          # Oct 31 23:59:59.999 is research
    assert is_holdout(HOLDOUT_P[0]) and is_holdout(HOLDOUT_P[1] - 1)
    assert not is_holdout(HOLDOUT_P[1])               # Nov 29 is not Holdout P
    with pytest.raises(HoldoutViolation):
        assert_not_holdout(HOLDOUT_P[0] + 1)
    assert RESEARCH_E[0] >= HOLDOUT_P[1]              # D-028: no overlap


def test_research_split_never_returns_holdout_and_rejects_overlapping_period():
    items = [RESEARCH_P[0], RESEARCH_P[1] - 1, HOLDOUT_P[0], HOLDOUT_P[1] - 1]
    assert research_split(items, lambda x: x) == items[:2]
    with pytest.raises(HoldoutViolation):
        research_split(items, lambda x: x, period=(RESEARCH_P[0], HOLDOUT_P[0] + 1))


def test_research_markets_from_file_excludes_holdout(tmp_path):
    p = tmp_path / "kalshi" / "markets"
    p.mkdir(parents=True)
    def m(tk, close):
        return {"ticker": tk, "open_time": "2026-10-01T00:00:00Z", "close_time": close, "floor_strike": 1,
                "expiration_value": "2", "result": "yes", "strike_type": "greater_or_equal"}
    rows = [m("R", "2026-10-15T00:15:00Z"), m("H", "2026-11-15T00:15:00Z"), m("L", "2026-11-29T00:15:00Z")]
    (p / "KXBTC15M.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    assert [x.ticker for x in research_markets(tmp_path)] == ["R"]


def test_trades_endpoint_by_cutoff():
    cut = 1_790_640_000     # 2026-09-29
    assert endpoint_for(cut - 1, cut) == "/historical/trades" and endpoint_for(cut, cut) == "/markets/trades"


# --- features: no look-ahead, gaps -----------------------------------------------------------------
def _ticks(seed=1, start=CLOSE - 70 * 60_000, end=CLOSE + 5_000, base=60000.0):
    rng = random.Random(seed)
    d, v = {}, base
    for ms in range(start, end, 1000):
        v += rng.gauss(0, 3)
        d[ms] = D(f"{v:.2f}")
    return d


def test_features_use_only_values_before_the_checkpoint():
    d = _ticks()
    target = d[CLOSE - 15 * 60_000 - 60_000]
    p1, note = features_at(d.get, CLOSE, 30, target)
    assert note is None and set(p1) == {5, 15, 60}
    d2 = dict(d)
    d2[CLOSE - 30_000] = D("1")          # value stamped AT the checkpoint must not matter
    for ms in range(CLOSE - 29_000, CLOSE + 5000, 1000):
        d2[ms] = D("1")                   # nor anything after it
    p2, _ = features_at(d2.get, CLOSE, 30, target)
    assert p1 == p2
    d3 = dict(d)
    d3[CLOSE - 31_000] = D("1")          # but the last value before it does
    assert features_at(d3.get, CLOSE, 30, target)[0] != p1


def test_features_flag_gaps():
    d = _ticks()
    target = D("60000")
    w = dict(d)
    del w[CLOSE - 45_000]                 # a published window value is missing
    assert features_at(w.get, CLOSE, 30, target) == ({}, "window_gap")
    s = {k: v for k, v in d.items() if k > CLOSE - 30 * 60_000}  # only 30 min of history
    assert features_at(s.get, CLOSE, 120, target)[1] == "sigma_gap_60"


# --- scoring ----------------------------------------------------------------------------------------
def test_log_loss_and_clipping():
    assert log_loss(0.5, 1) == pytest.approx(0.693147, abs=1e-6)
    assert log_loss(1.0, 0) == pytest.approx(-__import__("math").log(0.001))


def _rows(model_edge=0.0, n_days=20, per_day=50, seed=3):
    rng = random.Random(seed)
    rows = []
    for d in range(n_days):
        for i in range(per_day):
            q = rng.uniform(0.2, 0.8)
            y = 1 if rng.random() < q else 0
            pm = min(max(q + rng.gauss(0, 0.08), 0.01), 0.99)
            pmodel = min(max(q + rng.gauss(0, 0.08) * (1 - model_edge), 0.01), 0.99)
            rows.append(Row(f"T{d}-{i}", f"day{d}", 30, y, pm, {5: pmodel, 15: pmodel, 60: pmodel}))
    return rows


def test_bootstrap_detects_a_clearly_better_model_and_is_deterministic():
    rows = _rows(model_edge=0.9)
    c1 = day_block_bootstrap(rows, 15, 30, resamples=2000)
    c2 = day_block_bootstrap(rows, 15, 30, resamples=2000)
    assert c1 == c2 and c1.diff > 0 and c1.ci_low > 0 and c1.n_days == 20


def test_bootstrap_no_edge_ci_straddles_zero():
    rows = _rows(model_edge=0.0, seed=11)
    c = day_block_bootstrap(rows, 15, 30, resamples=2000)
    assert c.ci_low < 0 < c.ci_high


def test_bootstrap_excludes_rows_without_market_price():
    rows = _rows(n_days=3, per_day=10)
    for r in rows[:10]:
        r.p_market = None
    assert day_block_bootstrap(rows, 15, 30, resamples=100).n == 20


def test_select_window_rule_and_tie_break():
    rows = [Row("a", "d", 30, 1, 0.5, {5: 0.6, 15: 0.7, 60: 0.8}), Row("b", "d", 30, 0, 0.5, {5: 0.4, 15: 0.3, 60: 0.2})]
    assert select_window(rows)[0] == 60
    tie = [Row("a", "d", 30, 1, 0.5, {5: 0.7, 15: 0.7, 60: 0.7})]
    assert select_window(tie)[0] == 15
    rows.append(Row("c", "d", 30, 1, 0.5, {5: 0.9}))          # incomplete rows are ignored by selection
    assert select_window(rows)[0] == 60
