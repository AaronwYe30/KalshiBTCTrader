"""Read-only check: which Kalshi incentive programs are active or upcoming, and do any cover
crypto series (KXBTC15M, KXBTC, KXETH15M, ...)?

Uses the public GET /incentive_programs endpoint (no key needed, nothing is sent but GET).
Run:  .venv/bin/python scripts/research/check_incentives.py
"""
from __future__ import annotations

import collections
import json
import sys
import time
import urllib.parse
import urllib.request

BASE = "https://external-api.kalshi.com/trade-api/v2/incentive_programs"
CRYPTO_PREFIXES = ("KXBTC", "KXETH", "KXSOL", "KXXRP", "KXDOGE")


def fetch(status: str) -> list[dict]:
    out, cursor = [], None
    while True:
        q = {"status": status, "limit": 10000}
        if cursor:
            q["cursor"] = cursor
        req = urllib.request.Request(f"{BASE}?{urllib.parse.urlencode(q)}", headers={"Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=60) as r:
            d = json.load(r)
        out += d.get("incentive_programs", [])
        cursor = d.get("next_cursor")
        if not cursor:
            return out
        time.sleep(0.5)


def main() -> int:
    for status in ("active", "upcoming"):
        ps = fetch(status)
        series = collections.Counter(p["market_ticker"].split("-")[0] for p in ps)
        crypto = [p for p in ps if p["market_ticker"].startswith(CRYPTO_PREFIXES)]
        print(f"\n{status.upper()}: {len(ps)} programs across {len(series)} series")
        print("  most common series:", ", ".join(f"{s} ({n})" for s, n in series.most_common(10)))
        print(f"  crypto programs: {len(crypto)}")
        by_series = collections.defaultdict(list)
        for p in crypto:
            by_series[p["market_ticker"].split("-")[0]].append(p)
        for s, items in sorted(by_series.items()):
            total = sum(p["period_reward"] for p in items) / 10000
            types = collections.Counter(p["incentive_type"] for p in items)
            ex = items[0]
            print(f"  {s}: {len(items)} markets, total reward ${total:,.2f}, types {dict(types)}; e.g. "
                  f"{ex['market_ticker']} ${ex['period_reward'] / 10000:,.2f} target {ex.get('target_size_fp')} "
                  f"discount {ex.get('discount_factor_bps')}bps {ex['start_date']} -> {ex['end_date']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
