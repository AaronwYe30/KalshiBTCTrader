"""Read-only Kalshi REST client. GET only — there is deliberately no way to send other methods.

Rate limiting: Basic tier is 200 read tokens/s; we budget well below (default 50 tokens/s).
Default cost 10 tokens/request; CF passthrough 50 tokens (VERIFIED_FACTS 8.1, 6.1).
"""
from __future__ import annotations

import asyncio
import logging
import random
from datetime import UTC, datetime
from urllib.parse import urlparse

import httpx

from kbot.kalshi.auth import Signer
from kbot.kalshi.hosts import HOSTS
from kbot.ratelimit import TokenBucket

log = logging.getLogger(__name__)

DEFAULT_COST = 10
CF_COST = 50


class KalshiHTTPError(RuntimeError):
    def __init__(self, status: int, path: str, body: str):
        super().__init__(f"HTTP {status} for {path}: {body[:300]}")
        self.status = status


def iso_instant(ts_ms: int) -> str:
    d = datetime.fromtimestamp(ts_ms / 1000, tz=UTC)
    return d.strftime("%Y-%m-%dT%H:%M:%S.") + f"{d.microsecond // 1000:03d}Z"


class ReadOnlyClient:
    def __init__(self, env: str, signer: Signer | None = None, tokens_per_s: float = 50.0,
                 timeout: float = 15.0, base_url: str | None = None):
        self.base = base_url or HOSTS[env].rest
        self.signer = signer
        self.bucket = TokenBucket(tokens_per_s, capacity=max(tokens_per_s, CF_COST))
        self._client = httpx.AsyncClient(timeout=timeout)

    async def aclose(self) -> None:
        await self._client.aclose()

    async def get(self, path: str, params: dict | None = None, auth: bool = False,
                  cost: int = DEFAULT_COST, retries: int = 6) -> dict:
        url = self.base + path
        full_path = urlparse(url).path
        for attempt in range(retries + 1):
            await self.bucket.acquire(cost)
            headers = self.signer.headers("GET", full_path) if (auth and self.signer) else {}
            try:
                r = await self._client.get(url, params=params, headers=headers)
            except httpx.TransportError as e:
                if attempt == retries:
                    raise
                await self._backoff(attempt, f"transport error {type(e).__name__}")
                continue
            if r.status_code == 200:
                return r.json()
            if r.status_code in (429, 500, 502, 503, 504) and attempt < retries:
                # 429 has no Retry-After: back off harder than for server errors.
                await self._backoff(attempt + (2 if r.status_code == 429 else 0), f"HTTP {r.status_code}")
                continue
            raise KalshiHTTPError(r.status_code, path, r.text)
        raise RuntimeError("unreachable")

    @staticmethod
    async def _backoff(attempt: int, why: str) -> None:
        delay = min(30.0, 0.5 * 2 ** attempt) * (0.5 + random.random())
        log.warning("retrying after %s in %.1fs", why, delay)
        await asyncio.sleep(delay)

    # --- convenience -------------------------------------------------------------------------
    async def markets(self, series: str, status: str, limit: int = 100) -> list[dict]:
        out, cursor = [], None
        while True:
            params = {"series_ticker": series, "status": status, "limit": limit}
            if cursor:
                params["cursor"] = cursor
            body = await self.get("/markets", params=params)
            out.extend(body.get("markets", []))
            cursor = body.get("cursor")
            if not cursor or len(out) >= 1000:
                return out

    async def market(self, ticker: str) -> dict:
        return (await self.get(f"/markets/{ticker}")).get("market", {})

    async def cf_history_hour(self, hour_start_ms: int, index_id: str = "BRTI") -> list[dict]:
        """One hour of CF Benchmarks ticks starting at an hour-aligned timestamp (VERIFIED_FACTS 6.2)."""
        if hour_start_ms % 3_600_000:
            raise ValueError("hour_start_ms must be hour-aligned")
        body = await self.get("/cfbenchmarks/history/values",
                              params={"id": index_id, "timespan": "HOUR", "timestamp": iso_instant(hour_start_ms)},
                              auth=True, cost=CF_COST)
        data = body.get("data", body)
        return data.get("payload", []) if isinstance(data, dict) else []
