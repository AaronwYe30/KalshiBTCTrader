"""Spot recorder pure logic (D-031): routing, subscribe message, ticker ordering, file output."""
import json

from kbot.recorder.spot import SpotRecorder, TickerOrder, spot_channel_for, subscribe_message
from kbot.recorder.storage import iter_raw_lines


def test_channel_routing():
    assert spot_channel_for("ticker") == "coinbase_ticker"
    assert spot_channel_for("heartbeat") == "coinbase_heartbeat"
    assert spot_channel_for("subscriptions") == "coinbase_control"
    assert spot_channel_for("error") == "coinbase_control"
    assert spot_channel_for("something_new") == "coinbase_other"
    assert spot_channel_for(None) == "coinbase_other"


def test_subscribe_message_shape():
    m = subscribe_message(("BTC-USD",))
    assert m["type"] == "subscribe"
    assert {c["name"] for c in m["channels"]} == {"ticker", "heartbeat"}
    assert all(c["product_ids"] == ["BTC-USD"] for c in m["channels"])


def test_ticker_order_allows_jumps_flags_backwards():
    t = TickerOrder()
    assert t.observe("BTC-USD", 100) is False
    assert t.observe("BTC-USD", 250) is False      # jumps are normal (shared sequence)
    assert t.observe("BTC-USD", 250) is True       # duplicate
    assert t.observe("BTC-USD", 200) is True       # out of order
    assert t.observe("ETH-USD", 1) is False        # per product
    t.reset()
    assert t.observe("BTC-USD", 5) is False


def test_handle_writes_under_data_spot(tmp_path):
    rec = SpotRecorder(tmp_path)
    tick = {"type": "ticker", "sequence": 10, "product_id": "BTC-USD", "price": "91234.56",
            "best_bid": "91234.55", "best_ask": "91234.57", "time": "2026-11-30T12:00:00.000001Z",
            "trade_id": 1, "last_size": "0.01"}
    rec.handle(json.dumps(tick), 1_796_000_000_000_000_000, 1)
    rec.handle(json.dumps({"type": "heartbeat", "sequence": 11, "last_trade_id": 1, "product_id": "BTC-USD",
                           "time": "2026-11-30T12:00:00Z"}), 1_796_000_000_100_000_000, 2)
    rec.handle(json.dumps({**tick, "sequence": 9}), 1_796_000_000_200_000_000, 3)   # out of order
    rec.handle("not json", 1_796_000_000_300_000_000, 4)
    rec.writer.close_all()
    assert rec.out_of_order == 1
    assert rec.last_price == {"BTC-USD": "91234.56"}
    assert rec.counts == {"coinbase_ticker": 2, "coinbase_heartbeat": 1, "coinbase_malformed": 1}
    files = sorted((tmp_path / "spot" / "raw").rglob("*.jsonl.zst"))
    assert {f.name.split("__")[0] for f in files} == {"coinbase_ticker", "coinbase_heartbeat", "coinbase_malformed"}
    assert not (tmp_path / "raw").exists()          # never writes into the Kalshi raw tree
    lines = [r for f in files if f.name.startswith("coinbase_ticker") for r in iter_raw_lines(f)]
    assert lines[0]["conn"] == "coinbase" and json.loads(lines[0]["raw"])["price"] == "91234.56"
    assert (tmp_path / "spot" / "raw" / "manifest.jsonl").exists()
