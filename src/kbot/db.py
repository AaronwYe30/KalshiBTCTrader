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
