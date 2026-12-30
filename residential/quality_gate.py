from __future__ import annotations

import argparse
import ipaddress
import json
import statistics
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

INVENTORIES = (
    Path("residential/data/vpngate-candidates.json"),
    Path("residential/data/nym-exit-candidates.json"),
    Path("residential/data/sentinel-residential-candidates.json"),
)
DEFAULT_LEDGER = Path("residential/data/quality-results.json")

# Conservative initial gate. A result must be based on an authorized,
# protocol-aware tunnel test, not merely an open TCP port or provider probe.
MIN_SAMPLES = 3
MIN_SPAN_HOURS = 24.0
MIN_SUCCESS_RATE = 0.95
MAX_MEDIAN_LATENCY_MS = 300.0
MIN_MEDIAN_DOWNLOAD_MBPS = 2.0
MAX_MEDIAN_REQUEST_FAILURE_PCT = 20.0


def _valid_public_ip(value: Any) -> str:
    if not isinstance(value, str):
        raise ValueError("IP must be a string")
    ip = ipaddress.ip_address(value)
    if not ip.is_global:
        raise ValueError(f"IP is not globally routable: {value}")
    return str(ip)


def _parse_time(value: Any) -> datetime:
    if not isinstance(value, str) or not value:
        raise ValueError("timestamp must be a non-empty ISO-8601 string")
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("timestamp must include timezone")
    return parsed.astimezone(timezone.utc)


def evaluate_record(ip: str, record: dict[str, Any]) -> dict[str, Any]:
    tests = record.get("tests", [])
    if not isinstance(tests, list):
        tests = []
    valid = []
    for item in tests:
        if not isinstance(item, dict):
            continue
        # Require affirmative authorization, an actual tunnel test, and an
        # independently observed egress matching this candidate.
        if item.get("authorized") is not True:
            continue
        if item.get("test_type") != "protocol_tunnel":
            continue
        if item.get("exit_ip_verified") is not True:
            continue
        try:
            exit_ip = _valid_public_ip(item.get("exit_ip"))
            timestamp = _parse_time(item.get("tested_at"))
            latency = float(item.get("latency_ms"))
            speed = float(item.get("download_mbps"))
            request_failure = float(item.get("request_failure_pct"))
        except (TypeError, ValueError):
            continue
        if exit_ip != ip or latency < 0 or speed < 0 or not 0 <= request_failure <= 100:
            continue
        valid.append({
            "tested_at": timestamp,
            "success": item.get("success") is True,
            "latency_ms": latency,
            "download_mbps": speed,
            "request_failure_pct": request_failure,
            "protocol": str(item.get("protocol") or "unknown"),
        })

    valid.sort(key=lambda x: x["tested_at"])
    if not valid:
        return {
            "quality_status": "not_tested",
            "quality_pass": False,
            "valid_sample_count": 0,
            "reason": "No authorized protocol-tunnel tests with independently verified matching egress.",
        }

    span_hours = (valid[-1]["tested_at"] - valid[0]["tested_at"]).total_seconds() / 3600
    successes = [x for x in valid if x["success"]]
    success_rate = len(successes) / len(valid)
    if successes:
        median_latency = statistics.median(x["latency_ms"] for x in successes)
        median_speed = statistics.median(x["download_mbps"] for x in successes)
        median_failure = statistics.median(x["request_failure_pct"] for x in successes)
    else:
        median_latency = median_speed = median_failure = None

    reasons = []
    if len(valid) < MIN_SAMPLES:
        reasons.append(f"need at least {MIN_SAMPLES} valid samples")
    if span_hours < MIN_SPAN_HOURS:
        reasons.append(f"sample span must be at least {MIN_SPAN_HOURS:g} hours")
    if success_rate < MIN_SUCCESS_RATE:
        reasons.append(f"success rate below {MIN_SUCCESS_RATE:.0%}")
    if median_latency is None or median_latency > MAX_MEDIAN_LATENCY_MS:
        reasons.append(f"median latency exceeds {MAX_MEDIAN_LATENCY_MS:g} ms or no successful sample")
    if median_speed is None or median_speed < MIN_MEDIAN_DOWNLOAD_MBPS:
        reasons.append(f"median download below {MIN_MEDIAN_DOWNLOAD_MBPS:g} Mbps or no successful sample")
    if median_failure is None or median_failure > MAX_MEDIAN_REQUEST_FAILURE_PCT:
        reasons.append(f"median HTTPS request failure rate exceeds {MAX_MEDIAN_REQUEST_FAILURE_PCT:g}% or no successful sample")

    passed = not reasons
    return {
        "quality_status": "passed" if passed else "below_threshold",
        "quality_pass": passed,
        "valid_sample_count": len(valid),
        "sample_span_hours": round(span_hours, 2),
        "success_rate": round(success_rate, 4),
        "median_latency_ms": round(median_latency, 2) if median_latency is not None else None,
        "median_download_mbps": round(median_speed, 2) if median_speed is not None else None,
        "median_request_failure_pct": round(median_failure, 2) if median_failure is not None else None,
        "last_tested_at": valid[-1]["tested_at"].isoformat().replace("+00:00", "Z"),
        "protocols": sorted({x["protocol"] for x in valid}),
        "reason": "All quality thresholds passed." if passed else "; ".join(reasons),
        # Quality success alone never establishes residential status.
        "residential_status": "unverified",
        "subscription_status": "not_publishable_without_client_profile",
    }


