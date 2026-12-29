from residential.nym_collector import collect_inventory, normalize_gateways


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
    assert candidates[0]["bgp_prefix"] == "106.0.0.0/8"
    assert candidates[0]["bgp_prefix_status"] == "matched"
    assert candidates[1]["bgp_prefix"] is None
    assert candidates[1]["asn_route_hint"] == "106.0.0.0/8"
    assert candidates[1]["bgp_prefix_status"] == "family_mismatch"
    assert stats["bgp_prefix_status_counts"] == {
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
    assert candidates[0]["bgp_prefix"] == "2001:4860::/32"
    assert candidates[0]["bgp_prefix_status"] == "matched"


def test_out_of_prefix_candidate_is_not_mislabelled():
    candidates, _ = normalize_gateways([
        gateway("outside-prefix", ["8.8.8.8"], route="106.0.0.0/8")
    ])
    assert candidates[0]["bgp_prefix"] is None
    assert candidates[0]["bgp_prefix_status"] == "not_contained"


def test_inventory_preserves_advertised_host_ip_caveat():
    inventory = collect_inventory([gateway("node-1", ["106.1.2.3"])], fetched_at="2026-12-28T00:00:00Z")
    item = inventory["candidates"][0]
    assert item["actual_exit_ip_status"] == "not_verified"
    assert item["network_type_hint"] == "isp_classified"
    assert item["residential_status"] == "unverified"
    assert inventory["fetched_at"] == "2026-12-28T00:00:00Z"
