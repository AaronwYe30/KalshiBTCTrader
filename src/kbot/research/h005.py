"""H-005 — selective "bet only when the model disagrees" strategy (pre-registered 2026-12-02, D-038).

ONE-TIME evaluation on Holdout E (markets closing 2027-01-01 <= close < 2027-02-01 UTC) from the owner's
recordings. The rule, model, fill model, fee and pass level are fixed in docs/RESEARCH_LOG.md (H-005) and must
not change. This file implements exactly that text; if they disagree, the RESEARCH_LOG text wins and the run
must not be used.

Two entry points (stdlib + numpy only; `zstandard` used if installed, else the `zstd` command):
  holdout  : kbot h005-evaluate --i-understand-this-runs-once   (refuses before 2027-02-01T02:00Z, runs once)
  research : kbot h005-research-check --start 2026-11-29 --end 2026-12-31   (research period E only, no lock)
Standalone:  python3 src/kbot/research/h005.py research-check --data data --repo . --start ... --end ...
"""
from __future__ import annotations

import argparse
import datetime as dt
import glob
import hashlib
import io
import json
import math
import os
import re
import subprocess
import sys
from collections import defaultdict
from decimal import ROUND_HALF_UP, Decimal
from multiprocessing import Pool

import numpy as np

UTC = dt.timezone.utc


def _ms(y, m, d, h=0):
    return int(dt.datetime(y, m, d, h, tzinfo=UTC).timestamp() * 1000)


HOLDOUT_E = (_ms(2027, 1, 1), _ms(2027, 2, 1))
RESEARCH_E = (_ms(2026, 11, 29), _ms(2027, 1, 1))
EARLIEST_HOLDOUT_RUN = _ms(2027, 2, 1, 2)          # every January market settled
FROZEN_NAME = "frozen_model_20261202.json"
FROZEN_SHA256 = "286e0c9a75e70752c79b86156ddd11013ad5e83bf541f14b5962eea7ba83df35"
THRESH = 0.05            # model prob - price - exact taker fee >= 5c
LAT_MS = 250             # fill checked against the book 250 ms (exchange time) after the decision
EVAL_CONTRACTS = 10      # P&L fee: Kalshi rounding round_up(0.07*C*P*(1-P)) to the cent, C = 10
MIN_BETS = 500
LEVEL = 0.99
RESAMPLES = 10_000
SEED = 20261202


class H005Refused(RuntimeError):
    pass


