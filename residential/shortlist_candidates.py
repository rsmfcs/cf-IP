from __future__ import annotations

import argparse
import ipaddress
import json
from datetime import datetime, timezone
from collections import Counter
from pathlib import Path
from typing import Any

DATA_DIR = Path("residential/data")

# Nym documents an Oceanus-built Swiss home-hosted setup. These four
# identities are the Oceanus CH nodes currently listed in Thalwil on
# Init7 AS13030. This is operator-level evidence, not per-node premises
# confirmation or independent observation of the client egress IP.
OCEANUS_SWISS_HOME_SETUP_IDENTITIES = {
    "9ZmhwnWhWqsQrMBV9XUwUZJSYNr57jN6NTrEZPiD1RwL",
    "5k434EhsMhrsFJVnupQzmjx8bK5qRqBtEhR4pv1EGLdi",
    "4ej3eKmGG5qpBEVs7Z6XGAqu9scDdyXTjirdZVENpQkT",
    "37Uher7D6kMVgqoKVRWv4oRnS5sV6hLtv4friY2xK3YT",
}
OCEANUS_HOME_SETUP_SOURCE = "https://nym.com/docs/operators/residential-ip/home"
SOURCES = {
    "sentinel": DATA_DIR / "sentinel-residential-candidates.json",
    "nym": DATA_DIR / "nym-exit-candidates.json",
}


def _is_shortlist_candidate(source: str, item: dict[str, Any]) -> bool:
    crosscheck = item.get("classification_crosscheck") or {}
    openasn = item.get("openasn") or {}
    if crosscheck.get("status") != "corroborated" or openasn.get("verdict") != "residential_isp":
        return False
    if item.get("residential_status") == "verified":
        return False
    try:
        address = ipaddress.ip_address(item.get("ip", ""))
    except ValueError:
        return False
    if not address.is_global or address.version != item.get("ip_version"):
        return False
    if source == "sentinel":
        return item.get("sentnodes_active") is True and item.get("sentnodes_healthy") is True
    if source == "nym":
        probe = item.get("nym_probe") or {}
        wireguard = probe.get("wireguard") or {}
        family_probe_pass = any(
            wireguard.get(f"can_handshake_{family}") is True
            and wireguard.get(f"can_resolve_dns_{family}") is True
            and isinstance(wireguard.get(f"downloaded_file_size_bytes_{family}"), int)
            and wireguard.get(f"downloaded_file_size_bytes_{family}") > 0
            for family in ("v4", "v6")
        )
        return (
            probe.get("status") == "available"
            and probe.get("is_stale") is False
            and family_probe_pass
            and item.get("bgp_prefix_status") == "matched"
            and item.get("bgp_origin_asn_match") is True
        )
    return False


def _observation_span_hours(item: dict[str, Any]) -> float | None:
    """Return elapsed time between first/last directory observations, not uptime."""
    first = item.get("source_first_seen_at")
    last = item.get("source_last_seen_at")
    if not isinstance(first, str) or not isinstance(last, str):
        return None
    try:
        first_dt = datetime.fromisoformat(first.replace("Z", "+00:00"))
        last_dt = datetime.fromisoformat(last.replace("Z", "+00:00"))
        if first_dt.tzinfo is None:
            first_dt = first_dt.replace(tzinfo=timezone.utc)
        if last_dt.tzinfo is None:
            last_dt = last_dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None
    elapsed = (last_dt - first_dt).total_seconds()
    if elapsed < 0:
        return None
    return round(elapsed / 3600, 2)


