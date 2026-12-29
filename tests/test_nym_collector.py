from residential.nym_collector import (
    collect_inventory,
    enrich_bgp_routes,
    normalize_gateways,
    update_observation_history,
)


def gateway(identity, ips, kind="residential", country="JP", route="106.0.0.0/8"):
    return {
        "identity_key": identity,
        "name": "test node",
        "performance": "0.97",
        "ip_addresses": ips,
        "location": {
            "two_letter_iso_country_code": country,
            "city": "Tokyo",
            "region": "",
            "asn": {
                "asn": "AS2516",
                "name": "KDDI",
                "domain": "kddi.com",
                "route": route,
                "kind": kind,
            },
        },
    }


def test_only_nym_residential_exit_gateway_ips_are_collected():
    gateways = [
        gateway("home-like", ["106.1.2.3", "2001:4860:4860::8888"]),
        gateway("hosting", ["8.8.8.8"], kind="other"),
    ]
    candidates, stats = normalize_gateways(gateways)
    assert [item["ip"] for item in candidates] == ["106.1.2.3", "2001:4860:4860::8888"]
    assert stats["exit_gateway_count"] == 2
    assert stats["residential_asn_gateway_count"] == 1
    assert all(item["residential_status"] == "unverified" for item in candidates)


def test_duplicate_private_and_invalid_ips_are_filtered():
    gateways = [
        gateway("one", ["8.8.8.8", "192.168.1.1", "not-an-ip"]),
        gateway("two", ["8.8.8.8", "2001:db8::1"]),
    ]
    candidates, stats = normalize_gateways(gateways)
    assert [item["ip"] for item in candidates] == ["8.8.8.8"]
    assert stats["duplicate_ip_count"] == 1
    assert stats["invalid_or_non_global_ip_count"] == 3


def test_bgp_prefix_is_not_attached_across_address_families():
    candidates, stats = normalize_gateways([
        gateway("dual-stack", ["106.1.2.3", "2001:4860:4860::8888"])
    ])
    assert candidates[0]["bgp_prefix"] is None
    assert candidates[0]["bgp_prefix_status"] == "pending"
    assert candidates[1]["bgp_prefix"] is None
    assert candidates[1]["asn_route_hint"] == "106.0.0.0/8"
    assert candidates[1]["asn_route_hint_status"] == "family_mismatch"
    assert stats["asn_route_hint_status_counts"] == {
        "matched": 1,
        "missing": 0,
        "invalid": 0,
        "family_mismatch": 1,
        "not_contained": 0,
    }


def test_ipv6_bgp_prefix_must_contain_the_candidate():
    candidates, _ = normalize_gateways([
        gateway(
            "ipv6-node",
            ["2001:4860:4860::8888"],
            route="2001:4860::/32",
        )
    ])
    assert candidates[0]["bgp_prefix"] is None
    assert candidates[0]["asn_route_hint_status"] == "matched"


def test_out_of_prefix_candidate_is_not_mislabelled():
    candidates, _ = normalize_gateways([
        gateway("outside-prefix", ["8.8.8.8"], route="106.0.0.0/8")
    ])
    assert candidates[0]["bgp_prefix"] is None
    assert candidates[0]["asn_route_hint_status"] == "not_contained"


def test_inventory_preserves_advertised_host_ip_caveat():
    inventory = collect_inventory([gateway("node-1", ["106.1.2.3"])], fetched_at="2026-12-28T00:00:00Z")
    item = inventory["candidates"][0]
    assert item["actual_exit_ip_status"] == "not_verified"
    assert item["network_type_hint"] == "isp_classified"
    assert item["residential_status"] == "unverified"
    assert inventory["fetched_at"] == "2026-12-28T00:00:00Z"


def test_nym_performance_is_labelled_as_24h_score_not_uptime():
    candidates, _ = normalize_gateways([gateway("node-1", ["106.1.2.3"])])
    assert candidates[0]["nym_performance_window"] == "24h_average"
    assert "not a direct uptime" in candidates[0]["nym_performance_note"]


def test_observation_history_tracks_repeated_directory_presence():
    first_candidates, _ = normalize_gateways([gateway("node-1", ["106.1.2.3"])])
    first = update_observation_history(first_candidates, "2026-12-29T04:00:00Z")
    assert first_candidates[0]["source_first_seen_at"] == "2026-12-29T04:00:00Z"
    assert first_candidates[0]["source_observation_count"] == 1

    second_candidates, _ = normalize_gateways([gateway("node-1", ["106.1.2.3"])])
    second = update_observation_history(
        second_candidates,
        "2026-12-30T04:00:00Z",
        history=first,
    )
    item = second_candidates[0]
    assert item["source_first_seen_at"] == "2026-12-29T04:00:00Z"
    assert item["source_last_seen_at"] == "2026-12-30T04:00:00Z"
    assert item["source_observation_count"] == 2
    assert second["records"]["106.1.2.3"]["observation_count"] == 2