# ---------------------------------------------------------------------------------------------- raw reading
def _lines(path):
    try:
        import zstandard
        fh = open(path, "rb")
        reader = zstandard.ZstdDecompressor().stream_reader(fh)
        yield from io.TextIOWrapper(reader, encoding="utf-8")
        fh.close()
    except ImportError:
        p = subprocess.Popen(["zstd", "-dc", path], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        yield from p.stdout
        p.wait()


def _hour_dirs(raw, start_ms, end_ms):
    out = []
    h = (start_ms // 3600000) * 3600000
    while h < end_ms:
        t = dt.datetime.fromtimestamp(h / 1000, UTC)
        d = os.path.join(raw, t.strftime("%Y-%m-%d"), t.strftime("%H"))
        out.append((h, d))
        h += 3600000
    return out


RD = re.compile(r'^\{"recv_wall_ns": (\d+).*?"session_id": "([^"]+)".*?market_ticker\\":\\"(KXBTC15M-[^\\]+)\\"'
                r'.*?price_dollars\\":\\"([0-9.]+)\\",\\"delta_fp\\":\\"(-?[0-9.]+)\\",\\"side\\":\\"(yes|no)\\"'
                r'.*?ts_ms\\":(\d+)')


def _book_chunk(args):
    """Top-of-book price changes (exchange ts, yes bid milli, yes ask milli; -1 = empty side) for the hours in
    `emit`, after replaying `warm` hours without output."""
    warm, emit = args
    books, session, out = {}, None, defaultdict(list)
    for hour_dir, do_emit in [(d, False) for d in warm] + [(d, True) for d in emit]:
        for f in sorted(glob.glob(os.path.join(hour_dir, "orderbook_delta__*.zst"))):
            for ln in _lines(f):
                m = RD.match(ln)
                if m is None:
                    if "orderbook_snapshot" in ln:
                        r = json.loads(ln)
                        if r["session_id"] != session:
                            session = r["session_id"]; books.clear()
                        msg = json.loads(r["raw"])["msg"]; t = msg.get("market_ticker")
                        if t and t.startswith("KXBTC15M"):
                            yb = {int(round(float(px) * 1000)): float(sz) for px, sz in msg.get("yes_dollars_fp") or [] if float(sz) > 0}
                            nb = {int(round(float(px) * 1000)): float(sz) for px, sz in msg.get("no_dollars_fp") or [] if float(sz) > 0}
                            books[t] = [yb, nb, max(yb) if yb else -1, max(nb) if nb else -1, None]
                    continue
                recv, sess, t, px, d, side, ts = m.groups()
                if sess != session:
                    session = sess; books.clear(); continue
                b = books.get(t)
                if b is None:
                    continue
                k = 0 if side == "yes" else 1
                lv = b[k]; pr = int(round(float(px) * 1000)); nv = lv.get(pr, 0.0) + float(d)
                if nv > 1e-9:
                    lv[pr] = nv
                else:
                    lv.pop(pr, None)
                best = b[2 + k]
                if pr > best and nv > 1e-9:
                    b[2 + k] = pr
                elif pr == best and nv <= 1e-9:
                    b[2 + k] = max(lv) if lv else -1
                q = (b[2], b[3])
                if b[4] is None or q != b[4]:
                    b[4] = q
                    if do_emit:
                        out[t].append((int(ts), b[2], 1000 - b[3] if b[3] >= 0 else -1))
    return {t: np.array(v, dtype=np.int64) for t, v in out.items()}


def load_books(raw, start_ms, end_ms, procs=None):
    hours = [d for _, d in _hour_dirs(raw, start_ms, end_ms)]
    first_warm = [d for _, d in _hour_dirs(raw, start_ms - 3600000, start_ms)]
    n = max(1, min(procs or os.cpu_count() or 1, 8))
    size = max(1, math.ceil(len(hours) / n))
    jobs = []
    for i in range(0, len(hours), size):
        warm = first_warm if i == 0 else [hours[i - 1]]
        jobs.append((warm, hours[i:i + size]))
    merged = defaultdict(list)
    with Pool(len(jobs)) as pool:
        for part in pool.map(_book_chunk, jobs):
            for t, a in part.items():
                merged[t].append(a)
    books = {}
    for t, parts in merged.items():
        a = np.concatenate(parts)
        books[t] = a[np.argsort(a[:, 0], kind="stable")]
    return books


def load_brti_1hz(raw, start_ms, end_ms):
    T, V = [], []
    for _, d in _hour_dirs(raw, start_ms, end_ms):
        for f in sorted(glob.glob(os.path.join(d, "cfbenchmarks_value__*.zst"))):
            for ln in _lines(f):
                try:
                    r = json.loads(ln); m = json.loads(r["raw"])["msg"]; x = json.loads(m["data"])
                    T.append(int(x["time"])); V.append(float(x["value"]))
                except Exception:
                    pass
    a = np.column_stack([T, V]) if T else np.zeros((0, 2))
    a = a[np.argsort(a[:, 0], kind="stable")]
    _, u = np.unique(a[:, 0], return_index=True)
    return a[u, 0].astype(np.int64), a[u, 1]


def load_markets(raw):
    mk = {}
    for f in sorted(glob.glob(os.path.join(raw, "meta", "*.jsonl"))):
        for ln in open(f):
            if '"market_snapshot"' not in ln:
                continue
            m = json.loads(ln).get("market") or {}
            t = m.get("ticker")
            if not t or not t.startswith("KXBTC15M"):
                continue
            d = mk.setdefault(t, {})
            d["close"] = int(dt.datetime.fromisoformat(m["close_time"].replace("Z", "+00:00")).timestamp() * 1000)
            if m.get("floor_strike") is not None:
                d["K"] = float(m["floor_strike"])
            if m.get("result") in ("yes", "no"):
                d["result"] = m["result"]
    return {t: d for t, d in mk.items() if "K" in d and "result" in d}


# ---------------------------------------------------------------------------------------------- features
def features(TS, VS, cl, K, tau, prev):
    """Identical to scripts/research/direction_model_2026-12-02/m_features.py (exploration)."""
    def val(t):
        k = np.searchsorted(TS, t, side="right") - 1
        return VS[np.maximum(k, 0)], np.where(k >= 0, t - TS[np.maximum(k, 0)], 10**12)
    d1 = np.diff(VS); ok1 = np.diff(TS) == 1000
    c1 = np.concatenate([[0], np.cumsum(np.where(ok1, d1, 0))]); c2 = np.concatenate([[0], np.cumsum(np.where(ok1, d1 * d1, 0))])
    cn = np.concatenate([[0], np.cumsum(ok1)])

    def sig(t, w):
        j = np.searchsorted(TS, t, side="right") - 1; i = np.searchsorted(TS, t - w * 1000, side="left"); i = np.minimum(i, j)
        n = cn[j] - cn[i]; s1 = c1[j] - c1[i]; s2 = c2[j] - c2[i]
        return np.sqrt(np.maximum((s2 - s1 * s1 / np.maximum(n, 1)) / np.maximum(n - 1, 1), 1e-6)), n
    t = cl - tau * 1000
    S, age = val(t); s15, n15 = sig(t, 900); s60, n60 = sig(t, 3600)
    if tau > 60:
        z = (S - K + 0.005) / (s15 * np.sqrt(tau - 40))
    else:
        kk = np.arange(60); wt = cl[:, None] - 60000 + 1000 * kk[None, :]
        wv, _ = val(wt.ravel()); wv = wv.reshape(wt.shape)
        known = wt <= t[:, None]
        d = np.maximum(0, (wt - t[:, None]) / 1000.0)
        npub = known.sum(1); mean = ((known * wv).sum(1) + (60 - npub) * S) / 60
        sd = s15 * np.sqrt(((~known) * d * (2 * (60 - kk[None, :]) - 1)).sum(1)) / 60
        z = (mean - K + 0.005) / np.maximum(sd, 1e-9)
    f = {"z": np.clip(z, -8, 8)}
    for h in (10, 30, 60, 300, 900, 3600):
        Sh, _ = val(t - h * 1000); f[f"r{h}"] = np.clip((S - Sh) / (s15 * np.sqrt(h)), -6, 6)
    So, _ = val(cl - 900000)
    f["since_open"] = np.clip((S - So) / (s15 * np.sqrt(max(900 - tau, 1))), -6, 6) if tau < 900 else np.zeros(len(cl))
    f["open_gap"] = np.clip((So - K) / (s15 * np.sqrt(860)), -6, 6)
    f["vol_ratio"] = np.log(s15 / s60); f["vol"] = np.log(s15)
    hr = ((cl - tau * 1000) // 3600000) % 24
    f["hs"] = np.sin(2 * np.pi * hr / 24); f["hc"] = np.cos(2 * np.pi * hr / 24); f["prev"] = prev
    good = (age <= 5000) & (n15 >= 600) & (n60 >= 2400)
    return f, good


def fee_exact(p):
    return 0.07 * p * (1 - p)


def fee_rounded(p, c=EVAL_CONTRACTS):
    return math.ceil(round(0.07 * c * p * (1 - p) * 100, 9)) / 100 / c


def settle_check(m, close, K):
    vals = [m.get(close - 60000 + 1000 * k) for k in range(60)]
    if any(v is None for v in vals):
        return None
    a = (sum(Decimal(str(v)) for v in vals) / 60).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return "yes" if a >= Decimal(str(K)) else "no"


# ---------------------------------------------------------------------------------------------- core
def run(data_dir, start_ms, end_ms, model, procs=None):
    raw = os.path.join(data_dir, "raw")
    allm = load_markets(raw)
    res_by_close = {d["close"]: d["result"] for d in allm.values()}
    mk = sorted([(d["close"], t, d["K"], d["result"]) for t, d in allm.items() if start_ms <= d["close"] < end_ms])
    if not mk:
        raise H005Refused("no settled markets with a target in the period")
    cl = np.array([m[0] for m in mk], dtype=np.int64); K = np.array([m[2] for m in mk])
    Y = np.array([1.0 if m[3] == "yes" else 0.0 for m in mk])
    prev = np.array([(1.0 if res_by_close[c - 900000] == "yes" else -1.0) if (c - 900000) in res_by_close else 0.0 for c in cl])
    TS, VS = load_brti_1hz(raw, start_ms - 2 * 3600000 - 900000, end_ms)
    books = load_books(raw, start_ms - 900000, end_ms, procs)
    taus = model["taus"]; names = model["features"]
    P, G = {}, {}
    for tau in taus:
        f, good = features(TS, VS, cl, K, tau, prev)
        X = np.stack([f[n] for n in names], 1); m = model["models"][str(tau)]
        z = (X - np.array(m["mu"])) / np.array(m["sd"])
        P[tau] = 1 / (1 + np.exp(-(m["w"][0] + z @ np.array(m["w"][1:])))); G[tau] = good
    bets, skipped_nofill, no_book, mism = [], 0, 0, []
    tsmap = dict(zip(TS.tolist(), VS.tolist()))
    for i, (c, t, k_, r) in enumerate(mk):
        chk = settle_check(tsmap, c, k_)
        if chk is not None and chk != r:
            mism.append(t)
        top = books.get(t)
        if top is None or len(top) == 0:
            no_book += 1; continue
        for tau in taus:
            if not G[tau][i]:
                continue
            p = float(P[tau][i]); t0 = c - tau * 1000
            q = np.searchsorted(top[:, 0], t0, side="right") - 1
            q2 = np.searchsorted(top[:, 0], t0 + LAT_MS, side="right") - 1
            if q < 0:
                continue
            b, a = top[q, 1] / 1000, top[q, 2] / 1000; b2, a2 = top[q2, 1] / 1000, top[q2, 2] / 1000
            side = None
            if a >= 0 and p - a - fee_exact(a) >= THRESH:
                side, px, pxL, ps = "yes", a, a2, p
            elif b >= 0 and (1 - p) - (1 - b) - fee_exact(1 - b) >= THRESH:
                side, px, pxL, ps = "no", 1 - b, 1 - b2, 1 - p
            if side is None:
                continue
            if (side == "yes" and (a2 < 0 or pxL > px + 1e-9)) or (side == "no" and (b2 < 0 or pxL > px + 1e-9)):
                skipped_nofill += 1
                break                                   # price moved away: no fill, window done
            win = Y[i] if side == "yes" else 1 - Y[i]
            bets.append({"ticker": t, "close_ms": int(c), "tau": int(tau), "side": side, "model_p": ps, "price": round(pxL, 4),
                         "win": int(win), "pnl": float(win - pxL - fee_rounded(pxL))})
            break
    return summarize(bets, len(mk), skipped_nofill, no_book, mism)


def summarize(bets, n_markets, skipped_nofill, no_book, mism):
    out = {"markets": n_markets, "markets_without_book": no_book, "windows_skipped_no_fill": skipped_nofill,
           "settlement_mismatches": mism, "bets": len(bets), "rule": {"thresh": THRESH, "latency_ms": LAT_MS,
           "fee_contracts": EVAL_CONTRACTS, "level": LEVEL, "min_bets": MIN_BETS}}
    if not bets:
        out.update(passed=False, reason="no bets"); return out
    pnl = np.array([b["pnl"] for b in bets]); day = np.array([b["close_ms"] // 86400000 for b in bets])
    days = np.unique(day); idx = {d: np.flatnonzero(day == d) for d in days}
    rng = np.random.default_rng(SEED); bs = np.empty(RESAMPLES)
    for r in range(RESAMPLES):
        pick = rng.choice(days, len(days), replace=True)
        sel = np.concatenate([idx[d] for d in pick]); bs[r] = pnl[sel].mean()
    lo99, hi99 = np.percentile(bs, [50 * (1 - LEVEL), 100 - 50 * (1 - LEVEL)]); lo95, hi95 = np.percentile(bs, [2.5, 97.5])
    out.update(mean_pnl=float(pnl.mean()), ci99=[float(lo99), float(hi99)], ci95=[float(lo95), float(hi95)], days=int(len(days)),
               win_rate=float(np.mean([b["win"] for b in bets])), mean_price=float(np.mean([b["price"] for b in bets])),
               mean_model_p=float(np.mean([b["model_p"] for b in bets])), total_pnl_1_contract=float(pnl.sum()))
    by = defaultdict(list)
    for b in bets:
        by["0-5 min in" if b["tau"] >= 600 else "5-10 min in" if b["tau"] >= 300 else "last 5 min"].append(b["pnl"])
    out["by_time"] = {k: {"n": len(v), "mean_pnl": float(np.mean(v))} for k, v in by.items()}
    out["passed"] = bool(len(bets) >= MIN_BETS and lo99 > 0)
    out["bet_list"] = bets
    return out


def print_report(res, title):
    print(title)
    print(f"markets {res['markets']}  without book {res['markets_without_book']}  settlement mismatches {len(res['settlement_mismatches'])}")
    print(f"bets {res['bets']}  windows skipped (price moved before fill) {res['windows_skipped_no_fill']}")
    if res["bets"]:
        print(f"won {res['win_rate']:.1%}  model said {res['mean_model_p']:.1%}  avg price {100*res['mean_price']:.1f}c")
        print(f"profit per contract {100*res['mean_pnl']:+.2f}c   99% CI [{100*res['ci99'][0]:+.2f}, {100*res['ci99'][1]:+.2f}]c   "
              f"95% CI [{100*res['ci95'][0]:+.2f}, {100*res['ci95'][1]:+.2f}]c   ({res['days']} days)")
        for k, v in res["by_time"].items():
            print(f"  {k:<12} n {v['n']:>4}  {100*v['mean_pnl']:+.2f}c")
    print(f"pass rule: >= {MIN_BETS} bets and the {LEVEL:.0%} CI entirely above 0  ->  {'PASS' if res.get('passed') else 'FAIL'}")


def load_frozen(data_dir):
    p = os.path.join(data_dir, "derived", "h005", FROZEN_NAME)
    raw = open(p, "rb").read()
    if hashlib.sha256(raw).hexdigest() != FROZEN_SHA256:
        raise H005Refused(f"frozen model {p} does not match the registered sha256")
    return json.loads(raw)


def preflight(data_dir):
    """Checks that cannot reveal anything about January: recordings exist for every January hour (names only) and
    the decompressor works on a December file. Problems are reported before the lock is written."""
    raw = os.path.join(data_dir, "raw")
    hours = _hour_dirs(raw, HOLDOUT_E[0], HOLDOUT_E[1])
    missing = [d for _, d in hours if not glob.glob(os.path.join(d, "orderbook_delta__*.zst"))]
    dec = sorted(glob.glob(os.path.join(raw, "2026-12-31", "*", "cfbenchmarks_value__*.zst")))
    if not dec:
        raise H005Refused("refused before locking: no 2026-12-31 recordings (needed for look-back features)")
    next(iter(_lines(dec[0])))
    meta = glob.glob(os.path.join(raw, "meta", "2027-01-*.jsonl"))
    print(f"preflight: {len(hours) - len(missing)}/{len(hours)} January hours have order-book files; "
          f"{len(meta)}/31 January meta files")
    if len(meta) < 16:
        raise H005Refused("refused before locking: market snapshots (raw/meta) missing for most of January")
    if len(missing) > len(hours) // 2:
        raise H005Refused("refused before locking: more than half of January has no order-book recordings")


def research_check(data_dir, start_ms, end_ms, procs=None):
    if not (RESEARCH_E[0] <= start_ms < end_ms <= RESEARCH_E[1]):
        raise H005Refused("research check is only allowed inside research period E: 2026-11-29 <= close < 2027-01-01")
    return run(data_dir, start_ms, end_ms, load_frozen(data_dir), procs)


def holdout_evaluate(repo_root, data_dir, confirm, now_ms=None, procs=None):
    if not confirm:
        raise H005Refused("refused: add --i-understand-this-runs-once (H-005 is evaluated on Holdout E exactly once)")
    now_ms = now_ms if now_ms is not None else int(dt.datetime.now(UTC).timestamp() * 1000)
    if now_ms < EARLIEST_HOLDOUT_RUN:
        raise H005Refused("refused: Holdout E (January 2027) is not complete; run on or after 2027-02-01 02:00 UTC")
    log = os.path.join(repo_root, "docs", "RESEARCH_LOG.md")
    if "## H-005" not in open(log, encoding="utf-8").read():
        raise H005Refused("refused: H-005 is not registered in docs/RESEARCH_LOG.md")
    model = load_frozen(data_dir)
    lock = os.path.join(data_dir, "derived", "h005", "E.lock")
    if os.path.exists(lock):
        raise H005Refused(f"refused: H-005 was already evaluated on Holdout E ({lock} exists). It cannot be re-run.")
    preflight(data_dir)
    with open(lock, "x") as fh:                         # written before any holdout data is read
        fh.write(dt.datetime.now(UTC).isoformat() + "\n")
    res = run(data_dir, HOLDOUT_E[0], HOLDOUT_E[1], model, procs)
    res["evaluated_utc"] = dt.datetime.now(UTC).isoformat(); res["holdout"] = "E 2027-01-01 <= close < 2027-02-01"
    with open(os.path.join(data_dir, "derived", "h005", "E_result.json"), "w") as fh:
        json.dump(res, fh, indent=1)
    with open(log, "a", encoding="utf-8") as fh:
        fh.write(f"\n**H-005 Holdout E result ({res['evaluated_utc'][:10]}):** **{'PASS' if res['passed'] else 'FAIL'}** "
                 f"(>= {MIN_BETS} bets and {LEVEL:.0%} CI above 0). Bets {res['bets']} of {res['markets']} markets; "
                 + (f"profit per contract {100*res['mean_pnl']:+.2f}c, 99% CI [{100*res['ci99'][0]:+.2f}, {100*res['ci99'][1]:+.2f}]c, "
                    f"won {res['win_rate']:.1%} at avg price {100*res['mean_price']:.1f}c, model said {res['mean_model_p']:.1%}. "
                    if res['bets'] else "") + "Details: data/derived/h005/E_result.json.\n")
    return res


def _day(s):
    t = dt.datetime.fromisoformat(s)
    return int((t if t.tzinfo else t.replace(tzinfo=UTC)).timestamp() * 1000)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    rc = sub.add_parser("research-check")
    rc.add_argument("--data", default="data"); rc.add_argument("--start", required=True); rc.add_argument("--end", required=True)
    rc.add_argument("--procs", type=int, default=None)
    rc.add_argument("--dump", default=None, help="write the bet list as JSON (checking only)")
    he = sub.add_parser("holdout")
    he.add_argument("--data", default="data"); he.add_argument("--repo", default=".")
    he.add_argument("--i-understand-this-runs-once", action="store_true")
    a = ap.parse_args()
    try:
        if a.cmd == "research-check":
            r = research_check(a.data, _day(a.start), _day(a.end), a.procs)
            if a.dump:
                json.dump(r.get("bet_list", []), open(a.dump, "w"))
            print_report(r, f"H-005 RESEARCH CHECK (not the holdout): closes {a.start} <= close < {a.end}")
        else:
            r = holdout_evaluate(a.repo, a.data, a.i_understand_this_runs_once)
            print_report(r, "H-005 — HOLDOUT E (January 2027) — ONE-TIME RESULT")
    except H005Refused as e:
        print(str(e)); sys.exit(2)
