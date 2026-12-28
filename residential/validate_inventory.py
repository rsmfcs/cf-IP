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


def main() -> int:
    total = 0
    for path in DEFAULT_FILES:
        if not path.exists():
            raise FileNotFoundError(f"required candidate inventory is missing: {path}")
        count = validate_file(path)
        total += count
        print(f"Validated {path}: {count} candidates; count fields consistent")
    print(f"Validated {len(DEFAULT_FILES)} candidate inventories ({total} records)")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"Candidate inventory validation failed: {exc}", file=sys.stderr)
        raise SystemExit(1)
