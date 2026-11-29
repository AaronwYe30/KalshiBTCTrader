"""Stage 0 / 02: capture KXBTC15M series + current market metadata, historical cutoff,
exchange schedule, and recent settled markets (for settlement checks).

Public endpoints only. Run:  .venv/bin/python scripts/stage0/s02_market_inspect.py
"""
from __future__ import annotations

from collections import Counter

from common import SERIES, current_market, get, report, save_json


def main() -> None:
    lines = []
    series = get("prod", f"/series/{SERIES}").json()
    save_json("s02_series.json", series)
    s = series.get("series", {})
    lines.append(f"series fee_type={s.get('fee_type')} fee_multiplier={s.get('fee_multiplier')} "
                 f"frequency={s.get('frequency')} contract_terms={s.get('contract_terms_url')}")

    m = current_market("prod")
    save_json("s02_current_market.json", m)
    lines.append(f"current market {m.get('ticker')} open={m.get('open_time')} close={m.get('close_time')} "
                 f"expected_expiration={m.get('expected_expiration_time')} status={m.get('status')}")
    lines.append(f"strike_type={m.get('strike_type')} floor_strike={m.get('floor_strike')} "
                 f"custom_strike={m.get('custom_strike')} can_close_early={m.get('can_close_early')}")
    lines.append(f"price_level_structure={m.get('price_level_structure')} price_ranges={m.get('price_ranges')}")
    lines.append(f"rules_primary: {m.get('rules_primary')}")
    lines.append(f"rules_secondary: {m.get('rules_secondary')}")
    present_cent = sorted(k for k in m if k in {"yes_bid", "yes_ask", "no_bid", "no_ask", "last_price", "tick_size"})
    lines.append(f"legacy cent/tick fields still present on market object: {present_cent or 'none'}")

    cutoff = get("prod", "/historical/cutoff").json()
    save_json("s02_historical_cutoff.json", cutoff)
    lines.append(f"historical cutoff: {cutoff}")

    sched = get("prod", "/exchange/schedule")
    save_json("s02_exchange_schedule.json", sched.json() if sched.status_code == 200 else {"http": sched.status_code})
    lines.append(f"exchange schedule http={sched.status_code} (saved)")

    settled = []
    cursor = None
    for _ in range(3):
        params = {"series_ticker": SERIES, "status": "settled", "limit": 200}
        if cursor:
            params["cursor"] = cursor
        r = get("prod", "/markets", params=params).json()
        settled.extend(r.get("markets", []))
        cursor = r.get("cursor")
        if not cursor:
            break
    save_json("s02_settled_markets.json", settled)
    results = Counter(x.get("result") for x in settled)
    lines.append(f"settled markets fetched: {len(settled)} results={dict(results)}")
    if settled:
        x = settled[0]
        lines.append(f"example settled {x.get('ticker')}: floor_strike={x.get('floor_strike')} "
                     f"expiration_value={x.get('expiration_value')} result={x.get('result')} "
                     f"settlement_ts={x.get('settlement_ts')}")
        ties = [y["ticker"] for y in settled
                if y.get("expiration_value") not in (None, "") and y.get("floor_strike") is not None
                and str(y.get("expiration_value")) == f"{float(y['floor_strike']):.2f}"]
        lines.append(f"exact ties (expiration_value == floor_strike) in sample: {len(ties)} {ties[:5]}")
    report("s02 market inspect", lines)


if __name__ == "__main__":
    main()
