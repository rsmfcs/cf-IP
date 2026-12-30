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
        "nym_probe": {"status": "available", "is_stale": False, "last_updated_utc": "2026-12-29T00:00:00Z", "wireguard": {
            "can_handshake_v4": True, "can_resolve_dns_v4": True,
            "downloaded_file_size_bytes_v4": 10485760, "download_duration_milliseconds_v4": 415,
            "can_handshake_v6": True, "can_resolve_dns_v6": True,
            "downloaded_file_size_bytes_v6": 10485760, "download_duration_milliseconds_v6": 378,
        }},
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
    assert result["candidates"][0]["endpoint_status"].startswith("nym_gateway_probe_handshake_and_download")
    assert result["candidates"][0]["nym_probe_validated_families"] == ["v4", "v6"]
    assert result["candidates"][0]["nym_ipv6_downloaded_bytes"] == 10485760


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



def test_shortlist_rejects_nym_probe_without_handshake_and_download():
    nym = {
        "ip": "2a01:e0a::1",
        "ip_version": 6,
        "nym_probe": {"status": "available", "is_stale": False, "wireguard": {
            "can_handshake_v6": True, "can_resolve_dns_v6": True,
            "downloaded_file_size_bytes_v6": 0,
        }},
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


def test_shortlist_marks_oceanus_operator_level_home_setup_without_verifying_household():
    nym = {
        "ip": "217.118.194.66",
        "ip_version": 4,
        "country_code": "CH",
        "city": "Thalwil",
        "asn": "AS13030",
        "nym_name": "🐬 Oceanus Switzerland CH 1",
        "nym_identity_key": "9ZmhwnWhWqsQrMBV9XUwUZJSYNr57jN6NTrEZPiD1RwL",
        "nym_probe": {"status": "available", "is_stale": False, "wireguard": {
            "can_handshake_v4": True, "can_resolve_dns_v4": True,
            "downloaded_file_size_bytes_v4": 10485760,
        }},
        "bgp_prefix_status": "matched",
        "bgp_origin_asn_match": True,
        "openasn": {"asn": 13030, "as_org": "Init7", "verdict": "residential_isp"},
        "classification_crosscheck": {"status": "corroborated"},
        "residential_status": "unverified",
    }
    inventories = {
        "sentinel": {"candidate_count": 0, "candidates": []},
        "nym": {"candidate_count": 1, "candidates": [nym]},
    }
    candidate = build_shortlist(inventories)["candidates"][0]
    evidence = candidate["operator_deployment_evidence"]
    assert evidence["status"] == "official_operator_level_home_hosted_setup_documented"
    assert evidence["per_node_household_confirmed"] is False
    assert evidence["actual_client_egress_verified"] is False
    assert candidate["residential_status"] == "unverified"
    assert candidate["actual_exit_ip_status"] == "not_verified"


def test_shortlist_does_not_apply_oceanus_evidence_to_other_identity_or_asn():
    nym = {
        "ip": "217.118.194.66",
        "ip_version": 4,
        "country_code": "CH",
        "city": "Thalwil",
        "asn": "AS64500",
        "nym_name": "Other operator",
        "nym_identity_key": "9ZmhwnWhWqsQrMBV9XUwUZJSYNr57jN6NTrEZPiD1RwL",
        "nym_probe": {"status": "available", "is_stale": False, "wireguard": {
            "can_handshake_v4": True, "can_resolve_dns_v4": True,
            "downloaded_file_size_bytes_v4": 10485760,
        }},
        "bgp_prefix_status": "matched",
        "bgp_origin_asn_match": True,
        "openasn": {"asn": 64500, "as_org": "Other", "verdict": "residential_isp"},
        "classification_crosscheck": {"status": "corroborated"},
        "residential_status": "unverified",
    }
    inventories = {
        "sentinel": {"candidate_count": 0, "candidates": []},
        "nym": {"candidate_count": 1, "candidates": [nym]},
    }
    candidate = build_shortlist(inventories)["candidates"][0]
    assert "operator_deployment_evidence" not in candidate

 
 
def test_nym_shortlist_exposes_directory_persistence_without_promoting_verification():
    nym = {
        "ip": "2a01:e0a::1",
        "ip_version": 6,
        "country_code": "FR",
        "city": "Paris",
        "asn": "AS12322",
        "nym_identity_key": "identity",
        "source_first_seen_at": "2026-12-29T08:00:00+00:00",
        "source_last_seen_at": "2026-12-30T02:00:00+00:00",
        "source_observation_count": 10,
        "nym_probe": {"status": "available", "is_stale": False, "wireguard": {
            "can_handshake_v4": True, "can_resolve_dns_v4": True,
            "downloaded_file_size_bytes_v4": 10485760,
        }},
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
    candidate = build_shortlist(inventories)["candidates"][0]
    assert candidate["source_observation_count"] == 10
    assert candidate["source_observation_span_hours"] == 18.0
    assert candidate["source_observation_semantics"].startswith("Successful Nym directory snapshots")
    assert candidate["residential_status"] == "unverified"
    assert candidate["actual_exit_ip_status"] == "not_verified"


def test_nym_observation_span_rejects_invalid_or_reversed_timestamps():
    from residential.shortlist_candidates import _observation_span_hours

    assert _observation_span_hours({
        "source_first_seen_at": "not-a-time",
        "source_last_seen_at": "2026-12-30T02:00:00Z",
    }) is None
    assert _observation_span_hours({
        "source_first_seen_at": "2026-12-30T03:00:00Z",
        "source_last_seen_at": "2026-12-30T02:00:00Z",
    }) is None
