from __future__ import annotations

import argparse
import json
import sys
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

API_BASE = "https://discovery.mysterium.network/api/v4"
SOURCE = "Mysterium public Discovery API"
IP_TYPES = ("residential", "hosting", "business", "cellular", "dialup", "college")


def fetch_country_counts(ip_type: str, timeout: int = 20) -> dict[str, int]:
    if ip_type not in IP_TYPES:
        raise ValueError(f"Unsupported IP type: {ip_type}")
    query = urllib.parse.urlencode({"ip_type": ip_type})
    url = f"{API_BASE}/countries?{query}"
    request = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "cf-IP-residential-source-audit/0.1"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        payload = json.loads(response.read().decode("utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("Unexpected countries response: expected a JSON object")
    counts: dict[str, int] = {}
    for country, count in payload.items():
        if isinstance(country, str) and isinstance(count, int) and count >= 0:
            counts[country.upper()] = count
    return counts


def build_summary(fetcher=fetch_country_counts) -> dict[str, Any]:
    counts: dict[str, dict[str, int]] = {}
    errors: dict[str, str] = {}
    for ip_type in IP_TYPES:
        try:
            counts[ip_type] = fetcher(ip_type)
        except Exception as exc:
            errors[ip_type] = str(exc)[:240]
    return {
        "source": SOURCE,
        "source_url": API_BASE,
        "count_unit": "public_service_proposals_not_unique_nodes_or_exit_ips",
        "collected_at": datetime.now(timezone.utc).isoformat(),
        "status": "ok" if not errors else ("partial" if counts else "error"),
        "ip_type_country_counts": counts,
        "country_totals": {ip_type: sum(country_counts.values()) for ip_type, country_counts in counts.items()},
        "errors": errors,
        "limitations": [
            "This API returns public service-proposal counts by country and IP classification, not unique node counts or public exit IP addresses.",
            "Proposal records expose provider_id, approximate location, quality, and contact definitions; nats/p2p contact broker_addresses are rendezvous brokers, not provider exit IPs.",
            "The residential label is the network's own classification and does not prove a consumer household line.",
            "This summary is for source evaluation only; it is not an IP candidate inventory and cannot be used as a list of connection targets.",
        ],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Audit Mysterium public residential-node availability by country.")
    parser.add_argument("--output", type=Path, default=Path("residential/data/mysterium-residential-summary.json"))
    args = parser.parse_args(argv)
    summary = build_summary()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Mysterium country summary: status={summary['status']}, types={len(summary['ip_type_country_counts'])}/{len(IP_TYPES)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
