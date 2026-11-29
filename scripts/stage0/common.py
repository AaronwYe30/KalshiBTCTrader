"""Shared helpers for Stage 0 throwaway scripts.

Read-only. Never prints secrets. Never places orders.
Signing per https://docs.kalshi.com/getting_started/api_keys (retrieved 2026-11-28):
  message = str(timestamp_ms) + METHOD + path (from /trade-api/..., query string stripped)
  RSA: RSA-PSS, SHA-256, MGF1(SHA-256), salt = digest length. Ed25519: sign message bytes.
"""
from __future__ import annotations

import base64
import json
import sys
import time
from pathlib import Path
from urllib.parse import urlparse

import httpx
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ed25519, padding, rsa

REPO = Path(__file__).resolve().parents[2]
OUT = REPO / "data" / "stage0"          # data/ is gitignored
OUT.mkdir(parents=True, exist_ok=True)

HOSTS = {
    "prod": {
        "rest": "https://external-api.kalshi.com/trade-api/v2",
        "ws": "wss://external-api-ws.kalshi.com/trade-api/ws/v2",
    },
    "demo": {
        "rest": "https://external-api.demo.kalshi.co/trade-api/v2",
        "ws": "wss://external-api-ws.demo.kalshi.co/trade-api/ws/v2",
    },
}

SERIES = "KXBTC15M"

# Endpoints these scripts may call. Anything else is refused (guard against accidents).
ALLOWED_METHODS = {"GET"}


def load_env() -> dict[str, str]:
    env_path = REPO / ".env"
    if not env_path.exists():
        sys.exit(f".env not found at {env_path}")
    values: dict[str, str] = {}
    for line in env_path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        values[k.strip()] = v.strip().strip('"').strip("'")
    return values


class Signer:
    def __init__(self, key_id: str, key_path: str):
        if not key_id or not key_path:
            raise SystemExit("Missing key id or key path in .env")
        data = Path(key_path).expanduser().read_bytes()
        if data.lstrip().startswith(b"{\\rtf"):
            raise SystemExit(f"{key_path} is an RTF file, not a plain-text PEM key")
        self.key = serialization.load_pem_private_key(data, password=None)
        if isinstance(self.key, rsa.RSAPrivateKey):
            self.kind = "rsa"
        elif isinstance(self.key, ed25519.Ed25519PrivateKey):
            self.kind = "ed25519"
        else:
            raise SystemExit("Unsupported key type")
        self.key_id = key_id

    def headers(self, method: str, path: str) -> dict[str, str]:
        ts = str(int(time.time() * 1000))
        path = path.split("?", 1)[0]
        msg = (ts + method.upper() + path).encode("utf-8")
        if self.kind == "rsa":
            sig = self.key.sign(
                msg,
                padding.PSS(mgf=padding.MGF1(hashes.SHA256()),
                            salt_length=padding.PSS.DIGEST_LENGTH),
                hashes.SHA256(),
            )
        else:
            sig = self.key.sign(msg)
        return {
            "KALSHI-ACCESS-KEY": self.key_id,
            "KALSHI-ACCESS-SIGNATURE": base64.b64encode(sig).decode(),
            "KALSHI-ACCESS-TIMESTAMP": ts,
        }


def signer_for(env_name: str) -> Signer:
    env = load_env()
    p = env_name.upper()
    return Signer(env.get(f"KALSHI_{p}_KEY_ID", ""), env.get(f"KALSHI_{p}_PRIVATE_KEY_PATH", ""))


def get(env_name: str, path: str, params: dict | None = None, signer: Signer | None = None,
        client: httpx.Client | None = None) -> httpx.Response:
    """GET only. path is relative to /trade-api/v2, e.g. '/exchange/status'."""
    base = HOSTS[env_name]["rest"]
    url = base + path
    full_path = urlparse(url).path
    headers = signer.headers("GET", full_path) if signer else {}
    c = client or httpx.Client(timeout=15)
    return c.get(url, params=params, headers=headers)


def save_json(name: str, obj) -> Path:
    p = OUT / name
    p.write_text(json.dumps(obj, indent=2, sort_keys=True, default=str))
    return p


def report(name: str, lines: list[str]) -> None:
    """Append a human-readable summary to data/stage0/REPORT.md (no secrets)."""
    p = OUT / "REPORT.md"
    with p.open("a") as f:
        f.write(f"\n## {name} ({time.strftime('%Y-%m-%d %H:%M:%S %Z')})\n\n")
        for line in lines:
            f.write(f"- {line}\n")
    for line in lines:
        print(line)


def current_market(env_name: str = "prod") -> dict:
    r = get(env_name, "/markets", params={"series_ticker": SERIES, "status": "open", "limit": 10})
    r.raise_for_status()
    markets = r.json().get("markets", [])
    if not markets:
        raise SystemExit("No open KXBTC15M market found")
    markets.sort(key=lambda m: m.get("close_time", ""))
    return markets[0]
