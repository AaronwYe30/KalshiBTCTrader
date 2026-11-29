"""Kalshi hosts per environment (VERIFIED_FACTS 4.1, retrieved 2026-11-28). Dedicated hosts (D-002)."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Hosts:
    rest: str
    ws_market: str
    ws_user: str  # fills / user orders (separate host)


HOSTS: dict[str, Hosts] = {
    "prod": Hosts(
        rest="https://external-api.kalshi.com/trade-api/v2",
        ws_market="wss://external-api-ws.kalshi.com/trade-api/ws/v2",
        ws_user="wss://user-ws.kalshi.com/trade-api/ws/v2",
    ),
    "demo": Hosts(
        rest="https://external-api.demo.kalshi.co/trade-api/v2",
        ws_market="wss://external-api-ws.demo.kalshi.co/trade-api/ws/v2",
        ws_user="wss://user-ws.demo.kalshi.co/trade-api/ws/v2",
    ),
}

WS_PATH = "/trade-api/ws/v2"
