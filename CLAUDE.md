# CLAUDE.md — KalshiBTCTrader

`docs/SPEC.md` is the source of truth for this project. Read it fully before doing any work, and follow §0 ("How to use this document").

## Hard rules
- Work one stage at a time (SPEC §12). Do not start a stage until the owner has accepted the previous one. **Current stage: Stage 3 (research). Stages 0, 1 and 2 accepted (D-016, D-035, D-036). Both recorders (`kbot record`, `kbot record-spot`) must keep running until 2027-02-01 for Holdout E.** Never delete or move `data/raw`; the recorder may be running. Stage 3 build has started (D-027): research data only; **never load Holdout P (closes 2026-11-01 → 2026-11-28) or Holdout E (Jan 2027) unless the owner explicitly starts the one-time holdout evaluation** (`docs/HOLDOUT.md`). Stage 0 accepted 2026-11-28; facts in `docs/VERIFIED_FACTS.md`, settlement rule in `docs/SETTLEMENT_SPEC.md`. No order code, no strategy code. **H-005 is registered (D-038): its rule and frozen model must not change; its one-time Holdout E test (`kbot h005-evaluate`) runs only from 2027-02-01 and only when the owner starts it.**
- Never place real-money orders. Never set `MODE=live`. The production key is read-only by design (D-005); never ask the owner to add write scope before Stage 7.
- Order-construction code is blocked until the NO-order price scale is verified in demo (D-008).
- Never read, print, log, copy or commit private key files (`~/.kalshi/*`) or values from `.env`. Load secrets only through config at runtime. Never put secrets in fixtures, notebooks, logs or screenshots.
- Never invent Kalshi endpoints, field names, fee rules or settlement rules. Use only https://docs.kalshi.com (index: https://docs.kalshi.com/llms.txt) and record the URL and retrieval date in `docs/VERIFIED_FACTS.md`. Assume your training data contains obsolete Kalshi API patterns.
- Prices and quantities are `Decimal`, never `float`.
- Do not add infrastructure (Redis, Kafka, Kubernetes, cloud services) without owner approval.
- **Update `docs/SPEC.md` continuously, in the same piece of work, never batched to stage end** (SPEC §0 rule 9): whenever a decision is added, a rule/threshold changes, a stage's status changes, a research or holdout result comes in, or a command is added. Update §0.1, the affected section, §12, Appendices, and the changelog. DECISIONS.md stays the detailed log.
- Record assumptions in `docs/DECISIONS.md`. If something in `docs/SPEC.md` is wrong, say so and propose an edit rather than silently deviating.

## Environment
- macOS, Python 3.12 virtualenv at `.venv/`.
- Secrets: `.env` (gitignored) holds key IDs and paths; private keys live in `~/.kalshi/` outside the repo.
- Kalshi environment defaults to `demo`.

## End of each stage, report
Files changed, commands to run, tests run and results, known limitations, acceptance status against the stage criteria.
