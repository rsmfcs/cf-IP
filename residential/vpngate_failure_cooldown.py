from __future__ import annotations

import argparse
import ipaddress
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any


DEFAULT_COOLDOWN_SECONDS = 2 * 60 * 60


def _parse_timestamp(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("failure timestamps must include a timezone")
    return parsed.astimezone(timezone.utc)


def load_cooling_down_relay_ips(
    ledger_path: Path = Path("residential/data/failed-attempts.json"),
    now: datetime | None = None,
    cooldown_seconds: int = DEFAULT_COOLDOWN_SECONDS,
) -> set[str]:
    """Return failed relays still inside the finite cooldown window; malformed ledgers fail closed."""
    if cooldown_seconds < 1:
        raise ValueError("cooldown must be positive")
    if not ledger_path.exists():
        return set()
    try:
        ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
        records = ledger["records"]
        if not isinstance(records, dict):
            raise ValueError("records must be an object")
        current = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
        cooling: set[str] = set()
        for relay_ip, record in records.items():
            address = str(ipaddress.ip_address(relay_ip))
            if not isinstance(record, dict):
                raise ValueError(f"invalid failure record for {address}")
            last_failed_at = _parse_timestamp(record["last_failed_at"])
            if current - last_failed_at < timedelta(seconds=cooldown_seconds):
                cooling.add(address)
        return cooling
    except (OSError, KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"could not safely read VPN Gate failure cooldown ledger: {exc}") from exc


def record_failed_attempts(
    failures: list[dict[str, Any]],
    ledger: dict[str, Any],
    attempted_at: str,
    run_id: str,
    run_attempt: str,
) -> dict[str, Any]:
    """Persist only failed candidate attempts, separately from the success evidence ledger."""
    timestamp = _parse_timestamp(attempted_at).isoformat().replace("+00:00", "Z")
    records = ledger.setdefault("records", {})
    if not isinstance(records, dict):
        raise ValueError("failure ledger records must be an object")
    # A relay may appear more than once in failed_candidates when multiple
    # authentication modes were tried. Cooldown history is per relay/run,
    # not per credential attempt, so collapse those rows before persisting.
    failures_by_relay: dict[str, str] = {}
    for failure in failures:
        relay_ip = str(ipaddress.ip_address(failure["relay_ip"]))
        category = str(failure.get("failure_category") or "probe_failed")[:80]
        failures_by_relay[relay_ip] = category

    for relay_ip, category in failures_by_relay.items():
        record = records.setdefault(relay_ip, {"relay_ip": relay_ip, "attempts": []})
        attempts = record.setdefault("attempts", [])
        run_key = (str(run_id), str(run_attempt))
        existing = next((
            item for item in attempts
            if (str(item.get("workflow_run_id")), str(item.get("workflow_run_attempt"))) == run_key
        ), None)
        entry = {
            "attempted_at": timestamp,
            "workflow_run_id": str(run_id),
            "workflow_run_attempt": str(run_attempt),
            "failure_category": category,
        }
        if existing is None:
            attempts.append(entry)
        else:
            existing.update(entry)
        record["attempts"] = attempts[-10:]
        record["last_failed_at"] = timestamp
        record["failure_category"] = category
    ledger["schema_version"] = 1
    ledger["description"] = (
        "Finite cooldown history for failed VPN Gate volunteer relay probes; "
        "this is not a success or residential-verification ledger."
    )
    ledger["record_count"] = len(records)
    return ledger


def main() -> int:
    parser = argparse.ArgumentParser(description="Persist failed VPN Gate candidate attempts.")
    parser.add_argument("--result", required=True)
    parser.add_argument("--ledger", required=True)
    parser.add_argument("--run-id", default="manual")
    parser.add_argument("--run-attempt", default="1")
    args = parser.parse_args()
    result = json.loads(Path(args.result).read_text(encoding="utf-8"))
    status = result.get("status")
    if status not in {"candidate_probe_failed", "connected_and_verified"}:
        raise ValueError(f"unsupported probe result status for cooldown recording: {status!r}")
    failures = result.get("failed_candidates", [])
    if not isinstance(failures, list):
        raise ValueError("failed_candidates must be a list")
    if not failures:
        print("No failed fallback candidates to cool down.")
        return 0
    attempted_at = result.get("attempted_at") or result.get("validated_at")
    if not attempted_at:
        raise ValueError("probe result is missing attempted_at/validated_at timestamp")
    ledger_path = Path(args.ledger)
    ledger = json.loads(ledger_path.read_text(encoding="utf-8")) if ledger_path.exists() else {}
    updated = record_failed_attempts(
        failures, ledger, attempted_at, args.run_id, args.run_attempt,
    )
    ledger_path.parent.mkdir(parents=True, exist_ok=True)
    temporary = ledger_path.with_suffix(ledger_path.suffix + ".tmp")
    temporary.write_text(json.dumps(updated, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(ledger_path)
    print(f"Recorded {len(result.get('failed_candidates', []))} failed candidate attempt(s).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
