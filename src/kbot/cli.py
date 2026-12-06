"""Command line: `kbot <command>`.

    kbot config            show effective configuration (secrets redacted)
    kbot record            run the recorder until Ctrl+C (or --minutes N)
    kbot record-spot       record Coinbase BTC spot price (separate process, D-031)
    kbot status            summarize recorded data, sessions and gaps
    kbot cf-depth          measure how far back CF Benchmarks BRTI history goes
    kbot db-import-meta    load recorder meta events into Postgres (idempotent)
    kbot validate-settlements [--cf] [--db]   Stage 2: recompute settlements from captured BRTI
    kbot validate-books [--hours N]           Stage 2: rebuild books, compare with Kalshi ticker
    kbot markets-download                     Stage 3 prep: settled KXBTC15M markets (live tier)
    kbot cf-download --days N                 Stage 3 prep: cache CF BRTI history by hour
    kbot build-labels                         Stage 3 prep: label set, every market re-verified
    kbot db-backup                            pg_dump to data/backups/
    kbot trades-download                      Stage 3: last trade before each H-001 checkpoint (research period)
    kbot h001-research                        Stage 3: H-001 volatility selection + research-period comparison
    kbot h002-research                        Stage 3: H-002 candidate selection (fit Sep 23-Oct 20, validate Oct 21-31)
    kbot market-calibration                   Stage 3: D-033 market price vs outcome (research period)
    kbot holdout-evaluate --i-understand-this-runs-once   ONE-TIME H-001 + H-002 test on Holdout P
    kbot h005-research-check --start D --end D             H-005 rule on research data E (check only, D-038)
    kbot h005-evaluate --i-understand-this-runs-once       ONE-TIME H-005 test on Holdout E (from 2027-02-01)
"""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys
import time
from collections import Counter
from pathlib import Path

from kbot.config import Settings, load_settings
from kbot.logging_setup import setup_logging

log = logging.getLogger("kbot")


def _signer(s: Settings, env: str):
    from kbot.kalshi.auth import Signer
    key_id, path = s.key_for(env)  # type: ignore[arg-type]
    return Signer(key_id, path)


def cmd_config(s: Settings, _a) -> int:
    print(json.dumps(s.redacted(), indent=2))
    return 0


def cmd_record(s: Settings, a) -> int:
    from kbot.kalshi.rest import ReadOnlyClient
    from kbot.recorder.app import Recorder
    if a.no_orderbook:
        s.recorder_orderbook = False
    signer = _signer(s, s.recorder_env)
    rec = Recorder(s, signer=signer, rest=ReadOnlyClient(s.recorder_env, signer))
    summary = asyncio.run(rec.run(duration_s=a.minutes * 60 if a.minutes else None))
    print(json.dumps(summary, indent=2))
    return 0


def cmd_record_spot(s: Settings, a) -> int:
    from kbot.recorder.spot import SpotRecorder
    rec = SpotRecorder(s.data_dir, products=tuple(a.product))
    summary = asyncio.run(rec.run(duration_s=a.minutes * 60 if a.minutes else None))
    print(json.dumps(summary, indent=2))
    return 1 if summary.get("failed") else 0


def _iter_meta(data_dir: Path):
    for p in sorted((data_dir / "raw" / "meta").glob("*.jsonl")):
        with open(p) as f:
            for line in f:
                line = line.strip()
                if line:
                    try:
                        yield json.loads(line)
                    except json.JSONDecodeError:
                        continue


