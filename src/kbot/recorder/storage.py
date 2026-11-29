"""Raw-file storage: rotating zstd JSONL writers, a manifest of closed files with sha256,
and an uncompressed meta log of sessions, connections, gaps and market snapshots."""
from __future__ import annotations

import hashlib
import json
import os
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

import zstandard as zstd

from kbot.recorder.core import hour_key, raw_path


@dataclass
class _Open:
    path: Path
    fh: BinaryIO
    zw: zstd.ZstdCompressionWriter
    hour: int
    lines: int = 0
    raw_bytes: int = 0


def read_zst(path: Path) -> bytes:
    """Decompress a raw file frame by frame. Handles multiple frames (one per flush/close)
    and a truncated last frame after a crash (returns everything that was flushed)."""
    data = Path(path).read_bytes()
    dctx = zstd.ZstdDecompressor()
    out: list[bytes] = []
    while data:
        dobj = dctx.decompressobj()
        try:
            out.append(dobj.decompress(data))
        except zstd.ZstdError:
            break  # corrupt tail: keep what we have
        rest = dobj.unused_data
        if len(rest) >= len(data):  # no progress; avoid an infinite loop
            break
        data = rest
    return b"".join(out)


def iter_zst_lines(path: Path, chunk: int = 1 << 20):
    """Stream lines from a raw file with bounded memory, frame by frame and chunk by chunk.
    Same tolerance as read_zst: several frames per file and a truncated last frame."""
    dctx = zstd.ZstdDecompressor()
    dobj = dctx.decompressobj()
    fresh = True            # dobj has not finished a frame yet
    buf = b""
    with open(path, "rb") as f:
        while True:
            data = f.read(chunk)
            if not data:
                break
            while data:
                try:
                    out = dobj.decompress(data)
                except zstd.ZstdError:
                    if fresh:
                        data = b""          # corrupt data: stop this file, keep what we have
                        break
                    dobj, fresh = dctx.decompressobj(), True   # previous frame ended exactly here
                    continue
                fresh = False
                if out:
                    buf += out
                    *lines, buf = buf.split(b"\n")
                    yield from (ln for ln in lines if ln.strip())
                rest = dobj.unused_data
                if rest:                    # a frame ended inside this chunk; start the next one
                    dobj, fresh = dctx.decompressobj(), True
                data = rest
            else:
                continue
            break
    if buf.strip():
        yield buf


def iter_raw_lines(path: Path):
    """Yield parsed JSON records from a raw recorder file."""
    for line in read_zst(path).splitlines():
        if line.strip():
            yield json.loads(line)


class RawWriter:
    """One open compressed file per channel per UTC hour. Flushes a complete zstd block on
    flush() so a crash loses at most the unflushed tail; files are closed on hour change."""

    def __init__(self, data_dir: Path, session_id: str, level: int = 3):
        self.data_dir = data_dir
        self.session_id = session_id
        # One ZstdCompressor PER open file: a compressor must not drive several streams at once
        # (sharing one mixed the channels' compressed data together; see test_interleaved_channels).
        self._level = level
        self._open: dict[str, _Open] = {}
        self.total_lines = 0
        self.total_raw_bytes = 0
        self.manifest = data_dir / "raw" / "manifest.jsonl"

    def write(self, channel: str, wall_ns: int, line: bytes) -> None:
        h = hour_key(wall_ns)
        o = self._open.get(channel)
        if o is not None and o.hour != h:
            self._close(channel)
            o = None
        if o is None:
            path = raw_path(self.data_dir, channel, wall_ns, self.session_id)
            path.parent.mkdir(parents=True, exist_ok=True)
            fh = open(path, "ab")  # noqa: SIM115 - closed in _close
            cctx = zstd.ZstdCompressor(level=self._level, write_checksum=True)
            o = _Open(path, fh, cctx.stream_writer(fh, closefd=False), h)
            self._open[channel] = o
        o.zw.write(line)
        o.lines += 1
        o.raw_bytes += len(line)
        self.total_lines += 1
        self.total_raw_bytes += len(line)

    def flush(self) -> None:
        for o in self._open.values():
            o.zw.flush(zstd.FLUSH_BLOCK)
            o.fh.flush()

    def _close(self, channel: str) -> None:
        o = self._open.pop(channel)
        o.zw.flush(zstd.FLUSH_FRAME)
        o.zw.close()
        o.fh.flush()
        os.fsync(o.fh.fileno())
        o.fh.close()
        digest = hashlib.sha256(o.path.read_bytes()).hexdigest()
        rec = {"path": str(o.path.relative_to(self.data_dir)), "channel": channel, "session_id": self.session_id,
               "lines": o.lines, "raw_bytes": o.raw_bytes, "file_bytes": o.path.stat().st_size,
               "sha256": digest, "closed_at": time.time()}
        self.manifest.parent.mkdir(parents=True, exist_ok=True)
        with open(self.manifest, "a") as f:
            f.write(json.dumps(rec) + "\n")

    def close_all(self) -> None:
        for ch in list(self._open):
            self._close(ch)

    def compressed_bytes_open(self) -> int:
        return sum(o.path.stat().st_size for o in self._open.values() if o.path.exists())


class MetaLog:
    """Append-only JSONL of recorder events: data/raw/meta/YYYY-MM-DD.jsonl (UTC).
    Each event has a unique event_id so it can be imported into Postgres idempotently."""

    def __init__(self, data_dir: Path, session_id: str):
        self.dir = data_dir / "raw" / "meta"
        self.dir.mkdir(parents=True, exist_ok=True)
        self.session_id = session_id

    def event(self, kind: str, **data) -> dict:
        now = time.time()
        rec = {"event_id": uuid.uuid4().hex, "session_id": self.session_id, "kind": kind,
               "wall_ts": now, "utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now)), **data}
        path = self.dir / (time.strftime("%Y-%m-%d", time.gmtime(now)) + ".jsonl")
        with open(path, "a") as f:
            f.write(json.dumps(rec, default=str) + "\n")
        return rec