def _candidate_record(source: str, item: dict[str, Any]) -> dict[str, Any]:
    openasn = item.get("openasn") or {}
    asn = str(openasn.get("asn") or item.get("asn") or "unknown")
    country = item.get("country") or item.get("country_code") or "unknown"
    city = item.get("city") or "unknown"
    cluster_id = f"{asn}:{country}:{city}".lower().replace(" ", "-")
    record: dict[str, Any] = {
        "ip": str(ipaddress.ip_address(item["ip"])),
        "ip_version": ipaddress.ip_address(item["ip"]).version,
        "source": source,
        "country": country,
        "city": city,
        "asn": asn,
        "network_name": openasn.get("as_org") or item.get("asn_name"),
        "cluster_id": cluster_id,
        "network_classification": "residential_isp",
        "classification_evidence": "source residential label/classification + OpenASN residential_isp corroboration",
        "residential_status": "unverified",
        "actual_exit_ip_status": "not_verified",
        "next_validation": "independent_endpoint_and_exit_ip_check",
    }
    if source == "sentinel":
        record.update({
            "sentinel_node_addresses": item.get("sentinel_node_addresses", []),
            "advertised_remote_addrs": item.get("advertised_remote_addrs", []),
            "endpoint_status": "source_reports_active_and_healthy",
        })
    else:
        probe = item.get("nym_probe") or {}
        wireguard = probe.get("wireguard") or {}
        validated_families = [
            family for family in ("v4", "v6")
            if wireguard.get(f"can_handshake_{family}") is True
            and wireguard.get(f"can_resolve_dns_{family}") is True
            and isinstance(wireguard.get(f"downloaded_file_size_bytes_{family}"), int)
            and wireguard.get(f"downloaded_file_size_bytes_{family}") > 0
        ]
        record.update({
            "source_first_seen_at": item.get("source_first_seen_at"),
            "source_last_seen_at": item.get("source_last_seen_at"),
            "source_observation_count": item.get("source_observation_count"),
            "source_observation_span_hours": _observation_span_hours(item),
            "source_observation_semantics": "Successful Nym directory snapshots only; elapsed span is not continuous uptime or residential proof.",
            "nym_identity_key": item.get("nym_identity_key"),
            "nym_name": item.get("nym_name"),
            "nym_probe_status": probe.get("status"),
            "nym_probe_last_updated_utc": probe.get("last_updated_utc"),
            "nym_probe_validated_families": validated_families,
            "nym_probe_wireguard_handshake_v4": wireguard.get("can_handshake_v4"),
            "nym_probe_wireguard_handshake_v6": wireguard.get("can_handshake_v6"),
            "nym_probe_dns_v4": wireguard.get("can_resolve_dns_v4"),
            "nym_probe_dns_v6": wireguard.get("can_resolve_dns_v6"),
            "nym_ipv4_download_duration_ms": wireguard.get("download_duration_milliseconds_v4"),
            "nym_ipv4_downloaded_bytes": wireguard.get("downloaded_file_size_bytes_v4"),
            "nym_ipv6_download_duration_ms": wireguard.get("download_duration_milliseconds_v6"),
            "nym_ipv6_downloaded_bytes": wireguard.get("downloaded_file_size_bytes_v6"),
            "nym_probe_scope": "Nym-operated gateway probe; handshake and download evidence, not independently observed client egress",
            "endpoint_status": "nym_gateway_probe_handshake_and_download_available_not_independent_egress_observation",
        })
        if (
            item.get("nym_identity_key") in OCEANUS_SWISS_HOME_SETUP_IDENTITIES
            and str(item.get("nym_name") or "").startswith("🐬 Oceanus Switzerland CH ")
            and str(item.get("asn") or "").removeprefix("AS") == "13030"
            and str(country).upper() == "CH"
            and str(city).lower() == "thalwil"
        ):
            record["operator_deployment_evidence"] = {
                "status": "official_operator_level_home_hosted_setup_documented",
                "operator": "Oceanus",
                "deployment": "Swiss home-hosted Nym node setup",
                "scope": "Nym documents an Oceanus-built Swiss home-hosted setup; the public directory maps this identity to an Oceanus Switzerland node in Thalwil on Init7 AS13030. Per-node premises and household-line mapping are not independently disclosed.",
                "source_url": OCEANUS_HOME_SETUP_SOURCE,
                "per_node_household_confirmed": False,
                "actual_client_egress_verified": False,
            }
    return record


def build_shortlist(inventories: dict[str, dict[str, Any]]) -> dict[str, Any]:
    candidates: list[dict[str, Any]] = []
    for source in ("sentinel", "nym"):
        payload = inventories.get(source, {})
        items = payload.get("candidates", [])
        if not isinstance(items, list):
            raise ValueError(f"{source}: candidates must be a list")
        if payload.get("candidate_count") != len(items):
            raise ValueError(f"{source}: candidate_count mismatch")
        for item in items:
            if isinstance(item, dict) and _is_shortlist_candidate(source, item):
                candidates.append(_candidate_record(source, item))

    candidates.sort(key=lambda item: (
        item["source"], item["country"], item["city"], item["ip_version"], item["ip"]
    ))
    clusters = {item["cluster_id"] for item in candidates}
    return {
        "schema_version": 1,
        "purpose": "research shortlist only; not a residential-verified list and not for CF-IP subscription",
        "selection_rule": [
            "OpenASN verdict must be residential_isp",
            "source classification cross-check must be corroborated",
            "Sentinel candidates must be reported active and healthy",
            "Nym candidates must have a fresh available probe, at least one address-family handshake+DNS+download success, and matched same-family BGP origin",
        ],
        "candidate_count": len(candidates),
        "cluster_count": len(clusters),
        "ipv4_count": sum(item["ip_version"] == 4 for item in candidates),
        "ipv6_count": sum(item["ip_version"] == 6 for item in candidates),
        "source_counts": dict(Counter(item["source"] for item in candidates)),
        "candidates": candidates,
        "warning": "ISP classification and source health do not prove a physical household connection. Actual client egress IP is not independently verified. Keep all entries isolated from the production subscription.",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Build a conservative ISP-corroborated residential research shortlist.")
    parser.add_argument("--output", type=Path, default=DATA_DIR / "isp-candidate-shortlist.json")
    args = parser.parse_args()
    inventories = {
        source: json.loads(path.read_text(encoding="utf-8"))
        for source, path in SOURCES.items()
    }
    result = build_shortlist(inventories)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(
        "ISP candidate shortlist generated: "
        f"{result['candidate_count']} IPs across {result['cluster_count']} network/location clusters "
        f"(IPv4 {result['ipv4_count']}, IPv6 {result['ipv6_count']})."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
