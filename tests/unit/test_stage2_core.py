"""Stage 2 core: units, order book, BRTI settlement windows, market registry.

Uses two real fixtures recorded by the owner's recorder on 2026-11-29:
  * settlement_KXBTC15M-26NOV282345-45.json — BRTI 1 Hz ticks around the 23:45 ET close
    (official expiration value 59240.67, target 59262.06, result NO)
  * book_ticker_KXBTC15M-26NOV282345-45.jsonl.gz — 12 s of order-book + ticker messages
"""
import gzip
import json
from decimal import Decimal
from pathlib import Path

import pytest

from kbot.market.registry import Registry, check_market, outcome, rules_template_hash
from kbot.state.book import BookSet, OrderBook
from kbot.state.brti import BrtiSeries
from kbot.units import UnitError, complement, dec, on_grid, round2

FIX = Path(__file__).resolve().parents[1] / "fixtures"
D = Decimal


# --- units -----------------------------------------------------------------------------------
def test_units_refuse_float_and_convert():
    with pytest.raises(UnitError):
        dec(0.5)
    assert complement(D("0.3100")) == D("0.6900")
    assert round2(D("59240.665")) == D("59240.67")   # half-up
    assert round2(D("59240.664999")) == D("59240.66")


def test_on_grid_tapered_deci_cent():
    ranges = [{"start": "0.0000", "end": "0.1000", "step": "0.0010"},
              {"start": "0.1000", "end": "0.9000", "step": "0.0100"},
              {"start": "0.9000", "end": "1.0000", "step": "0.0010"}]
    assert on_grid(D("0.0050"), ranges) and on_grid(D("0.3100"), ranges) and on_grid(D("0.9950"), ranges)
    assert not on_grid(D("0.3150"), ranges)            # 0.001 step not allowed between 0.10 and 0.90
    assert on_grid(D("1.0000"), ranges) and not on_grid(D("1.0010"), ranges)


# --- order book --------------------------------------------------------------------------------
def _snap(yes, no):
    return {"market_ticker": "X", "yes_dollars_fp": [[p, s] for p, s in yes], "no_dollars_fp": [[p, s] for p, s in no]}


def test_book_quotes_from_bids_only():
    b = OrderBook("X")
    b.apply_snapshot(_snap([("0.3100", "10"), ("0.3000", "5")], [("0.6800", "7"), ("0.6700", "3")]))
    q = b.quote()
    assert (q.yes_bid, q.yes_bid_size, q.yes_ask, q.yes_ask_size) == (D("0.3100"), D("10"), D("0.3200"), D("7"))
    assert (q.no_bid, q.no_ask) == (D("0.6800"), D("0.6900"))
    assert b.usable


def test_book_deltas_add_remove_and_negative_invalidates():
    b = OrderBook("X")
    b.apply_snapshot(_snap([("0.3100", "10")], [("0.6800", "7")]))
    b.apply_delta({"price_dollars": "0.3100", "delta_fp": "-10.00", "side": "yes"})
    assert D("0.3100") not in b.yes
    b.apply_delta({"price_dollars": "0.3000", "delta_fp": "2.50", "side": "yes"})
    assert b.quote().yes_bid == D("0.3000")
    b.apply_delta({"price_dollars": "0.6800", "delta_fp": "-8.00", "side": "no"})   # below zero
    assert not b.valid and "negative" in b.invalid_reason


def test_book_use_yes_price_normalises_no_levels():
    b = OrderBook("X", use_yes_price=True)
    # with use_yes_price, a NO bid at NO price 0.68 is reported at YES price 0.32
    b.apply_snapshot(_snap([("0.3100", "10")], [("0.3200", "7")]))
    assert b.quote().yes_ask == D("0.3200") and D("0.6800") in b.no


def test_crossed_book_is_flagged_not_fatal():
    b = OrderBook("X")
    b.apply_snapshot(_snap([("0.3100", "10")], [("0.6800", "7")]))
    b.apply_delta({"price_dollars": "0.7000", "delta_fp": "1", "side": "no"})   # yes ask 0.30 < yes bid 0.31
    assert b.valid and b.crossed and not b.usable and b.crossed_events == 1
    b.apply_delta({"price_dollars": "0.7000", "delta_fp": "-1", "side": "no"})
    assert b.usable