def cmd_status(s: Settings, a) -> int:
    raw = s.data_dir / "raw"
    if not raw.exists():
        print("No recorded data yet.")
        return 0
    files = [p for p in raw.rglob("*.jsonl.zst")]
    total = sum(p.stat().st_size for p in files)
    by_ch: Counter = Counter()
    for p in files:
        by_ch[p.name.split("__")[0]] += p.stat().st_size
    print(f"raw files: {len(files)}  compressed size: {total/1e9:.2f} GB")
    for ch, b in by_ch.most_common():
        print(f"  {ch:28s} {b/1e6:10.1f} MB")
    kinds: Counter = Counter()
    sessions: dict[str, dict] = {}
    recent: list[dict] = []
    for e in _iter_meta(s.data_dir):
        kinds[e["kind"]] += 1
        sid = e.get("session_id", "?")
        ss = sessions.setdefault(sid, {"start": None, "end": None})
        if e["kind"] == "session_start":
            ss["start"] = e["utc"]
        if e["kind"] == "session_end":
            ss["end"] = e["utc"]
        if e["kind"] in ("ws_disconnected", "seq_gap", "market_silent", "unexpected_second_sid",
                         "clock_sleep", "clock_stall", "queue_overflow_start",
                         "subscribe_error", "market_poll_error"):
            recent.append(e)
    print(f"\nsessions: {len(sessions)}")
    for sid, ss in list(sessions.items())[-a.sessions:]:
        print(f"  {sid}  start={ss['start']}  end={ss['end'] or '(running or crashed)'}")
    print("\nevent counts:", dict(kinds))
    if recent:
        print(f"\nlast {min(len(recent), a.events)} problem events:")
        for e in recent[-a.events:]:
            extra = {k: v for k, v in e.items() if k not in ("event_id", "session_id", "wall_ts", "utc", "kind")}
            print(f"  {e['utc']} {e['kind']} {json.dumps(extra, default=str)[:160]}")
    return 0


def cmd_cf_depth(s: Settings, a) -> int:
    """Binary-search the oldest hour for which CF history returns data (owner's account)."""
    from kbot.kalshi.rest import KalshiHTTPError, ReadOnlyClient

    async def run() -> dict:
        c = ReadOnlyClient("prod", _signer(s, "prod"), tokens_per_s=40)
        hour = 3_600_000
        now_h = (int(time.time() * 1000) // hour) * hour - 2 * hour

        async def has_data(h: int) -> bool:
            try:
                return len(await c.cf_history_hour(h)) > 0
            except KalshiHTTPError:
                return False

        try:
            if not await has_data(now_h):
                return {"error": "no data for a recent hour"}
            lo_days = 0
            hi_days = 1
            while hi_days <= a.max_days and await has_data(now_h - hi_days * 24 * hour):
                lo_days, hi_days = hi_days, hi_days * 2
            if hi_days > a.max_days:
                return {"oldest_with_data_days_ago": f">= {lo_days} (search capped at {a.max_days})"}
            while hi_days - lo_days > 1:
                mid = (lo_days + hi_days) // 2
                if await has_data(now_h - mid * 24 * hour):
                    lo_days = mid
                else:
                    hi_days = mid
            return {"oldest_with_data_days_ago": lo_days, "first_missing_days_ago": hi_days}
        finally:
            await c.aclose()

    print(json.dumps(asyncio.run(run()), indent=2))
    return 0


def cmd_db_import_meta(s: Settings, _a) -> int:
    from kbot.db import import_meta_events
    n = import_meta_events(s.database_url, _iter_meta(s.data_dir))
    print(f"imported {n} new events")
    return 0


def _write_jsonl(path: Path, rows) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w") as f:
        for r in rows:
            f.write(json.dumps(r, default=str) + "\n")
    return path


def _stamp() -> str:
    return time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())


