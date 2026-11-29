# Stage 0 scripts (throwaway, read-only)

GET requests and WebSocket subscriptions only. No orders. Outputs go to `data/stage0/` (gitignored); the summary is `data/stage0/REPORT.md` and contains no secrets.

## Run (from the repo root, in your own Terminal)

```bash
cd /Users/aaronye/Documents/Projects/KalshiBTCTrader
bash scripts/stage0/run_all.sh
```

That installs `httpx`, `websockets` and `cryptography` into `.venv`, then runs:

| Script | What it checks |
|---|---|
| `s01_auth_and_latency.py` | Demo + prod keys authenticate; key scopes; clock offset; REST round-trip latency |
| `s02_market_inspect.py` | Series + current market metadata, rules, price grid, historical cutoff, schedule, recent settled markets |
| `s04_settlement_check.py` | CF Benchmarks history access; reproduces recent targets and expiration values under 3 window conventions |
| `s03_ws_sample.py` | ~4 min live WebSocket sample: message types, seq gaps, BRTI tick spacing, latency |

For the most useful WebSocket sample, start `run_all.sh` about 5 minutes before a quarter-hour (e.g. at :10, :25, :40 or :55) so the sample spans a market close.
