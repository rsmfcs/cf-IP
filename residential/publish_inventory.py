from __future__ import annotations

import argparse
import ipaddress
import json
from pathlib import Path
from typing import Any

DEFAULT_INVENTORIES = {
    "vpngate": Path("residential/data/vpngate-candidates.json"),
    "nym": Path("residential/data/nym-exit-candidates.json"),
    "sentinel": Path("residential/data/sentinel-residential-candidates.json"),
}
DEFAULT_LEDGER = Path("residential/data/validation-results.json")


def _public_ip(value: Any, context: str) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{context}: IP must be a string")
    try:
        address = ipaddress.ip_address(value)
    except ValueError as exc:
        raise ValueError(f"{context}: invalid IP address {value!r}") from exc
    if not address.is_global:
        raise ValueError(f"{context}: IP address is not globally routable: {value}")
    return str(address)


def _load_inventory(path: Path, source: str) -> list[dict[str, Any]]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    candidates = payload.get("candidates")
    if not isinstance(candidates, list):
        raise ValueError(f"{path}: candidates must be a list")
    if payload.get("candidate_count") != len(candidates):
        raise ValueError(f"{path}: candidate_count does not match candidates length")
    result = []
    for index, candidate in enumerate(candidates):
        if not isinstance(candidate, dict):
            raise ValueError(f"{path}: candidate {index} must be an object")
        item = dict(candidate)
        item["ip"] = _public_ip(item.get("ip"), f"{path} candidate {index}")
        item["sources"] = [source]
        item["validation_level"] = "candidate_only"
        item["residential_status"] = "unverified"
        result.append(item)
    return result


def build_publication(
    inventories: dict[str, dict[str, Any]],
    ledger: dict[str, Any],
) -> dict[str, Any]:
    """Build isolated research outputs; only explicitly evidenced home exits qualify."""
    merged: dict[str, dict[str, Any]] = {}
    source_record_count = 0
    for source, payload in inventories.items():
        candidates = payload.get("candidates")
        if not isinstance(candidates, list) or payload.get("candidate_count") != len(candidates):
            raise ValueError(f"{source}: invalid candidate inventory count")
        for index, candidate in enumerate(candidates):
            if not isinstance(candidate, dict):
                raise ValueError(f"{source}: candidate {index} must be an object")
            ip = _public_ip(candidate.get("ip"), f"{source} candidate {index}")
            source_record_count += 1
            if ip not in merged:
                merged[ip] = {
                    "ip": ip,
                    "ip_version": ipaddress.ip_address(ip).version,
                    "sources": [],
                    "source_records": [],
                    "validation_level": "candidate_only",
                    "residential_status": "unverified",
                }
            item = merged[ip]
            if source not in item["sources"]:
                item["sources"].append(source)
            item["source_records"].append(dict(candidate))

    records = ledger.get("records", {})
    if not isinstance(records, dict):
        raise ValueError("validation ledger records must be an object")

    tunnel_verified: dict[str, dict[str, Any]] = {}
    residential_verified: dict[str, dict[str, Any]] = {}
    for relay_ip, record in records.items():
        relay_ip = _public_ip(relay_ip, "validation ledger key")
        if not isinstance(record, dict):
            continue
        if (record.get("residential_status") != "verified"
                or record.get("validation_level") != "residential_verified"
                or record.get("residential_review_status") != "approved"):
            continue
        evidence = record.get("residential_evidence")
        if not isinstance(evidence, list) or not evidence:
            continue
        exit_ip = _public_ip(record.get("verified_exit_ip") or relay_ip, f"residential record {relay_ip}")
        residential_verified[exit_ip] = {
            "ip": exit_ip,
            "ip_version": ipaddress.ip_address(exit_ip).version,
            "relay_ip": relay_ip,
            "validation_level": "residential_verified",
            "residential_status": "verified",
            "residential_evidence": evidence,
            "sources": ["validation-ledger"],
        }

    for relay_ip, record in records.items():
        try:
            normalized_relay = _public_ip(relay_ip, "validation ledger key")
        except ValueError:
            raise
        if not isinstance(record, dict):
            continue
        attempts = record.get("attempts", [])
        if not isinstance(attempts, list):
            continue
        successful = [
            attempt for attempt in attempts
            if isinstance(attempt, dict)
            and attempt.get("status") == "connected_and_verified"
            and attempt.get("validation_level") == "tunnel_verified"
            and attempt.get("default_route_unchanged") is True
            and isinstance(attempt.get("probe_routes"), dict)
            and len(attempt["probe_routes"]) >= 2
            and all(str(device).startswith("tun") for device in attempt["probe_routes"].values())
        ]
        if not successful:
            continue
        attempt = successful[-1]
        exit_ip = _public_ip(attempt.get("exit_ip"), f"tunnel validation {normalized_relay}")
        entry = {
            "ip": exit_ip,
            "ip_version": ipaddress.ip_address(exit_ip).version,
            "relay_ip": normalized_relay,
            "validation_level": "tunnel_verified",
            "residential_status": "unverified",
            "validated_at": attempt.get("validated_at"),
            "network_org": attempt.get("network_org"),
            "hostname": attempt.get("hostname"),
            "country": attempt.get("country"),
            "region": attempt.get("region"),
            "city": attempt.get("city"),
            "sources": ["validation-ledger"],
        }
        tunnel_verified[exit_ip] = entry

    for ip, entry in tunnel_verified.items():
        if ip in merged:
            merged[ip]["validation_level"] = "tunnel_verified"
            merged[ip]["tunnel_validation"] = entry

    candidates = sorted(merged.values(), key=lambda item: (item["ip_version"], int(ipaddress.ip_address(item["ip"]))))
    tunnel_items = sorted(tunnel_verified.values(), key=lambda item: (item["ip_version"], int(ipaddress.ip_address(item["ip"]))))
    home_items = sorted(residential_verified.values(), key=lambda item: (item["ip_version"], int(ipaddress.ip_address(item["ip"]))))
    return {
        "schema_version": 1,
        "purpose": "residential research outputs; never mix with Cloudflare edge-IP scan or subscription",
        "source_record_count": source_record_count,
        "unique_candidate_count": len(candidates),
        "tunnel_verified_count": len(tunnel_items),
        "residential_verified_count": len(home_items),
        "candidate_inventory": candidates,
        "tunnel_verified": tunnel_items,
        "residential_verified": home_items,
    }


