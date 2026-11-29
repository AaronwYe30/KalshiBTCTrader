from pathlib import Path

from hypothesis import given
from hypothesis import strategies as st

from kbot.recorder.core import ClockWatch, SeqTracker, channel_for, hour_key, raw_path


def test_seq_in_order_no_events():
    t = SeqTracker()
    assert all(t.observe(1, s) is None for s in range(1, 100))


def test_seq_gap_detected_and_resumes():
    t = SeqTracker()
    t.observe(1, 1)
    t.observe(1, 2)
    ev = t.observe(1, 5)
    assert ev and ev.kind == "gap" and (ev.prev, ev.seq) == (2, 5)
    assert t.observe(1, 6) is None


def test_seq_duplicate_and_out_of_order():
    t = SeqTracker()
    t.observe(1, 10)
    assert t.observe(1, 10).kind == "dup"
    assert t.observe(1, 9).kind == "dup"
    assert t.observe(1, 11) is None


def test_seq_snapshot_resets_baseline():
    t = SeqTracker()
    t.observe(1, 1)
    t.observe(1, 2)
    assert t.observe(1, 1, is_snapshot=True) is None
    assert t.observe(1, 2) is None


def test_seq_independent_sids_and_reset():
    t = SeqTracker()
    t.observe(1, 1)
    t.observe(2, 100)
    assert t.observe(2, 101) is None
    t.reset()
    assert t.observe(1, 50) is None  # first after reset is a new baseline


@given(st.lists(st.integers(min_value=1, max_value=10_000), min_size=1, max_size=200))
def test_seq_never_misses_a_gap(seqs):
    t = SeqTracker()
    gaps = 0
    expected = 0
    last = None
    for s in seqs:
        ev = t.observe(7, s)
        if last is not None and s > last and s != last + 1:
            expected += 1
        if ev and ev.kind == "gap":
            gaps += 1
        if last is None or s > last:
            last = s
    assert gaps == expected


def test_clock_sleep_and_stall():
    cw = ClockWatch(threshold_s=5)
    assert cw.tick(1000.0, 10.0) is None
    assert cw.tick(1001.0, 11.0) is None
    ev = cw.tick(1601.0, 12.0)  # wall jumped 600 s, monotonic 1 s => sleep
    assert ev and ev.kind == "sleep"
    ev = cw.tick(1621.0, 32.0)  # both jumped 20 s => loop stall
    assert ev and ev.kind == "stall"
    assert cw.tick(1622.0, 33.0) is None


def test_channel_routing():
    assert channel_for("orderbook_snapshot") == "orderbook_delta"
    assert channel_for("orderbook_delta") == "orderbook_delta"
    assert channel_for("cfbenchmarks_value_5hz") == "cfbenchmarks_value_5hz"
    assert channel_for("market_lifecycle_v2") == "lifecycle"
    assert channel_for("something_new") == "other"
    assert channel_for(None) == "other"


def test_raw_path_and_hour_key():
    ns = 1_795_922_100_000_000_000  # 2026-11-29T03:15:00Z
    p = raw_path(Path("/d"), "trade", ns, "S1")
    assert str(p) == "/d/raw/2026-11-29/03/trade__S1.jsonl.zst"
    assert hour_key(ns) == hour_key(ns + 44 * 60 * 10**9)
    assert hour_key(ns) != hour_key(ns + 46 * 60 * 10**9)
