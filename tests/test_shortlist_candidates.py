from residential.shortlist_candidates import build_shortlist


def _candidate(ip, version, *, verdict="residential_isp", crosscheck="corroborated"):
    return {
        "ip": ip,
        "ip_version": version,
        "country": "France",
        "city": "Paris",
        "asn": "12322",
        "openasn": {"asn": 12322, "as_org": "Free", "verdict": verdict},
        "classification_crosscheck": {"status": crosscheck},
        "residential_status": "unverified",
        "sentnodes_active": True,
        "sentnodes_healthy": True,
        "sentinel_node_addresses": ["sentnode-test"],
        "advertised_remote_addrs": [f"{ip}:1234"],
    }


def test_shortlist_keeps_only_corroborated_healthy_sentinel_candidates():
    inventories = {
        "sentinel": {
            "candidate_count": 3,
            "candidates": [
                _candidate("82.67.1.2", 4),
                _candidate("82.67.1.3", 4, verdict="hosting"),
                _candidate("82.67.1.4", 4, crosscheck="conflict"),
            ],
        },
        "nym": {"candidate_count": 0, "candidates": []},
    }
    result = build_shortlist(inventories)
    assert result["candidate_count"] == 1
    assert result["ipv4_count"] == 1
    assert result["ipv6_count"] == 0
    assert result["candidates"][0]["residential_status"] == "unverified"
    assert result["candidates"][0]["actual_exit_ip_status"] == "not_verified"


def test_shortlist_requires_fresh_nym_probe_and_matched_bgp():
    nym = {
        "ip": "2a01:e0a::1",
        "ip_version": 6,
        "country_code": "FR",
        "city": "Paris",
        "asn": "AS12322",
        "asn_name": "Free",
        "nym_identity_key": "identity",
        "nym_probe": {"status": "available", "is_stale": False, "last_updated_utc": "2026-12-29T00:00:00Z"},
        "bgp_prefix_status": "matched",
        "bgp_origin_asn_match": True,
        "openasn": {"asn": 12322, "as_org": "Free", "verdict": "residential_isp"},
        "classification_crosscheck": {"status": "corroborated"},
        "residential_status": "unverified",
    }
    inventories = {
        "sentinel": {"candidate_count": 0, "candidates": []},
        "nym": {"candidate_count": 1, "candidates": [nym]},
    }
    result = build_shortlist(inventories)
    assert result["candidate_count"] == 1
    assert result["ipv6_count"] == 1
    assert result["candidates"][0]["endpoint_status"].startswith("nym_gateway_probe_available")


def test_shortlist_rejects_stale_or_unverified_nym_probe():
    nym = {
        "ip": "2a01:e0a::1",
        "ip_version": 6,
        "nym_probe": {"status": "available", "is_stale": True},
        "bgp_prefix_status": "matched",
        "bgp_origin_asn_match": True,
        "openasn": {"verdict": "residential_isp"},
        "classification_crosscheck": {"status": "corroborated"},
    }
    inventories = {
        "sentinel": {"candidate_count": 0, "candidates": []},
        "nym": {"candidate_count": 1, "candidates": [nym]},
    }
    assert build_shortlist(inventories)["candidate_count"] == 0