def test_observation_history_bootstraps_from_previous_inventory():
    previous = {
        "fetched_at": "2026-12-28T04:00:00Z",
        "candidates": [{"ip": "106.1.2.3", "nym_identity_key": "node-1"}],
    }
    candidates, _ = normalize_gateways([gateway("node-1", ["106.1.2.3"])])
    history = update_observation_history(
        candidates,
        "2026-12-29T04:00:00Z",
        previous_inventory=previous,
    )
    item = candidates[0]
    assert item["source_first_seen_at"] == "2026-12-28T04:00:00Z"
    assert item["source_observation_count"] == 2
    assert history["records"]["106.1.2.3"]["identity_keys"] == ["node-1"]


def test_observation_history_keeps_disappeared_ips_for_reappearance():
    first_candidates, _ = normalize_gateways([gateway("node-1", ["106.1.2.3"])])
    first = update_observation_history(first_candidates, "2026-12-29T04:00:00Z")

    empty = update_observation_history([], "2026-12-30T04:00:00Z", history=first)
    assert "106.1.2.3" in empty["records"]

    returned_candidates, _ = normalize_gateways([gateway("node-1", ["106.1.2.3"])])
    returned = update_observation_history(
        returned_candidates,
        "2026-12-31T04:00:00Z",
        history=empty,
    )
    assert returned_candidates[0]["source_observation_count"] == 2
    assert returned_candidates[0]["source_first_seen_at"] == "2026-12-29T04:00:00Z"


def test_same_timestamp_does_not_inflate_observation_count():
    candidates, _ = normalize_gateways([gateway("node-1", ["106.1.2.3"])])
    first = update_observation_history(candidates, "2026-12-29T04:00:00Z")
    repeated_candidates, _ = normalize_gateways([gateway("node-1", ["106.1.2.3"])])
    repeated = update_observation_history(
        repeated_candidates,
        "2026-12-29T04:00:00Z",
        history=first,
    )
    assert repeated_candidates[0]["source_observation_count"] == 1


def test_ripestat_enrichment_fills_ipv6_route_without_reusing_ipv4_hint():
    candidates, _ = normalize_gateways([
        gateway("dual-stack", ["106.1.2.3", "2001:4860:4860::8888"])
    ])
    calls = []

    def lookup(ip):
        calls.append(ip)
        if ":" in ip:
            return {"prefix": "2001:4860::/32", "asns": ["AS2516"]}
        return {"prefix": "106.0.0.0/8", "asns": ["2516"]}

    counts = enrich_bgp_routes(candidates, lookup=lookup)
    ipv4, ipv6 = candidates
    assert len(calls) == 2
    assert ipv4["bgp_prefix"] == "106.0.0.0/8"
    assert ipv4["bgp_prefix_status"] == "matched"
    assert ipv6["bgp_prefix"] == "2001:4860::/32"
    assert ipv6["bgp_prefix_status"] == "matched"
    assert ipv6["asn_route_hint_status"] == "family_mismatch"
    assert ipv6["bgp_origin_asn_match"] is True
    assert counts == {"matched": 2, "unrouted": 0, "lookup_error": 0, "invalid_response": 0}


def test_ripestat_prefix_must_contain_ip_and_match_address_family():
    candidates, _ = normalize_gateways([
        gateway("bad-route", ["2001:4860:4860::8888"])
    ])
    counts = enrich_bgp_routes(
        candidates,
        lookup=lambda ip: {"prefix": "106.0.0.0/8", "asns": ["AS2516"]},
    )
    assert candidates[0]["bgp_prefix"] is None
    assert candidates[0]["bgp_prefix_status"] == "invalid_response"
    assert counts["invalid_response"] == 1


def test_ripestat_lookup_failure_is_non_fatal_and_does_not_trust_hint():
    candidates, _ = normalize_gateways([
        gateway("lookup-fails", ["2001:4860:4860::8888"])
    ])

    def fail(ip):
        raise TimeoutError("RIPEstat timeout")

    counts = enrich_bgp_routes(candidates, lookup=fail)
    assert candidates[0]["bgp_prefix"] is None
    assert candidates[0]["bgp_prefix_status"] == "lookup_error"
    assert candidates[0]["bgp_lookup_error"] == "RIPEstat timeout"
    assert counts["lookup_error"] == 1


def test_ripestat_origin_asn_mismatch_is_recorded_not_silently_accepted():
    candidates, _ = normalize_gateways([
        gateway("origin-mismatch", ["2001:4860:4860::8888"])
    ])
    enrich_bgp_routes(
        candidates,
        lookup=lambda ip: {"prefix": "2001:4860::/32", "asns": ["AS64500"]},
    )
    assert candidates[0]["bgp_prefix"] == "2001:4860::/32"
    assert candidates[0]["bgp_origin_asn_match"] is False
