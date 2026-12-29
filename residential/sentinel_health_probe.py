from __future__ import annotations

import argparse
import json
import ssl
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

API = "https://api.sentnodes.com/v2/node/"
SUCHNODE_API = "https://nodes.suchnode.net/"
NODE_TESTER_API = "https://test.sentinel.co/api/public/node/"
INPUT = Path("residential/data/isp-candidate-shortlist.json")
OUTPUT = Path("residential/data/sentinel-health-checks.json")
USER_AGENT = "cf-IP-residential-research/0.5"
MAX_WORKERS = 4
MAX_RESPONSE_BYTES = 256 * 1024


def _get_json(url: str, timeout: int = 15, verify_tls: bool = True) -> dict[str, Any]:
    request = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": USER_AGENT})
    try:
        context = None if verify_tls else ssl._create_unverified_context()
        with urllib.request.urlopen(request, timeout=timeout, context=context) as response:
            raw = response.read(MAX_RESPONSE_BYTES + 1)
    except urllib.error.HTTPError as exc:
        detail = exc.read(2048).decode("utf-8", "replace")
        raise RuntimeError(f"HTTP {exc.code}: {detail[:300]}") from exc
    if len(raw) > MAX_RESPONSE_BYTES:
        raise ValueError("response exceeded size limit")
    payload = json.loads(raw.decode("utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("API returned non-object JSON")
    return payload


def _fetch_record(node_address: str, timeout: int = 25) -> dict[str, Any]:
    if not node_address.startswith("sentnode1") or len(node_address) > 128:
        raise ValueError("invalid Sentinel node address")
    return _get_json(API + urllib.parse.quote(node_address, safe=""), timeout=timeout)



def _fetch_suchnode_record(node_address: str, timeout: int = 15) -> dict[str, Any]:
    if not node_address.startswith("sentnode1") or len(node_address) != 47:
        raise ValueError("invalid Sentinel node address for SuchNode lookup")
    query = urllib.parse.urlencode({"node": node_address})
    return _get_json(f"{SUCHNODE_API}?{query}", timeout=timeout)




def _fetch_node_tester_record(node_address: str, timeout: int = 15) -> dict[str, Any]:
    if not node_address.startswith("sentnode1") or len(node_address) != 47:
        raise ValueError("invalid Sentinel node address for Node Tester lookup")
    query = urllib.parse.urlencode({"historyLimit": 25})
    url = NODE_TESTER_API + urllib.parse.quote(node_address, safe="") + "?" + query
    return _get_json(url, timeout=timeout)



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


def parse_node_info(payload: dict[str, Any]) -> dict[str, Any]:
    # The official Go SDK's GetInfo decodes the standard response's Result object.
    info = payload.get("result") if isinstance(payload.get("result"), dict) else payload
    if not isinstance(info, dict):
        raise ValueError("node info response has no result object")
    service_type = info.get("service_type")
    if not isinstance(service_type, str) or not service_type.strip():
        raise ValueError("node info response has no service_type")
    return {
        "service_type": service_type.lower(),
        "service_metadata": info.get("service_metadata"),
        "node_version": info.get("version"),
        "handshake_dns": info.get("handshake_dns"),
        "uplink": info.get("uplink"),
        "downlink": info.get("downlink"),
        "peer_count": info.get("peers"),
    }


def fetch_node_info(api_address: str, fetcher=_get_json) -> dict[str, Any]:
    if not isinstance(api_address, str) or not api_address.strip():
        raise ValueError("missing node API address")
    parsed = urllib.parse.urlsplit("//" + api_address.strip())
    if not parsed.hostname or parsed.port is None or parsed.username or parsed.password:
        raise ValueError("invalid node API address")
    # The Sentinel SDK's node.GetInfo performs HTTPS GET on the remote address root.
    url = f"https://{parsed.netloc}/"
    # Some Sentinel nodes use self-signed certificates. This metadata-only GET
    # sends no credentials or signatures; TLS peer identity is therefore not
    # authenticated when verification is disabled. Treat the response as a hint.
    payload = fetcher(url, verify_tls=False)
    return parse_node_info(payload)


def run_checks(shortlist: dict[str, Any], fetcher=_fetch_record, info_fetcher=fetch_node_info, suchnode_fetcher=_fetch_suchnode_record, tester_fetcher=_fetch_node_tester_record) -> dict[str, Any]:
    candidates = [item for item in shortlist.get("candidates", []) if item.get("source") == "sentinel"]
    nodes: dict[str, list[str]] = {}
    endpoint_map: dict[str, dict[str, set[str]]] = {}
    for item in candidates:
        node_addresses = [x for x in item.get("sentinel_node_addresses", []) if isinstance(x, str) and x.startswith("sentnode1")]
        for address in node_addresses:
            nodes.setdefault(address, []).append(item.get("ip", ""))
            for endpoint in item.get("advertised_remote_addrs", []):
                if isinstance(endpoint, str) and endpoint.strip():
                    endpoint_map.setdefault(address, {}).setdefault(endpoint.strip(), set()).add(item.get("ip", ""))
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

    # Test each advertised address independently, including IPv6 siblings that
    # share one Sentinel node identity. SentNodes' single-node record may only
    # expose one API address and would otherwise hide a broken IPv6 endpoint.
    row_by_node = {row["node_address"]: row for row in rows}
    endpoint_jobs: dict[tuple[str, str], set[str]] = {}
    for node_address, endpoints in endpoint_map.items():
        for endpoint, candidate_ips in endpoints.items():
            endpoint_jobs[(node_address, endpoint)] = candidate_ips
    for node_address, row in row_by_node.items():
        if not endpoint_map.get(node_address) and row.get("node_api_address"):
            endpoint_jobs[(node_address, row["node_api_address"])] = set(row.get("candidate_ips", []))

    endpoint_results: dict[str, list[dict[str, Any]]] = {address: [] for address in nodes}
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
        futures = {
            pool.submit(info_fetcher, endpoint): (node_address, endpoint, candidate_ips)
            for (node_address, endpoint), candidate_ips in endpoint_jobs.items()
        }
        for future in as_completed(futures):
            node_address, endpoint, candidate_ips = futures[future]
            try:
                info = future.result()
                endpoint_results[node_address].append({
                    "advertised_address": endpoint,
                    "candidate_ips": sorted(candidate_ips),
                    "status": "available_unverified_tls",
                    "tls_peer_verified": False,
                    "node_info": info,
                })
            except Exception as exc:
                endpoint_results[node_address].append({
                    "advertised_address": endpoint,
                    "candidate_ips": sorted(candidate_ips),
                    "status": "unavailable",
                    "tls_peer_verified": False,
                    "error": str(exc)[:300],
                })

    for node_address, row in row_by_node.items():
        checks = sorted(endpoint_results.get(node_address, []), key=lambda item: item["advertised_address"])
        row["endpoint_checks"] = checks
        successful = [item for item in checks if item["status"] == "available_unverified_tls"]
        row["node_info"] = successful[0]["node_info"] if successful else None
        row["node_info_status"] = "available_unverified_tls" if successful else "unavailable"
        row["node_info_tls_peer_verified"] = False if successful else None

    # Independent community cross-check from SuchNode (separate from SentNodes).
    suchnode_results: dict[str, dict[str, Any]] = {}
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
        futures = {pool.submit(suchnode_fetcher, address): address for address in nodes}
        for future in as_completed(futures):
            address = futures[future]
            try:
                suchnode_results[address] = {"status": "available", "record": future.result()}
            except Exception as exc:
                suchnode_results[address] = {"status": "unavailable", "error": str(exc)[:300]}
    for row in rows:
        row["suchnode_crosscheck"] = suchnode_results.get(row["node_address"], {"status": "missing"})

    # Sentinel Node Tester exposes read-only results from real historical
    # sessions. The public page may be paused/stale; preserve timestamps and
    # raw status rather than treating an old pass as current availability.
    tester_results: dict[str, dict[str, Any]] = {}
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
        futures = {pool.submit(tester_fetcher, address): address for address in nodes}
        for future in as_completed(futures):
            address = futures[future]
            try:
                tester_results[address] = {"status": "available", "record": future.result()}
            except Exception as exc:
                tester_results[address] = {"status": "unavailable", "error": str(exc)[:300]}
    for row in rows:
        row["node_tester_crosscheck"] = tester_results.get(row["node_address"], {"status": "missing"})

    rows.sort(key=lambda row: row["node_address"])
    suchnode_ok = sum(item.get("status") == "available" for item in suchnode_results.values())
    tester_ok = sum(item.get("status") == "available" for item in tester_results.values())
    info_ok = sum(row.get("node_info_status") == "available_unverified_tls" for row in rows)
    endpoint_success = sum(item["status"] == "available_unverified_tls" for values in endpoint_results.values() for item in values)
    endpoint_count = sum(len(values) for values in endpoint_results.values())
    return {
        "schema_version": 6,
        "source": "SentNodes + per-advertised-address Sentinel node.GetInfo + SuchNode + Sentinel Node Tester historical public results",
        "fetched_at_utc": datetime.now(timezone.utc).isoformat(),
        "candidate_ip_count": len(candidates),
        "unique_node_count": len(nodes),
        "checked_node_count": len(rows),
        "active_healthy_node_count": sum(row["health_state"] == "active_healthy" for row in rows),
        "active_unhealthy_node_count": sum(row["health_state"] == "active_unhealthy" for row in rows),
        "inactive_node_count": sum(row["health_state"] == "inactive" for row in rows),
        "api_error_count": len(errors) + sum(row["health_state"] == "api_error" for row in rows),
        "node_info_success_count": info_ok,
        "node_info_error_count": len(rows) - info_ok,
        "advertised_endpoint_count": endpoint_count,
        "advertised_endpoint_info_success_count": endpoint_success,
        "advertised_endpoint_info_error_count": endpoint_count - endpoint_success,
        "suchnode_crosscheck_success_count": suchnode_ok,
        "suchnode_crosscheck_error_count": len(nodes) - suchnode_ok,
        "node_tester_crosscheck_success_count": tester_ok,
        "node_tester_crosscheck_error_count": len(nodes) - tester_ok,
        "service_type_counts": {
            service: sum(row.get("node_info", {}).get("service_type") == service for row in rows)
            for service in sorted({row.get("node_info", {}).get("service_type") for row in rows if row.get("node_info")})
        },
        "results": rows,
        "errors": errors,
        "warning": "SentNodes is a third-party monitor. Its isResidential/isActive/isHealthy labels do not prove a physical household. Every advertised address is queried using HTTPS GET with certificate verification disabled because node certificates may be self-signed; returned service metadata is untrusted and only a protocol hint. SuchNode is a separate community data source. Node Tester records are historical results from real sessions and may be stale when public testing is paused. No new VPN session is created by this workflow, and no actual exit IP is independently observed.",
    }

def main() -> int:
    parser = argparse.ArgumentParser(description="Check Sentinel health and discover protocol via the official node info endpoint.")
    parser.add_argument("--input", type=Path, default=INPUT)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args()
    shortlist = json.loads(args.input.read_text(encoding="utf-8"))
    result = run_checks(shortlist)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"SentNodes records: {result['active_healthy_node_count']}/{result['unique_node_count']} active+healthy; node info {result['node_info_success_count']}/{result['unique_node_count']}; protocols {json.dumps(result['service_type_counts'], sort_keys=True)}.")
    for error in result["errors"]:
        print("SentNodes API error: " + json.dumps(error, ensure_ascii=False))
    return 0 if result["checked_node_count"] == result["unique_node_count"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
