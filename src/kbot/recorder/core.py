"""Pure, dependency-free recorder logic (unit-tested): sequence tracking, sleep/stall
detection, message routing and file paths."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

# Message type -> channel file. Unknown types go to "other" so nothing is lost.
TYPE_TO_CHANNEL = {
    "orderbook_snapshot": "orderbook_delta",
    "orderbook_delta": "orderbook_delta",
    "trade": "trade",
    "ticker": "ticker",
    "market_lifecycle_v2": "lifecycle",
    "event_lifecycle": "lifecycle",
    "event_fee_update": "lifecycle",
    "cfbenchmarks_value": "cfbenchmarks_value",
    "cfbenchmarks_value_5hz": "cfbenchmarks_value_5hz",
    "subscribed": "control",
    "unsubscribed": "control",
    "ok": "control",
    "error": "control",
}


def channel_for(msg_type: str | None) -> str:
    return TYPE_TO_CHANNEL.get(msg_type or "", "other")


@dataclass
class SeqEvent:
    kind: str  # "gap" | "dup"
    sid: int
    prev: int
    seq: int


@dataclass
class SeqTracker:
    """Tracks per-sid sequence numbers for one connection. Reset on (re)connect."""
    last: dict[int, int] = field(default_factory=dict)

    def reset(self) -> None:
        self.last.clear()

    def forget(self, sid: int) -> None:
        self.last.pop(sid, None)

    def observe(self, sid: int, seq: int, is_snapshot: bool = False) -> SeqEvent | None:
        prev = self.last.get(sid)
        if is_snapshot or prev is None:
            self.last[sid] = seq
            return None
        if seq <= prev:
            return SeqEvent("dup", sid, prev, seq)
        self.last[sid] = seq
        if seq != prev + 1:
            return SeqEvent("gap", sid, prev, seq)
        return None


@dataclass
class ClockEvent:
    kind: str  # "sleep" (wall advanced much more than monotonic) | "stall" (both jumped)
    wall_gap_s: float
    mono_gap_s: float


class ClockWatch:
    """Fed every ~1 s with (wall_s, mono_s). On macOS, time.monotonic() does not advance
    during system sleep, so sleep shows up as wall >> mono. An event-loop stall shows both
    clocks jumping together."""

    def __init__(self, expected_interval_s: float = 1.0, threshold_s: float = 5.0):
        self.expected = expected_interval_s
        self.threshold = threshold_s
        self._prev: tuple[float, float] | None = None

    def tick(self, wall_s: float, mono_s: float) -> ClockEvent | None:
        prev, self._prev = self._prev, (wall_s, mono_s)
        if prev is None:
            return None
        dw, dm = wall_s - prev[0], mono_s - prev[1]
        if dw - dm > self.threshold:
            return ClockEvent("sleep", dw, dm)
        if dm - self.expected > self.threshold:
            return ClockEvent("stall", dw, dm)
        return None


def raw_path(data_dir: Path, channel: str, wall_ns: int, session_id: str) -> Path:
    """data/raw/YYYY-MM-DD/HH/<channel>__<session>.jsonl.zst (UTC)."""
    d = datetime.fromtimestamp(wall_ns / 1e9, tz=UTC)
    return data_dir / "raw" / d.strftime("%Y-%m-%d") / d.strftime("%H") / f"{channel}__{session_id}.jsonl.zst"


def hour_key(wall_ns: int) -> int:
    return wall_ns // 3_600_000_000_000
