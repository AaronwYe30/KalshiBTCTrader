"""ONE-TIME evaluation of H-001 and H-002 on Holdout P (docs/HOLDOUT.md, docs/RESEARCH_LOG.md).

Locks, all required:
  1. the caller passes confirm=True (CLI flag --i-understand-this-runs-once)
  2. docs/DECISIONS.md records Stage 1 AND Stage 2 as accepted (D-027)
  3. no previous run: data/derived/holdout/P.lock must not exist. It is written after the data download
     (downloading is not evaluating, so a network failure there does not use up the one run) and before
     any score is computed.
  4. H-002 uses the most recent frozen model from `kbot h002-research`, unchanged

Nothing in this module refits anything. Results are written to data/derived/holdout/ and appended to
docs/RESEARCH_LOG.md under each hypothesis.
"""
from __future__ import annotations

import json
import time
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path

from kbot.market.registry import Market
from kbot.models.model0 import p_yes
from kbot.research.h001 import Row, day_block_bootstrap, model_inputs
from kbot.research.h001_run import HourTicks
from kbot.research.h002 import Fitted
from kbot.research.h002_run import WINDOW_MIN, build_zrows
from kbot.research.holdout import HOLDOUT_P, in_period
from kbot.research.labels import load_markets_file
from kbot.research.trades import OFFSETS_S, load_cache

LEVELS = {"H-001": 0.99, "H-002": 0.995}     # registered pass levels
ACCEPT_MARKERS = ("Stage 1 accepted by the owner", "Stage 2 accepted by the owner")


class HoldoutLocked(RuntimeError):
    pass


def lock_path(data_dir: Path) -> Path:
    return data_dir / "derived" / "holdout" / "P.lock"


def check_preconditions(repo: Path, data_dir: Path, confirm: bool) -> Path:
    if not confirm:
        raise HoldoutLocked("refusing: pass --i-understand-this-runs-once (Holdout P can be evaluated only once)")
    decisions = (repo / "docs" / "DECISIONS.md").read_text()
    missing = [m for m in ACCEPT_MARKERS if m not in decisions]
    if missing:
        raise HoldoutLocked(f"refusing: docs/DECISIONS.md does not record {missing} (D-027)")
    if lock_path(data_dir).exists():
        raise HoldoutLocked(f"refusing: Holdout P was already evaluated ({lock_path(data_dir)})")
    frozen = sorted((data_dir / "derived" / "h002").glob("frozen_*.json"))
    if not frozen:
        raise HoldoutLocked("refusing: no frozen H-002 model; run `kbot h002-research` first")
    if "frozen_model" not in json.loads(frozen[-1].read_text()):
        raise HoldoutLocked("refusing: frozen H-002 file lacks the exact model; re-run `kbot h002-research`")
    return frozen[-1]


def holdout_markets(data_dir: Path, series: str) -> list[Market]:
    ms = [Market.from_api(m) for m in load_markets_file(data_dir, series)]
    ms = [m for m in ms if in_period(m.close_ms, HOLDOUT_P) and m.result in ("yes", "no") and m.floor_strike is not None]
    return sorted(ms, key=lambda m: m.close_ms)


def h001_rows(data_dir: Path, markets: list[Market], series: str) -> list[Row]:
    trades = load_cache(data_dir, series)
    ticks = HourTicks(data_dir / "cf")
    rows = []
    for m in markets:
        day = datetime.fromtimestamp(m.close_ms / 1000, tz=UTC).strftime("%Y-%m-%d")
        for off in OFFSETS_S:
            inp, _note = model_inputs(ticks, m.close_ms, off, (WINDOW_MIN,))
            probs = {} if inp is None else {WINDOW_MIN: p_yes(inp.spot, m.floor_strike, off, inp.sigma[WINDOW_MIN],
                                                              published_sum=inp.published_sum,
                                                              published=inp.published).p_yes}
            tr = trades.get((m.ticker, off))
            pm = float(tr["yes_price"]) if tr and tr.get("yes_price") is not None else None
            rows.append(Row(m.ticker, day, off, 1 if m.result == "yes" else 0, pm, probs))
    return rows


