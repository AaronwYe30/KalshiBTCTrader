"""Market registry, target validation and settlement checks (SETTLEMENT_SPEC §6–§8).

Built from recorder meta events (`market_snapshot` first_seen / settled) or from REST market
objects. Pure logic: no I/O.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal

from kbot.state.brti import BrtiSeries
from kbot.units import dec, round2


def iso_ms(s: str) -> int:
    return int(datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp() * 1000)


def rules_template_hash(rules_primary: str, rules_secondary: str) -> str:
    """Hash of the rules with digits masked, so per-market dates/times don't change it but a
    change in wording does (SETTLEMENT_SPEC §8)."""
    text = re.sub(r"\d+", "#", (rules_primary or "") + "\n" + (rules_secondary or ""))
    text = re.sub(r"\b(AM|PM|EST|EDT|January|February|March|April|May|June|July|August|September|October|"
                  r"November|December|Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)\b", "~", text)
    return hashlib.sha256(text.encode()).hexdigest()[:16]


@dataclass
class Market:
    ticker: str
    open_ms: int
    close_ms: int
    floor_strike: Decimal | None = None
    expiration_value: Decimal | None = None
    result: str | None = None
    strike_type: str | None = None
    rules_hash: str | None = None
    price_ranges: list[dict] | None = None
    status: str | None = None

    @classmethod
    def from_api(cls, m: dict) -> Market:
        def d(k):
            v = m.get(k)
            return None if v in (None, "") else dec(str(v))
        return cls(
            ticker=m["ticker"], open_ms=iso_ms(m["open_time"]), close_ms=iso_ms(m["close_time"]),
            floor_strike=d("floor_strike"), expiration_value=d("expiration_value"), result=m.get("result") or None,
            strike_type=m.get("strike_type"), price_ranges=m.get("price_ranges"), status=m.get("status"),
            rules_hash=rules_template_hash(m.get("rules_primary", ""), m.get("rules_secondary", ""))
            if m.get("rules_primary") else None,
        )

    def merge(self, other: Market) -> None:
        for f in ("floor_strike", "expiration_value", "result", "strike_type", "rules_hash", "price_ranges", "status"):
            v = getattr(other, f)
            if v not in (None, ""):
                setattr(self, f, v)


def outcome(a: Decimal, k: Decimal, strike_type: str | None = "greater_or_equal") -> str:
    if strike_type not in (None, "greater_or_equal"):
        raise ValueError(f"unsupported strike_type {strike_type!r}")
    return "yes" if a >= k else "no"


@dataclass
class Registry:
    markets: dict[str, Market] = field(default_factory=dict)

    def upsert(self, m: dict) -> Market:
        new = Market.from_api(m)
        cur = self.markets.get(new.ticker)
        if cur is None:
            self.markets[new.ticker] = new
            return new
        cur.merge(new)
        return cur

    def by_close(self) -> list[Market]:
        return sorted(self.markets.values(), key=lambda x: x.close_ms)

    def previous(self, m: Market) -> Market | None:
        """The market whose close is this market's open (same series)."""
        series = m.ticker.split("-")[0]
        for x in self.markets.values():
            if x.close_ms == m.open_ms and x.ticker.split("-")[0] == series:
                return x
        return None

    def rules_hashes(self) -> dict[str, list[str]]:
        out: dict[str, list[str]] = {}
        for x in self.by_close():
            if x.rules_hash:
                out.setdefault(x.rules_hash, []).append(x.ticker)
        return out


@dataclass
class SettlementCheck:
    ticker: str
    close_ms: int
    status: str                         # match | mismatch | incomplete_capture | not_settled
    computed: Decimal | None = None
    official: Decimal | None = None
    n_ticks: int = 0
    missing_seconds: int = 0
    sources: dict = field(default_factory=dict)
    official_result: str | None = None
    computed_result: str | None = None
    target_status: str | None = None    # chain_ok | chain_mismatch | no_previous | n/a
    target_local: str | None = None     # local_ok | local_mismatch | local_incomplete | n/a
    notes: list[str] = field(default_factory=list)


def check_market(m: Market, reg: Registry, brti: BrtiSeries) -> SettlementCheck:
    w = brti.window(m.close_ms)
    c = SettlementCheck(m.ticker, m.close_ms, "not_settled", computed=w.value, official=m.expiration_value,
                        n_ticks=w.n, missing_seconds=len(w.missing_ms), sources=w.sources,
                        official_result=m.result)
    if m.expiration_value is not None:
        if not w.complete:
            c.status = "incomplete_capture"
        else:
            c.status = "match" if w.value == round2(m.expiration_value) else "mismatch"
    if w.complete and m.floor_strike is not None:
        c.computed_result = outcome(w.value, m.floor_strike, m.strike_type)
        if m.result and c.computed_result != m.result:
            c.notes.append(f"result disagreement: computed {c.computed_result}, official {m.result}")
            c.status = "mismatch"
    # Target validation (SETTLEMENT_SPEC §6)
    prev = reg.previous(m)
    if m.floor_strike is None:
        c.target_status = "n/a"
    elif prev is None or prev.expiration_value is None:
        c.target_status = "no_previous"
    else:
        c.target_status = "chain_ok" if round2(prev.expiration_value) == round2(m.floor_strike) else "chain_mismatch"
    if m.floor_strike is not None:
        wo = brti.window(m.open_ms)
        c.target_local = ("local_incomplete" if not wo.complete
                          else "local_ok" if wo.value == round2(m.floor_strike) else "local_mismatch")
    return c
