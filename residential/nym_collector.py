from __future__ import annotations

import argparse
import ipaddress
import json
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import quote
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

API_URL = "https://mainnet-node-status-api.nymtech.cc/dvpn/v1/directory/gateways/exit"
USER_AGENT = "cf-IP-residential-research/0.1"
MAX_RESPONSE_BYTES = 8 * 1024 * 1024
RIPESTAT_NETWORK_INFO_URL = "https://stat.ripe.net/data/network-info/data.json"
RIPESTAT_TIMEOUT = 12
RIPESTAT_MAX_RESPONSE_BYTES = 1024 * 1024
RIPESTAT_WORKERS = 6


def fetch_gateways(timeout: int = 30) -> list[dict[str, Any]]:
    request = urllib.request.Request(API_URL, headers={
        "Accept": "application/json",
        "User-Agent": USER_AGENT,
    })
    with urllib.request.urlopen(request, timeout=timeout) as response:
        payload = response.read(MAX_RESPONSE_BYTES + 1)
    if len(payload) > MAX_RESPONSE_BYTES:
        raise ValueError("Nym gateway directory response exceeded size limit")
    data = json.loads(payload.decode("utf-8"))
    if not isinstance(data, list):
        raise ValueError("Nym exit gateway API did not return a JSON array")
    if data and not isinstance(data[0], dict):
        raise ValueError("Nym exit gateway API array contains non-object records")
    return data


def _public_ip(value: Any) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    if not isinstance(value, str):
        return None
    try:
        address = ipaddress.ip_address(value)
    except ValueError:
        return None
    if not address.is_global:
        return None
    return address


def _matching_bgp_prefix(route: Any, address: ipaddress.IPv4Address | ipaddress.IPv6Address) -> tuple[str | None, str]:
    """Only attach a route when it is valid, same-family, and contains this candidate IP."""
    if not isinstance(route, str) or not route.strip():
        return None, "missing"
    try:
        network = ipaddress.ip_network(route, strict=False)
    except ValueError:
        return None, "invalid"
    if network.version != address.version:
        return None, "family_mismatch"
    if address not in network:
        return None, "not_contained"
    return str(network), "matched"


def fetch_ripestat_network_info(ip: str, timeout: int = RIPESTAT_TIMEOUT) -> dict[str, Any]:
    """Look up the independently observed routed prefix and origin ASNs for one IP."""
    url = f"{RIPESTAT_NETWORK_INFO_URL}?resource={quote(ip, safe=':')}"
    request = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        payload = response.read(RIPESTAT_MAX_RESPONSE_BYTES + 1)
    if len(payload) > RIPESTAT_MAX_RESPONSE_BYTES:
        raise ValueError("RIPEstat network-info response exceeded size limit")
    result = json.loads(payload.decode("utf-8"))
    if not isinstance(result, dict) or result.get("status") != "ok":
        raise ValueError("RIPEstat network-info returned a non-ok response")
    data = result.get("data")
    if not isinstance(data, dict):
        raise ValueError("RIPEstat network-info response is missing data")
    asns = data.get("asns")
    return {"prefix": data.get("prefix"), "asns": asns if isinstance(asns, list) else []}


def _normalize_asn(value: Any) -> str | None:
    if isinstance(value, int):
        return f"AS{value}"
    if isinstance(value, str) and value.strip():
        normalized = value.strip().upper()
        return normalized if normalized.startswith("AS") else f"AS{normalized}"
    if isinstance(value, dict):
        return _normalize_asn(value.get("asn"))
    return None


def enrich_bgp_routes(candidates: list[dict[str, Any]], lookup=fetch_ripestat_network_info) -> dict[str, int]:
    """Attach RIPE RIS-observed prefixes; never infer a route from another address family."""
    counts = {"matched": 0, "unrouted": 0, "lookup_error": 0, "invalid_response": 0}
    with ThreadPoolExecutor(max_workers=RIPESTAT_WORKERS) as executor:
        futures = {executor.submit(lookup, item["ip"]): item for item in candidates if isinstance(item.get("ip"), str)}
        for future in as_completed(futures):
            item = futures[future]
            ip = item["ip"]
            item["asn_route_hint_status"] = item.get("asn_route_hint_status") or item.get("bgp_prefix_status", "missing")
            item["bgp_prefix"] = None
            item["bgp_origin_asns"] = []
            item["bgp_origin_asn_match"] = None
            item["bgp_prefix_source"] = None
            item.pop("bgp_lookup_error", None)
            try:
                result = future.result()
            except Exception as exc:
                item["bgp_prefix_status"] = "lookup_error"
                item["bgp_lookup_error"] = str(exc)[:200]
                counts["lookup_error"] += 1
                continue
            raw_prefix = result.get("prefix") if isinstance(result, dict) else None
            raw_asns = result.get("asns", []) if isinstance(result, dict) else []
            if not raw_prefix:
                item["bgp_prefix_status"] = "unrouted"
                counts["unrouted"] += 1
                continue
            try:
                address = ipaddress.ip_address(ip)
                network = ipaddress.ip_network(raw_prefix, strict=False)
                if network.version != address.version or address not in network:
                    raise ValueError("RIPEstat prefix does not contain candidate IP")
            except (TypeError, ValueError):
                item["bgp_prefix_status"] = "invalid_response"
                counts["invalid_response"] += 1
                continue
            origins = sorted({asn for value in raw_asns if (asn := _normalize_asn(value)) is not None})
            item["bgp_prefix"] = str(network)
            item["bgp_prefix_status"] = "matched"
            item["bgp_origin_asns"] = origins
            expected = _normalize_asn(item.get("asn"))
            item["bgp_origin_asn_match"] = expected in origins if expected and origins else None
            item["bgp_prefix_source"] = "RIPEstat network-info (RIPE RIS/RISwhois)"
            counts["matched"] += 1
    return counts

