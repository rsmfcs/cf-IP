from __future__ import annotations

import argparse
import ipaddress
import json
from pathlib import Path
from typing import Any


def append_quality_sample(result: dict[str, Any], ledger: dict[str, Any], run_id: str, run_attempt: str) -> dict[str, Any]:
    if result.get("status") != "connected_and_verified":
        raise ValueError("only a verified tunnel result can produce a quality sample")
    relay_ip = str(ipaddress.ip_address(result.get("relay_ip", "")))
    exit_ip = str(ipaddress.ip_address(result.get("exit_ip", "")))
    if relay_ip != exit_ip:
        raise ValueError("quality sample requires exit IP to match the selected candidate")
    measurement = result.get("quality_measurement")
    if not isinstance(measurement, dict):
        raise ValueError("missing real tunnel quality measurements")
    latency = measurement.get("latency_ms")
    speed = measurement.get("download_mbps")
    failure_rate = measurement.get("request_failure_pct")
    successes = measurement.get("latency_successes")
    if latency is None or speed is None or failure_rate is None or not isinstance(successes, int):
        raise ValueError("latency and capped download measurements are required")
    sample = {
        "authorized": True,
        "authorization_basis": "user_requested_one_pass_test_of_public_vpngate_listing",
        "test_type": "protocol_tunnel",
        "protocol": "openvpn",
        "exit_ip_verified": True,
        "exit_ip": exit_ip,
        "tested_at": result.get("validated_at"),
        "success": successes >= 4 and float(speed) > 0,
        "latency_ms": float(latency),
        "download_mbps": float(speed),
        "request_failure_pct": float(failure_rate),
        "latency_attempts": measurement.get("latency_attempts"),
        "latency_successes": successes,
        "download_bytes": measurement.get("download_bytes"),
        "download_limit_bytes": measurement.get("download_limit_bytes"),
        "workflow_run_id": str(run_id),
        "workflow_run_attempt": str(run_attempt),
        "note": "HTTPS request failure rate is not ICMP packet loss; download capped at 5 MB.",
    }
    ledger.setdefault("schema_version", 1)
    ledger.setdefault("description", "Real protocol tunnel quality samples from user-requested public VPN Gate tests. Residential identity remains unverified.")
    records = ledger.setdefault("records", {})
    entry = records.setdefault(relay_ip, {"tests": []})
    tests = entry.setdefault("tests", [])
    identity = (sample["workflow_run_id"], sample["workflow_run_attempt"])
    if not any((item.get("workflow_run_id"), item.get("workflow_run_attempt")) == identity for item in tests):
        tests.append(sample)
    ledger["record_count"] = sum(len(item.get("tests", [])) for item in records.values())
    return ledger


def main() -> int:
    parser = argparse.ArgumentParser(description="Persist one measured VPN tunnel quality sample.")
    parser.add_argument("--result", required=True)
    parser.add_argument("--ledger", required=True)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--run-attempt", required=True)
    args = parser.parse_args()
    result = json.loads(Path(args.result).read_text(encoding="utf-8"))
    path = Path(args.ledger)
    ledger = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"records": {}}
    updated = append_quality_sample(result, ledger, args.run_id, args.run_attempt)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(updated, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)
    print(f"Recorded one measured quality sample for {result['relay_ip']}; residential identity remains unverified.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
