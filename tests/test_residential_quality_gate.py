from __future__ import annotations

from residential.quality_gate import build_report, evaluate_record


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
        "packet_loss_pct": 0,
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
            "packet_loss_pct": 0,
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
        "packet_loss_pct": 0,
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
