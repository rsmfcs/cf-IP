from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

DEFAULT_FILES = (
    Path("residential/data/vpngate-candidates.json"),
    Path("residential/data/nym-exit-candidates.json"),
    Path("residential/data/sentinel-residential-candidates.json"),
)


def validate_inventory(data: dict[str, Any], source: str = "<memory>") -> int:
    candidates = data.get("candidates")
    if not isinstance(candidates, list):
        raise ValueError(f"{source}: candidates must be a list")
    actual = len(candidates)
    declared = data.get("candidate_count")
    if declared != actual:
        raise ValueError(
            f"{source}: candidate_count={declared!r} does not match candidates length={actual}"
        )

    for section_name in ("asn_enrichment", "openasn_enrichment"):
        section = data.get(section_name)
        if isinstance(section, dict) and "lookup_count" in section:
            if section["lookup_count"] != actual:
                raise ValueError(
                    f"{source}: {section_name}.lookup_count={section['lookup_count']!r} "
                    f"does not match candidates length={actual}"
                )
    return actual


def validate_file(path: Path) -> int:
    data = json.loads(path.read_text(encoding="utf-8"))
    return validate_inventory(data, str(path))


def summarize_cross_source_ips(inventories: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Count unique IPs and report, but do not reject, cross-source overlap."""
    ip_sources: dict[str, set[str]] = {}
    record_count = 0
    for source, inventory in inventories.items():
        for candidate in inventory.get("candidates", []):
            ip = candidate.get("ip") if isinstance(candidate, dict) else None
            if not isinstance(ip, str) or not ip:
                continue
            record_count += 1
            ip_sources.setdefault(ip, set()).add(source)

    duplicates = {
        ip: sorted(sources)
        for ip, sources in ip_sources.items()
        if len(sources) > 1
    }
    return {
        "record_count": record_count,
        "unique_ip_count": len(ip_sources),
        "duplicate_ip_count": len(duplicates),
        "duplicates": duplicates,
    }


def main() -> int:
    total = 0
    inventories: dict[str, dict[str, Any]] = {}
    for path in DEFAULT_FILES:
        if not path.exists():
            raise FileNotFoundError(f"required candidate inventory is missing: {path}")
        data = json.loads(path.read_text(encoding="utf-8"))
        count = validate_inventory(data, str(path))
        inventories[path.name] = data
        total += count
        print(f"Validated {path}: {count} candidates; count fields consistent")

    cross_source = summarize_cross_source_ips(inventories)
    print(
        "Cross-source inventory: "
        f"{cross_source['record_count']} records, "
        f"{cross_source['unique_ip_count']} unique IPs, "
        f"{cross_source['duplicate_ip_count']} IPs shared by multiple sources"
    )
    for ip, sources in cross_source["duplicates"].items():
        print(f"Cross-source duplicate {ip}: {', '.join(sources)}")
    print(f"Validated {len(DEFAULT_FILES)} candidate inventories ({total} records)")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"Candidate inventory validation failed: {exc}", file=sys.stderr)
        raise SystemExit(1)
