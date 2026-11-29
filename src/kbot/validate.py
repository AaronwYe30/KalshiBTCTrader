"""Stage 2 validators over recorded data (SPEC §12 Stage 2 acceptance).

validate_settlements: recompute every settled market's expiration value from captured BRTI
  (optionally filling gaps from CF history) and compare with Kalshi; check target chaining.
validate_books: rebuild order books from deltas and compare best YES bid/ask with Kalshi's
  `ticker` channel; report gaps, invalid periods, crossed books, off-grid prices.
"""
from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from dataclasses import asdict, dataclass, field
from decimal import Decimal
from pathlib import Path

from kbot.ingest.replay import iter_records, load_meta
from kbot.market.registry import Registry, SettlementCheck, check_market
from kbot.state.book import BookSet
from kbot.state.brti import BrtiSeries
from kbot.units import dec, on_grid


def registry_from_meta(meta: Iterable[dict]) -> Registry:
    reg = Registry()
    for e in meta:
        if e.get("kind") == "market_snapshot" and isinstance(e.get("market"), dict):
            m = e["market"]
            if m.get("ticker") and m.get("open_time") and m.get("close_time"):
                reg.upsert(m)
    return reg


def brti_from_recordings(data_dir: Path, start_ms: int | None = None, end_ms: int | None = None) -> BrtiSeries:
    s = BrtiSeries()
    for r in iter_records(data_dir, ["cfbenchmarks_value", "cfbenchmarks_value_5hz"], start_ms, end_ms,
                          with_markers=False):
        s.add_message(r.msg)
    return s


@dataclass
class SettlementReport:
    checks: list[SettlementCheck]
    rules_hashes: dict[str, list[str]]
    brti_conflicts: list
    counts: dict = field(default_factory=dict)

    def summary(self) -> dict:
        c = Counter(x.status for x in self.checks)
        t = Counter(x.target_status for x in self.checks)
        lt = Counter(x.target_local for x in self.checks)
        return {"markets": len(self.checks), "status": dict(c), "target_chain": dict(t), "target_local": dict(lt),
                "rules_variants": len(self.rules_hashes), "brti_conflicts": len(self.brti_conflicts)}

    @property
    def ok(self) -> bool:
        """Stage 2 acceptance: no mismatch, no broken target chain, one rules variant."""
        return (not any(x.status == "mismatch" for x in self.checks)
                and not any(x.target_status == "chain_mismatch" or x.target_local == "local_mismatch"
                            for x in self.checks)
                and len(self.rules_hashes) <= 1 and not self.brti_conflicts)


def validate_settlements(data_dir: Path, brti: BrtiSeries | None = None, reg: Registry | None = None) -> SettlementReport:
    reg = reg or registry_from_meta(load_meta(data_dir))
    brti = brti or brti_from_recordings(data_dir)
    checks = [check_market(m, reg, brti) for m in reg.by_close() if m.expiration_value is not None]
    return SettlementReport(checks, reg.rules_hashes(), list(brti.conflicts))


@dataclass
class BookStats:
    ticker: str
    ticker_checks: int = 0
    exact_matches: int = 0          # book state as of the ticker's exchange timestamp
    near_matches: int = 0           # book showed the ticker's quote within +/- 1 s
    checks_while_invalid: int = 0
    mismatches: list[dict] = field(default_factory=list)
    crossed_events: int = 0
    off_grid: int = 0
    snapshots: int = 0
    deltas: int = 0

    @property
    def match_rate(self) -> float | None:
        n = self.ticker_checks - self.checks_while_invalid
        return (self.exact_matches / n) if n else None

    @property
    def near_rate(self) -> float | None:
        n = self.ticker_checks - self.checks_while_invalid
        return (self.near_matches / n) if n else None