def test_bookset_gap_invalidates_shared_sid_until_snapshot():
    bs = BookSet()
    bs.on_message({"type": "orderbook_snapshot", "sid": 2, "seq": 1, "msg": _snap([("0.3", "1")], [("0.6", "1")]) | {"market_ticker": "A"}})
    bs.on_message({"type": "orderbook_snapshot", "sid": 2, "seq": 2, "msg": _snap([("0.4", "1")], [("0.5", "1")]) | {"market_ticker": "B"}})
    bs.on_message({"type": "orderbook_delta", "sid": 2, "seq": 4,
                   "msg": {"market_ticker": "A", "price_dollars": "0.3", "delta_fp": "1", "side": "yes"}})
    assert bs.gaps == 1 and not bs.books["A"].valid and not bs.books["B"].valid
    bs.on_message({"type": "orderbook_snapshot", "sid": 2, "seq": 5, "msg": _snap([("0.3", "9")], [("0.6", "1")]) | {"market_ticker": "A"}})
    assert bs.books["A"].valid and not bs.books["B"].valid
    # duplicates are ignored
    before = dict(bs.books["A"].yes)
    bs.on_message({"type": "orderbook_delta", "sid": 2, "seq": 5,
                   "msg": {"market_ticker": "A", "price_dollars": "0.3", "delta_fp": "1", "side": "yes"}})
    assert bs.books["A"].yes == before and bs.dups == 1


def test_real_book_matches_kalshi_ticker_quotes():
    """Independent check of NO-leg pricing: our reconstructed best YES bid/ask must equal the
    yes_bid/yes_ask that Kalshi's own `ticker` channel reports."""
    bs = BookSet(use_yes_price=False)
    checked = 0
    with gzip.open(FIX / "book_ticker_KXBTC15M-26NOV282345-45.jsonl.gz", "rt") as f:
        for line in f:
            m = json.loads(json.loads(line)["raw"])
            bs.on_message(m)
            if m["type"] == "ticker":
                q = bs.books[m["msg"]["market_ticker"]].quote()
                assert q.yes_bid == dec(m["msg"]["yes_bid_dollars"])
                assert q.yes_ask == dec(m["msg"]["yes_ask_dollars"])
                checked += 1
    assert checked == 12 and bs.gaps == 0
    assert all(b.valid for b in bs.books.values())


# --- BRTI settlement window ------------------------------------------------------------------------
def _golden():
    fx = json.loads((FIX / "settlement_KXBTC15M-26NOV282345-45.json").read_text())
    s = BrtiSeries()
    for t, v in fx["ticks"]:
        s.add(t, v, "1hz")
    return fx, s


def test_golden_settlement_value_matches_kalshi():
    fx, s = _golden()
    w = s.window(fx["close_ms"])
    assert w.complete and w.n == 60
    assert w.value == D(fx["expected_expiration_value"])           # 59240.67, official
    assert outcome(w.value, D(fx["expected_target"])) == fx["expected_result"]


def test_window_excludes_tick_at_close_and_after():
    fx, s = _golden()
    T = fx["close_ms"]
    s.ticks[T] = D("1")            # absurd value at T must not matter
    s.ticks[T + 1000] = D("1")
    assert s.window(T).value == D(fx["expected_expiration_value"])
    s.ticks[T - 60_000] = D("1")   # but T-60 s IS in the window
    assert s.window(T).value != D(fx["expected_expiration_value"])


def test_incomplete_window_has_no_value_and_5hz_fills_gap():
    fx, s = _golden()
    T = fx["close_ms"]
    missing = T - 30_000
    v = s.ticks.pop(missing)
    w = s.window(T)
    assert not w.complete and w.value is None and w.missing_ms == [missing]
    s.add(missing + 200, "1", "5hz")       # sub-second 5 Hz values are ignored
    assert not s.window(T).complete
    s.add(missing, v, "5hz")               # whole-second 5 Hz value fills the gap
    w = s.window(T)
    assert w.complete and w.value == D(fx["expected_expiration_value"]) and w.sources == {"1hz": 59, "5hz": 1}


def test_source_priority_and_conflicts():
    s = BrtiSeries()
    s.add(1000, "100.00", "cf_history")
    s.add(1000, "100.50", "1hz")           # 1 Hz wins and the disagreement is recorded
    assert s.ticks[1000] == D("100.50") and s.source[1000] == "1hz" and len(s.conflicts) == 1
    s.add(1000, "100.50", "5hz")           # lower priority, same value: no conflict
    assert s.source[1000] == "1hz" and len(s.conflicts) == 1


def test_partial_final_minute():
    fx, s = _golden()
    T = fx["close_ms"]
    total, published, remaining = s.partial(T, now_ms=T - 30_500)   # 29 or 30 seconds published
    assert published == 30 and remaining == 30
    assert total == sum(s.ticks[t] for t in range(T - 60_000, T - 30_000, 1000))


