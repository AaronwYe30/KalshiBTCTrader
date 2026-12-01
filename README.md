# KalshiBTCTrader

Research-first system for Kalshi BTC 15-minute markets (series `KXBTC15M`), built local-first on macOS.
`docs/SPEC.md` is the source of truth. **Current stage: 1 — foundation + data recorder.** There is no trading code; the production API key is read-only.

## One-time setup (macOS)

Requirements: Python 3.12+, Git, Postgres.app (only for the database).

```bash
cd ~/Documents/Projects/KalshiBTCTrader
python3.12 -m venv .venv            # skip if .venv already exists
.venv/bin/pip install -U pip
.venv/bin/pip install -e ".[dev]"
cp -n .env.example .env             # then fill in key IDs (see below)
```

Secrets: private keys live in `~/.kalshi/` (folder `chmod 700`, files `chmod 600`); `.env` holds only key IDs and paths. Neither is ever committed. See `docs/DECISIONS.md` D-003 and D-005.

Check configuration (secrets redacted):

```bash
.venv/bin/kbot config
```

## Database (Postgres.app)

Docker Desktop no longer supports macOS 14, so Postgres runs in **Postgres.app** (postgresapp.com), see `docs/DECISIONS.md` D-017.

One time: install Postgres.app, open it, click **Initialize**, then:

```bash
PSQL=/Applications/Postgres.app/Contents/Versions/latest/bin/psql
$PSQL -d postgres -c "CREATE ROLE kbot LOGIN PASSWORD 'kbot';"   # local-only password
$PSQL -d postgres -c "CREATE DATABASE kbot OWNER kbot;"
.venv/bin/alembic upgrade head       # create/upgrade tables
.venv/bin/alembic current            # should print the latest revision with (head)
```

Postgres.app must be running (elephant icon in the menu bar) for database commands. `docker-compose.yml` is kept as an alternative for machines that can run Docker.

The recorder does **not** need Postgres; it writes files. `kbot db-import-meta` loads session and gap records into Postgres.

## Recorder

```bash
caffeinate -i .venv/bin/kbot record          # run until Ctrl+C; caffeinate keeps the Mac from idle-sleeping
.venv/bin/kbot record --minutes 20            # timed run
.venv/bin/kbot record --no-orderbook          # BRTI + trades + ticker only (much smaller)
caffeinate -i .venv/bin/kbot record-spot     # Coinbase BTC-USD spot price, separate process, own terminal (D-031); data in data/spot/
.venv/bin/kbot status                         # data size, sessions, gaps and disconnects
```

What it records (production, read-only):

| Connection | Channels | Why |
|---|---|---|
| reference | `cfbenchmarks_value` (1 Hz), `cfbenchmarks_value_5hz` | BRTI: settlement uses the 1 Hz whole-second values |
| market | `market_lifecycle_v2`, and per KXBTC15M market `orderbook_delta`, `trade`, `ticker` | order book, trades, target/settlement events |

Where data goes (all gitignored):

- `data/raw/YYYY-MM-DD/HH/<channel>__<session>.jsonl.zst` — every frame verbatim with local receive time (wall + monotonic), zstd-compressed, rotated hourly (UTC).
- `data/raw/manifest.jsonl` — each closed file with line count and sha256.
- `data/raw/meta/YYYY-MM-DD.jsonl` — sessions, connects/disconnects, sequence gaps, order-book re-snapshots, sleep/stall detection, and market metadata snapshots (first seen and after settlement).
- `logs/record.log` — JSON logs (rotating).

Read a file in Python with `kbot.recorder.storage.iter_raw_lines(path)`, which handles the several compressed frames per file and a truncated tail after a crash. From the shell: `zstd -dc <file> | head` (`brew install zstd`).

Gaps are expected when the Mac sleeps or the network drops; they are recorded, never hidden. Starting with `caffeinate -i` prevents idle sleep while the recorder runs (closing the lid still sleeps the Mac).

## Stage 2: validate the recorded data

```bash
.venv/bin/alembic upgrade head                      # adds markets / settlement tables (once)
.venv/bin/kbot validate-settlements                 # recompute every settled market from captured BRTI
.venv/bin/kbot validate-settlements --cf --db       # also fill gaps from CF history; save to Postgres
.venv/bin/kbot validate-books                       # rebuild order books; compare with Kalshi's ticker
.venv/bin/kbot validate-books --hours 3             # only the last 3 hours (faster)
```

`validate-settlements` prints `RESULT: PASS` or `FAIL` with a line per problem; details go to
`data/derived/validation/`. See `docs/SETTLEMENT_SPEC.md` for the rule being checked.

## Stage 3 groundwork (research data, read-only)

```bash
.venv/bin/kbot markets-download                     # settled KXBTC15M markets -> data/kalshi/markets/
.venv/bin/kbot build-labels                         # CF history + re-verification of every market (~30 min first run)
.venv/bin/kbot cf-download --days 7                 # cache BRTI history by hour -> data/cf/
.venv/bin/kbot db-backup                            # pg_dump -> data/backups/
```

## Tests and checks

```bash
.venv/bin/pytest                      # unit + local integration tests (no internet, no keys)
.venv/bin/ruff check src tests
```

## Other commands

```bash
.venv/bin/kbot cf-depth               # how far back CF Benchmarks BRTI history goes (read-only)
```

## Layout

```
src/kbot/            application package (config, Kalshi client, recorder, CLI)
migrations/          Alembic migrations
tests/               unit and integration tests
scripts/stage0/      Stage 0 throwaway verification scripts
docs/                SPEC, VERIFIED_FACTS, SETTLEMENT_SPEC, DECISIONS
```
