"""Postgres access (Stage 1: recorder sessions and data gaps only).

Schema lives in migrations/ (Alembic). Raw market data is NOT stored in Postgres (SPEC §10).
"""
from __future__ import annotations

from collections.abc import Iterable

from sqlalchemy import create_engine, text

SESSION_KINDS = {"session_start", "session_end"}
GAP_KINDS = {"ws_disconnected", "seq_gap", "market_silent", "clock_sleep", "clock_stall", "queue_overflow_start",
             "queue_overflow_end", "orderbook_resnapshot"}


def import_meta_events(database_url: str, events: Iterable[dict]) -> int:
    """Insert recorder meta events. Idempotent on event_id."""
    eng = create_engine(database_url)
    n = 0
    with eng.begin() as conn:
        for e in events:
            kind = e.get("kind")
            if kind in SESSION_KINDS:
                if kind == "session_start":
                    res = conn.execute(text(
                        "INSERT INTO collection_sessions (session_id, started_at, start_event_id, settings) "
                        "VALUES (:sid, to_timestamp(:ts), :eid, CAST(:settings AS jsonb)) "
                        "ON CONFLICT (session_id) DO NOTHING"),
                        {"sid": e["session_id"], "ts": e["wall_ts"], "eid": e["event_id"],
                         "settings": _json(e.get("settings", {}))})
                else:
                    res = conn.execute(text(
                        "UPDATE collection_sessions SET ended_at = to_timestamp(:ts), summary = CAST(:summary AS jsonb) "
                        "WHERE session_id = :sid AND ended_at IS NULL"),
                        {"sid": e["session_id"], "ts": e["wall_ts"],
                         "summary": _json({k: v for k, v in e.items() if k not in ("event_id", "session_id")})})
                n += res.rowcount or 0
            elif kind in GAP_KINDS:
                res = conn.execute(text(
                    "INSERT INTO data_gaps (event_id, session_id, kind, occurred_at, details) "
                    "VALUES (:eid, :sid, :kind, to_timestamp(:ts), CAST(:details AS jsonb)) "
                    "ON CONFLICT (event_id) DO NOTHING"),
                    {"eid": e["event_id"], "sid": e["session_id"], "kind": kind, "ts": e["wall_ts"],
                     "details": _json({k: v for k, v in e.items()
                                       if k not in ("event_id", "session_id", "kind", "wall_ts", "utc")})})
                n += res.rowcount or 0
    return n


def _json(obj) -> str:
    import json
    return json.dumps(obj, default=str)


def save_settlement_report(database_url: str, reg, checks, rule_version: str = "KXBTC15M-v1") -> int:
    """Upsert markets and insert one settlement_checks row per check (Stage 2)."""
    import json

    from kbot.market.registry import Market

    def ts(ms):
        return ms / 1000

    eng = create_engine(database_url)
    with eng.begin() as conn:
        for m in reg.markets.values():
            assert isinstance(m, Market)
            conn.execute(text(
                "INSERT INTO markets (ticker, series, open_time, close_time, floor_strike, expiration_value, result, "
                "strike_type, rules_hash, status, updated_at) VALUES (:t, :s, to_timestamp(:o), to_timestamp(:c), :k, "
                ":a, :r, :st, :rh, :stat, now()) ON CONFLICT (ticker) DO UPDATE SET floor_strike = EXCLUDED.floor_strike, "
                "expiration_value = EXCLUDED.expiration_value, result = EXCLUDED.result, rules_hash = EXCLUDED.rules_hash, "
                "status = EXCLUDED.status, updated_at = now()"),
                {"t": m.ticker, "s": m.ticker.split("-")[0], "o": ts(m.open_ms), "c": ts(m.close_ms),
                 "k": m.floor_strike, "a": m.expiration_value, "r": m.result, "st": m.strike_type,
                 "rh": m.rules_hash, "stat": m.status})
        for c in checks:
            conn.execute(text(
                "INSERT INTO settlement_checks (ticker, rule_version, status, computed, official, n_ticks, "
                "missing_seconds, sources, target_status, target_local, notes) VALUES (:t, :rv, :st, :cp, :of, :n, :ms, "
                "CAST(:src AS jsonb), :ts, :tl, CAST(:notes AS jsonb))"),
                {"t": c.ticker, "rv": rule_version, "st": c.status, "cp": c.computed, "of": c.official, "n": c.n_ticks,
                 "ms": c.missing_seconds, "src": json.dumps(c.sources), "ts": c.target_status, "tl": c.target_local,
                 "notes": json.dumps(c.notes)})
    return len(checks)
