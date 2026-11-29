import json
import random
from datetime import UTC, datetime, timedelta

import pytest

from kbot.cfcache import HOUR_MS, save_hour
from kbot.research.h002 import Empirical, Fitted, ZRow
from kbot.research.holdout_eval import HoldoutLocked, check_preconditions, evaluate, lock_path
from kbot.research.trades import OFFSETS_S, cache_path

LOG = """# Research log

## H-001 — x
**Holdout result:** —

---

## H-002 — y
**Holdout result:** —
"""


def _repo(tmp_path, accepted=True):
    (tmp_path / "docs").mkdir(parents=True, exist_ok=True)
    dec = "- D-030 Stage 1 accepted by the owner\n- D-031 Stage 2 accepted by the owner\n" if accepted else "- nothing\n"
    (tmp_path / "docs" / "DECISIONS.md").write_text(dec)
    (tmp_path / "docs" / "RESEARCH_LOG.md").write_text(LOG)
    return tmp_path


def _frozen(data_dir, model=True):
    p = data_dir / "derived" / "h002"
    p.mkdir(parents=True, exist_ok=True)
    body = {"selected": "C"}
    if model:
        body["frozen_model"] = Fitted.from_json(
            {"candidate": "C", "per_offset": {str(o): {"a": 0.0, "b": 0.9} for o in OFFSETS_S}}).to_json()
    (p / "frozen_20261130T000000Z.json").write_text(json.dumps(body))


def _iso(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _holdout_data(data_dir, n_markets=8):
    """Synthetic Holdout P markets (Nov 10) with CF ticks and settlement values."""
    rng = random.Random(4)
    start = datetime(2026, 11, 10, 0, 0, tzinfo=UTC)
    t0 = int(start.timestamp() * 1000) - HOUR_MS
    ticks, v = {}, 60000.0
    for ms in range(t0, t0 + (n_markets // 4 + 3) * HOUR_MS, 1000):
        v += rng.gauss(0, 3)
        ticks[ms] = round(v, 2)
    for h in range(t0, t0 + (n_markets // 4 + 3) * HOUR_MS, HOUR_MS):
        save_hour(data_dir / "cf", h, [{"time": ms, "value": f"{ticks[ms]:.2f}"} for ms in range(h, h + HOUR_MS, 1000)])
    mk = []
    for i in range(n_markets):
        o = start + timedelta(minutes=15 * i)
        c = o + timedelta(minutes=15)
        om, cm = int(o.timestamp() * 1000), int(c.timestamp() * 1000)
        k = round(sum(ticks[t] for t in range(om - 60000, om, 1000)) / 60, 2)
        a = round(sum(ticks[t] for t in range(cm - 60000, cm, 1000)) / 60, 2)
        mk.append({"ticker": f"KXBTC15M-T{i}", "open_time": _iso(o), "close_time": _iso(c), "floor_strike": k,
                   "expiration_value": f"{a:.2f}", "result": "yes" if a >= k else "no", "strike_type": "greater_or_equal"})
    p = data_dir / "kalshi" / "markets"
    p.mkdir(parents=True, exist_ok=True)
    (p / "KXBTC15M.jsonl").write_text("".join(json.dumps(m) + "\n" for m in mk))
    return mk


def _fake_download(data_dir, calls):
    def f(markets):
        calls.append(len(markets))
        p = cache_path(data_dir, "KXBTC15M")
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(p, "a") as fh:
            for m in markets:
                for off in OFFSETS_S:
                    fh.write(json.dumps({"ticker": m.ticker, "offset_s": off, "checkpoint_s": m.close_ms // 1000 - off,
                                         "yes_price": "0.5000", "created_time": "x"}) + "\n")
    return f


def test_preconditions_each_lock_refuses(tmp_path):
    data = tmp_path / "data"
    _frozen(data)
    with pytest.raises(HoldoutLocked, match="runs-once"):
        check_preconditions(_repo(tmp_path), data, confirm=False)
    with pytest.raises(HoldoutLocked, match="Stage"):
        check_preconditions(_repo(tmp_path, accepted=False), data, confirm=True)
    lock_path(data).parent.mkdir(parents=True)
    lock_path(data).write_text("{}")
    with pytest.raises(HoldoutLocked, match="already"):
        check_preconditions(_repo(tmp_path), data, confirm=True)


def test_preconditions_need_exact_frozen_model(tmp_path):
    data = tmp_path / "data"
    with pytest.raises(HoldoutLocked, match="no frozen"):
        check_preconditions(_repo(tmp_path), data, confirm=True)
    _frozen(data, model=False)
    with pytest.raises(HoldoutLocked, match="exact model"):
        check_preconditions(_repo(tmp_path), data, confirm=True)


def test_failed_download_does_not_use_up_the_run(tmp_path):
    repo, data = _repo(tmp_path), tmp_path / "data"
    _frozen(data)
    _holdout_data(data)

    def broken(_m):
        raise ConnectionError("wifi")
    with pytest.raises(ConnectionError):
        evaluate(repo, data, confirm=True, download_trades=broken, resamples=200)
    assert not lock_path(data).exists()


def test_full_run_records_results_and_cannot_run_twice(tmp_path):
    repo, data = _repo(tmp_path), tmp_path / "data"
    _frozen(data)
    mk = _holdout_data(data)
    calls = []
    res = evaluate(repo, data, confirm=True, download_trades=_fake_download(data, calls), resamples=200)
    assert calls == [len(mk)] and res["markets"] == len(mk)
    assert set(res) >= {"H-001", "H-002"} and res["H-001"]["level"] == 0.99 and res["H-002"]["level"] == 0.995
    log = (repo / "docs" / "RESEARCH_LOG.md").read_text()
    assert "**Holdout result:** —" not in log and log.count("**Holdout result (") == 2
    assert log.index("## H-001") < log.index("Holdout result (") < log.index("## H-002")
    assert (data / "derived" / "holdout" / "P_result.json").exists()
    with pytest.raises(HoldoutLocked, match="already"):
        evaluate(repo, data, confirm=True, download_trades=_fake_download(data, calls), resamples=200)


def test_fitted_json_roundtrip_all_candidates():
    r = ZRow("x", "d", 0, 30, 1, 0.5, 0.8, -0.7, 0.1)
    for f in (Fitted("A", {30: 4.0}), Fitted("B", {30: Empirical([-1.0, 0.0, 0.5, 2.0])}), Fitted("C", {30: (0.1, 0.8)})):
        g = Fitted.from_json(json.loads(json.dumps(f.to_json())))
        assert g.p_yes(r) == f.p_yes(r)
