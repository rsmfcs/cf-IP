from residential.nym_collector import collect_inventory, normalize_gateways


def gateway(identity, ips, kind="residential", country="JP"):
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
                "route": "106.0.0.0/8",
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


def test_inventory_preserves_advertised_host_ip_caveat():
    inventory = collect_inventory([gateway("node-1", ["106.1.2.3"])], fetched_at="2026-12-28T00:00:00Z")
    item = inventory["candidates"][0]
    assert item["actual_exit_ip_status"] == "not_verified"
    assert item["network_type_hint"] == "isp_classified"
    assert item["residential_status"] == "unverified"
    assert inventory["fetched_at"] == "2026-12-28T00:00:00Z"
