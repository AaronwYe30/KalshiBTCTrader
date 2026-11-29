"""Configuration (pydantic-settings). Values come from the environment and `.env`.

Secrets are never logged: key IDs are shown only as their last 4 characters.
"""
from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[2]

Env = Literal["demo", "prod"]
Mode = Literal["backtest", "replay", "paper", "demo", "live"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=REPO_ROOT / ".env", env_file_encoding="utf-8", extra="ignore")

    kalshi_env: Env = "demo"
    mode: Mode = "paper"

    kalshi_demo_key_id: str = ""
    kalshi_demo_private_key_path: Path | None = None
    kalshi_prod_key_id: str = ""
    kalshi_prod_private_key_path: Path | None = None

    database_url: str = "postgresql+psycopg://kbot:kbot@localhost:5432/kbot"
    data_dir: Path = REPO_ROOT / "data"
    log_dir: Path = REPO_ROOT / "logs"
    log_level: str = "INFO"

    # Recorder. Market data only exists in production, so the recorder reads prod
    # with the read-only production key.
    recorder_env: Env = "prod"
    recorder_series: list[str] = Field(default_factory=lambda: ["KXBTC15M"])
    recorder_orderbook: bool = True
    # D-007: always explicit. False = Kalshi's current default (NO levels in no-leg pricing).
    recorder_use_yes_price: bool = False
    recorder_queue_max: int = 500_000
    recorder_flush_seconds: float = 5.0
    recorder_market_poll_seconds: float = 20.0
    recorder_subscribe_lead_seconds: int = 180   # subscribe to a market this long before it opens
    recorder_unsubscribe_after_seconds: int = 120  # keep a market subscribed this long after close
    recorder_watchdog_every_seconds: float = 15.0
    recorder_silent_after_seconds: float = 60.0   # an open market silent this long => gap + re-add

    @field_validator("mode")
    @classmethod
    def _no_live_before_stage7(cls, v: str) -> str:
        if v == "live":
            raise ValueError("MODE=live is not available before Stage 7 (SPEC §8, §12).")
        return v

    @model_validator(mode="after")
    def _paths(self) -> Settings:
        for p in ("kalshi_demo_private_key_path", "kalshi_prod_private_key_path"):
            v = getattr(self, p)
            if v is not None:
                setattr(self, p, Path(v).expanduser())
        return self

    def key_for(self, env: Env) -> tuple[str, Path]:
        key_id = self.kalshi_prod_key_id if env == "prod" else self.kalshi_demo_key_id
        path = self.kalshi_prod_private_key_path if env == "prod" else self.kalshi_demo_private_key_path
        if not key_id or path is None:
            raise ValueError(f"Missing KALSHI_{env.upper()}_KEY_ID or KALSHI_{env.upper()}_PRIVATE_KEY_PATH in .env")
        return key_id, path

    def redacted(self) -> dict:
        d = self.model_dump()
        for k in ("kalshi_demo_key_id", "kalshi_prod_key_id"):
            d[k] = ("…" + d[k][-4:]) if d[k] else ""
        d["database_url"] = _redact_url(d["database_url"])
        return {k: str(v) if isinstance(v, Path) else v for k, v in d.items()}


def _redact_url(url: str) -> str:
    if "@" in url and "://" in url:
        scheme, rest = url.split("://", 1)
        return f"{scheme}://***@{rest.split('@', 1)[1]}"
    return url


def load_settings(**overrides) -> Settings:
    return Settings(**overrides)
