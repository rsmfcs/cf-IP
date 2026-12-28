from __future__ import annotations

import argparse
import csv
import io
import ipaddress
import json
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

API_URL = "https://www.vpngate.net/api/iphone/"
EXCLUDED_IPV4_NETWORKS = (ipaddress.ip_network("219.100.37.0/24"),)
EXCLUDED_HOST_PREFIXES = ("public-vpn-",)


def parse_vpngate_csv(payload: str) -> list[dict[str, Any]]:
    """Parse VPN Gate's CSV response, ignoring comment/footer records."""
    lines = payload.splitlines()
    header_index = next(
        (i for i, line in enumerate(lines) if line.lstrip("#").startswith("HostName,")),
        None,
    )
    if header_index is None:
        raise ValueError("VPN Gate CSV header was not found")

    reader = csv.DictReader(io.StringIO("\n".join(lines[header_index:])))
    records: list[dict[str, Any]] = []
    for row in reader:
        if not row or not row.get("IP"):
            continue
        normalized = {str(k).lstrip("#"): (v or "").strip() for k, v in row.items() if k}
        try:
            address = ipaddress.ip_address(normalized.get("IP", ""))
        except ValueError:
            continue
        if not address.is_global:
            continue
        normalized["IP"] = str(address)
        records.append(normalized)
    return records


def is_known_official_relay(record: dict[str, Any]) -> bool:
    hostname = record.get("HostName", "").strip().lower()
    if any(hostname.startswith(prefix) for prefix in EXCLUDED_HOST_PREFIXES):
        return True
    try:
        address = ipaddress.ip_address(record.get("IP", ""))
    except ValueError:
        return True
    return address.version == 4 and any(address in network for network in EXCLUDED_IPV4_NETWORKS)


def _number(value: str, default: int = 0) -> int:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return default


def build_inventory(records: list[dict[str, Any]], fetched_at: str | None = None) -> dict[str, Any]:
    candidates = []
    seen: set[tuple[str, str]] = set()
    for record in records:
        if is_known_official_relay(record):
            continue
        ip = record["IP"]
        country = record.get("CountryShort", "").upper()
        key = (ip, country)
        if key in seen:
            continue
        seen.add(key)
        candidates.append({
            "ip": ip,
            "ip_version": ipaddress.ip_address(ip).version,
            "country_code": country or None,
            "country_name": record.get("CountryLong") or None,
            "hostname": record.get("HostName") or None,
            "operator": record.get("Operator") or None,
            "score": _number(record.get("Score", "")),
            "ping_ms": _number(record.get("Ping", "")),
            "speed_bps": _number(record.get("Speed", "")),
            "uptime_seconds": _number(record.get("Uptime", "")),
            "active_sessions": _number(record.get("NumVpnSessions", "")),
            "source": "VPN Gate volunteer relay API",
            "residential_status": "unverified",
            "validation_status": "candidate_only",
            "notes": "Volunteer-operated relay; not proof of a residential broadband connection.",
        })
    candidates.sort(key=lambda x: (x["country_code"] or "", -x["speed_bps"], x["ip"]))
    return {
        "schema_version": 1,
        "source": API_URL,
        "fetched_at": fetched_at or datetime.now(timezone.utc).isoformat(),
        "candidate_count": len(candidates),
        "warning": "VPN Gate volunteer relays are not guaranteed to be home broadband. No OpenVPN credentials/configuration are stored.",
        "candidates": candidates,
    }


def fetch_payload(timeout: int = 30) -> str:
    request = urllib.request.Request(API_URL, headers={"User-Agent": "cf-IP-residential-research/0.1"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        charset = response.headers.get_content_charset() or "utf-8"
        return response.read().decode(charset, errors="replace")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Collect VPN Gate volunteer relay metadata (not verified home broadband).")
    parser.add_argument("--input", type=Path, help="Read a saved API response instead of making a network request.")
    parser.add_argument("--output", type=Path, default=Path("residential/data/vpngate-candidates.json"))
    args = parser.parse_args(argv)
    payload = args.input.read_text(encoding="utf-8") if args.input else fetch_payload()
    inventory = build_inventory(parse_vpngate_csv(payload))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(inventory, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {inventory['candidate_count']} unverified volunteer relay candidates to {args.output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
