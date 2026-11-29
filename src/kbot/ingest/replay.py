"""Read recorded raw data back in time order (SPEC §10.1).

Files: data/raw/YYYY-MM-DD/HH/<channel>__<session>.jsonl.zst, each line
{"recv_wall_ns", "recv_mono_ns", "conn", "session_id", "raw"}. Files of the same channel are
already in receive order; this merges several channels/sessions by recv_wall_ns and inserts
connection markers from the meta log so consumers can reset sequence state on reconnects.
"""
from __future__ import annotations

import heapq
import json
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from kbot.recorder.storage import iter_zst_lines


@dataclass(frozen=True)
class Rec:
    recv_wall_ns: int
    conn: str
    session_id: str
    channel: str
    msg: dict


def load_meta(data_dir: Path) -> list[dict]:
    out = []
    for p in sorted((data_dir / "raw" / "meta").glob("*.jsonl")):
        for line in p.read_text().splitlines():
            if line.strip():
                try:
                    out.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
    return out


def raw_files(data_dir: Path, channels: Iterable[str], start_ms: int | None = None,
              end_ms: int | None = None) -> list[Path]:
    chans = set(channels)
    out = []
    root = data_dir / "raw"
    for day in sorted(p for p in root.glob("????-??-??") if p.is_dir()):
        for hour in sorted(p for p in day.iterdir() if p.is_dir()):
            h_start = int(datetime.strptime(f"{day.name} {hour.name}", "%Y-%m-%d %H").replace(tzinfo=UTC)
                          .timestamp() * 1000)
            if end_ms is not None and h_start >= end_ms:
                continue
            if start_ms is not None and h_start + 3_600_000 <= start_ms:
                continue
            for f in sorted(hour.glob("*.jsonl.zst")):
                if f.name.split("__")[0] in chans:
                    out.append(f)
    return out


def _iter_file(path: Path, channel: str) -> Iterator[Rec]:
    for line in iter_zst_lines(path):
        try:
            r = json.loads(line)
            msg = json.loads(r["raw"])
        except (json.JSONDecodeError, KeyError):
            continue
        if isinstance(msg, dict):
            yield Rec(r["recv_wall_ns"], r.get("conn", "?"), r.get("session_id", "?"), channel, msg)


def _markers(meta: list[dict]) -> list[Rec]:
    out = []
    for e in meta:
        if e.get("kind") in ("ws_connected", "ws_disconnected"):
            out.append(Rec(int(e["wall_ts"] * 1e9), e.get("conn", "?"), e.get("session_id", "?"), "_marker",
                           {"type": "_" + e["kind"][3:]}))  # _connected / _disconnected
    return sorted(out, key=lambda r: r.recv_wall_ns)


def iter_records(data_dir: Path, channels: Iterable[str], start_ms: int | None = None, end_ms: int | None = None,
                 with_markers: bool = True, keep: Callable[[Rec], bool] | None = None) -> Iterator[Rec]:
    files = raw_files(data_dir, channels, start_ms, end_ms)
    streams: list[Iterable[Rec]] = [_iter_file(f, f.name.split("__")[0]) for f in files]
    if with_markers:
        streams.append(_markers(load_meta(data_dir)))
    lo = start_ms * 1_000_000 if start_ms is not None else None
    hi = end_ms * 1_000_000 if end_ms is not None else None
    for r in heapq.merge(*streams, key=lambda r: r.recv_wall_ns):
        if lo is not None and r.recv_wall_ns < lo:
            continue
        if hi is not None and r.recv_wall_ns >= hi:
            continue
        if keep is None or keep(r):
            yield r