def write_outputs(publication: dict[str, Any], output_dir: Path) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "candidate-inventory.json").write_text(
        json.dumps(publication["candidate_inventory"], ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    (output_dir / "tunnel-verified.json").write_text(
        json.dumps(publication["tunnel_verified"], ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    (output_dir / "residential-verified.json").write_text(
        json.dumps(publication["residential_verified"], ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    for version in (4, 6):
        addresses = [
            item["ip"] for item in publication["residential_verified"]
            if item["ip_version"] == version
        ]
        (output_dir / f"residential-ipv{version}.txt").write_text(
            "".join(address + "\n" for address in addresses), encoding="utf-8"
        )
    summary = {key: value for key, value in publication.items() if key not in {
        "candidate_inventory", "tunnel_verified", "residential_verified"
    }}
    (output_dir / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="Build isolated residential research outputs.")
    parser.add_argument("--output-dir", type=Path, default=Path("residential/output"))
    parser.add_argument("--ledger", type=Path, default=DEFAULT_LEDGER)
    args = parser.parse_args()
    inventories = {}
    for source, path in DEFAULT_INVENTORIES.items():
        candidates = _load_inventory(path, source)
        inventories[source] = {
            "candidate_count": len(candidates),
            "candidates": candidates,
        }
    ledger = json.loads(args.ledger.read_text(encoding="utf-8")) if args.ledger.exists() else {"records": {}}
    publication = build_publication(inventories, ledger)
    write_outputs(publication, args.output_dir)
    print(
        "Residential research outputs generated: "
        f"{publication['unique_candidate_count']} candidates, "
        f"{publication['tunnel_verified_count']} tunnel-verified, "
        f"{publication['residential_verified_count']} residential-verified."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