def validate_books(data_dir: Path, start_ms: int | None = None, end_ms: int | None = None,
                   use_yes_price: bool = False, max_examples: int = 5, near_ms: int = 1000) -> dict:
    """Rebuild books from deltas and compare with Kalshi's `ticker` quotes using EXCHANGE time:
    the book as of the ticker message's ts_ms (deltas carry ts_ms). `control` is replayed too,
    because `ok`/`unsubscribed` replies consume sequence numbers on the shared book sid."""
    import bisect

    reg = registry_from_meta(load_meta(data_dir))
    books: dict[tuple[str, str], BookSet] = {}
    stats: dict[str, BookStats] = {}
    timeline: dict[tuple, list[tuple[int, Decimal, Decimal, bool]]] = {}
    tickers: list[tuple[tuple, int, str, str, int]] = []
    gaps = 0
    for r in iter_records(data_dir, ["orderbook_delta", "ticker", "control"], start_ms, end_ms):
        key = (r.session_id, r.conn)
        bs = books.setdefault(key, BookSet(use_yes_price=use_yes_price))
        t = r.msg.get("type")
        body = r.msg.get("msg") if isinstance(r.msg.get("msg"), dict) else {}
        recv_ms = r.recv_wall_ns // 1_000_000
        if t == "_connected":
            bs.reset_connection()
            for (sk, ck, _tk), tl in timeline.items():
                if (sk, ck) == key and tl:
                    tl.append((recv_ms, tl[-1][1], tl[-1][2], False))   # unusable from the reconnect on
            continue
        if t == "ticker":
            tk = body.get("market_ticker")
            kb, ka = body.get("yes_bid_dollars"), body.get("yes_ask_dollars")
            if tk and kb is not None and ka is not None:
                tickers.append(((*key, tk), int(body.get("ts_ms") or recv_ms), kb, ka, r.recv_wall_ns))
            continue
        before = bs.gaps
        b = bs.on_message(r.msg)
        gaps += bs.gaps - before
        if bs.gaps != before:  # a gap invalidates books on the sid: record that on their timelines
            gap_ts = int(body.get("ts_ms") or recv_ms)
            for (sk, ck, tk), tl in timeline.items():
                if (sk, ck) == key and tl and not bs.books[tk].valid:
                    tl.append((gap_ts, tl[-1][1], tl[-1][2], False))
        if b is None:
            continue
        st = stats.setdefault(b.ticker, BookStats(b.ticker))
        if t == "orderbook_snapshot":
            st.snapshots += 1
        else:
            st.deltas += 1
            m = reg.markets.get(b.ticker)
            pd = body.get("price_dollars")
            if m and m.price_ranges and pd is not None and not on_grid(dec(pd), m.price_ranges):
                st.off_grid += 1
        st.crossed_events = b.crossed_events
        ts = int(body.get("ts_ms") or recv_ms)
        qb, qa = b.quote_kalshi()
        tl = timeline.setdefault((*key, b.ticker), [])
        if tl and ts < tl[-1][0]:
            ts = tl[-1][0]  # keep the timeline sorted (snapshots carry only receive time)
        state = (ts, qb, qa, b.usable)
        if not tl or tl[-1][1:] != state[1:]:
            tl.append(state)
    # Evaluate ticker quotes against the book timeline.
    for k, ts, kb, ka, _recv_ns in tickers:
        tk = k[2]
        st = stats.setdefault(tk, BookStats(tk))
        tl = timeline.get(k)
        st.ticker_checks += 1
        if not tl:
            st.checks_while_invalid += 1
            continue
        times = [x[0] for x in tl]
        i = bisect.bisect_right(times, ts) - 1
        if i < 0 or not tl[i][3]:
            st.checks_while_invalid += 1
            continue
        kbd, kad = dec(kb), dec(ka)
        if tl[i][1] == kbd and tl[i][2] == kad:
            st.exact_matches += 1
            st.near_matches += 1
            continue
        lo = bisect.bisect_left(times, ts - near_ms)
        hi = bisect.bisect_right(times, ts + near_ms)
        if any(x[1] == kbd and x[2] == kad and x[3] for x in tl[max(lo - 1, 0):hi]):
            st.near_matches += 1
        elif len(st.mismatches) < max_examples:
            st.mismatches.append({"ticker_ts_ms": ts, "book_bid": str(tl[i][1]), "book_ask": str(tl[i][2]),
                                  "ticker_bid": kb, "ticker_ask": ka})
    out = {k: asdict(v) | {"match_rate": v.match_rate, "near_rate": v.near_rate} for k, v in sorted(stats.items())}
    n = sum(v.ticker_checks - v.checks_while_invalid for v in stats.values())
    return {"markets": out, "seq_gaps": gaps, "ticker_checks": n,
            "overall_match_rate": (sum(v.exact_matches for v in stats.values()) / n) if n else None,
            "overall_near_rate": (sum(v.near_matches for v in stats.values()) / n) if n else None}


def to_jsonable(obj):
    if isinstance(obj, Decimal):
        return str(obj)
    if isinstance(obj, dict):
        return {k: to_jsonable(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [to_jsonable(v) for v in obj]
    return obj


def check_to_dict(c: SettlementCheck) -> dict:
    return to_jsonable(asdict(c))

