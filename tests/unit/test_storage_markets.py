import json

import zstandard as zstd

from kbot.recorder.markets import desired
from kbot.recorder.storage import MetaLog, RawWriter, iter_raw_lines, read_zst

HOUR_NS = 3_600_000_000_000


def _read_zst(path):
    with open(path, "rb") as f:
        return zstd.ZstdDecompressor().stream_reader(f, read_across_frames=True).read().decode()


def test_writer_roundtrip_rotation_and_manifest(tmp_path):
    w = RawWriter(tmp_path, "S1")
    t0 = 1_795_920_000_000_000_000 - (1_795_920_000_000_000_000 % HOUR_NS)
    w.write("trade", t0 + 1, b'{"a":1}\n')
    w.write("trade", t0 + 2, b'{"a":2}\n')
    w.flush()
    first = next((tmp_path / "raw").rglob("trade__S1.jsonl.zst"))
    assert _read_zst(first).splitlines() == ['{"a":1}', '{"a":2}']  # readable after flush, before close
    w.write("trade", t0 + HOUR_NS + 1, b'{"a":3}\n')  # next hour -> rotation closes the first file
    w.close_all()
    files = sorted((tmp_path / "raw").rglob("*.jsonl.zst"))
    assert len(files) == 2
    manifest = [json.loads(x) for x in (tmp_path / "raw" / "manifest.jsonl").read_text().splitlines()]
    assert [m["lines"] for m in manifest] == [2, 1]
    assert all(len(m["sha256"]) == 64 for m in manifest)
    assert w.total_lines == 3


def test_read_after_close_multiple_frames(tmp_path):
    w = RawWriter(tmp_path, "S2")
    t0 = 1_795_920_000_000_000_000 - (1_795_920_000_000_000_000 % HOUR_NS)
    for i in range(5):
        w.write("cfbenchmarks_value", t0 + i, json.dumps({"i": i}).encode() + b"\n")
        w.flush()                       # one block per flush, like the recorder's flusher
    w.close_all()
    path = next((tmp_path / "raw").rglob("cfbenchmarks_value__S2.jsonl.zst"))
    assert [r["i"] for r in iter_raw_lines(path)] == [0, 1, 2, 3, 4]


def test_interleaved_channels(tmp_path):
    """Several channel files open at once, writes interleaved, as in the live recorder."""
    w = RawWriter(tmp_path, "S4")
    t0 = 1_795_920_000_000_000_000 - (1_795_920_000_000_000_000 % HOUR_NS)
    channels = ["cfbenchmarks_value", "cfbenchmarks_value_5hz", "orderbook_delta", "trade", "control"]
    for i in range(300):
        ch = channels[i % len(channels)]
        w.write(ch, t0 + i, json.dumps({"ch": ch, "i": i}).encode() + b"\n")
        if i % 37 == 0:
            w.flush()
    w.close_all()
    for ch in channels:
        path = next((tmp_path / "raw").rglob(f"{ch}__S4.jsonl.zst"))
        recs = list(iter_raw_lines(path))
        assert [r["i"] for r in recs] == [i for i in range(300) if channels[i % len(channels)] == ch]
        assert {r["ch"] for r in recs} == {ch}


def test_read_after_crash_keeps_flushed_data(tmp_path):
    w = RawWriter(tmp_path, "S3")
    t0 = 1_795_920_000_000_000_000 - (1_795_920_000_000_000_000 % HOUR_NS)
    w.write("trade", t0, b'{"a":1}\n')
    w.flush()
    w.write("trade", t0 + 1, b'{"a":2}\n')  # never flushed: simulates a crash
    path = next((tmp_path / "raw").rglob("trade__S3.jsonl.zst"))
    assert read_zst(path).splitlines()[0] == b'{"a":1}'


def test_meta_events_have_ids(tmp_path):
    m = MetaLog(tmp_path, "S1")
    a = m.event("seq_gap", sid=1)
    b = m.event("seq_gap", sid=1)
    assert a["event_id"] != b["event_id"]
    lines = next((tmp_path / "raw" / "meta").glob("*.jsonl")).read_text().splitlines()
    assert len(lines) == 2 and json.loads(lines[0])["kind"] == "seq_gap"


def test_desired_window():
    mk = [
        {"ticker": "A", "open_time": "2026-11-29T03:00:00Z", "close_time": "2026-11-29T03:15:00Z"},
        {"ticker": "B", "open_time": "2026-11-29T03:15:00Z", "close_time": "2026-11-29T03:30:00Z"},
        {"ticker": "C", "open_time": "2026-11-29T04:00:00Z", "close_time": "2026-11-29T04:15:00Z"},
        {"ticker": "bad"},
    ]
    from kbot.recorder.markets import parse_ts
    t = parse_ts("2026-11-29T03:13:00Z")
    assert set(desired(mk, t, lead_s=180, after_s=120)) == {"A", "B"}
    t2 = parse_ts("2026-11-29T03:16:30Z")
    assert set(desired(mk, t2, lead_s=180, after_s=120)) == {"A", "B"}
    t3 = parse_ts("2026-11-29T03:17:30Z")
    assert set(desired(mk, t3, lead_s=180, after_s=120)) == {"B"}


def test_streaming_reader_matches_full_reader(tmp_path):
    """iter_zst_lines must equal read_zst for multi-frame files and truncated tails, at any chunk size."""
    from kbot.recorder.storage import iter_zst_lines
    w = RawWriter(tmp_path, "S9")
    t0 = 1_795_920_000_000_000_000 - (1_795_920_000_000_000_000 % HOUR_NS)
    for i in range(2000):
        w.write("orderbook_delta", t0 + i, json.dumps({"i": i, "pad": "x" * (i % 50)}).encode() + b"\n")
        if i % 97 == 0:
            w.flush()
    w.close_all()
    path = next((tmp_path / "raw").rglob("orderbook_delta__S9.jsonl.zst"))
    full = [ln for ln in read_zst(path).splitlines() if ln.strip()]
    for chunk in (7, 64, 1000, 1 << 20):
        assert list(iter_zst_lines(path, chunk=chunk)) == full
    data = path.read_bytes()
    cut = tmp_path / "cut.jsonl.zst"
    cut.write_bytes(data[: len(data) * 2 // 3])          # simulate a crash mid-file
    streamed = list(iter_zst_lines(cut, chunk=100))
    assert streamed and streamed == [ln for ln in read_zst(cut).splitlines() if ln.strip()][: len(streamed)]
    assert json.loads(streamed[0])["i"] == 0
