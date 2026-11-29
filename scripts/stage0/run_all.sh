#!/usr/bin/env bash
# Stage 0: run all read-only verification scripts. No orders are placed.
# Usage (from repo root):  bash scripts/stage0/run_all.sh
set -euo pipefail
cd "$(dirname "$0")"
PY="../../.venv/bin/python"
"$PY" -m pip install -q -r requirements.txt
echo "== s01 auth + latency ==";      "$PY" s01_auth_and_latency.py
echo "== s02 market inspect ==";      "$PY" s02_market_inspect.py
echo "== s04 settlement check ==";    "$PY" s04_settlement_check.py --n 8 || echo "s04 failed (see output)"
echo "== s03 websocket sample (~4 min) =="; "$PY" s03_ws_sample.py --seconds 240
echo
echo "Done. Summary: data/stage0/REPORT.md (no secrets in it)."
