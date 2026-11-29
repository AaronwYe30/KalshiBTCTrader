"""Stage 0 / 01: confirm demo + prod keys authenticate, check clock offset, measure REST latency.

Read-only. Prints status codes and timings only (no balances, no secrets).
Run:  .venv/bin/python scripts/stage0/s01_auth_and_latency.py
"""
from __future__ import annotations

import statistics
import time
from email.utils import parsedate_to_datetime

import httpx

from common import get, report, save_json, signer_for

N_PINGS = 20


def check(env_name: str) -> dict:
    out: dict = {"env": env_name}
    signer = signer_for(env_name)
    out["key_type"] = signer.kind
    with httpx.Client(timeout=15) as c:
        # Public endpoint: latency + clock offset from Date header.
        rtts, offsets = [], []
        for _ in range(N_PINGS):
            t0 = time.time()
            r = get(env_name, "/exchange/status", client=c)
            t1 = time.time()
            rtts.append((t1 - t0) * 1000)
            if "date" in r.headers:
                server = parsedate_to_datetime(r.headers["date"]).timestamp()
                offsets.append(((t0 + t1) / 2 - server) * 1000)
        out["exchange_status_http"] = r.status_code
        out["exchange_status_body"] = r.json() if r.status_code == 200 else None
        out["rtt_ms_p50"] = round(statistics.median(rtts), 1)
        out["rtt_ms_p90"] = round(sorted(rtts)[int(0.9 * len(rtts)) - 1], 1)
        out["rtt_ms_min"] = round(min(rtts), 1)
        out["clock_offset_ms_approx"] = round(statistics.median(offsets), 0) if offsets else None

        # Authenticated read-only calls: report status codes only.
        for path in ["/exchange/user_data_timestamp", "/portfolio/balance", "/api_keys"]:
            r = get(env_name, path, signer=signer, client=c)
            out[f"auth_{path}"] = r.status_code
            if r.status_code != 200:
                try:
                    out[f"auth_{path}_error"] = r.json()
                except Exception:
                    out[f"auth_{path}_error"] = r.text[:300]
        # Scopes of keys (no secrets in this response, but only keep scopes + ids).
        r = get(env_name, "/api_keys", signer=signer, client=c)
        if r.status_code == 200:
            keys = r.json().get("api_keys", [])
            out["api_key_scopes"] = [
                {"api_key_id_suffix": str(k.get("api_key_id", ""))[-4:], "scopes": k.get("scopes")}
                for k in keys
            ]
    return out


def main() -> None:
    results = {}
    lines = []
    for env_name in ("demo", "prod"):
        try:
            res = check(env_name)
        except SystemExit as e:
            res = {"env": env_name, "fatal": str(e)}
        except Exception as e:  # noqa: BLE001
            res = {"env": env_name, "fatal": f"{type(e).__name__}: {e}"}
        results[env_name] = res
        if "fatal" in res:
            lines.append(f"{env_name}: FAILED - {res['fatal']}")
            continue
        lines.append(
            f"{env_name}: key={res['key_type']} status={res['exchange_status_http']} "
            f"user_data_ts={res['auth_/exchange/user_data_timestamp']} "
            f"balance={res['auth_/portfolio/balance']} api_keys={res['auth_/api_keys']} "
            f"rtt p50={res['rtt_ms_p50']}ms p90={res['rtt_ms_p90']}ms min={res['rtt_ms_min']}ms "
            f"clock_offset~{res['clock_offset_ms_approx']}ms (1s Date-header resolution)"
        )
        if res.get("api_key_scopes"):
            lines.append(f"{env_name}: key scopes = {res['api_key_scopes']}")
    save_json("s01_auth_and_latency.json", results)
    report("s01 auth + latency", lines)


if __name__ == "__main__":
    main()
