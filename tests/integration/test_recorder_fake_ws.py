"""End-to-end recorder test against a local fake Kalshi WebSocket (no internet, no keys).

The fake follows Kalshi's documented semantics: ONE subscription (sid) per channel per
connection; a repeated `subscribe` adds markets and replies `ok`; `update_subscription`
supports add_markets / delete_markets / get_snapshot; `seq` is shared per sid.

Scenario (about 6 s):
  * markets A (closes after ~2 s) and B (open throughout) share each channel's sid
  * an order-book seq gap at ~0.8 s  -> recorder must request get_snapshot
  * the reference connection drops at ~1 s -> recorder must reconnect and resubscribe
  * A closes -> recorder must delete_markets A, and B must KEEP streaming (first live trial bug)
  * the server silently forgets B at ~3 s -> watchdog must log market_silent and re-add B
"""
import asyncio
import json
import time
from datetime import UTC, datetime, timedelta

import pytest
import websockets
from websockets.asyncio.server import serve

from kbot.config import Settings
from kbot.recorder.app import Recorder
from kbot.recorder.storage import iter_raw_lines

pytestmark = pytest.mark.integration

MARKET_CHANNELS = ("orderbook_delta", "trade", "ticker")


class FakeKalshi:
    def __init__(self):
        self.t0 = time.time()
        self.commands: list[tuple[float, dict]] = []
        self.dropped_reference = False
        self.gap_injected = False
        self.forgot_b = False
        self.events: list[tuple[float, str]] = []

    def cmds(self, name, action=None):
        return [(t, c) for t, c in self.commands
                if c["cmd"] == name and (action is None or c["params"].get("action") == action)]

    async def handler(self, ws):
        subs: dict[str, dict] = {}   # channel -> {"sid": int, "tickers": set, "seq": int}
        next_sid = [0]

        def nseq(ch):
            subs[ch]["seq"] += 1
            return subs[ch]["seq"]

        async def send(obj):
            obj["sending_ts_ms"] = int(time.time() * 1000)
            await ws.send(json.dumps(obj))

        async def snapshot(ch, ticker):
            await send({"type": "orderbook_snapshot", "sid": subs[ch]["sid"], "seq": nseq(ch),
                        "msg": {"market_ticker": ticker, "yes_dollars_fp": [], "no_dollars_fp": []}})

        async def emitter():
            is_reference = False
            while True:
                await asyncio.sleep(0.05)
                el = time.time() - self.t0
                for ch, st in list(subs.items()):
                    if ch.startswith("cfbenchmarks"):
                        is_reference = True
                        await send({"type": ch, "sid": st["sid"], "seq": nseq(ch),
                                    "msg": {"index_id": "BRTI", "data": json.dumps(
                                        {"time": int(time.time()) * 1000, "value": "60000.00"})}})
                    elif ch in MARKET_CHANNELS:
                        if ch == "orderbook_delta" and el > 0.8 and not self.gap_injected:
                            self.gap_injected = True
                            nseq(ch)  # skip one seq number => gap
                        if el > 3.0 and not self.forgot_b:
                            self.forgot_b = True
                            self.events.append((time.time(), "forgot_b"))
                            for s2 in subs.values():
                                s2.get("tickers", set()).discard("B")
                        for tk in sorted(st["tickers"]):
                            msg = {"type": ch if ch != "orderbook_delta" else "orderbook_delta",
                                   "sid": st["sid"], "msg": {"market_ticker": tk}}
                            if ch != "ticker":
                                msg["seq"] = nseq(ch)
                            await send(msg)
                if is_reference and el > 1.0 and not self.dropped_reference:
                    self.dropped_reference = True
                    await ws.close()
                    return

        task = asyncio.create_task(emitter())
        try:
            async for raw in ws:
                cmd = json.loads(raw)
                self.commands.append((time.time(), cmd))
                p = cmd.get("params", {})
                if cmd["cmd"] == "subscribe":
                    ch = p["channels"][0]
                    tickers = set(p.get("market_tickers", []))
                    if ch in subs:
                        if ch not in MARKET_CHANNELS:
                            await send({"type": "error", "id": cmd["id"], "msg": {"code": 6, "msg": "already subscribed"}})
                            continue
                        new = tickers - subs[ch]["tickers"]
                        subs[ch]["tickers"] |= tickers
                        await send({"type": "ok", "id": cmd["id"], "sid": subs[ch]["sid"], "seq": nseq(ch),
                                    "msg": {"market_tickers": sorted(subs[ch]["tickers"])}})
                    else:
                        next_sid[0] += 1
                        subs[ch] = {"sid": next_sid[0], "tickers": tickers, "seq": 0}
                        new = tickers
                        await send({"type": "subscribed", "id": cmd["id"], "msg": {"channel": ch, "sid": next_sid[0]}})
                    if ch == "orderbook_delta":
                        for tk in sorted(new):
                            await snapshot(ch, tk)
                elif cmd["cmd"] == "update_subscription":
                    ch = next(c for c, st in subs.items() if st["sid"] == p["sid"])
                    tickers = set(p.get("market_tickers", []))
                    if p["action"] == "delete_markets":
                        subs[ch]["tickers"] -= tickers
                    elif p["action"] == "add_markets":
                        subs[ch]["tickers"] |= tickers
                    elif p["action"] == "get_snapshot":
                        for tk in sorted(tickers & subs[ch]["tickers"]):
                            await snapshot(ch, tk)
                    await send({"type": "ok", "id": cmd["id"], "sid": p["sid"], "seq": nseq(ch),
                                "msg": {"market_tickers": sorted(subs[ch]["tickers"])}})
                elif cmd["cmd"] == "unsubscribe":
                    for ch in [c for c, st in subs.items() if st["sid"] in p["sids"]]:
                        sid = subs.pop(ch)["sid"]
                        await send({"type": "unsubscribed", "id": cmd["id"], "sid": sid})
        except websockets.exceptions.ConnectionClosed:
            pass  # the recorder closing at shutdown is expected
        finally:
            task.cancel()


