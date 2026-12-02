# When you're back at the PC (written 2026-12-01)

Run these in window 3 (not the two recorder windows). Paste each output to Claude.

- [ ] 1. Test the new market accuracy check (should say "5 passed"):
      `.venv/bin/pytest tests/unit/test_calibration.py -q`
- [ ] 2. Run the market accuracy check (reads Sept–Oct data you already have, ~1–2 min):
      `.venv/bin/kbot market-calibration`
- [ ] 3. Check whether Kalshi pays liquidity rewards on the BTC 15-minute markets (read-only, no key, no orders):
      `.venv/bin/python scripts/research/check_incentives.py`
- [ ] 4. Commit:
      ```
      git add CHECKLIST_NEXT.md src/kbot/cli.py src/kbot/research/calibration.py tests/unit/test_calibration.py scripts/research/ docs/
      git commit -m "Market calibration study (D-033), incentive check script, research notes; SPEC update"
      git push
      ```
- [ ] 5. Glance at windows 1 and 2: window 1 shows `dropped: 0`; window 2 shows a recent BTC price.

Research notes for context: Project doc `claude/EDGE_RESEARCH.md`.
