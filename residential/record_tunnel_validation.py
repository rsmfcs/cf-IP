from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from typing import Any


def record_result(result: dict[str, Any], ledger: dict[str, Any], run_id: str, run_attempt: str) -> dict[str, Any]:
    if result.get("status") != "connected_and_verified":
        raise ValueError("only a successful tunnel verification can be recorded")
    if result.get("validation_level") != "tunnel_verified":
        raise ValueError("unexpected validation level")
    relay_ip = result.get("relay_ip")
    exit_ip = result.get("exit_ip")
    if not isinstance(relay_ip, str) or not isinstance(exit_ip, str):
        raise ValueError("relay_ip and exit_ip are required")
    if result.get("residential_status") != "unverified":
        raise ValueError("tunnel verification must not imply residential verification")

    ledger.setdefault("schema_version", 1)
    ledger.setdefault("description", "Evidence ledger for explicitly run single-relay validation; tunnel verification is not proof of a physical home connection.")
    records = ledger.setdefault("records", {})
    record = records.setdefault(relay_ip, {
        "relay_ip": relay_ip,
        "source": "VPN Gate volunteer relay",
        "validation_level": "candidate_only",
        "residential_status": "unverified",
        "attempts": [],
    })
    if record.get("source") != "VPN Gate volunteer relay":
        raise ValueError("existing record source mismatch")
    attempt = {
        "validated_at": result.get("validated_at"),
        "workflow_run_id": str(run_id),
        "workflow_run_attempt": str(run_attempt),
        "status": result["status"],
        "validation_level": "tunnel_verified",
        "exit_ip": exit_ip,
        "exit_matches_relay": bool(result.get("exit_matches_relay")),
        "tunnel_interface": result.get("tunnel_interface"),
        "country": result.get("country"),
        "region": result.get("region"),
        "city": result.get("city"),
        "network_org": result.get("network_org"),
        "hostname": result.get("hostname"),
        "probe_routes": result.get("probe_routes"),
        "default_route_unchanged": result.get("default_route_unchanged"),
    }
    attempts = record.setdefault("attempts", [])
    identity = (attempt["workflow_run_id"], attempt["workflow_run_attempt"])
    if not any((item.get("workflow_run_id"), item.get("workflow_run_attempt")) == identity for item in attempts):
        attempts.append(attempt)
    record["validation_level"] = "tunnel_verified"
    record["residential_status"] = "unverified"
    ledger["record_count"] = len(records)
    return ledger


def main() -> int:
    parser = argparse.ArgumentParser(description="Persist one successful VPN Gate tunnel verification.")
    parser.add_argument("--result", required=True)
    parser.add_argument("--ledger", required=True)
    args = parser.parse_args()
    result = json.loads(Path(args.result).read_text(encoding="utf-8"))
    ledger_path = Path(args.ledger)
    ledger = json.loads(ledger_path.read_text(encoding="utf-8")) if ledger_path.exists() else {}
    updated = record_result(
        result, ledger,
        os.environ.get("GITHUB_RUN_ID", "manual"),
        os.environ.get("GITHUB_RUN_ATTEMPT", "1"),
    )
    temporary = ledger_path.with_suffix(ledger_path.suffix + ".tmp")
    temporary.write_text(json.dumps(updated, ensure_ascii=False, indent=2) + "\\n", encoding="utf-8")
    temporary.replace(ledger_path)
    print(f"Recorded tunnel verification for {result['relay_ip']}; physical residential status remains unverified.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
