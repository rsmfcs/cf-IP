from datetime import datetime, timezone

from residential.sentinel_health_probe import normalize_health, run_checks


def sample_payload(**overrides):
    data = {
        "address": "sentnode1abc", "isResidential": True, "isActive": True,
        "isHealthy": True, "isDuplicate": False, "isWhitelisted": True,
        "connection": {"proxy": "vmess", "transport": "grpc", "security": "none"},
        "api": "node.example:443", "errorMessage": None,
        "fetchedAt": "2026-12-29T09:00:00Z", "sessions": 2, "peers": 2,
        "healthCheck": [],
    }
    data.update(overrides)
    return {"success": True, "data": data}


def test_active_healthy_record_captures_protocol_and_age():
    row = normalize_health("sentnode1abc", sample_payload(), datetime(2026, 12, 29, 10, tzinfo=timezone.utc))
    assert row["health_state"] == "active_healthy"
    assert row["is_residential"] is True
    assert row["service_connection"]["proxy"] == "vmess"
    assert row["service_connection"]["transport"] == "grpc"
    assert row["fetched_age_seconds"] == 3600
    assert row["tunnel_handshake_verified"] is False
    assert row["actual_exit_ip_verified"] is False


def test_duplicate_inactive_and_unhealthy_are_distinguished():
    assert normalize_health("sentnode1abc", sample_payload(isDuplicate=True))["health_state"] == "duplicate"
    assert normalize_health("sentnode1abc", sample_payload(isActive=False))["health_state"] == "inactive"
    assert normalize_health("sentnode1abc", sample_payload(isHealthy=False))["health_state"] == "active_unhealthy"


def test_api_error_is_not_misclassified_as_unhealthy():
    assert normalize_health("sentnode1abc", {"success": False, "data": {}})["health_state"] == "api_error"


def test_checks_deduplicate_nodes_and_keep_ip_mapping():
    shortlist = {"candidates": [
        {"source": "sentinel", "ip": "198.51.100.10", "sentinel_node_addresses": ["sentnode1abc"]},
        {"source": "sentinel", "ip": "198.51.100.11", "sentinel_node_addresses": ["sentnode1abc"]},
        {"source": "nym", "ip": "203.0.113.2", "sentinel_node_addresses": ["sentnode1ignore"]},
    ]}
    result = run_checks(shortlist, lambda address: sample_payload())
    assert result["unique_node_count"] == 1
    assert result["checked_node_count"] == 1
    assert result["results"][0]["candidate_ips"] == ["198.51.100.10", "198.51.100.11"]
