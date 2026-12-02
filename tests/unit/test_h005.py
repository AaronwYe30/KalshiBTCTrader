"""H-005 one-time evaluator: guards and fee rounding (no real data needed)."""
import os

import pytest

from kbot.research import h005

FEB = h005._ms(2027, 2, 1, 3)


def _setup(tmp_path, register=True):
    repo, data = tmp_path / "repo", tmp_path / "data"
    (repo / "docs").mkdir(parents=True)
    (repo / "docs" / "RESEARCH_LOG.md").write_text("# log\n" + ("\n## H-005 test\n" if register else ""))
    (data / "derived" / "h005").mkdir(parents=True)
    return str(repo), str(data)


def test_fee_rounding():
    assert h005.fee_rounded(0.36) == pytest.approx(0.017)     # 0.07*10*0.36*0.64 = 0.16128 -> $0.17 / 10
    assert h005.fee_rounded(0.5) == pytest.approx(0.018)      # 0.175 -> $0.18 / 10
    assert h005.fee_exact(0.5) == pytest.approx(0.0175)


def test_refuses_without_flag_and_before_february(tmp_path):
    repo, data = _setup(tmp_path)
    with pytest.raises(h005.H005Refused, match="runs-once"):
        h005.holdout_evaluate(repo, data, confirm=False)
    with pytest.raises(h005.H005Refused, match="not complete"):
        h005.holdout_evaluate(repo, data, confirm=True, now_ms=h005._ms(2027, 1, 31, 23))


def test_refuses_unregistered_and_wrong_model(tmp_path):
    repo, data = _setup(tmp_path, register=False)
    with pytest.raises(h005.H005Refused, match="not registered"):
        h005.holdout_evaluate(repo, data, confirm=True, now_ms=FEB)
    repo, data = _setup(tmp_path / "b")
    with open(os.path.join(data, "derived", "h005", h005.FROZEN_NAME), "w") as fh:
        fh.write("{}")
    with pytest.raises(h005.H005Refused, match="sha256"):
        h005.holdout_evaluate(repo, data, confirm=True, now_ms=FEB)


def test_research_check_refuses_holdout_dates(tmp_path):
    with pytest.raises(h005.H005Refused, match="research period E"):
        h005.research_check(str(tmp_path), h005._ms(2027, 1, 1), h005._ms(2027, 1, 5))
    with pytest.raises(h005.H005Refused, match="research period E"):
        h005.research_check(str(tmp_path), h005._ms(2026, 11, 20), h005._ms(2026, 11, 30))


def test_frozen_hash_constant_matches_committed_copy():
    here = os.path.dirname(__file__)
    p = os.path.join(here, "..", "..", "docs", "research", "h005", h005.FROZEN_NAME)
    import hashlib
    assert hashlib.sha256(open(p, "rb").read()).hexdigest() == h005.FROZEN_SHA256