def cmd_validate_settlements(s: Settings, a) -> int:
    from kbot.ingest.replay import load_meta
    from kbot.validate import brti_from_recordings, check_to_dict, registry_from_meta, validate_settlements

    reg = registry_from_meta(load_meta(s.data_dir))
    brti = brti_from_recordings(s.data_dir)
    if a.cf:
        from kbot.cfcache import fetch_hours, hours_for_markets
        from kbot.kalshi.rest import ReadOnlyClient

        async def fill():
            c = ReadOnlyClient("prod", _signer(s, "prod"), tokens_per_s=40)
            try:
                settled = [m for m in reg.markets.values() if m.expiration_value is not None]
                rows = await fetch_hours(c, hours_for_markets(settled), s.data_dir / "cf")
            finally:
                await c.aclose()
            for r in rows.values():
                brti.add_cf_history(r)
        asyncio.run(fill())
    rep = validate_settlements(s.data_dir, brti=brti, reg=reg)
    out = _write_jsonl(s.data_dir / "derived" / "validation" / f"settlements_{_stamp()}.jsonl",
                       [check_to_dict(c) for c in rep.checks])
    summ = rep.summary()
    print(json.dumps(summ, indent=2))
    for c in rep.checks:
        if c.status == "mismatch" or c.target_status == "chain_mismatch" or c.target_local == "local_mismatch":
            print(f"  PROBLEM {c.ticker}: status={c.status} computed={c.computed} official={c.official} "
                  f"target={c.target_status}/{c.target_local} {c.notes}")
    if rep.brti_conflicts:
        print(f"  BRTI source conflicts (first 5): {rep.brti_conflicts[:5]}")
    print(f"details: {out}")
    print("RESULT:", "PASS" if rep.ok else "FAIL")
    if a.db:
        from kbot.db import save_settlement_report
        n = save_settlement_report(s.database_url, reg, rep.checks)
        print(f"saved {n} checks to Postgres")
    return 0 if rep.ok else 1


def cmd_validate_books(s: Settings, a) -> int:
    from kbot.validate import to_jsonable, validate_books
    start = int((time.time() - a.hours * 3600) * 1000) if a.hours else None
    res = validate_books(s.data_dir, start_ms=start)
    out = _write_jsonl(s.data_dir / "derived" / "validation" / f"books_{_stamp()}.jsonl",
                       [{"ticker": k} | to_jsonable(v) for k, v in res["markets"].items()])
    def r4(x):
        return None if x is None else round(x, 4)
    print(f"markets: {len(res['markets'])}  ticker checks: {res['ticker_checks']}  seq gaps: {res['seq_gaps']}  "
          f"exact match (exchange time): {r4(res['overall_match_rate'])}  within 1 s: {r4(res['overall_near_rate'])}")
    for tk, v in res["markets"].items():
        nr = v["near_rate"]
        flag = "" if (nr is None or nr >= 0.99) and not v["off_grid"] else "  <-- check"
        print(f"  {tk}: checks={v['ticker_checks']} exact={r4(v['match_rate'])} within_1s={r4(nr)} "
              f"invalid={v['checks_while_invalid']} crossed={v['crossed_events']} off_grid={v['off_grid']}{flag}")
    print(f"details: {out}")
    return 0


def cmd_markets_download(s: Settings, a) -> int:
    from kbot.kalshi.rest import ReadOnlyClient
    from kbot.research.labels import save_markets_file

    async def run():
        c = ReadOnlyClient("prod", None, tokens_per_s=40)
        try:
            out, cursor = [], None
            while True:
                params = {"series_ticker": a.series, "status": "settled", "limit": 1000}
                if cursor:
                    params["cursor"] = cursor
                body = await c.get("/markets", params=params)
                out.extend(body.get("markets", []))
                cursor = body.get("cursor")
                if not cursor or (a.max and len(out) >= a.max):
                    return out
        finally:
            await c.aclose()
    ms = asyncio.run(run())
    p = save_markets_file(s.data_dir, a.series, ms)
    closes = sorted(m["close_time"] for m in ms)
    print(f"{len(ms)} settled markets ({closes[0] if closes else '-'} .. {closes[-1] if closes else '-'}) -> {p}")
    print("note: live tier only (markets settled after the historical cutoff); see VERIFIED_FACTS 8.3")
    return 0


