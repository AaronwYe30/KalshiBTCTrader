"""Overnight favourite rule and its paper trader (D-045). No network: a fake read-only client and a fake clock."""
import asyncio
import json
from datetime import UTC, datetime
from decimal import Decimal as D

from kbot.paper import overnight as paper
from kbot.strategy import overnight_fav as rule


def ms(y, mo, d, h, mi=0, s=0):
    return int(datetime(y, mo, d, h, mi, s, tzinfo=UTC).timestamp() * 1000)


def book(yes, no):
    """yes/no: lists of (price, size) bids, any order."""
    return {"orderbook_fp": {"yes_dollars": [[f"{p:.4f}", f"{c:.2f}"] for p, c in sorted(yes)],
                             "no_dollars": [[f"{p:.4f}", f"{c:.2f}"] for p, c in sorted(no)]}}


# --- the rule ----------------------------------------------------------------------------------------
def test_window_edges_eastern_time():
    # 2026-12-05 is EST (UTC-5). Close 00:15 ET -> decision 00:05: in. Close 00:00 -> decision 23:50: out.
    assert rule.in_window(ms(2026, 12, 5, 5, 15))
    assert not rule.in_window(ms(2026, 12, 5, 5, 0))
    # Close 06:00 ET -> decision 05:50: in. Close 06:15 -> decision 06:05: out.
    assert rule.in_window(ms(2026, 12, 5, 11, 0))
    assert not rule.in_window(ms(2026, 12, 5, 11, 15))
    # Summer (EDT, UTC-4): close 02:15 ET = 06:15 UTC -> in; 06:15 ET = 10:15 UTC -> out.
    assert rule.in_window(ms(2026, 7, 1, 6, 15))
    assert not rule.in_window(ms(2026, 7, 1, 10, 15))


def test_parse_and_asks():
    q = rule.parse_orderbook(book(yes=[(0.05, 10), (0.06, 200)], no=[(0.92, 50), (0.93, 700)]))
    assert q.yes_bid == D("0.06") and q.no_bid == D("0.93")
    assert q.yes_ask == D("0.07") and q.no_ask == D("0.94")       # asks are 1 - the other side's best bid
    assert q.yes_ask_size == D("700") and q.no_ask_size == D("200")
    assert q.spread == D("0.01")


def test_decide_boundaries():
    fav_yes = lambda ask: rule.decide(rule.parse_orderbook(book(yes=[(float(ask) - 0.01, 100)], no=[(1 - float(ask), 100)])))  # noqa: E731
    assert fav_yes(D("0.90")).side == "yes"
    assert fav_yes(D("0.899")) is None
    assert fav_yes(D("0.999")).ask == D("0.999")
    # NO favourite: YES at 6/7c -> NO ask 94c
    d = rule.decide(rule.parse_orderbook(book(yes=[(0.06, 300)], no=[(0.93, 50)])))
    assert d.side == "no" and d.ask == D("0.94") and d.size_at_ask == D("300")
    # spread over 5c -> no bet; exactly 5c -> bet
    assert rule.decide(rule.parse_orderbook(book(yes=[(0.89, 10)], no=[(0.05, 10)]))) is None          # YES 89/95: 6c
    assert rule.decide(rule.parse_orderbook(book(yes=[(0.90, 10)], no=[(0.05, 10)]))).side == "yes"    # 90/95: 5c
    # one side of the book empty -> no bet
    assert rule.decide(rule.parse_orderbook(book(yes=[(0.95, 10)], no=[]))) is None
    assert rule.no_bet_reason(rule.parse_orderbook(book(yes=[(0.50, 1)], no=[(0.49, 1)]))) == "no side priced 90-99.9c"


def test_fill_walks_the_book_up_to_the_limit():
    q = rule.parse_orderbook(book(yes=[(0.92, 10)], no=[(0.07, 30), (0.06, 50), (0.05, 1000)]))   # YES asks 93, 94, 95
    filled, avg = rule.fill(q, "yes", D("100"), D("0.94"))
    assert filled == D("80") and avg == (D("30") * D("0.93") + D("50") * D("0.94")) / D("80")
    filled, avg = rule.fill(q, "yes", D("20"), D("0.94"))
    assert filled == D("20") and avg == D("0.93")


def test_fee_and_pnl():
    assert rule.taker_fee(D("100"), D("0.93")) == D("0.46")          # 0.07*100*0.93*0.07 = 0.4557 -> 0.46
    assert rule.taker_fee(D("0"), D("0.93")) == D("0")
    assert rule.settle_pnl("yes", D("100"), D("0.93"), D("0.46"), "yes") == D("6.54")
    assert rule.settle_pnl("yes", D("100"), D("0.93"), D("0.46"), "no") == D("-93.46")


# --- the paper trader --------------------------------------------------------------------------------
class Clock:
    def __init__(self, t):
        self.t = t

    def now(self):
        return self.t

    async def sleep(self, s):
        self.t += max(s, 0.0)
        await asyncio.sleep(0)


