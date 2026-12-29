from __future__ import annotations

import argparse
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

API = "https://api.health.sentinel.co/v1/records/"
INPUT = Path("residential/data/isp-candidate-shortlist.json")
OUTPUT = Path("residential/data/sentinel-health-checks.json")
USER_AGENT = "cf-IP-residential-research/0.3"
MAX_WORKERS = 4
MAX_RESPONSE_BYTES = 256 * 1024


def _fetch_record(node_address: str, timeout: int = 20) -> dict[str, Any]:
    if not node_address.startswith("sentnode1") or len(node_address) > 128:
        raise ValueError("invalid Sentinel node address")
    url = API + urllib.parse.quote(node_address, safe="")
    request = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read(MAX_RESPONSE_BYTES + 1)
    except urllib.error.HTTPError as exc:
        detail = exc.read(2048).decode("utf-8", "replace")
        raise RuntimeError(f"Sentinel health API HTTP {exc.code}: {detail[:300]}") from exc
    if len(raw) > MAX_RESPONSE_BYTES:
        raise ValueError("Sentinel health API response exceeded size limit")
    payload = json.loads(raw.decode("utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("Sentinel health API returned non-object JSON")
    return payload


def _parse_timestamp(value: Any) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc).isoformat()


def normalize_health(node_address: str, payload: dict[str, Any], checked_at: datetime | None = None) -> dict[str, Any]:
    result = payload.get("result") if isinstance(payload.get("result"), dict) else {}
    timestamps = {
        key: _parse_timestamp(result.get(key))
        for key in ("info_fetch_timestamp", "config_exchange_timestamp", "location_fetch_timestamp")
    }
    timestamps_valid = all(timestamps.values())
    status = result.get("status")
    ok = result.get("ok") is True
    success = payload.get("success") is True
    if success and ok and status == 1 and timestamps_valid:
        state = "healthy"
    elif not success:
        state = "api_error"
    elif status != 1 or not ok:
        state = "unhealthy"
    else:
        state = "incomplete"
    now = checked_at or datetime.now(timezone.utc)
    ages = {}
    for key, value in timestamps.items():
        if value:
            parsed = datetime.fromisoformat(value)
            ages[key] = round((now - parsed).total_seconds(), 1)
        else:
            ages[key] = None
    return {
        "node_address": node_address,
        "health_state": state,
        "api_success": success,
        "ok": ok,
        "status": status,
        "timestamps_utc": timestamps,
        "timestamp_age_seconds": ages,
        "checked_at_utc": now.isoformat(),
        "tunnel_handshake_verified": False,
        "actual_exit_ip_verified": False,
        "residential_status": "unverified",
    }


def run_checks(shortlist: dict[str, Any], fetcher=_fetch_record) -> dict[str, Any]:
    candidates = [item for item in shortlist.get("candidates", []) if item.get("source") == "sentinel"]
    nodes: dict[str, list[str]] = {}
    for item in candidates:
        for address in item.get("sentinel_node_addresses", []):
            if isinstance(address, str) and address.startswith("sentnode1"):
                nodes.setdefault(address, []).append(item.get("ip", ""))
    rows = []
    errors = []
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
        futures = {pool.submit(fetcher, address): address for address in nodes}
        for future in as_completed(futures):
            address = futures[future]
            try:
                payload = future.result()
                row = normalize_health(address, payload)
                row["candidate_ips"] = sorted(set(nodes[address]))
                rows.append(row)
            except Exception as exc:
                errors.append({"node_address": address, "candidate_ips": sorted(set(nodes[address])), "error": str(exc)[:400]})
    rows.sort(key=lambda row: row["node_address"])
    return {
        "schema_version": 1,
        "source": "Sentinel public Health Check API",
        "fetched_at_utc": datetime.now(timezone.utc).isoformat(),
        "candidate_ip_count": len(candidates),
        "unique_node_count": len(nodes),
        "checked_node_count": len(rows),
        "healthy_node_count": sum(row["health_state"] == "healthy" for row in rows),
        "unhealthy_node_count": sum(row["health_state"] == "unhealthy" for row in rows),
        "api_error_count": len(errors) + sum(row["health_state"] == "api_error" for row in rows),
        "results": rows,
        "errors": errors,
        "warning": "This endpoint independently checks Sentinel node health metadata (ok/status/timestamps). It does not establish a paid session, perform a VPN handshake, observe actual tunnel egress IP, or prove residential hosting.",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Independently check Sentinel node health records.")
    parser.add_argument("--input", type=Path, default=INPUT)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args()
    shortlist = json.loads(args.input.read_text(encoding="utf-8"))
    result = run_checks(shortlist)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(
        "Sentinel independent health checks: "
        f"{result['healthy_node_count']}/{result['unique_node_count']} healthy, "
        f"{result['unhealthy_node_count']} unhealthy, {result['api_error_count']} API errors."
    )
    for error in result["errors"]:
        print("Sentinel health check error: " + json.dumps(error, ensure_ascii=False))
    return 0 if result["checked_node_count"] == result["unique_node_count"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
