from residential.record_tunnel_validation import record_result


def test_record_result_keeps_tunnel_and_residential_status_separate():
    result = {
        "status": "connected_and_verified",
        "validation_level": "tunnel_verified",
        "residential_status": "unverified",
        "relay_ip": "59.135.146.174",
        "exit_ip": "59.135.146.174",
        "exit_matches_relay": True,
        "tunnel_interface": "tun0",
        "validated_at": "2026-12-28T10:20:00Z",
        "default_route_unchanged": True,
    }
    ledger = record_result(result, {}, "123", "1")
    record = ledger["records"]["59.135.146.174"]
    assert record["validation_level"] == "tunnel_verified"
    assert record["residential_status"] == "unverified"
    assert len(record["attempts"]) == 1


def test_record_result_is_idempotent_for_same_workflow_attempt():
    result = {
        "status": "connected_and_verified",
        "validation_level": "tunnel_verified",
        "residential_status": "unverified",
        "relay_ip": "59.135.146.174",
        "exit_ip": "59.135.146.174",
    }
    ledger = record_result(result, {}, "123", "1")
    ledger = record_result(result, ledger, "123", "1")
    assert len(ledger["records"]["59.135.146.174"]["attempts"]) == 1


def test_record_result_rejects_failed_or_residential_claims():
    import pytest

    failed = {
        "status": "connection_failed",
        "validation_level": "tunnel_verified",
        "residential_status": "unverified",
        "relay_ip": "59.135.146.174",
        "exit_ip": "59.135.146.174",
    }
    with pytest.raises(ValueError, match="successful tunnel"):
        record_result(failed, {}, "123", "1")

    overclaimed = {
        "status": "connected_and_verified",
        "validation_level": "tunnel_verified",
        "residential_status": "verified",
        "relay_ip": "59.135.146.174",
        "exit_ip": "59.135.146.174",
    }
    with pytest.raises(ValueError, match="must not imply"):
        record_result(overclaimed, {}, "123", "1")
