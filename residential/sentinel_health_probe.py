from __future__ import annotations

import argparse
import json
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

API = "https://api.sentnodes.com/v2/node/"
INPUT = Path("residential/data/isp-candidate-shortlist.json")
OUTPUT = Path("residential/data/sentinel-health-checks.json")
USER_AGENT = "cf-IP-residential-research/0.4"
MAX_WORKERS = 4
MAX_RESPONSE_BYTES = 256 * 1024


def _fetch_record(node_address: str, timeout: int = 25) -> dict[str, Any]:
    if not node_address.startswith("sentnode1") or len(node_address) > 128:
        raise ValueError("invalid Sentinel node address")
    url = API + urllib.parse.quote(node_address, safe="")
    request = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read(MAX_RESPONSE_BYTES + 1)
    except urllib.error.HTTPError as exc:
        detail = exc.read(2048).decode("utf-8", "replace")
        raise RuntimeError(f"SentNodes API HTTP {exc.code}: {detail[:300]}") from exc
    if len(raw) > MAX_RESPONSE_BYTES:
        raise ValueError("SentNodes API response exceeded size limit")
    payload = json.loads(raw.decode("utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("SentNodes API returned non-object JSON")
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
    data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
    success = payload.get("success") is True
    active = data.get("isActive") is True
    healthy = data.get("isHealthy") is True
    duplicate = data.get("isDuplicate") is True
    fetched_at = _parse_timestamp(data.get("fetchedAt"))
    now = checked_at or datetime.now(timezone.utc)
    fetched_age = round((now - datetime.fromisoformat(fetched_at)).total_seconds(), 1) if fetched_at else None
    if not success or not data:
        state = "api_error"
    elif duplicate:
        state = "duplicate"
    elif not active:
        state = "inactive"
    elif not healthy:
        state = "active_unhealthy"
    else:
        state = "active_healthy"
    connection = data.get("connection") if isinstance(data.get("connection"), dict) else {}
    health_check = data.get("healthCheck") if isinstance(data.get("healthCheck"), list) else []
    return {
        "node_address": node_address,
        "health_state": state,
        "api_success": success,
        "is_active": active,
        "is_healthy": healthy,
        "is_residential": data.get("isResidential") is True,
        "is_duplicate": duplicate,
        "is_whitelisted": data.get("isWhitelisted"),
        "service_connection": {"proxy": connection.get("proxy"), "transport": connection.get("transport"), "security": connection.get("security")},
        "node_api_address": data.get("api"),
        "error_message": data.get("errorMessage"),
        "fetched_at_utc": fetched_at,
        "fetched_age_seconds": fetched_age,
        "sessions": data.get("sessions"),
        "peers": data.get("peers"),
        "health_check_records": health_check,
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
    rows, errors = [], []
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
        futures = {pool.submit(fetcher, address): address for address in nodes}
        for future in as_completed(futures):
            address = futures[future]
            try:
                row = normalize_health(address, future.result())
                row["candidate_ips"] = sorted(set(nodes[address]))
                rows.append(row)
            except Exception as exc:
                errors.append({"node_address": address, "candidate_ips": sorted(set(nodes[address])), "error": str(exc)[:400]})
    rows.sort(key=lambda row: row["node_address"])
    return {
        "schema_version": 2,
        "source": "SentNodes documented public single-node API",
        "fetched_at_utc": datetime.now(timezone.utc).isoformat(),
        "candidate_ip_count": len(candidates),
        "unique_node_count": len(nodes),
        "checked_node_count": len(rows),
        "active_healthy_node_count": sum(row["health_state"] == "active_healthy" for row in rows),
        "active_unhealthy_node_count": sum(row["health_state"] == "active_unhealthy" for row in rows),
        "inactive_node_count": sum(row["health_state"] == "inactive" for row in rows),
        "api_error_count": len(errors) + sum(row["health_state"] == "api_error" for row in rows),
        "results": rows,
        "errors": errors,
        "warning": "SentNodes is a third-party monitor. Its isResidential/isActive/isHealthy labels do not prove a physical household. This API does not perform a fresh VPN handshake or observe actual tunnel egress IP.",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Check Sentinel records through the documented SentNodes API.")
    parser.add_argument("--input", type=Path, default=INPUT)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args()
    shortlist = json.loads(args.input.read_text(encoding="utf-8"))
    result = run_checks(shortlist)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"SentNodes record checks: {result['active_healthy_node_count']}/{result['unique_node_count']} active+healthy, {result['active_unhealthy_node_count']} unhealthy, {result['inactive_node_count']} inactive, {result['api_error_count']} API errors.")
    for error in result["errors"]:
        print("SentNodes API error: " + json.dumps(error, ensure_ascii=False))
    return 0 if result["checked_node_count"] == result["unique_node_count"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