class FakeClient:
    """GET-only, like ReadOnlyClient."""
    def __init__(self, clock, close_ms, ticker="KXBTC15M-26DEC050215-15", fav=0.93, result="yes"):
        self.clock, self.close_ms, self.ticker, self.fav, self.result = clock, close_ms, ticker, fav, result
        self.book_calls = 0

    async def markets(self, series, status):
        assert series == "KXBTC15M" and status == "open"
        if self.clock.t * 1000 >= self.close_ms:
            return []
        return [{"ticker": self.ticker, "close_time": paper.iso(self.close_ms), "open_time": paper.iso(self.close_ms - 900_000)}]

    async def get(self, path, params=None, auth=False):
        assert path == f"/markets/{self.ticker}/orderbook"
        self.book_calls += 1
        # ask drifts up 1c after the decision
        later = self.clock.t * 1000 > rule.decision_ms(self.close_ms) + 500
        ask = self.fav + (0.01 if later else 0.0)
        return book(yes=[(ask - 0.01, 500)], no=[(1 - ask, 400)])

    async def market(self, ticker):
        done = self.clock.t * 1000 >= self.close_ms + 4000
        return {"ticker": ticker, "result": self.result if done else ""}


def run_until(p, clock, t_end):
    async def go():
        while clock.t < t_end:
            w = await p.step()
            await clock.sleep(w)
        for _ in range(5):                               # let the extra reads finish
            await asyncio.sleep(0)
    asyncio.run(go())


def events(path):
    return [json.loads(x) for x in path.read_text().splitlines()]


def test_paper_bet_later_reads_and_settlement(tmp_path):
    close = ms(2026, 12, 5, 7, 15)                       # 02:15 ET; decision 02:05 ET
    clock = Clock(rule.decision_ms(close) / 1000 - 30)
    client = FakeClient(clock, close)
    log = tmp_path / "events.jsonl"
    p = paper.OvernightPaper(client, log, contracts=D("100"), now=clock.now, sleep=clock.sleep)
    run_until(p, clock, close / 1000 + 60)
    ev = events(log)
    dec = [e for e in ev if e["type"] == "decision"]
    assert len(dec) == 1 and dec[0]["bet"] and dec[0]["side"] == "yes" and dec[0]["ask"] == "0.9300"
    assert 0 <= dec[0]["late_ms"] <= 1000
    assert D(dec[0]["filled"]) == D("100") and D(dec[0]["fee"]) == D("0.46")
    assert sorted(e["after_s"] for e in ev if e["type"] == "later") == [1, 5]
    st = [e for e in ev if e["type"] == "settled"]
    assert len(st) == 1 and st[0]["won"] and D(st[0]["pnl"]) == D("6.54")
    # restart on the same log: nothing is decided twice
    p2 = paper.OvernightPaper(client, log, now=clock.now, sleep=clock.sleep)
    assert client.ticker in p2.done and not p2.open_bets
    assert "total" in paper.report(events(log))


def test_late_decision_is_missed_not_placed(tmp_path):
    close = ms(2026, 12, 5, 7, 15)
    clock = Clock(rule.decision_ms(close) / 1000 - 5)
    client = FakeClient(clock, close)
    log = tmp_path / "events.jsonl"
    p = paper.OvernightPaper(client, log, now=clock.now, sleep=clock.sleep)
    asyncio.run(p.refresh_markets())
    p._last_refresh = clock.t
    clock.t += 65                                       # the laptop slept through the decision time
    asyncio.run(p.step())
    ev = events(log)
    assert [e["type"] for e in ev] == ["missed"] and ev[0]["late_ms"] >= 60_000
    assert client.book_calls == 0


def test_started_after_decision_is_not_a_miss_and_daytime_is_ignored(tmp_path):
    close = ms(2026, 12, 5, 7, 15)
    clock = Clock(rule.decision_ms(close) / 1000 + 60)     # started after this market's decision time
    log = tmp_path / "events.jsonl"
    p = paper.OvernightPaper(FakeClient(clock, close), log, now=clock.now, sleep=clock.sleep)
    asyncio.run(p.step())
    assert not log.exists()
    day = ms(2026, 12, 5, 18, 15)                            # 13:15 ET: outside the window
    clock2 = Clock(rule.decision_ms(day) / 1000 - 10)
    p2 = paper.OvernightPaper(FakeClient(clock2, day), tmp_path / "d.jsonl", now=clock2.now, sleep=clock2.sleep)
    run_until(p2, clock2, day / 1000 - 60)
    assert not (tmp_path / "d.jsonl").exists()


def test_no_bet_is_logged_with_reason(tmp_path):
    close = ms(2026, 12, 5, 7, 15)
    clock = Clock(rule.decision_ms(close) / 1000 - 3)
    log = tmp_path / "events.jsonl"
    p = paper.OvernightPaper(FakeClient(clock, close, fav=0.60), log, now=clock.now, sleep=clock.sleep)
    run_until(p, clock, rule.decision_ms(close) / 1000 + 10)
    ev = events(log)
    assert len(ev) == 1 and ev[0]["type"] == "decision" and not ev[0]["bet"] and "90-99.9c" in ev[0]["reason"]