def cmd_cf_download(s: Settings, a) -> int:
    from kbot.cfcache import HOUR_MS, fetch_hours, hour_floor
    from kbot.kalshi.rest import ReadOnlyClient
    end = hour_floor(int(time.time() * 1000)) - HOUR_MS
    hours = [end - i * HOUR_MS for i in range(int(a.days * 24))]

    async def run():
        c = ReadOnlyClient("prod", _signer(s, "prod"), tokens_per_s=40)
        try:
            return await fetch_hours(c, hours, s.data_dir / "cf")
        finally:
            await c.aclose()
    rows = asyncio.run(run())
    empty = [h for h, r in rows.items() if not r]
    print(f"{len(rows)} hours cached in {s.data_dir / 'cf'}; empty hours: {len(empty)}")
    return 0


def cmd_build_labels(s: Settings, a) -> int:
    from kbot.cfcache import fetch_hours, hours_for_markets
    from kbot.kalshi.rest import ReadOnlyClient
    from kbot.market.registry import Market
    from kbot.research.labels import build_labels, load_markets_file, save_labels
    from kbot.state.brti import BrtiSeries

    ms = load_markets_file(s.data_dir, a.series)
    if not ms:
        print("no markets file; run `kbot markets-download` first")
        return 2
    objs = [Market.from_api(m) for m in ms]
    brti = BrtiSeries()

    async def run():
        c = ReadOnlyClient("prod", _signer(s, "prod"), tokens_per_s=40)
        try:
            return await fetch_hours(c, hours_for_markets(objs), s.data_dir / "cf")
        finally:
            await c.aclose()
    for r in asyncio.run(run()).values():
        brti.add_cf_history(r)
    rows = build_labels(ms, brti)
    p = save_labels(s.data_dir, a.series, rows)
    st = Counter(r["status"] for r in rows)
    usable = sum(r["usable"] for r in rows)
    print(f"{len(rows)} labelled markets: {dict(st)}; usable: {usable} -> {p}")
    bad = [r for r in rows if r["status"] == "mismatch"]
    for r in bad[:10]:
        print(f"  MISMATCH {r['ticker']}: computed {r['computed_value']} official {r['official_value']}")
    return 0 if not bad else 1


def cmd_db_backup(s: Settings, a) -> int:
    import shutil
    import subprocess
    pg_dump = shutil.which("pg_dump") or "/Applications/Postgres.app/Contents/Versions/latest/bin/pg_dump"
    url = s.database_url.replace("postgresql+psycopg://", "postgresql://")
    out = s.data_dir / "backups" / f"kbot_{_stamp()}.dump"
    out.parent.mkdir(parents=True, exist_ok=True)
    r = subprocess.run([pg_dump, "--format=custom", f"--file={out}", url], capture_output=True, text=True)
    if r.returncode != 0:
        print(f"pg_dump failed: {r.stderr.strip()[:300]}")
        return 1
    print(f"backup written: {out} ({out.stat().st_size/1e6:.2f} MB)")
    return 0


