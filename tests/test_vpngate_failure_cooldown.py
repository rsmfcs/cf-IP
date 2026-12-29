from datetime import datetime, timezone
import json

import pytest

from residential.vpngate_failure_cooldown import (
    load_cooling_down_relay_ips,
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