def _verdict(comps, level) -> dict:
    passed = [c.offset_s for c in comps if c and c.ci_low > 0]
    return {"pass": bool(passed), "passing_checkpoints": passed, "level": level,
            "comparisons": [asdict(c) for c in comps if c]}


def evaluate(repo: Path, data_dir: Path, *, confirm: bool, download_trades, series: str = "KXBTC15M",
             resamples: int = 10_000) -> dict:
    """download_trades(markets) must fetch checkpoint trades for the given (holdout) markets."""
    frozen_path = check_preconditions(repo, data_dir, confirm)
    markets = holdout_markets(data_dir, series)
    if not markets:
        raise HoldoutLocked("refusing: no settled Holdout P markets in the markets file")
    download_trades(markets)                                   # data only; no scores computed yet
    frozen = Fitted.from_json(json.loads(frozen_path.read_text())["frozen_model"])
    lock = lock_path(data_dir)
    lock.parent.mkdir(parents=True, exist_ok=True)
    if lock.exists():
        raise HoldoutLocked("refusing: Holdout P was already evaluated")
    lock.write_text(json.dumps({"started_at": time.time(), "frozen_h002": str(frozen_path)}))   # run-once from here

    r1 = h001_rows(data_dir, markets, series)
    c1 = [day_block_bootstrap(r1, WINDOW_MIN, off, level=LEVELS["H-001"], resamples=resamples) for off in OFFSETS_S]
    zrows, _notes = build_zrows(data_dir, series, markets=markets)
    as_rows = [Row(r.ticker, r.day, r.offset_s, r.y, r.p_market, {0: frozen.p_yes(r)}) for r in zrows]
    c2 = [day_block_bootstrap(as_rows, 0, off, level=LEVELS["H-002"], resamples=resamples) for off in OFFSETS_S]

    result = {"holdout": "P", "period": "markets closing 2026-11-01 .. 2026-11-28 (UTC)", "markets": len(markets),
              "evaluated_at": datetime.now(UTC).isoformat(), "frozen_h002": str(frozen_path),
              "h002_candidate": frozen.candidate,
              "H-001": _verdict(c1, LEVELS["H-001"]), "H-002": _verdict(c2, LEVELS["H-002"])}
    out = lock.parent / "P_result.json"
    out.write_text(json.dumps(result, indent=2))
    record_in_log(repo / "docs" / "RESEARCH_LOG.md", result)
    lock.write_text(json.dumps({"completed_at": time.time(), "result": str(out)}))
    return result


def _format(name: str, v: dict, result: dict) -> str:
    lines = [f"**Holdout result ({result['evaluated_at'][:10]}, Holdout P, {result['markets']} markets):** "
             f"**{'PASS' if v['pass'] else 'FAIL'}** at {v['level']:.1%}"
             + (f" — passing checkpoints: {v['passing_checkpoints']}" if v["pass"] else "") + "."]
    for c in v["comparisons"]:
        lines.append(f"{c['offset_s']} s: n={c['n']}, days={c['n_days']}, diff={c['diff']:.5f} "
                     f"[{c['ci_low']:.5f}, {c['ci_high']:.5f}]")
    if name == "H-002":
        lines.append(f"Frozen model: candidate {result['h002_candidate']} ({result['frozen_h002']}).")
    return "  \n".join(lines)


def record_in_log(log_path: Path, result: dict) -> None:
    """Replace each hypothesis' '**Holdout result:** —' line with its result (H-001 first, then H-002)."""
    text = log_path.read_text()
    marker = "**Holdout result:** —"
    for name in ("H-001", "H-002"):
        head = text.index(f"## {name}")
        pos = text.index(marker, head)
        text = text[:pos] + _format(name, result[name], result) + text[pos + len(marker):]
    log_path.write_text(text)
