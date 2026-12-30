from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from residential.record_tunnel_quality import append_quality_sample
from residential.record_tunnel_validation import record_result
from residential.vpngate_failure_cooldown import record_failed_attempts


def _load(path: Path, default: dict[str, Any]) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default


def persist_batch(result_path: Path, validation_path: Path, quality_path: Path, failure_path: Path, run_id: str, run_attempt: str) -> dict[str, int]:
    result = json.loads(result_path.read_text(encoding="utf-8"))
    if result.get("status") != "batch_completed":
        raise ValueError("batch result is not complete")
    successes = result.get("successful_results")
    failures = result.get("failed_candidates")
    if not isinstance(successes, list) or not isinstance(failures, list):
        raise ValueError("batch result is missing success/failure arrays")

    validation = _load(validation_path, {"records": {}})
    quality = _load(quality_path, {"records": {}})
    for item in successes:
        record_result(item, validation, run_id, run_attempt)
        try:
            append_quality_sample(item, quality, run_id, run_attempt)
        except ValueError as exc:
            print(f"Tunnel verified but no comparable quality sample for {item.get('relay_ip')}: {exc}")

    if failures:
        record_failed_attempts(failures, _load(failure_path, {"records": {}}), result["attempted_at"], run_id, run_attempt)

    for path, data in ((validation_path, validation), (quality_path, quality)):
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_suffix(path.suffix + ".tmp")
        temp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        temp.replace(path)

    if failures:
        failure = _load(failure_path, {"records": {}})
        # Rebuild from the previous ledger plus this batch; idempotency is keyed by run id.
        failure = record_failed_attempts(failures, failure, result["attempted_at"], run_id, run_attempt)
        failure_path.parent.mkdir(parents=True, exist_ok=True)
        temp = failure_path.with_suffix(failure_path.suffix + ".tmp")
        temp.write_text(json.dumps(failure, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        temp.replace(failure_path)

    return {"tunnel_verified": len(successes), "failed": len(failures), "quality_samples": sum(1 for x in successes if x.get("exit_ip") == x.get("relay_ip"))}


def main() -> int:
    parser = argparse.ArgumentParser(description="Persist all successful and failed outcomes from one VPN Gate batch.")
    parser.add_argument("--result", required=True, type=Path)
    parser.add_argument("--validation-ledger", required=True, type=Path)
    parser.add_argument("--quality-ledger", required=True, type=Path)
    parser.add_argument("--failure-ledger", required=True, type=Path)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--run-attempt", required=True)
    args = parser.parse_args()
    counts = persist_batch(args.result, args.validation_ledger, args.quality_ledger, args.failure_ledger, args.run_id, args.run_attempt)
    print(json.dumps(counts, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
