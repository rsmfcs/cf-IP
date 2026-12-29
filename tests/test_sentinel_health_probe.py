from datetime import datetime, timezone

from residential.sentinel_health_probe import normalize_health, run_checks


def test_health_api_healthy_requires_ok_status_and_all_timestamps():
    payload = {
        "success": True,
        "result": {
            "ok": True,
            "status": 1,
            "info_fetch_timestamp": "2026-12-29T09:00:00Z",
            "config_exchange_timestamp": "2026-12-29T09:01:00Z",
            "location_fetch_timestamp": "2026-12-29T09:02:00Z",
        },
    }
    row = normalize_health("sentnode1abc", payload, datetime(2026, 12, 29, 10, tzinfo=timezone.utc))
    assert row["health_state"] == "healthy"
    assert row["tunnel_handshake_verified"] is False
    assert row["actual_exit_ip_verified"] is False


def test_health_api_incomplete_when_timestamp_missing():
    payload = {"success": True, "result": {"ok": True, "status": 1}}
    row = normalize_health("sentnode1abc", payload)
    assert row["health_state"] == "incomplete"


def test_health_api_unhealthy_when_status_not_one():
    payload = {"success": True, "result": {"ok": False, "status": 0}}
    row = normalize_health("sentnode1abc", payload)
    assert row["health_state"] == "unhealthy"


def test_health_checks_deduplicate_node_and_preserve_candidate_ip_mapping():
    shortlist = {"candidates": [
        {"source": "sentinel", "ip": "198.51.100.10", "sentinel_node_addresses": ["sentnode1abc"]},
        {"source": "sentinel", "ip": "198.51.100.11", "sentinel_node_addresses": ["sentnode1abc"]},
        {"source": "nym", "ip": "203.0.113.2", "sentinel_node_addresses": ["sentnode1ignore"]},
    ]}
    payload = {"success": True, "result": {
        "ok": True, "status": 1,
        "info_fetch_timestamp": "2026-12-29T09:00:00Z",
        "config_exchange_timestamp": "2026-12-29T09:00:00Z",
        "location_fetch_timestamp": "2026-12-29T09:00:00Z",
    }}
    result = run_checks(shortlist, lambda address: payload)
    assert result["unique_node_count"] == 1
    assert result["checked_node_count"] == 1
    assert result["results"][0]["candidate_ips"] == ["198.51.100.10", "198.51.100.11"]
