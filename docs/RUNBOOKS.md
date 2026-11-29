# Runbooks

Short procedures for things that will go wrong. Stage 1–2 scope (recording and validation only;
there is no trading code). Commands assume `cd ~/Documents/Projects/KalshiBTCTrader`.

## Health check (any time)
```bash
.venv/bin/kbot status            # data size, sessions, recent problem events
tail -3 logs/record.log           # last status lines: msgs/s, queue, gaps, markets
```
Healthy: `orderbook_delta` > 0 every minute while a market is open, `queue` near 0, `dropped` 0,
no new `market_silent` / `seq_gap` / `ws_disconnected` events.

## The recorder stopped (Terminal shows a prompt again, or a crash traceback)
1. Copy the last ~30 lines of the Terminal output (no secrets are printed).
2. Restart it: `caffeinate -i .venv/bin/kbot record`. A new session starts; the gap is visible in `kbot status`.
3. Report the traceback before changing anything.

## The Mac slept or lost network
Nothing to do. On wake the recorder logs `clock_sleep` and reconnects (`ws_disconnected` → `ws_connected`).
Markets that closed while asleep show as `incomplete_capture` in `kbot validate-settlements`; use `--cf`
to fill their BRTI windows from CF history.

## `market_silent` events
The watchdog re-adds the market automatically. A few per day after network blips is acceptable. Repeated
events for every market mean the subscription logic is broken: stop the recorder, run
`.venv/bin/pytest -q`, and report.

## Disconnect storm (many `ws_disconnected` per hour)
Check Wi-Fi first. If Kalshi is in maintenance (Thursdays 03:00–05:00 ET) this is expected. Otherwise
note the times and report; do not lower the backoff.

## Disk filling up
`df -h ~` and `du -sh data/raw`. Full order-book recording is ~1–2 GB/day. Options (owner decision):
move older `data/raw/YYYY-MM-DD` folders to an external drive (never edit files in place), or record with
`--no-orderbook`.

## Settlement validator says FAIL
`kbot validate-settlements` prints each PROBLEM line. A `mismatch` means our settlement rule or our BRTI
capture disagrees with Kalshi: **treat as blocking**. Re-run with `--cf` to see whether CF history agrees
with our capture; record the case in `docs/DECISIONS.md` before any further work.

## Postgres
Postgres.app must be running (elephant icon). Backup: `.venv/bin/kbot db-backup` → `data/backups/`.
Restore (into an empty `kbot` DB): `/Applications/Postgres.app/Contents/Versions/latest/bin/pg_restore -d kbot <file>`.

## Key compromise
Revoke the key on Kalshi immediately, create a new one (read-only for production), replace the `.pem` in
`~/.kalshi/`, update `.env`, and record it in `docs/DECISIONS.md`.