def cmd_trades_download(s: Settings, a) -> int:
    from kbot.kalshi.rest import ReadOnlyClient
    from kbot.market.registry import iso_ms
    from kbot.research.h001_run import research_markets
    from kbot.research.trades import download

    markets = research_markets(s.data_dir, a.series)
    if a.max_markets:
        markets = markets[: a.max_markets]

    async def run():
        # Authenticated (read-only key): account rate limits instead of stricter anonymous ones.
        c = ReadOnlyClient("prod", _signer(s, "prod"), tokens_per_s=a.rate)
        try:
            cut = (await c.get("/historical/cutoff", auth=True))["trades_created_ts"]
            return await download(c, s.data_dir, a.series, markets, iso_ms(cut) // 1000)
        finally:
            await c.aclose()
    n = asyncio.run(run())
    print(f"research markets: {len(markets)}; new checkpoint records: {n}")
    return 0


def cmd_h001_research(s: Settings, a) -> int:
    from dataclasses import asdict

    from kbot.research.h001 import WINDOWS_MIN, day_block_bootstrap, select_window
    from kbot.research.h001_run import build_rows
    from kbot.research.trades import OFFSETS_S

    rows, notes = build_rows(s.data_dir, a.series)
    w, means = select_window(rows)
    comps = [day_block_bootstrap(rows, w, off, resamples=a.resamples) for off in OFFSETS_S]
    print("H-001 RESEARCH PERIOD ONLY (markets closing 2026-09-23 .. 2026-10-31). Holdout P not touched.")
    print(f"rows: {len(rows)}  notes: {dict(notes)}")
    print("volatility window selection (mean log loss, lower is better):",
          {f"{k} min": round(v, 5) for k, v in means.items()}, f"-> selected {w} min")
    print(f"{'checkpoint':>10} {'n':>6} {'days':>5} {'LL market':>10} {'LL model':>10} {'diff':>9} {'99% CI':>22}")
    for c in comps:
        if c:
            print(f"{c.offset_s:>9}s {c.n:>6} {c.n_days:>5} {c.ll_market:>10.5f} {c.ll_model:>10.5f} "
                  f"{c.diff:>9.5f}  [{c.ci_low:.5f}, {c.ci_high:.5f}]")
    out = s.data_dir / "derived" / "h001" / f"research_{_stamp()}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"selected_window_min": w, "window_means": means, "notes": dict(notes),
                               "windows_tried": list(WINDOWS_MIN),
                               "comparisons": [asdict(c) for c in comps if c]}, indent=2))
    print(f"saved: {out}")
    print("diff > 0 means Model 0 had lower log loss than the last trade price. Research data only: not a result.")
    return 0


def cmd_h002_research(s: Settings, a) -> int:
    from dataclasses import asdict

    from kbot.research.h002 import CANDIDATES, fit, mean_log_loss, select
    from kbot.research.h002_run import build_zrows, compare_with_market, split

    rows, notes = build_zrows(s.data_dir, a.series)
    train, valid = split(rows)
    winner, scores = select(train, valid)
    print("H-002 RESEARCH DATA ONLY. Holdout P not touched.")
    print(f"rows: {len(rows)} (fit {len(train)}, validate {len(valid)})  notes: {dict(notes)}")
    from kbot.research.h001 import log_loss
    baseline = sum(log_loss(r.p0, r.y) for r in valid) / len(valid)
    print(f"validation mean log loss: Model 0 (normal) {baseline:.5f}  " +
          "  ".join(f"{c} {scores[c]:.5f}" for c in CANDIDATES) + f"  -> selected {winner}")
    fw = fit(winner, train)
    print(f"selected candidate {winner} (fitted on Sep 23-Oct 20) vs market on Oct 21-31, 99.5% day-block CI:")
    print(f"{'checkpoint':>10} {'n':>6} {'days':>5} {'LL market':>10} {'LL model':>10} {'diff':>9} {'99.5% CI':>22}")
    comps = compare_with_market(fw, valid, resamples=a.resamples)
    for c in comps:
        if c:
            print(f"{c.offset_s:>9}s {c.n:>6} {c.n_days:>5} {c.ll_market:>10.5f} {c.ll_model:>10.5f} "
                  f"{c.diff:>9.5f}  [{c.ci_low:.5f}, {c.ci_high:.5f}]")
    frozen = fit(winner, rows)          # registered: refit the winner on all research data, then freeze
    out = s.data_dir / "derived" / "h002" / f"frozen_{_stamp()}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"selected": winner, "validation_scores": scores, "validation_model0": baseline,
                               "fit_period": "2026-09-23..2026-10-20", "validation_period": "2026-10-21..2026-10-31",
                               "frozen_params_all_research": frozen.params(),
                               "frozen_model": frozen.to_json(),
                               "validation_comparison": [asdict(c) for c in comps if c],
                               "in_sample_all_research_ll": mean_log_loss(frozen, rows)}, indent=2, default=str))
    print(f"frozen parameters for the Holdout P evaluation: {out}")
    print("Research data only: not the H-002 result.")
    return 0