def normalize_gateways(gateways: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    candidates: list[dict[str, Any]] = []
    seen_ips: set[str] = set()
    prefix_status_counts = {
        "matched": 0,
        "missing": 0,
        "invalid": 0,
        "family_mismatch": 0,
        "not_contained": 0,
    }
    stats: dict[str, Any] = {
        "exit_gateway_count": len(gateways),
        "residential_asn_gateway_count": 0,
        "public_ip_count": 0,
        "duplicate_ip_count": 0,
        "invalid_or_non_global_ip_count": 0,
        "asn_route_hint_status_counts": prefix_status_counts,
        "bgp_prefix_status_counts": {"matched": 0, "unrouted": 0, "lookup_error": 0, "invalid_response": 0},
    }

    for gateway in gateways:
        location = gateway.get("location")
        location = location if isinstance(location, dict) else {}
        asn = location.get("asn")
        asn = asn if isinstance(asn, dict) else {}
        kind = str(asn.get("kind") or "").lower()
        if kind != "residential":
            continue

        identity = gateway.get("identity_key")
        if not isinstance(identity, str) or not identity.strip():
            continue
        stats["residential_asn_gateway_count"] += 1

        country = str(location.get("two_letter_iso_country_code") or "").upper()
        asn_number = asn.get("asn")
        asn_name = asn.get("name")
        asn_route_hint = asn.get("route")
        ip_values = gateway.get("ip_addresses")
        if not isinstance(ip_values, list):
            ip_values = []

        for raw_ip in ip_values:
            address = _public_ip(raw_ip)
            if address is None:
                stats["invalid_or_non_global_ip_count"] += 1
                continue
            ip = str(address)
            if ip in seen_ips:
                stats["duplicate_ip_count"] += 1
                continue
            seen_ips.add(ip)
            stats["public_ip_count"] += 1
            bgp_prefix, prefix_status = _matching_bgp_prefix(asn_route_hint, address)
            prefix_status_counts[prefix_status] += 1
            candidates.append({
                "ip": ip,
                "ip_version": address.version,
                "country_code": country or None,
                "city": location.get("city"),
                "region": location.get("region"),
                "asn": asn_number,
                "asn_name": asn_name,
                "asn_domain": asn.get("domain"),
                "asn_route_hint": asn_route_hint,
                "bgp_prefix": None,
                "bgp_prefix_status": "pending",
                "asn_route_hint_status": prefix_status,
                "nym_identity_key": identity,
                "nym_name": gateway.get("name"),
                "nym_performance": gateway.get("performance"),
                "nym_performance_window": "24h_average",
                "nym_performance_note": "Nym gateway performance score; not a direct uptime percentage or residential proof",
                "nym_exit_gateway": True,
                "source": "Nym official dVPN exit gateway directory",
                "network_type_hint": "isp_classified",
                "network_type_evidence": "Nym location.asn.kind=residential; ASN/IP intelligence classification only",
                "residential_status": "unverified",
                "actual_exit_ip_status": "not_verified",
                "validation_status": "public_exit_gateway_candidate",
            })

    return candidates, stats


def update_observation_history(
    candidates: list[dict[str, Any]],
    observed_at: str,
    history: dict[str, Any] | None = None,
    previous_inventory: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Track when a public candidate was seen; this is directory persistence, not uptime."""
    history = history if isinstance(history, dict) else {}
    raw_records = history.get("records")
    records: dict[str, dict[str, Any]] = {}
    if isinstance(raw_records, dict):
        for ip, record in raw_records.items():
            if isinstance(ip, str) and isinstance(record, dict):
                records[ip] = dict(record)

    # Bootstrap one known observation from the last inventory when introducing history.
    if not records and isinstance(previous_inventory, dict):
        previous_at = previous_inventory.get("fetched_at")
        previous_candidates = previous_inventory.get("candidates")
        if isinstance(previous_at, str) and isinstance(previous_candidates, list):
            for item in previous_candidates:
                if not isinstance(item, dict):
                    continue
                ip = item.get("ip")
                identity = item.get("nym_identity_key")
                if isinstance(ip, str):
                    records[ip] = {
                        "first_seen_at": previous_at,
                        "last_seen_at": previous_at,
                        "observation_count": 1,
                        "identity_keys": [identity] if isinstance(identity, str) and identity else [],
                    }

    for candidate in candidates:
        ip = candidate.get("ip")
        if not isinstance(ip, str):
            continue
        identity = candidate.get("nym_identity_key")
        previous = records.get(ip, {})
        first_seen = previous.get("first_seen_at")
        last_seen = previous.get("last_seen_at")
        count = previous.get("observation_count", 0)
        if not isinstance(count, int) or count < 0:
            count = 0
        identities = previous.get("identity_keys", [])
        if not isinstance(identities, list):
            identities = []
        identities = [value for value in identities if isinstance(value, str)]
        if isinstance(identity, str) and identity and identity not in identities:
            identities.append(identity)

        # Re-running the collector with the same timestamp must not inflate counts.
        if last_seen != observed_at:
            count += 1
        if not isinstance(first_seen, str) or not first_seen:
            first_seen = observed_at

        record = {
            "first_seen_at": first_seen,
            "last_seen_at": observed_at,
            "observation_count": count,
            "identity_keys": sorted(set(identities)),
        }
        records[ip] = record
        candidate["source_first_seen_at"] = record["first_seen_at"]
        candidate["source_last_seen_at"] = record["last_seen_at"]
        candidate["source_observation_count"] = record["observation_count"]
        candidate["source_identity_keys"] = record["identity_keys"]

    return {
        "schema_version": 1,
        "source": API_URL,
        "last_collection_at": observed_at,
        "observation_semantics": "Number of successful directory snapshots in which an IP appeared; not continuous uptime and not residential verification.",
        "records": records,
    }


def collect_inventory(gateways: list[dict[str, Any]], fetched_at: str | None = None) -> dict[str, Any]:
    candidates, stats = normalize_gateways(gateways)
    observed_at = fetched_at or datetime.now(timezone.utc).isoformat()
    return {
        "schema_version": 1,
        "source": API_URL,
        "fetched_at": observed_at,
        "candidate_count": len(candidates),
        "source_type": "public volunteer-operated dVPN exit gateways with ISP-classified ASN",
        "warning": (
            "Nym residential means ASN/IP intelligence classifies the network as ISP. "
            "It does not prove the node is physically home-hosted or that its advertised "
            "host IP is the actual tunnel egress IP. Nym performance is a rolling 24-hour "
            "gateway score, not a direct uptime percentage. Source observation history "
            "measures repeated directory appearances, not continuous uptime. bgp_prefix "
            "is populated only when the source route is valid, matches the candidate "
            "address family, and contains the IP. The authoritative bgp_prefix and origin ASN "
        "are independently looked up from RIPEstat network-info (RIPE RIS/RISwhois); "
        "asn_route_hint is retained only as the source-provided hint."
        ),
        "collection_stats": stats,
        "candidates": candidates,
    }


def _read_json_if_present(path: Path) -> dict[str, Any] | None:
    if not path.exists():
        return None
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"{path} must contain a JSON object")
    return value


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Collect Nym's public ISP-classified dVPN exit gateway IP candidates.")
    parser.add_argument("--output", type=Path, default=Path("residential/data/nym-exit-candidates.json"))
    parser.add_argument("--history-output", type=Path, default=None)
    args = parser.parse_args(argv)
    history_path = args.history_output or args.output.with_name("nym-observation-history.json")
    try:
        previous_inventory = _read_json_if_present(args.output)
        previous_history = _read_json_if_present(history_path)
        gateways = fetch_gateways()
        inventory = collect_inventory(gateways)
        bgp_counts = enrich_bgp_routes(inventory["candidates"])
        inventory["collection_stats"]["bgp_prefix_status_counts"] = bgp_counts
        inventory["collection_stats"]["asn_route_hint_status_counts"] = {
            status: sum(item.get("asn_route_hint_status") == status for item in inventory["candidates"])
            for status in ("matched", "missing", "invalid", "family_mismatch", "not_contained")
        }
        observation_history = update_observation_history(
            inventory["candidates"],
            inventory["fetched_at"],
            history=previous_history,
            previous_inventory=previous_inventory,
        )
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(inventory, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        history_path.write_text(json.dumps(observation_history, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        stats = inventory["collection_stats"]
        print(
            f"Nym exit directory: {stats['exit_gateway_count']} exit gateways; "
            f"{stats['residential_asn_gateway_count']} ISP-classified; "
            f"{inventory['candidate_count']} unique public IP candidates; "
            f"RIPEstat BGP prefixes={stats['bgp_prefix_status_counts']['matched']}; "
            f"observation history records={len(observation_history['records'])}"
        )
        return 0
    except Exception as exc:
        # Best effort: retain the last successful inventory and history if the public API is unavailable.
        print(f"Nym collection unavailable; previous snapshot retained: {exc}", file=sys.stderr)
        return 0


if __name__ == "__main__":
    sys.exit(main())
