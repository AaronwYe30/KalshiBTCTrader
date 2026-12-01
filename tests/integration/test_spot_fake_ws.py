"""Spot recorder against a local fake Coinbase feed (no internet).

Scenario (about 4 s): the fake requires a subscribe within 5 s (as documented), then sends a
heartbeat every 0.1 s and a ticker every 0.05 s. Connection 1 is closed by the server at 0.8 s;
connection 2 goes silent at 0.8 s (stale -> recorder must reconnect); connection 3 streams
normally until the end. Data must be readable and the meta log must show both disconnects.
"""
import asyncio
import json

import pytest
from websockets.asyncio.server import serve

from kbot.recorder.spot import SpotRecorder
from kbot.recorder.storage import iter_raw_lines

pytestmark = pytest.mark.integration


class FakeCoinbase:
    def __init__(self):
        self.conn_no = 0
        self.subscribes: list[dict] = []
        self.seq = 1000

    async def handler(self, ws):
        self.conn_no += 1
        n = self.conn_no
        sub = json.loads(await asyncio.wait_for(ws.recv(), timeout=5))
        self.subscribes.append(sub)
        await ws.send(json.dumps({"type": "subscriptions", "channels": sub["channels"]}))
        t0 = asyncio.get_running_loop().time()
        i = 0
        while True:
            elapsed = asyncio.get_running_loop().time() - t0
            if n == 1 and elapsed > 0.8:
                await ws.close()
                return
            if n == 2 and elapsed > 0.8:
                await ws.wait_closed()           # silent: recorder must detect staleness and leave
                return
            self.seq += 3
            i += 1
            await ws.send(json.dumps({"type": "ticker", "sequence": self.seq, "product_id": "BTC-USD",
                                      "price": f"{90000 + i}.00", "best_bid": "1", "best_ask": "2",
                                      "time": "2026-11-30T12:00:00Z", "trade_id": i, "last_size": "0.1"}))
            if i % 2 == 0:
                await ws.send(json.dumps({"type": "heartbeat", "sequence": self.seq + 1, "last_trade_id": i,
                                          "product_id": "BTC-USD", "time": "2026-11-30T12:00:00Z"}))
            await asyncio.sleep(0.05)


def test_spot_recorder_reconnects_and_records(tmp_path):
    fake = FakeCoinbase()

    async def main():
        async with serve(fake.handler, "127.0.0.1", 0) as server:
            port = server.sockets[0].getsockname()[1]
            rec = SpotRecorder(tmp_path, url=f"ws://127.0.0.1:{port}", stale_after_s=0.6,
                               flush_s=0.2, status_every_s=0.5)
            return rec, await rec.run(duration_s=5.0)

    rec, summary = asyncio.run(main())
    assert summary["failed"] is False
    assert summary["connects"] >= 3 and summary["disconnects"] >= 2
    assert all(s["type"] == "subscribe" for s in fake.subscribes)
    assert summary["out_of_order"] == 0
    files = sorted((tmp_path / "spot" / "raw").rglob("coinbase_ticker__*.jsonl.zst"))
    ticks = [json.loads(r["raw"]) for f in files for r in iter_raw_lines(f)]
    assert len(ticks) > 20
    meta = [json.loads(ln) for f in (tmp_path / "spot" / "raw" / "meta").glob("*.jsonl") for ln in f.read_text().splitlines()]
    reasons = [m["reason"] for m in meta if m["kind"] == "ws_disconnected"]
    assert any("stale" in r for r in reasons)
    assert any(m["kind"] == "session_end" for m in meta)