def cmd_market_calibration(s: Settings, a) -> int:
    from kbot.research.calibration import run
    res = run(s.data_dir, a.series, level=a.level, resamples=a.resamples)
    out = s.data_dir / "derived" / "calibration" / f"calibration_{_stamp()}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(res, indent=2))
    n = res["notes"]
    print(f"MARKET CALIBRATION (D-033) - {res['period']}")
    print(f"markets: {n.get('markets', 0)}  observations: {n.get('obs', 0)}  missing trade: {n.get('no_trade', 0)}")
    print("gap = YES win rate - mean price (+ favours buying YES, - favours buying NO); "
          f"CI = {res['level']:.0%} day-block bootstrap; after_fee = |gap| - taker fee, BEFORE spread")
    off = None
    for c in res["cells"]:
        if c["offset_s"] != off:
            off = c["offset_s"]
            print(f"\n  {off}s before close")
            print("    bucket      n     price   win     gap       CI                  fee     after_fee")
        flag = "  <-- significant" if c["significant"] else ""
        print(f"    {c['bucket']:<10}{c['n']:>6}  {c['mean_price']:.3f}  {c['win_rate']:.3f}  {c['gap']:+.4f}  "
              f"[{c['ci_lo']:+.4f}, {c['ci_hi']:+.4f}]  {c['fee']:.4f}  {c['after_fee']:+.4f}{flag}")
    sm = res["summary"]
    print(f"\ncells: {sm['cells']}  significant: {sm['significant']}  expected by chance: {sm['expected_by_chance']}  "
          f"significant and positive after fee: {sm['significant_and_positive_after_fee']}")
    print("Limits: last trade is not an executable price (spread unknown for this period); "
          "results are upper bounds and candidates only.")
    print(f"details: {out}")
    return 0


