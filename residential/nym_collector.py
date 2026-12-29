from __future__ import annotations

import argparse
import ipaddress
import json
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

API_URL = "https://mainnet-node-status-api.nymtech.cc/dvpn/v1/directory/gateways/exit"
USER_AGENT = "cf-IP-residential-research/0.1"
MAX_RESPONSE_BYTES = 8 * 1024 * 1024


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
        "bgp_prefix_status_counts": prefix_status_counts,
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
                "bgp_prefix": bgp_prefix,
                "bgp_prefix_status": prefix_status,
                "nym_identity_key": identity,
                "nym_name": gateway.get("name"),
                "nym_performance": gateway.get("performance"),
                "nym_exit_gateway": True,
                "source": "Nym official dVPN exit gateway directory",
                "network_type_hint": "isp_classified",
                "network_type_evidence": "Nym location.asn.kind=residential; ASN/IP intelligence classification only",
                "residential_status": "unverified",
                "actual_exit_ip_status": "not_verified",
                "validation_status": "public_exit_gateway_candidate",
            })

    return candidates, stats


def collect_inventory(gateways: list[dict[str, Any]], fetched_at: str | None = None) -> dict[str, Any]:
    candidates, stats = normalize_gateways(gateways)
    return {
        "schema_version": 1,
        "source": API_URL,
        "fetched_at": fetched_at or datetime.now(timezone.utc).isoformat(),
        "candidate_count": len(candidates),
        "source_type": "public volunteer-operated dVPN exit gateways with ISP-classified ASN",
        "warning": (
            "Nym residential means ASN/IP intelligence classifies the network as ISP. "
            "It does not prove the node is physically home-hosted or that its advertised "
            "host IP is the actual tunnel egress IP. bgp_prefix is populated only when "
            "the source route is valid, matches the candidate address family, and contains the IP; "
            "asn_route_hint preserves the unverified upstream route field."
        ),
        "collection_stats": stats,
        "candidates": candidates,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Collect Nym's public ISP-classified dVPN exit gateway IP candidates.")
    parser.add_argument("--output", type=Path, default=Path("residential/data/nym-exit-candidates.json"))
    args = parser.parse_args(argv)
    try:
        gateways = fetch_gateways()
        inventory = collect_inventory(gateways)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(inventory, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        stats = inventory["collection_stats"]
        print(
            f"Nym exit directory: {stats['exit_gateway_count']} exit gateways; "
            f"{stats['residential_asn_gateway_count']} ISP-classified; "
            f"{inventory['candidate_count']} unique public IP candidates; "
            f"BGP prefix matches={stats['bgp_prefix_status_counts']['matched']}"
        )
        return 0
    except Exception as exc:
        # Best effort: retain the last successful inventory if the public API is unavailable.
        print(f"Nym collection unavailable; previous snapshot retained: {exc}", file=sys.stderr)
        return 0


if __name__ == "__main__":
    sys.exit(main())
