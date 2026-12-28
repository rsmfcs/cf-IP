from residential.sentinel_collector import collect_inventory, fetch_residential_nodes, _extract_public_ip


def node(address, **overrides):
    value = {
        "address": address,
        "moniker": "test",
        "country": "Japan",
        "city": "Tokyo",
        "asn": "2516",
        "isResidential": True,
        "isActive": True,
        "isHealthy": True,
        "isDuplicate": False,
    }
    value.update(overrides)
    return value


def test_directory_pagination_and_residential_filter(monkeypatch):
    from residential import sentinel_collector as collector
    pages = {
        1: {"success": True, "data": {"nodes": [node("sentnode1a"), node("sentnode1b", isResidential=False)],
                                      "pagination": {"currentPage": 1, "lastPage": 2, "hasMorePages": True}}},
        2: {"success": True, "data": {"nodes": [node("sentnode1c", isHealthy=False), node("sentnode1d")],
                                      "pagination": {"currentPage": 2, "lastPage": 2, "hasMorePages": False}}},
    }
    monkeypatch.setattr(collector, "_get_json", lambda url, limit, timeout=25: pages[int(url.rsplit("=", 1)[1])])
    selected, stats = fetch_residential_nodes()
    assert [item["address"] for item in selected] == ["sentnode1a", "sentnode1d"]
    assert stats["directory_nodes_seen"] == 4
    assert stats["directory_pages_fetched"] == 2


def test_only_allowlisted_nodes_are_queried_and_public_ips_are_deduplicated():
    nodes = [
        node("sentnode1allowed"),
        node("sentnode1notres", isResidential=False),
        node("sentnode1unhealthy", isHealthy=False),
    ]
    queried = []

    def fetcher(address):
        queried.append(address)
        return ["9.9.9.9:443", "8.8.8.8:443", "[2606:4700::1]:443", "192.168.1.2:443"]

    result = collect_inventory(nodes, detail_fetcher=fetcher, fetched_at="2026-12-28T00:00:00Z")
    assert queried == ["sentnode1allowed"]
    assert [item["ip"] for item in result["candidates"]] == ["8.8.8.8", "9.9.9.9", "2606:4700::1"]
    assert result["collection_stats"]["ipv4_candidates"] == 1
    assert result["collection_stats"]["ipv6_candidates"] == 1
    assert all(item["residential_status"] == "unverified" for item in result["candidates"])
    assert all(item["actual_exit_ip_status"] == "not_verified" for item in result["candidates"])


def test_remote_address_parser_rejects_hostnames_and_non_global_ranges():
    assert _extract_public_ip("1.1.1.1:443") == ("1.1.1.1", 4)
    assert _extract_public_ip("[2606:4700::1]:443") == ("2606:4700::1", 6)
    assert _extract_public_ip("example.com:443") is None
    assert _extract_public_ip("10.0.0.1:443") is None
    assert _extract_public_ip("2001:db8::1") is None


def test_all_chain_lookup_failures_do_not_create_empty_snapshot():
    def fail(_):
        raise OSError("LCD unavailable")
    try:
        collect_inventory([node("sentnode1a")], detail_fetcher=fail)
    except RuntimeError as exc:
        assert "all Sentinel LCD detail lookups failed" in str(exc)
    else:
        raise AssertionError("expected failure")
