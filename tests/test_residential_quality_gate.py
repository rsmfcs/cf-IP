from __future__ import annotations

from residential.quality_gate import build_report, evaluate_record
from residential.record_tunnel_quality import append_quality_sample


def test_no_provider_probe_or_unauthorized_test_can_pass():
    record = {"tests": [{
        "authorized": False,
        "test_type": "provider_probe",
        "exit_ip_verified": True,
        "exit_ip": "59.135.146.174",
        "tested_at": "2026-01-01T00:00:00Z",
        "success": True,
        "latency_ms": 20,
        "download_mbps": 100,
        "request_failure_pct": 0,
    }]}
    result = evaluate_record("59.135.146.174", record)
    assert result["quality_status"] == "not_tested"
    assert result["quality_pass"] is False


def test_requires_three_samples_spanning_24_hours_and_thresholds():
    tests = []
    for timestamp in (
        "2026-01-01T00:00:00Z",
        "2026-01-01T12:00:00Z",
        "2026-01-02T00:00:00Z",
    ):
        tests.append({
            "authorized": True,
            "test_type": "protocol_tunnel",
            "protocol": "openvpn",
            "exit_ip_verified": True,
            "exit_ip": "59.135.146.174",
            "tested_at": timestamp,
            "success": True,
            "latency_ms": 120,
            "download_mbps": 12,
            "request_failure_pct": 0,
        })
    result = evaluate_record("59.135.146.174", {"tests": tests})
    assert result["quality_pass"] is True
    assert result["quality_status"] == "passed"
    assert result["residential_status"] == "unverified"
    assert result["subscription_status"] == "not_publishable_without_client_profile"


def test_wrong_exit_ip_is_ignored():
    result = evaluate_record("59.135.146.174", {"tests": [{
        "authorized": True,
        "test_type": "protocol_tunnel",
        "exit_ip_verified": True,
        "exit_ip": "175.193.150.198",
        "tested_at": "2026-01-01T00:00:00Z",
        "success": True,
        "latency_ms": 10,
        "download_mbps": 20,
        "request_failure_pct": 0,
    }]})
    assert result["quality_status"] == "not_tested"


def test_report_never_promotes_residential_or_subscription_status():
    inventory = {
        "candidate_count": 1,
        "source": "test",
        "candidates": [{"ip": "59.135.146.174"}],
    }
    report = build_report([inventory], {"records": {}})
    assert report["candidate_count"] == 1
    assert report["tested_count"] == 0
    assert report["quality_pass_count"] == 0
    assert report["residential_verified_count"] == 0
    assert report["subscription_ready_count"] == 0



def test_quality_sample_requires_verified_matching_exit_and_real_metrics():
    result = {
        "status": "connected_and_verified",
        "relay_ip": "59.135.146.174",
        "exit_ip": "59.135.146.174",
        "validated_at": "2026-12-30T10:00:00Z",
        "quality_measurement": {
            "latency_ms": 145.0,
            "download_mbps": 8.5,
            "request_failure_pct": 0.0,
            "latency_successes": 5,
            "latency_attempts": 5,
            "download_bytes": 5000000,
            "download_limit_bytes": 5000000,
        },
    }
    ledger = append_quality_sample(result, {"records": {}}, "12345", "1")
    sample = ledger["records"]["59.135.146.174"]["tests"][0]
    assert sample["test_type"] == "protocol_tunnel"
    assert sample["request_failure_pct"] == 0
    assert "packet_loss_pct" not in sample
    assert ledger["record_count"] == 1


def test_quality_sample_rejects_exit_mismatch():
    result = {
        "status": "connected_and_verified",
        "relay_ip": "59.135.146.174",
        "exit_ip": "175.193.150.198",
        "quality_measurement": {"latency_ms": 10, "download_mbps": 20, "request_failure_pct": 0, "latency_successes": 5},
    }
    try:
        append_quality_sample(result, {"records": {}}, "12345", "1")
    except ValueError as exc:
        assert "match" in str(exc)
    else:
        raise AssertionError("exit mismatch must be rejected")



def test_report_includes_live_tested_relay_missing_from_latest_inventory():
    inventory = {
        "candidate_count": 1,
        "source": "daily inventory",
        "candidates": [{"ip": "59.135.146.174"}],
    }
    live_test_ip = "60.99.101.110"
    ledger = {"records": {
        live_test_ip: {"tests": [{
            "authorized": True,
            "test_type": "protocol_tunnel",
            "protocol": "openvpn",
            "exit_ip_verified": True,
            "exit_ip": live_test_ip,
            "tested_at": "2026-12-30T08:49:05Z",
            "success": True,
            "latency_ms": 974.3,
            "download_mbps": 19.72,
            "request_failure_pct": 0.0,
        }]}
    }}

    report = build_report([inventory], ledger)

    assert report["candidate_count"] == 2
    assert report["tested_count"] == 1
    tested = next(item for item in report["candidates"] if item["ip"] == live_test_ip)
    assert tested["inventory_status"] == "not_in_latest_inventory"
    assert tested["quality_status"] == "below_threshold"
    assert tested["valid_sample_count"] == 1
    assert tested["median_latency_ms"] == 974.3
    assert tested["median_download_mbps"] == 19.72
    assert tested["quality_pass"] is False
    assert report["residential_verified_count"] == 0
    assert report["subscription_ready_count"] == 0
