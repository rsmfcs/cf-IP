from datetime import datetime, timezone
import json

import pytest

from residential.vpngate_failure_cooldown import (
    load_cooling_down_relay_ips,
    main,
    record_failed_attempts,
)


def test_cooldown_expires_after_two_hours(tmp_path):
    path = tmp_path / "failed-attempts.json"
    path.write_text(json.dumps({"records": {
        "198.51.100.10": {"last_failed_at": "2026-12-29T10:00:00Z"}
    }}))
    now = datetime(2026, 12, 29, 11, 0, tzinfo=timezone.utc)
    assert load_cooling_down_relay_ips(path, now=now) == {"198.51.100.10"}
    later = datetime(2026, 12, 29, 12, 0, 1, tzinfo=timezone.utc)
    assert load_cooling_down_relay_ips(path, now=later) == set()


def test_missing_cooldown_ledger_is_empty(tmp_path):
    assert load_cooling_down_relay_ips(tmp_path / "missing.json") == set()


def test_corrupt_cooldown_ledger_fails_closed(tmp_path):
    path = tmp_path / "failed-attempts.json"
    path.write_text("{broken")
    with pytest.raises(RuntimeError, match="could not safely read"):
        load_cooling_down_relay_ips(path)


def test_record_failed_attempts_updates_only_failure_ledger():
    ledger = record_failed_attempts(
        [{"relay_ip": "198.51.100.10", "failure_category": "authentication_rejected"}],
        {},
        "2026-12-29T10:00:00Z",
        "123",
        "1",
    )
    record = ledger["records"]["198.51.100.10"]
    assert record["last_failed_at"] == "2026-12-29T10:00:00Z"
    assert record["failure_category"] == "authentication_rejected"
    assert record["attempts"][0]["workflow_run_id"] == "123"
    assert ledger["record_count"] == 1


def test_cooling_down_relays_are_excluded_from_country_candidates(tmp_path):
    from residential.vpngate_profile_preflight import select_country_candidates

    path = tmp_path / "failed-attempts.json"
    path.write_text(json.dumps({"records": {
        "198.51.100.10": {"last_failed_at": "2026-12-29T10:00:00Z"}
    }}))
    now = datetime(2026, 12, 29, 11, 0, tzinfo=timezone.utc)
    cooling = load_cooling_down_relay_ips(path, now=now)
    rows = []
    for ip, score in (("198.51.100.10", "100"), ("198.51.100.11", "90")):
        rows.append({
            "IP": ip,
            "CountryShort": "KR",
            "Score": score,
            "Speed": "100",
            "OpenVPN_ConfigData_Base64": "profile",
        })
    assert select_country_candidates(rows, "KR", limit=2, excluded_ips=cooling) == [
        "198.51.100.11"
    ]


def test_cli_records_failed_fallbacks_from_successful_probe(tmp_path, monkeypatch):
    result_path = tmp_path / "probe-result.json"
    ledger_path = tmp_path / "failed-attempts.json"
    result_path.write_text(json.dumps({
        "status": "connected_and_verified",
        "validated_at": "2026-12-29T07:43:40Z",
        "failed_candidates": [{
            "relay_ip": "198.51.100.10",
            "failure_category": "authentication_rejected",
        }],
    }))
    monkeypatch.setattr("sys.argv", [
        "vpngate_failure_cooldown",
        "--result", str(result_path),
        "--ledger", str(ledger_path),
        "--run-id", "456",
        "--run-attempt", "1",
    ])
    assert main() == 0
    ledger = json.loads(ledger_path.read_text())
    assert ledger["records"]["198.51.100.10"]["last_failed_at"] == "2026-12-29T07:43:40Z"


def test_cli_successful_probe_without_failed_fallbacks_is_noop(tmp_path, monkeypatch):
    result_path = tmp_path / "probe-result.json"
    ledger_path = tmp_path / "failed-attempts.json"
    result_path.write_text(json.dumps({
        "status": "connected_and_verified",
        "validated_at": "2026-12-29T07:43:40Z",
        "failed_candidates": [],
    }))
    monkeypatch.setattr("sys.argv", [
        "vpngate_failure_cooldown",
        "--result", str(result_path),
        "--ledger", str(ledger_path),
    ])
    assert main() == 0
    assert not ledger_path.exists()


def test_record_failed_attempts_deduplicates_same_relay_within_one_run():
    failures = [
        {"relay_ip": "198.51.100.10", "failure_category": "authentication_rejected"},
        {"relay_ip": "198.51.100.10", "failure_category": "authentication_rejected"},
    ]
    ledger = record_failed_attempts(
        failures, {}, "2026-12-30T08:58:10Z", "789", "1",
    )
    attempts = ledger["records"]["198.51.100.10"]["attempts"]
    assert len(attempts) == 1
    assert attempts[0]["workflow_run_id"] == "789"


def test_record_failed_attempts_is_idempotent_for_same_run():
    failure = [{"relay_ip": "198.51.100.10", "failure_category": "authentication_rejected"}]
    ledger = record_failed_attempts(
        failure, {}, "2026-12-30T08:58:10Z", "789", "1",
    )
    record_failed_attempts(
        failure, ledger, "2026-12-30T08:58:10Z", "789", "1",
    )
    assert len(ledger["records"]["198.51.100.10"]["attempts"]) == 1
