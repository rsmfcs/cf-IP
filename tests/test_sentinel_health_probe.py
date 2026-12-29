from datetime import datetime, timezone

from residential.sentinel_health_probe import normalize_health, parse_node_info, run_checks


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


def test_active_healthy_record_captures_sentnodes_protocol_and_age():
    row = normalize_health("sentnode1abc", sample_payload(), datetime(2026, 12, 29, 10, tzinfo=timezone.utc))
    assert row["health_state"] == "active_healthy"
    assert row["is_residential"] is True
    assert row["service_connection"]["proxy"] == "vmess"
    assert row["fetched_age_seconds"] == 3600
    assert row["tunnel_handshake_verified"] is False
    assert row["actual_exit_ip_verified"] is False


def test_duplicate_inactive_and_unhealthy_are_distinguished():
    assert normalize_health("sentnode1abc", sample_payload(isDuplicate=True))["health_state"] == "duplicate"
    assert normalize_health("sentnode1abc", sample_payload(isActive=False))["health_state"] == "inactive"
    assert normalize_health("sentnode1abc", sample_payload(isHealthy=False))["health_state"] == "active_unhealthy"


def test_api_error_is_not_misclassified_as_unhealthy():
    assert normalize_health("sentnode1abc", {"success": False, "data": {}})["health_state"] == "api_error"


def test_node_info_parses_official_result_envelope():
    info = parse_node_info({"result": {
        "service_type": "wireguard", "service_metadata": {"listen_port": 51820},
        "handshake_dns": True, "uplink": "1000000", "downlink": "2000000", "peers": 4,
    }})
    assert info["service_type"] == "wireguard"
    assert info["service_metadata"]["listen_port"] == 51820


def test_node_info_rejects_missing_protocol():
    try:
        parse_node_info({"result": {"peers": 3}})
    except ValueError as exc:
        assert "service_type" in str(exc)
    else:
        raise AssertionError("missing service_type must fail closed")


def test_fetch_node_info_builds_https_root_url():
    from residential.sentinel_health_probe import fetch_node_info

    seen = []
    def fake_fetch(url, verify_tls=True):
        seen.append((url, verify_tls))
        return {"result": {"service_type": "vless", "service_metadata": {}}}

    info = fetch_node_info("203.0.113.10:8443", fetcher=fake_fetch)
    assert seen == [("https://203.0.113.10:8443/", False)]
    assert info["service_type"] == "vless"


def test_checks_deduplicate_nodes_and_keep_ip_mapping():
    shortlist = {"candidates": [
        {"source": "sentinel", "ip": "198.51.100.10", "sentinel_node_addresses": ["sentnode1abc"]},
        {"source": "sentinel", "ip": "198.51.100.11", "sentinel_node_addresses": ["sentnode1abc"]},
        {"source": "nym", "ip": "203.0.113.2", "sentinel_node_addresses": ["sentnode1ignore"]},
    ]}
    result = run_checks(
        shortlist,
        lambda address: sample_payload(),
        lambda api_address: {"service_type": "vmess", "service_metadata": {}},
        lambda address: {"health": "healthy", "address": address},
        lambda address: {"node": {"address": address}, "history": []},
    )
    assert result["unique_node_count"] == 1
    assert result["checked_node_count"] == 1
    assert result["node_info_success_count"] == 1
    assert result["service_type_counts"] == {"vmess": 1}
    assert result["suchnode_crosscheck_success_count"] == 1
    assert result["results"][0]["suchnode_crosscheck"]["record"]["health"] == "healthy"
    assert result["node_tester_crosscheck_success_count"] == 1
    assert result["results"][0]["node_tester_crosscheck"]["record"]["history"] == []
    assert result["results"][0]["candidate_ips"] == ["198.51.100.10", "198.51.100.11"]


def test_each_advertised_address_is_checked_including_ipv6_sibling():
    shortlist = {"candidates": [
        {
            "source": "sentinel",
            "ip": "82.67.106.96",
            "sentinel_node_addresses": ["sentnode1abc"],
            "advertised_remote_addrs": ["82.67.106.96:41596"],
        },
        {
            "source": "sentinel",
            "ip": "2a01:e0a:eaa:4f60:dea6:32ff:fedc:d2cf",
            "sentinel_node_addresses": ["sentnode1abc"],
            "advertised_remote_addrs": ["[2a01:e0a:eaa:4f60:dea6:32ff:fedc:d2cf]:41596"],
        },
    ]}
    def info_fetcher(endpoint):
        if endpoint.startswith("["):
            raise OSError("IPv6 endpoint unreachable")
        return {"service_type": "wireguard", "service_metadata": None}

    result = run_checks(shortlist, lambda address: sample_payload(), info_fetcher, lambda address: {"health": "healthy"}, lambda address: {"node": {"address": address}, "history": []})
    row = result["results"][0]
    assert result["candidate_ip_count"] == 2
    assert result["unique_node_count"] == 1
    assert result["advertised_endpoint_count"] == 2
    assert result["advertised_endpoint_info_success_count"] == 1
    assert result["advertised_endpoint_info_error_count"] == 1
    assert len(row["endpoint_checks"]) == 2
    assert row["node_info"]["service_type"] == "wireguard"