def cmd_holdout_evaluate(s: Settings, a) -> int:
    from kbot.config import REPO_ROOT
    from kbot.kalshi.rest import ReadOnlyClient
    from kbot.market.registry import iso_ms
    from kbot.research.holdout_eval import HoldoutLocked, evaluate
    from kbot.research.trades import download

    def fetch(markets):
        async def run():
            c = ReadOnlyClient("prod", _signer(s, "prod"), tokens_per_s=a.rate)
            try:
                cut = (await c.get("/historical/cutoff", auth=True))["trades_created_ts"]
                return await download(c, s.data_dir, a.series, markets, iso_ms(cut) // 1000, _allow_holdout=True)
            finally:
                await c.aclose()
        n = asyncio.run(run())
        print(f"holdout checkpoint trades downloaded: {n} new")

    try:
        res = evaluate(REPO_ROOT, s.data_dir, confirm=a.i_understand_this_runs_once, download_trades=fetch,
                       series=a.series)
    except HoldoutLocked as e:
        print(str(e))
        return 2
    print(f"HOLDOUT P — {res['markets']} markets ({res['period']})")
    for name in ("H-001", "H-002"):
        v = res[name]
        print(f"\n{name}: {'PASS' if v['pass'] else 'FAIL'} (needs CI above 0 at {v['level']:.1%} at >= 1 checkpoint)")
        for c in v["comparisons"]:
            print(f"  {c['offset_s']:>4}s n={c['n']} days={c['n_days']} diff={c['diff']:.5f} "
                  f"CI=[{c['ci_low']:.5f}, {c['ci_high']:.5f}]")
    print("\nRecorded in docs/RESEARCH_LOG.md and data/derived/holdout/P_result.json. This cannot be re-run.")
    return 0


def cmd_h005_research_check(s: Settings, a) -> int:
    from kbot.research import h005
    try:
        res = h005.research_check(str(s.data_dir), h005._day(a.start), h005._day(a.end), a.procs)
    except h005.H005Refused as e:
        print(str(e))
        return 2
    h005.print_report(res, f"H-005 RESEARCH CHECK (not the holdout): closes {a.start} <= close < {a.end}")
    return 0


def cmd_h005_evaluate(s: Settings, a) -> int:
    from kbot.config import REPO_ROOT
    from kbot.research import h005
    try:
        res = h005.holdout_evaluate(str(REPO_ROOT), str(s.data_dir), a.i_understand_this_runs_once, procs=a.procs)
    except h005.H005Refused as e:
        print(str(e))
        return 2
    h005.print_report(res, "H-005 — HOLDOUT E (January 2027) — ONE-TIME RESULT")
    print("\nRecorded in docs/RESEARCH_LOG.md and data/derived/h005/E_result.json. This cannot be re-run.")
    return 0


def _overnight_log(s: Settings, all_hours: bool) -> Path:
    return s.data_dir / "derived" / "paper_overnight" / ("events_allhours.jsonl" if all_hours else "events.jsonl")


def cmd_overnight_paper(s: Settings, a) -> int:
    """Paper-trade the overnight favourite (D-045). Read-only: Kalshi market data in, a local log out. No orders."""
    from decimal import Decimal

    from kbot.kalshi.rest import ReadOnlyClient
    from kbot.paper.overnight import OvernightPaper
    signer = None
    try:
        signer = _signer(s, "prod")
    except Exception:  # noqa: BLE001 - market data is public; the read-only key only raises the rate limit
        log.info("no read-only production key configured; reading anonymously")

    async def run() -> int:
        c = ReadOnlyClient("prod", signer, tokens_per_s=20)
        try:
            p = OvernightPaper(c, _overnight_log(s, a.all_hours), contracts=Decimal(a.contracts), auth=signer is not None,
                               all_hours=a.all_hours)
            if a.check:
                out = await p.check_once()
                for k, v in out.items():
                    print(f"{k:>22}: {v}")
                return 0 if out.get("ok") else 1
            await p.run(minutes=a.minutes)
            return 0
        finally:
            await c.aclose()
    try:
        return asyncio.run(run())
    except KeyboardInterrupt:
        print("stopped")
        return 0


def cmd_overnight_report(s: Settings, a) -> int:
    from kbot.paper.overnight import load_events, report
    print(report(load_events(_overnight_log(s, a.all_hours))))
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="kbot")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("config")
    r = sub.add_parser("record")
    r.add_argument("--minutes", type=float, default=None, help="stop after N minutes (default: run until Ctrl+C)")
    r.add_argument("--no-orderbook", action="store_true", help="record BRTI, trades and ticker only")
    rs = sub.add_parser("record-spot", help="record Coinbase BTC spot price (separate process, D-031)")
    rs.add_argument("--minutes", type=float, default=None, help="stop after N minutes (default: run until Ctrl+C)")
    rs.add_argument("--product", action="append", default=None, help="Coinbase product id (default BTC-USD)")
    st = sub.add_parser("status")
    st.add_argument("--sessions", type=int, default=10)
    st.add_argument("--events", type=int, default=15)
    cf = sub.add_parser("cf-depth")
    cf.add_argument("--max-days", type=int, default=2000)
    sub.add_parser("db-import-meta")
    vs = sub.add_parser("validate-settlements")
    vs.add_argument("--cf", action="store_true", help="fill uncaptured windows from CF history (read-only)")
    vs.add_argument("--db", action="store_true", help="save markets and checks to Postgres")
    vb = sub.add_parser("validate-books")
    vb.add_argument("--hours", type=float, default=None, help="only the last N hours")
    md = sub.add_parser("markets-download")
    md.add_argument("--series", default="KXBTC15M")
    md.add_argument("--max", type=int, default=None)
    cd = sub.add_parser("cf-download")
    cd.add_argument("--days", type=float, default=7)
    bl = sub.add_parser("build-labels")
    bl.add_argument("--series", default="KXBTC15M")
    sub.add_parser("db-backup")
    td = sub.add_parser("trades-download")
    td.add_argument("--series", default="KXBTC15M")
    td.add_argument("--max-markets", type=int, default=None)
    td.add_argument("--rate", type=float, default=50, help="read tokens/s (10 per request); lower on HTTP 429")
    hr = sub.add_parser("h001-research")
    hr.add_argument("--series", default="KXBTC15M")
    hr.add_argument("--resamples", type=int, default=10_000)
    h2 = sub.add_parser("h002-research")
    h2.add_argument("--series", default="KXBTC15M")
    h2.add_argument("--resamples", type=int, default=10_000)
    mc = sub.add_parser("market-calibration", help="D-033: market price vs outcome (research period)")
    mc.add_argument("--series", default="KXBTC15M")
    mc.add_argument("--level", type=float, default=0.99)
    mc.add_argument("--resamples", type=int, default=5_000)
    he = sub.add_parser("holdout-evaluate")
    he.add_argument("--series", default="KXBTC15M")
    he.add_argument("--rate", type=float, default=50)
    he.add_argument("--i-understand-this-runs-once", action="store_true")
    h5c = sub.add_parser("h005-research-check", help="H-005 rule on research period E (D-038)")
    h5c.add_argument("--start", required=True, help="first close, e.g. 2026-11-29")
    h5c.add_argument("--end", required=True, help="end (exclusive), at most 2027-01-01")
    h5c.add_argument("--procs", type=int, default=None)
    h5e = sub.add_parser("h005-evaluate", help="ONE-TIME H-005 test on Holdout E (D-038)")
    h5e.add_argument("--i-understand-this-runs-once", action="store_true")
    h5e.add_argument("--procs", type=int, default=None)
    op = sub.add_parser("overnight-paper", help="paper-trade the overnight favourite, read-only, no orders (D-045)")
    op.add_argument("--contracts", type=int, default=100, help="paper contracts per bet (default 100)")
    op.add_argument("--minutes", type=float, default=None, help="stop after N minutes (default: run until Ctrl+C)")
    op.add_argument("--all-hours", action="store_true", help="test mode: every window, logged to events_allhours.jsonl")
    op.add_argument("--check", action="store_true", help="read the current market once and show what the rule would do")
    orp = sub.add_parser("overnight-report", help="month-by-month summary of the overnight paper log (D-045)")
    orp.add_argument("--all-hours", action="store_true", help="the test-mode log")
    a = ap.parse_args(argv)
    if getattr(a, "cmd", None) == "record-spot" and not a.product:
        a.product = ["BTC-USD"]

    try:
        s = load_settings()
    except Exception as e:
        print(f"configuration error: {e}", file=sys.stderr)
        return 2
    setup_logging(s.log_dir, s.log_level, name=a.cmd)
    handlers = {"config": cmd_config, "record": cmd_record, "record-spot": cmd_record_spot, "status": cmd_status,
                "cf-depth": cmd_cf_depth, "db-import-meta": cmd_db_import_meta,
                "validate-settlements": cmd_validate_settlements, "validate-books": cmd_validate_books,
                "markets-download": cmd_markets_download, "cf-download": cmd_cf_download,
                "build-labels": cmd_build_labels, "db-backup": cmd_db_backup,
                "trades-download": cmd_trades_download, "h001-research": cmd_h001_research,
                "h002-research": cmd_h002_research, "market-calibration": cmd_market_calibration, "holdout-evaluate": cmd_holdout_evaluate,
                "h005-research-check": cmd_h005_research_check, "h005-evaluate": cmd_h005_evaluate,
                "overnight-paper": cmd_overnight_paper, "overnight-report": cmd_overnight_report}
    return handlers[a.cmd](s, a)


if __name__ == "__main__":
    raise SystemExit(main())