def build_report(inventories: list[dict[str, Any]], ledger: dict[str, Any]) -> dict[str, Any]:
    candidates: dict[str, dict[str, Any]] = {}
    for payload in inventories:
        rows = payload.get("candidates")
        if not isinstance(rows, list) or payload.get("candidate_count") != len(rows):
            raise ValueError("invalid candidate inventory count")
        for row in rows:
            ip = _valid_public_ip(row.get("ip") if isinstance(row, dict) else None)
            entry = candidates.setdefault(ip, {
                "ip": ip,
                "ip_version": ipaddress.ip_address(ip).version,
                "sources": [],
                "inventory_status": "present_in_latest_inventory",
            })
            source = str(row.get("source") or payload.get("source") or "unknown")
            if source not in entry["sources"]:
                entry["sources"].append(source)

    records = ledger.get("records", {})
    if not isinstance(records, dict):
        raise ValueError("quality ledger records must be an object")
    # Preserve measurements for live-probed relays that have already
    # disappeared from the slower daily candidate inventory. Mark them
    # explicitly so historical evidence is not mistaken for a current listing.
    for raw_ip in records:
        ip = _valid_public_ip(raw_ip)
        if ip not in candidates:
            candidates[ip] = {
                "ip": ip,
                "ip_version": ipaddress.ip_address(ip).version,
                "sources": ["Authorized protocol-tunnel quality ledger"],
                "inventory_status": "not_in_latest_inventory",
            }
    report = []
    for ip, candidate in sorted(
        candidates.items(),
        key=lambda pair: (pair[1]["ip_version"], int(ipaddress.ip_address(pair[0]))),
    ):
        evaluation = evaluate_record(ip, records.get(ip, {}) if isinstance(records.get(ip, {}), dict) else {})
        report.append({**candidate, **evaluation})
    passed = [x for x in report if x["quality_pass"]]
    return {
        "schema_version": 1,
        "purpose": "quality gate for residential-exit research; not a proxy subscription by itself",
        "candidate_count": len(report),
        "tested_count": sum(x["valid_sample_count"] > 0 for x in report),
        "quality_pass_count": len(passed),
        "residential_verified_count": 0,
        "subscription_ready_count": 0,
        "thresholds": {
            "minimum_samples": MIN_SAMPLES,
            "minimum_sample_span_hours": MIN_SPAN_HOURS,
            "minimum_success_rate": MIN_SUCCESS_RATE,
            "maximum_median_latency_ms": MAX_MEDIAN_LATENCY_MS,
            "minimum_median_download_mbps": MIN_MEDIAN_DOWNLOAD_MBPS,
            "maximum_median_request_failure_pct": MAX_MEDIAN_REQUEST_FAILURE_PCT,
        },
        "candidates": report,
        "quality_passed": passed,
        "warning": "Quality pass is not proof of residential hosting. No bare IP is emitted as a usable proxy; a supported client profile and separate residential evidence/review are required.",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Evaluate authorized residential candidate quality evidence.")
    parser.add_argument("--ledger", type=Path, default=DEFAULT_LEDGER)
    parser.add_argument("--output", type=Path, default=Path("residential/output/quality-report.json"))
    args = parser.parse_args()
    inventories = [json.loads(path.read_text(encoding="utf-8")) for path in INVENTORIES]
    ledger = json.loads(args.ledger.read_text(encoding="utf-8")) if args.ledger.exists() else {"records": {}}
    report = build_report(inventories, ledger)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(
        f"Quality report: {report['candidate_count']} candidates, "
        f"{report['tested_count']} tested, {report['quality_pass_count']} passed; "
        "0 residential verified and 0 subscription-ready."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
