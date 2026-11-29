# Decisions Log

Format: ID — date — decision — reason. Superseded decisions are kept and marked.

- **D-001 — 2026-11-28 — Use RSA API keys.** Kalshi's default; both work with our signer, which detects the key type from the parsed key. Kalshi's API keys page now calls Ed25519 "recommended"; switching is a key swap plus `.env` change, revisit at Stage 7.
- **D-002 — 2026-11-28 — Use the dedicated external hosts** (`external-api*.kalshi.com`, `external-api*.demo.kalshi.co`), not the shared hosts. Kalshi recommends them.
- **D-003 — 2026-11-28 — Secrets layout.** Private keys in `~/.kalshi/` (dir 700, files 600); key IDs and paths in `.env` (gitignored); Claude Code deny rules in `.claude/settings.json`; `CLAUDE.md` forbids reading them.
- **D-004 — 2026-11-28 — Security incident noted.** A production private key was exposed during setup and must be revoked and replaced (owner action). Rule reaffirmed: private keys are never pasted or uploaded anywhere.
- **D-005 — 2026-11-28 — Production key should be read-only until Stage 7.** Keys default to read+write when created without scopes. Recommended owner action: create a prod key with only `read` scope for Stages 0–6; create a separate subaccount-restricted trading key only for the live pilot.
- **D-006 — 2026-11-28 — Stage 0 scripts are throwaway.** `scripts/stage0/` is not imported by application code; they are GET-only (enforced in `common.py`) and write outputs to `data/stage0/` (gitignored).
- **D-007 — 2026-11-28 — Always set `use_yes_price` explicitly** on order book subscriptions and record its value with the raw data, because Kalshi plans to flip the default. Which value the app uses is decided in Stage 2.
- **D-008 — 2026-11-28 — Order code is blocked on the NO-price question.** Until demo tests confirm how `price` is interpreted for `ask`/NO orders, no order-construction code is written.
- **D-009 — 2026-11-28 — Unknown-order resolution.** Because `GET /portfolio/orders` has no `client_order_id` filter, resolution uses the `user_orders` stream plus orders listed by ticker/time window, matched locally on `client_order_id`.
- **D-010 — 2026-11-28 — No third-party Kalshi SDK** in the trading path (SPEC §0.5); thin client written against official docs.
- **D-011 — 2026-11-28 — Our own BRTI averages are the reference, not Kalshi's `avg_60s_data`**, which appears to depend on subscription history (VERIFIED_FACTS 4.9).
- **D-012 — 2026-11-28 — Target validation uses the previous market's expiration value** (VERIFIED_FACTS 1.11).
- **D-013 — 2026-11-28 — Settlement calculation = mean of the 60 whole-second BRTI values in `[T−60 s, T)`, rounded half-up to 2 decimals** (VERIFIED_FACTS 1.10). Supersedes the `(T−60,T]` working assumption.
- **D-014 — 2026-11-28 — Ignore Kalshi's convenience averages** (`avg_60s_data`, `last_60s_windowed_average_15min`); one of them disagreed with the official value.
- **D-015 — 2026-11-28 — Recorder captures BRTI on its own WebSocket connection**, separate from heavy order-book traffic.
