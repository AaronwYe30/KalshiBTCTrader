"""Stage 2 validators end to end on a synthetic data dir built from the REAL fixtures:
raw files written with the recorder's own RawWriter/MetaLog, then replayed and validated."""
import gzip
import json
from pathlib import Path

import pytest

from kbot.recorder.core import channel_for
from kbot.recorder.storage import MetaLog, RawWriter
from kbot.validate import validate_books, validate_settlements

pytestmark = pytest.mark.integration
FIX = Path(__file__).resolve().parents[1] / "fixtures"


def _write_raw(w: RawWriter, wall_ns: int, conn: str, raw: str):
    m = json.loads(raw)
    line = json.dumps({"recv_wall_ns": wall_ns, "recv_mono_ns": 0, "conn": conn, "session_id": "S", "raw": raw})
    w.write(channel_for(m.get("type")), wall_ns, line.encode() + b"\n")


def _market(ticker, open_iso, close_iso, **kw):
    return {"ticker": ticker, "open_time": open_iso, "close_time": close_iso, "strike_type": "greater_or_equal",
            "rules_primary": "If the simple average ... before 11:45 PM EST ...", "rules_secondary": "rounded to 2 dp"} | kw


def test_validate_settlements_on_recorded_layout(tmp_path):
    fx = json.loads((FIX / "settlement_KXBTC15M-26NOV282345-45.json").read_text())
    w = RawWriter(tmp_path, "S")
    meta = MetaLog(tmp_path, "S")
    for t, v in fx["ticks"]:
        raw = json.dumps({"type": "cfbenchmarks_value", "sid": 1, "seq": 1,
                          "msg": {"index_id": "BRTI", "data": json.dumps({"time": t, "value": v})}})
        _write_raw(w, t * 1_000_000 + 50_000_000, "reference", raw)
    w.close_all()
    meta.event("market_snapshot", phase="settled", market=_market(
        "KXBTC15M-26NOV282330-30", "2026-11-29T04:15:00Z", "2026-11-29T04:30:00Z",
        floor_strike=59258.08, expiration_value="59262.06", result="yes"))
    meta.event("market_snapshot", phase="settled", market=_market(
        "KXBTC15M-26NOV282345-45", "2026-11-29T04:30:00Z", "2026-11-29T04:45:00Z",
        floor_strike=59262.06, expiration_value="59240.67", result="no"))
    rep = validate_settlements(tmp_path)
    by = {c.ticker: c for c in rep.checks}
    assert by["KXBTC15M-26NOV282345-45"].status == "match"
    assert by["KXBTC15M-26NOV282345-45"].target_status == "chain_ok"
    assert by["KXBTC15M-26NOV282330-30"].status == "incomplete_capture"   # its window was not recorded
    assert rep.ok and rep.summary()["rules_variants"] == 1


def test_validate_books_on_recorded_layout(tmp_path):
    w = RawWriter(tmp_path, "S")
    meta = MetaLog(tmp_path, "S")
    with gzip.open(FIX / "book_ticker_KXBTC15M-26NOV282345-45.jsonl.gz", "rt") as f:
        for line in f:
            r = json.loads(line)
            _write_raw(w, r["recv_wall_ns"], "market", r["raw"])
    w.close_all()
    meta.event("market_snapshot", phase="first_seen", market=_market(
        "KXBTC15M-26NOV282345-45", "2026-11-29T04:30:00Z", "2026-11-29T04:45:00Z",
        price_ranges=[{"start": "0.0000", "end": "0.1000", "step": "0.0010"},
                      {"start": "0.1000", "end": "0.9000", "step": "0.0100"},
                      {"start": "0.9000", "end": "1.0000", "step": "0.0010"}]))
    res = validate_books(tmp_path)
    v = res["markets"]["KXBTC15M-26NOV282345-45"]
    assert res["seq_gaps"] == 0 and v["ticker_checks"] == 12 and v["near_rate"] == 1.0
    assert v["off_grid"] == 0 and v["checks_while_invalid"] == 0