def _iso(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


async def test_recorder_end_to_end(tmp_path):
    fake = FakeKalshi()
    async with serve(fake.handler, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        url = f"ws://127.0.0.1:{port}"
        now = datetime.now(UTC)
        markets = [
            {"ticker": "A", "open_time": _iso(now - timedelta(minutes=1)), "close_time": _iso(now + timedelta(seconds=2))},
            {"ticker": "B", "open_time": _iso(now - timedelta(minutes=1)), "close_time": _iso(now + timedelta(minutes=14))},
        ]

        async def fetch_markets():
            return markets

        async def fetch_market(_t):
            return {}

        s = Settings(_env_file=None, data_dir=tmp_path, log_dir=tmp_path / "logs",
                     recorder_market_poll_seconds=0.3, recorder_flush_seconds=0.5,
                     recorder_unsubscribe_after_seconds=0,
                     recorder_watchdog_every_seconds=0.3, recorder_silent_after_seconds=1.0)
        rec = Recorder(s, signer=None, ref_url=url, market_url=url,
                       fetch_markets=fetch_markets, fetch_market=fetch_market)
        summary = await rec.run(duration_s=6.5)

    meta = [json.loads(x) for p in (tmp_path / "raw" / "meta").glob("*.jsonl") for x in p.read_text().splitlines()]
    kinds = [e["kind"] for e in meta]
    assert kinds[0] == "session_start" and kinds[-1] == "session_end"

    # Shared-sid semantics: markets are removed with delete_markets, never by unsubscribing.
    assert not fake.cmds("unsubscribe"), "unsubscribe would drop every market on the channel"
    deletes = fake.cmds("update_subscription", "delete_markets")
    assert deletes and all(c["params"]["market_tickers"] == ["A"] for _, c in deletes)
    t_delete = min(t for t, _ in deletes)

    # B keeps streaming after A is removed (the first live trial's bug).
    files = {p.name.split("__")[0]: p for p in (tmp_path / "raw").rglob("*.jsonl.zst")}
    book = [r for r in iter_raw_lines(files["orderbook_delta"])]
    b_after_delete = [r for r in book if r["recv_wall_ns"] / 1e9 > t_delete + 0.2
                      and json.loads(r["raw"]).get("msg", {}).get("market_ticker") == "B"]
    assert b_after_delete, "market B must keep streaming after A is removed"

    # Seq gap -> get_snapshot on the shared sid.
    assert "seq_gap" in kinds and "orderbook_resnapshot" in kinds
    assert fake.cmds("update_subscription", "get_snapshot")

    # Silent market -> watchdog logs it and re-adds B, and B data resumes.
    assert "market_silent" in kinds
    t_forgot = fake.events[0][0]
    readds = [c for t, c in fake.cmds("subscribe") if t > t_forgot and "B" in c["params"].get("market_tickers", [])]
    assert readds
    assert [r for r in book if r["recv_wall_ns"] / 1e9 > t_forgot + 1.5
            and json.loads(r["raw"]).get("msg", {}).get("market_ticker") == "B"]

    # Reference reconnect.
    assert kinds.count("ws_connected") >= 3 and "ws_disconnected" in kinds

    # D-007: use_yes_price explicit on order-book subscriptions.
    first_book = next(c for _, c in fake.cmds("subscribe") if c["params"]["channels"] == ["orderbook_delta"])
    assert first_book["params"]["use_yes_price"] is False

    assert summary["dropped"] == 0 and summary["market_silent_events"] >= 1
    assert "unexpected_second_sid" not in kinds

    ref = list(iter_raw_lines(files["cfbenchmarks_value"]))
    assert ref and {"recv_wall_ns", "recv_mono_ns", "conn", "session_id", "raw"} <= set(ref[0])
    assert json.loads(ref[0]["raw"])["type"] == "cfbenchmarks_value"