def test_add_message_parses_websocket_frames():
    s = BrtiSeries()
    ok = s.add_message({"type": "cfbenchmarks_value", "msg": {"index_id": "BRTI",
                        "data": json.dumps({"time": 1795927440000, "value": "59240.10"})}})
    assert ok and s.ticks[1795927440000] == D("59240.10")
    assert not s.add_message({"type": "trade", "msg": {}})
    assert not s.add_message({"type": "cfbenchmarks_value", "msg": {"data": "not json"}})


# --- registry / settlement check -------------------------------------------------------------------
def _mk(ticker, open_iso, close_iso, **kw):
    m = {"ticker": ticker, "open_time": open_iso, "close_time": close_iso, "strike_type": "greater_or_equal"}
    return m | kw


def test_check_market_golden_and_target_chain():
    fx, s = _golden()
    reg = Registry()
    reg.upsert(_mk("KXBTC15M-26NOV282330-30", "2026-11-29T04:15:00Z", "2026-11-29T04:30:00Z",
                   expiration_value="59262.06", result="yes", floor_strike=59258.08))
    reg.upsert(_mk("KXBTC15M-26NOV282345-45", "2026-11-29T04:30:00Z", "2026-11-29T04:45:00Z"))
    reg.upsert(_mk("KXBTC15M-26NOV282345-45", "2026-11-29T04:30:00Z", "2026-11-29T04:45:00Z",
                   floor_strike=59262.06, expiration_value="59240.67", result="no"))   # settled snapshot merges in
    c = check_market(reg.markets["KXBTC15M-26NOV282345-45"], reg, s)
    assert c.status == "match" and c.computed == D("59240.67") and c.computed_result == "no"
    assert c.target_status == "chain_ok" and c.target_local == "local_incomplete"


def test_check_market_detects_mismatch_and_bad_chain():
    fx, s = _golden()
    reg = Registry()
    reg.upsert(_mk("S-PREV", "2026-11-29T04:15:00Z", "2026-11-29T04:30:00Z", expiration_value="59262.07"))
    reg.upsert(_mk("S-CUR", "2026-11-29T04:30:00Z", "2026-11-29T04:45:00Z",
                   floor_strike=59262.06, expiration_value="59240.68", result="no"))
    c = check_market(reg.markets["S-CUR"], reg, s)
    assert c.status == "mismatch" and c.target_status == "chain_mismatch"


def test_rules_template_hash_ignores_times_but_not_wording():
    a = rules_template_hash("If the simple average of the sixty seconds of CF Benchmarks' BRTI before 7:15 PM EST on "
                            "Nov 28, 2026 is at least ... before 7:00 PM EST on November 28, 2026", "rounded to 2 decimals")
    b = rules_template_hash("If the simple average of the sixty seconds of CF Benchmarks' BRTI before 11:45 PM EST on "
                            "Nov 28, 2026 is at least ... before 11:30 PM EST on November 28, 2026", "rounded to 2 decimals")
    c = rules_template_hash("If the median of the sixty seconds of CF Benchmarks' BRTI before 7:15 PM EST on "
                            "Nov 28, 2026 is at least ... before 7:00 PM EST on November 28, 2026", "rounded to 2 decimals")
    assert a == b and a != c


def test_empty_side_uses_kalshi_ticker_convention():
    b = OrderBook("X")
    b.apply_snapshot(_snap([("0.9990", "5")], []))
    assert b.quote().yes_ask is None and b.quote_kalshi() == (D("0.9990"), D("1"))
    b.apply_snapshot(_snap([], [("0.9990", "5")]))
    assert b.quote_kalshi() == (D("0"), D("0.0010"))


def test_non_book_sids_are_not_sequence_checked():
    bs = BookSet()
    bs.on_message({"type": "orderbook_snapshot", "sid": 2, "seq": 1, "msg": _snap([("0.3", "1")], [("0.6", "1")]) | {"market_ticker": "A"}})
    bs.on_message({"type": "ok", "sid": 3, "seq": 15363})      # trade sid reply seen in control file
    bs.on_message({"type": "ok", "sid": 3, "seq": 56477})
    bs.on_message({"type": "ok", "sid": 2, "seq": 2})          # book sid reply consumes a book seq
    bs.on_message({"type": "orderbook_delta", "sid": 2, "seq": 3,
                   "msg": {"market_ticker": "A", "price_dollars": "0.3", "delta_fp": "1", "side": "yes"}})
    assert bs.gaps == 0 and bs.books["A"].valid
