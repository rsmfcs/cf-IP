from pathlib import Path
import sys
import ipaddress

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src import main


def test_country_flag():
    assert main.country_flag("US") == "🇺🇸"
    assert main.country_flag("JP") == "🇯🇵"
    assert main.country_flag(None) == "🌐"


def test_subscription_line_has_chinese_country_and_city():
    item = {"ip": "198.41.199.134", "port": 443, "country_code": "US", "city": "Los Angeles"}
    assert main.subscription_line(item) == "198.41.199.134:443#美国-洛杉矶"


def test_subscription_line_falls_back_to_chinese_country_only():
    item = {"ip": "198.41.199.134", "port": 443, "country_code": "JP", "city": ""}
    assert main.subscription_line(item) == "198.41.199.134:443#日本"


def test_preferred_regions_rank_before_other_regions():
    base = {
        "port": 443, "latency_ms": 50.0, "jitter_ms": 5.0,
        "success_rate": 1.0, "speed_mbps": 100.0,
    }
    results = [
        {**base, "ip": "192.0.2.1", "country_code": "CA"},
        {**base, "ip": "192.0.2.2", "country_code": "JP"},
        {**base, "ip": "192.0.2.3", "country_code": "HK"},
        {**base, "ip": "192.0.2.4", "country_code": "US"},
        {**base, "ip": "192.0.2.5", "country_code": "SG"},
    ]

    ranked = main.sort_and_score(results, ["HK", "US", "SG", "JP"])

    assert [item["country_code"] for item in ranked] == ["JP", "HK", "US", "SG", "CA"]


def test_custom_ipv4_seed_addresses_are_included_in_candidate_pool(monkeypatch):
    custom_ips = [
        "172.65.235.78",
        "104.25.243.161",
        "104.25.246.22",
        "104.25.247.242",
        "104.21.85.45",
        "104.25.241.25",
        "104.25.242.228",
        "104.21.84.237",
    ]
    monkeypatch.setattr(
        main,
        "fetch_text",
        lambda url: chr(10).join(["104.16.0.0/12", "172.64.0.0/13"]) + chr(10),
    )

    networks = main.fetch_networks(4, custom_ips)
    candidates = main.candidate_ips(networks, limit=100, samples_per_network=24)

    assert set(custom_ips).issubset(set(candidates))

def test_select_region_candidates_applies_region_quotas_and_fallback():
    candidates = []
    next_ip = 1
    for code, count in (("HK", 10), ("US", 10), ("SG", 6), ("JP", 6), ("CA", 20)):
        for _ in range(count):
            candidates.append({"ip": f"198.51.0.{next_ip}", "country_code": code})
            next_ip += 1

    selected = main.select_region_candidates(
        candidates,
        {"HK": 2, "US": 2, "SG": 1, "JP": 1},
        multiplier=2,
        fallback_count=3,
    )
    counts = {}
    for item in selected:
        counts[item["country_code"]] = counts.get(item["country_code"], 0) + 1

    assert counts == {"HK": 4, "US": 4, "SG": 2, "JP": 2, "CA": 3}


def test_spread_candidates_samples_across_the_address_range():
    candidates = [
        {"ip": f"198.51.100.{index}", "country_code": "CA"}
        for index in range(1, 21)
    ]
    selected = main._spread_candidates(candidates, 4)
    assert [item["ip"] for item in selected] == [
        "198.51.100.1", "198.51.100.7", "198.51.100.13", "198.51.100.20"
    ]


def test_parse_colo_code_from_cloudflare_trace():
    assert main.parse_colo_code("fl=abc\nh=www.cloudflare.com\ncolo=HKG\n") == "HKG"
    assert main.parse_colo_code("fl=abc\ncolo=\n") is None
    assert main.parse_colo_code("colo=HongKong\n") is None


def test_empty_scan_clears_previous_subscriptions(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "ROOT", tmp_path)
    monkeypatch.setattr(main, "OUTPUT", tmp_path / "output")
    (tmp_path / "output" / "ipv4").mkdir(parents=True)
    (tmp_path / "china-cu-cm.txt").write_text("1.1.1.1:443#美国\n", encoding="utf-8")
    (tmp_path / "output" / "ipv4" / "all.json").write_text('[{"ip": "1.1.1.1"}]', encoding="utf-8")

    main.write_family_outputs(4, [], [20])

    assert (tmp_path / "china-cu-cm.txt").read_text(encoding="utf-8") == ""
    assert (tmp_path / "output" / "ipv4" / "all.json").read_text(encoding="utf-8") == '[{"ip": "1.1.1.1"}]'


def test_ipv6_outputs_clear_stale_unverified_addresses_when_empty(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "ROOT", tmp_path)
    monkeypatch.setattr(main, "OUTPUT", tmp_path / "output")
    (tmp_path / "china-cu-cm.txt").write_text("1.1.1.1:443#美国\n", encoding="utf-8")
    (tmp_path / "china-cm.txt").write_text("1.1.1.1:443#美国\n", encoding="utf-8")
    (tmp_path / "output" / "ipv4").mkdir(parents=True)
    (tmp_path / "output" / "ipv4" / "china-cm.txt").write_text("1.1.1.1:443#美国\n", encoding="utf-8")
    (tmp_path / "output" / "ipv4" / "china-cu-cm.txt").write_text("1.1.1.1:443#美国\n", encoding="utf-8")
    (tmp_path / "all.txt").write_text("1.1.1.1:443#美国\n[2606:4700::old]:443#旧IPv6\n", encoding="utf-8")

    main.write_ipv6_source_outputs([], [], {"candidate_count": 0})

    assert (tmp_path / "output" / "ipv6" / "all.txt").read_text(encoding="utf-8") == ""
    assert (tmp_path / "all.txt").read_text(encoding="utf-8") == "1.1.1.1:443#美国\n"


def test_ipv6_outputs_publish_only_carrier_qualified_ips(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "ROOT", tmp_path)
    monkeypatch.setattr(main, "OUTPUT", tmp_path / "output")
    (tmp_path / "china-cu-cm.txt").write_text("1.1.1.1:443#美国\n", encoding="utf-8")
    (tmp_path / "china-cm.txt").write_text("2.2.2.2:443#美国\n", encoding="utf-8")
    (tmp_path / "output" / "ipv4").mkdir(parents=True)
    (tmp_path / "output" / "ipv4" / "china-cm.txt").write_text("2.2.2.2:443#美国\n", encoding="utf-8")
    (tmp_path / "output" / "ipv4" / "china-cu-cm.txt").write_text("1.1.1.1:443#美国\n", encoding="utf-8")
    candidates = [
        {"ip": "2606:4700:4700::1111", "port": 443, "country_code": "US", "city": "Los Angeles"}
    ]
    qualified = [{
        **candidates[0],
        "china_qualified": True,
        "china_mobile_unicom_qualified": True,
        "china_carrier_qualified": {"CT": True, "CU": True, "CM": True},
        "china_probe": {"ct_rtt_ms": 80, "cu_rtt_ms": 100, "cm_rtt_ms": 90},
        "score": 90,
    }]
    main.write_ipv6_source_outputs(candidates, qualified, {"candidate_count": 1})

    expected = "[2606:4700:4700::1111]:443#美国-洛杉矶\n"
    assert (tmp_path / "output" / "ipv6" / "all.txt").read_text(encoding="utf-8") == expected
    assert (tmp_path / "output" / "ipv6" / "china-ct-ipv6.txt").read_text(encoding="utf-8") == expected
    assert (tmp_path / "output" / "ipv6" / "china-cu-ipv6.txt").read_text(encoding="utf-8") == expected
    assert (tmp_path / "output" / "ipv6" / "china-cm-ipv6.txt").read_text(encoding="utf-8") == expected
    assert (tmp_path / "china-ct.txt").read_text(encoding="utf-8") == expected
    assert (tmp_path / "china-cu-cm.txt").read_text(encoding="utf-8") == "1.1.1.1:443#美国\n" + expected
    assert (tmp_path / "all.txt").read_text(encoding="utf-8") == "2.2.2.2:443#美国\n" + expected


def test_ipv6_subscriptions_use_carrier_specific_hkg_labels(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "ROOT", tmp_path)
    monkeypatch.setattr(main, "OUTPUT", tmp_path / "output")
    (tmp_path / "china-cu-cm.txt").write_text("", encoding="utf-8")
    item = {
        "ip": "2606:4700:4700::3333",
        "port": 443,
        "country_code": "US",
        "city": "Los Angeles",
        "region_zh": "美国-洛杉矶",
        "china_qualified": True,
        "china_mobile_unicom_qualified": True,
        "china_carrier_qualified": {"CT": True, "CU": True, "CM": True},
        "china_probe": {
            "ct_rtt_ms": 80, "cu_rtt_ms": 100, "cm_rtt_ms": 90,
            "carrier_colo_counts": {
                "CM": {"HKG": 3, "SJC": 1},
                "CU": {"SJC": 3, "HKG": 1},
            },
        },
        "china_edge_region": "中国香港-HKG",
        "score": 90,
    }

    main.write_ipv6_source_outputs([item], [item], {"candidate_count": 1})

    assert "[2606:4700:4700::3333]:443#中国香港-HKG-CM" in (
        tmp_path / "output" / "ipv6" / "china-cm-ipv6.txt"
    ).read_text(encoding="utf-8")
    assert "[2606:4700:4700::3333]:443#美国-洛杉矶" in (
        tmp_path / "output" / "ipv6" / "china-cu-ipv6.txt"
    ).read_text(encoding="utf-8")
    assert "[2606:4700:4700::3333]:443#中国香港-HKG-CM" in (
        tmp_path / "output" / "ipv6" / "all.txt"
    ).read_text(encoding="utf-8")


def test_ipv6_outputs_never_publish_partially_qualified_ip(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "ROOT", tmp_path)
    monkeypatch.setattr(main, "OUTPUT", tmp_path / "output")
    (tmp_path / "china-cu-cm.txt").write_text("1.1.1.1:443#美国\n", encoding="utf-8")
    (tmp_path / "china-cm.txt").write_text("1.1.1.1:443#美国\n", encoding="utf-8")
    (tmp_path / "output" / "ipv4").mkdir(parents=True)
    (tmp_path / "output" / "ipv4" / "china-cm.txt").write_text("1.1.1.1:443#美国\n", encoding="utf-8")
    (tmp_path / "output" / "ipv4" / "china-cu-cm.txt").write_text("1.1.1.1:443#美国\n", encoding="utf-8")
    candidate = {
        "ip": "2606:4700:4700::2222", "port": 443,
        "country_code": "US", "city": "Los Angeles",
        "china_qualified": False,
        "china_carrier_qualified": {"CT": True, "CU": False, "CM": True},
        "china_probe": {"ct_rtt_ms": 80, "cu_rtt_ms": None, "cm_rtt_ms": 90},
    }

    main.write_ipv6_source_outputs([candidate], [candidate], {"candidate_count": 1})

    assert (tmp_path / "output" / "ipv6" / "all.txt").read_text(encoding="utf-8") == "[2606:4700:4700::2222]:443#美国-洛杉矶\n"
    assert (tmp_path / "output" / "ipv6" / "china-ct-ipv6.txt").read_text(encoding="utf-8") != ""
    assert (tmp_path / "output" / "ipv6" / "china-cu-ipv6.txt").read_text(encoding="utf-8") == ""
    assert (tmp_path / "china-ct.txt").read_text(encoding="utf-8") != ""
    assert (tmp_path / "china-cu-cm.txt").read_text(encoding="utf-8") == "1.1.1.1:443#美国\n"
    assert (tmp_path / "all.txt").read_text(encoding="utf-8") == "1.1.1.1:443#美国\n[2606:4700:4700::2222]:443#美国-洛杉矶\n"


def test_probe_stages_filter_candidates_in_order(monkeypatch):
    calls = []

    def tcp(ip, port, timeout, version=4):
        calls.append(("tcp", ip))
        return ip != "198.51.100.3"

    def tls(ip, port, timeout, version=4):
        calls.append(("tls", ip))
        return ip != "198.51.100.2"

    def http(ip, port, timeout, version, user_agent):
        calls.append(("http", ip))
        return ip == "198.51.100.1"

    monkeypatch.setattr(main, "tcp_connect_probe", tcp)
    monkeypatch.setattr(main, "tls_handshake_probe", tls)
    monkeypatch.setattr(main, "http_response_probe", http)
    config = {"scan": {"timeout_seconds": 1, "workers": 2, "user_agent": "test"}}

    survivors = main.run_probe_stages(
        ["198.51.100.1", "198.51.100.2", "198.51.100.3"], config
    )

    assert survivors == ["198.51.100.1"]
    assert ("tls", "198.51.100.3") not in calls
    assert ("http", "198.51.100.2") not in calls
    assert ("http", "198.51.100.1") in calls


def test_ipv6_subscription_line_uses_brackets():
    item = {"ip": "2606:4700:4700::1111", "port": 443, "country_code": "US", "city": "Los Angeles"}
    assert main.subscription_line(item) == "[2606:4700:4700::1111]:443#美国-洛杉矶"


def test_hostmonit_ipv6_parser_validates_deduplicates_and_filters(monkeypatch):
    payload = {
        "code": 200,
        "info": {
            "CM": [
                {"ip": "2400:cb00::1"},
                {"ip": "2400:cb00::1"},
                {"ip": "not-an-ip"},
                {"ip": "192.0.2.1"},
                {"ip": "fe80::1"},
            ],
            "CU": [{"ip": "2606:4700:4700::1111"}],
        },
    }

    class FakeResponse:
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return False
        def read(self):
            import json
            return json.dumps(payload).encode("utf-8")

    def fake_urlopen(request, timeout):
        assert request.full_url == main.HOSTMONIT_API_URL
        assert request.get_method() == "POST"
        return FakeResponse()

    monkeypatch.setattr(main, "urlopen", fake_urlopen)
    items, metadata = main.fetch_hostmonit_ipv6()

    assert [item["ip"] for item in items] == ["2400:cb00::1", "2606:4700:4700::1111"]
    assert metadata["candidate_count"] == 2
    assert items[0]["source"] == "CM"
    assert items[0]["quality_status"] == "source_candidate_unverified"


def test_ipv4_outputs_create_individual_and_dual_carrier_files(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "ROOT", tmp_path)
    monkeypatch.setattr(main, "OUTPUT", tmp_path / "output")
    base = {
        "port": 443, "country_code": "US", "city": "Los Angeles",
        "speed_mbps": 50, "success_rate": 1.0, "jitter_ms": 5,
        "score": 90, "china_ct_rtt_ms": 80, "china_cu_rtt_ms": 90,
        "china_cm_rtt_ms": 100, "china_mobile_unicom_qualified": True,
        "china_qualified": True,
    }
    items = [
        {**base, "ip": "1.1.1.1", "china_carrier_qualified": {"CT": True, "CU": True, "CM": True}},
        {**base, "ip": "1.0.0.1", "china_carrier_qualified": {"CT": False, "CU": True, "CM": False}},
        {**base, "ip": "8.8.8.8", "china_carrier_qualified": {"CT": True, "CU": False, "CM": True}},
    ]
    main.write_family_outputs(4, items, [20, 50])
    assert len((tmp_path / "china-ct.txt").read_text(encoding="utf-8").splitlines()) == 2
    dual = (tmp_path / "china-cu-cm.txt").read_text(encoding="utf-8")
    assert "1.1.1.1:443" in dual
    assert "1.0.0.1:443" not in dual
    assert not (tmp_path / "best-cf-ip-scanned-top20.txt").exists()

    # CM's actual HKG route must override an aggregate label from the other
    # carrier (e.g. CU routed to Singapore) in the CM subscription.
    hkg_item = {
        **base,
        "ip": "172.64.147.7",
        "china_edge_region": "新加坡-SIN",
        "china_carrier_qualified": {"CT": False, "CU": True, "CM": True},
        "china_probe": {
            "carrier_colo_counts": {
                "CM": {"HKG": 3, "SJC": 1},
                "CU": {"SJC": 4},
            }
        },
    }
    main.write_family_outputs(4, [hkg_item], [20])
    mobile = (tmp_path / "china-cm.txt").read_text(encoding="utf-8")
    assert "172.64.147.7:443#中国香港-HKG-CM" in mobile

def test_priority_ipv4_ranges_receive_extra_samples_and_keep_seed_ips(monkeypatch):
    priority_ranges = ["104.16.0.0/13", "104.24.0.0/14", "172.64.0.0/13"]
    seed_ips = ["172.65.235.78", "104.25.243.161", "104.25.246.22",
                "104.25.247.242", "104.21.85.45", "104.25.241.25",
                "104.25.242.228", "104.21.84.237"]
    monkeypatch.setattr(
        main,
        "fetch_text",
        lambda url: chr(10).join([
            "104.16.0.0/13", "104.24.0.0/14", "172.64.0.0/13",
            "103.21.244.0/22", "103.22.200.0/22",
        ]) + chr(10),
    )
    networks = main.fetch_networks(4, seed_ips)
    candidates = main.candidate_ips(
        networks,
        limit=2048,
        samples_per_network=160,
        priority_networks=priority_ranges,
        priority_samples_per_network=300,
        benchmark_sample_ratio=0.0,
    )

    assert len(candidates) <= 2048
    assert set(seed_ips).issubset(set(candidates))
    assert sum(ipaddress.ip_address(ip) in ipaddress.ip_network("104.16.0.0/13") for ip in candidates) >= 300
    assert sum(ipaddress.ip_address(ip) in ipaddress.ip_network("104.24.0.0/14") for ip in candidates) >= 300
    assert sum(ipaddress.ip_address(ip) in ipaddress.ip_network("172.64.0.0/13") for ip in candidates) >= 300
    assert any(ipaddress.ip_address(ip) in ipaddress.ip_network("103.21.244.0/22") for ip in candidates)


def test_local_benchmark_prefixes_are_primary_candidate_source(monkeypatch):
    monkeypatch.setattr(
        main, "fetch_text",
        lambda url: "104.16.0.0/13\n104.24.0.0/14\n172.64.0.0/13\n103.21.244.0/22\n",
    )
    networks = main.fetch_networks(4, [])
    candidates = main.candidate_ips(
        networks, limit=200, samples_per_network=20,
        priority_networks=[], benchmark_sample_ratio=0.65,
    )
    local = [ip for ip in candidates if any(
        ipaddress.ip_address(ip) in prefix for prefix in main.BENCHMARK_PREFIXES[4]
    )]
    assert len(candidates) == 200
    assert len(local) >= 125
    assert len(local) <= 130
    assert len(set(candidates) - set(local)) > 0


def test_priority_sampling_respects_total_candidate_limit():
    networks = [
        ipaddress.ip_network("104.16.0.0/13"),
        ipaddress.ip_network("104.24.0.0/14"),
        ipaddress.ip_network("172.64.0.0/13"),
        ipaddress.ip_network("103.21.244.0/22"),
    ]
    candidates = main.candidate_ips(
        networks,
        limit=100,
        samples_per_network=24,
        priority_networks=["104.16.0.0/13", "104.24.0.0/14", "172.64.0.0/13"],
        priority_samples_per_network=300,
    )
    assert len(candidates) == 100
    local = [ip for ip in candidates if any(
        ipaddress.ip_address(ip) in prefix for prefix in main.BENCHMARK_PREFIXES[4]
    )]
    assert len(local) >= 60
    assert any(
        not any(ipaddress.ip_address(ip) in network for network in [
            ipaddress.ip_network("104.16.0.0/13"),
            ipaddress.ip_network("104.24.0.0/14"),
            ipaddress.ip_network("172.64.0.0/13"),
        ])
        for ip in candidates
    )



def test_speed_tests_prioritize_exact_seeds_and_priority_ranges(monkeypatch):
    tested = []
    monkeypatch.setattr(main, "download_speed", lambda ip, *args: tested.append(ip) or 1.0)
    results = []
    for index in range(55):
        results.append({
            "ip": f"198.51.100.{index + 1}",
            "port": 443,
            "latency_ms": 100.0,
            "jitter_ms": 5.0,
            "success_rate": 1.0,
            "priority_seed": index < 8,
            "priority_ipv4": index < 12,
        })
    config = {"scan": {
        "max_speed_candidates": 50,
        "speed_tests": 1,
        "speed_test_bytes": 1000,
        "timeout_seconds": 1,
        "user_agent": "test",
    }}

    main.run_speed_tests(results, 4, config)

    assert len(tested) == 50
    assert tested[:8] == [f"198.51.100.{index}" for index in range(1, 9)]
    assert all(item.get("speed_tested", False) for item in results[:50])
    assert all(not item.get("speed_tested", False) for item in results[50:])



def test_subscription_line_prefers_mainland_observed_hong_kong_edge():
    item = {
        "ip": "198.41.199.134",
        "port": 443,
        "country_code": "CA",
        "city": "Toronto",
        "region_zh": "加拿大-多伦多",
        "china_edge_region": "中国香港-HKG",
    }
    assert main.subscription_line(item) == "198.41.199.134:443#中国香港-HKG"


def test_subscription_line_prefers_mainland_observed_us_edge():
    item = {
        "ip": "198.41.199.134",
        "port": 443,
        "country_code": "CA",
        "city": "Toronto",
        "region_zh": "加拿大-多伦多",
        "china_edge_region": "美国-LAX",
    }
    assert main.subscription_line(item) == "198.41.199.134:443#美国-LAX"


def test_fetch_networks_parses_cloudflare_public_api_json(monkeypatch):
    payload = {
        "success": True,
        "result": {
            "ipv4_cidrs": ["104.16.0.0/13", "172.64.0.0/13"],
            "ipv6_cidrs": ["2606:4700::/32"],
        },
    }
    monkeypatch.setattr(main, "fetch_text", lambda url: __import__("json").dumps(payload))
    networks = main.fetch_networks(4, [])
    assert [str(network) for network in networks] == ["104.16.0.0/13", "172.64.0.0/13"]


def test_fetch_networks_falls_back_to_plain_text_when_api_fails(monkeypatch):
    calls = []
    def fake_fetch(url):
        calls.append(url)
        if "api.cloudflare.com" in url:
            raise OSError("temporary API failure")
        return "104.16.0.0/13\n172.64.0.0/13\n"
    monkeypatch.setattr(main, "fetch_text", fake_fetch)
    networks = main.fetch_networks(4, [])
    assert len(calls) == 2
    assert [str(network) for network in networks] == ["104.16.0.0/13", "172.64.0.0/13"]


def test_wetest_ipv4_parser_accepts_only_official_cloudflare_addresses(monkeypatch):
    html = """
    <table>
      <tr><td data-label="线路名称">移动</td><td data-label="优选地址">104.16.149.120</td></tr>
      <tr><td data-label="线路名称">联通</td><td data-label="优选地址">1.1.1.1</td></tr>
      <tr><td data-label="线路名称">电信</td><td data-label="优选地址">104.16.149.120</td></tr>
      <tr><td data-label="线路名称">移动</td><td data-label="优选地址">not-an-ip</td></tr>
    </table>
    """
    monkeypatch.setattr(main, "fetch_text", lambda url, timeout=20.0: html)
    networks = [ipaddress.ip_network("104.16.0.0/13")]
    ips, metadata = main.fetch_wetest_ipv4(networks)

    assert ips == ["104.16.149.120"]
    assert metadata["rows_parsed"] == 3
    assert metadata["cloudflare_accepted"] == 1
    assert metadata["rejected_non_cloudflare"] == 1
    assert metadata["quality_status"] == "source_candidate_unverified"


def test_cfnew_ipv4_candidates_keep_region_hints_and_reject_non_cloudflare_ips(monkeypatch):
    payload = {
        "defaultIpv4": [
            {"ip": "104.16.149.120", "isp": "移动", "colo": "HKG"},
            {"ip": "104.16.149.120", "isp": "联通", "colo": "HKG"},
            {"ip": "104.16.149.121", "isp": "电信", "colo": "NRT"},
            {"ip": "35.206.196.5", "isp": "移动", "colo": "TPE"},
        ]
    }
    monkeypatch.setattr(
        main, "fetch_text", lambda url, timeout=20.0: __import__("json").dumps(payload)
    )
    networks = [ipaddress.ip_network("104.16.0.0/13")]
    candidates, metadata = main.fetch_cfnew_ipv4(networks)

    assert [item["ip"] for item in candidates] == [
        "104.16.149.120", "104.16.149.121",
    ]
    assert candidates[0]["source_colos"] == ["HKG"]
    assert candidates[0]["source_carriers"] == ["CM", "CU"]
    assert candidates[1]["source_colos"] == ["NRT"]
    assert metadata["rows_parsed"] == 4
    assert metadata["cloudflare_accepted"] == 2
    assert metadata["rejected_non_cloudflare"] == 1
    assert metadata["source_colo_counts"] == {"HKG": 1, "NRT": 1}


def test_wetest_ipv4_candidates_are_kept_inside_total_candidate_limit():
    networks = [ipaddress.ip_network("104.16.0.0/13")]
    seeds = ["104.16.149.120", "104.16.149.121"]
    candidates = main.candidate_ips(
        networks, limit=20, samples_per_network=5,
        priority_networks=[], extra_candidates=seeds,
    )
    assert set(seeds).issubset(set(candidates))
    assert len(candidates) <= 20


def test_wetest_ipv4_candidate_outside_cloudflare_ranges_is_rejected():
    networks = [ipaddress.ip_network("104.16.0.0/13")]
    candidates = main.candidate_ips(
        networks, limit=20, samples_per_network=5,
        extra_candidates=["1.1.1.1", "not-an-ip"],
    )
    assert "1.1.1.1" not in candidates


def test_select_region_candidates_adds_geoip_independent_exploration_slice():
    candidates = [
        {"ip": f"198.51.100.{index}", "country_code": "CA"}
        for index in range(1, 11)
    ]
    selected = main.select_region_candidates(
        candidates, {"HK": 2}, multiplier=1, fallback_count=1,
        exploration_count=3,
    )
    marked = [item for item in selected if item.get("region_exploration_sample")]
    assert len(marked) == 3
    assert all(item["country_code"] == "CA" for item in marked)
    assert len({item["ip"] for item in selected}) == len(selected)



def test_country_top_candidates_preserves_historical_and_focus_ipv6_candidates():
    candidates = [
        {
            "ip": f"2606:4700:1::{index}",
            "country_code": "US",
            "score": 100 - index,
            "source": [],
            "source_colos": [],
        }
        for index in range(1, 5)
    ]
    historical = {
        "ip": "2606:4700:2::1",
        "country_code": "US",
        "score": 1,
        "source": ["previously_qualified"],
        "source_colos": [],
    }
    focus = {
        "ip": "2606:4700:3::1",
        "country_code": "US",
        "score": 0,
        "source": ["CFnew"],
        "source_colos": ["HKG"],
    }

    selected = main.select_country_top_candidates(
        candidates + [historical, focus], per_country_limit=2
    )
    selected_ips = {item["ip"] for item in selected}

    assert len(selected) == 4
    assert historical["ip"] in selected_ips
    assert focus["ip"] in selected_ips
    assert {candidates[0]["ip"], candidates[1]["ip"]}.issubset(selected_ips)



def test_country_top_candidates_preserves_local_ipv6_benchmark_candidates():
    ordinary = [
        {"ip": f"2606:4700:1::{index}", "country_code": "CA",
         "score": 100 - index, "source": [], "source_colos": []}
        for index in range(1, 5)
    ]
    local = {
        "ip": "2606:4700:2::1", "country_code": "CA", "score": 0,
        "source": ["local-benchmark-prefix-sample"], "source_colos": [],
    }
    historical = {
        "ip": "2606:4700:3::1", "country_code": "CA", "score": 1,
        "source": ["previously_qualified"], "source_colos": [],
    }

    selected = main.select_country_top_candidates(
        ordinary + [local, historical], per_country_limit=1
    )
    selected_ips = {item["ip"] for item in selected}
    assert local["ip"] in selected_ips
    assert historical["ip"] in selected_ips
    assert ordinary[0]["ip"] in selected_ips


def test_country_top_candidates_preserves_taiwan_and_korea_source_hints():
    candidates = [
        {
            "ip": f"2606:4700:4::{index}", "country_code": "US",
            "score": 100 - index, "source": [], "source_colos": [],
        }
        for index in range(1, 5)
    ]
    taiwan = {
        "ip": "2606:4700:5::1", "country_code": "CA",
        "source": ["CFnew"], "source_colos": ["TPE"],
    }
    korea = {
        "ip": "2606:4700:6::1", "country_code": "GB",
        "source": ["CFnew"], "source_colos": ["ICN"],
    }

    selected = main.select_country_top_candidates(
        candidates + [taiwan, korea], per_country_limit=1
    )
    selected_ips = {item["ip"] for item in selected}
    assert taiwan["ip"] in selected_ips
    assert korea["ip"] in selected_ips


def test_country_top_candidates_preserves_single_source_colo_hint():
    candidates = [
        {"ip": f"2606:4700:4::{index}", "country_code": "US", "score": 100 - index}
        for index in range(1, 4)
    ]
    hinted = {
        "ip": "2606:4700:5::1",
        "country_code": "US",
        "score": 0,
        "source_colo": "NRT",
    }

    selected = main.select_country_top_candidates(
        candidates + [hinted], per_country_limit=1
    )
    assert hinted["ip"] in {item["ip"] for item in selected}


def test_ipv4_recovery_seeds_load_only_unexpired_global_addresses(tmp_path, monkeypatch):
    from datetime import datetime, timedelta, timezone
    import json

    now = datetime(2026, 12, 16, 8, 0, tzinfo=timezone.utc)
    path = tmp_path / "ipv4-qualified-seeds.json"
    path.write_text(json.dumps({
        "items": [
            {"ip": "173.245.59.177", "expires_at": (now + timedelta(hours=1)).isoformat()},
            {"ip": "192.0.2.1", "expires_at": (now + timedelta(hours=1)).isoformat()},
            {"ip": "108.162.192.1", "expires_at": (now - timedelta(seconds=1)).isoformat()},
            {"ip": "2606:4700::1", "expires_at": (now + timedelta(hours=1)).isoformat()},
        ]
    }), encoding="utf-8")
    monkeypatch.setattr(main, "IPV4_RECOVERY_SEEDS_PATH", path)

    assert main.load_ipv4_recovery_seeds(now) == ["173.245.59.177"]


def test_ipv4_recovery_seed_expiry_tracks_last_domestic_evidence(tmp_path, monkeypatch):
    from datetime import datetime, timedelta, timezone
    import json

    now = datetime(2026, 12, 16, 8, 0, tzinfo=timezone.utc)
    path = tmp_path / "ipv4-qualified-seeds.json"
    path.write_text(json.dumps({
        "items": [
            {"ip": "173.245.59.177", "expires_at": (now + timedelta(hours=24)).isoformat()},
            {"ip": "108.162.192.1", "expires_at": (now + timedelta(hours=1)).isoformat()},
        ]
    }), encoding="utf-8")
    monkeypatch.setattr(main, "IPV4_RECOVERY_SEEDS_PATH", path)

    main.save_ipv4_recovery_seeds([
        {
            "ip": "173.245.59.177",
            "china_cm_qualified": True,
            "china_mobile_unicom_qualified": False,
            "china_carrier_qualified": {"CM": True, "CU": False},
            "china_evidence_age_hours": 2.0,
        }
    ], now)
    saved = json.loads(path.read_text(encoding="utf-8"))
    expiries = {row["ip"]: row["expires_at"] for row in saved["items"]}

    assert datetime.fromisoformat(expiries["173.245.59.177"]) == now + timedelta(hours=166)
    assert "108.162.192.1" in expiries  # Keep prior evidence only until its original expiry.



def test_hkg_region_label_uses_per_carrier_evidence_without_cross_carrier_borrowing():
    from src.main import _region_evidence_label

    # CM has repeated HKG evidence; CU reaches a different POP. Do not hide
    # the real CM route or incorrectly claim that CU also reaches HKG.
    assert _region_evidence_label(
        {"china_probe": {
            "colo_counts": {"HKG": 2, "SJC": 7},
            "carrier_colo_counts": {
                "CM": {"HKG": 2},
                "CU": {"SJC": 7},
            },
        }}, "hk"
    ) == "中国香港-HKG-CM"

    # Two HKG probes from only one carrier remain one-carrier evidence.
    assert _region_evidence_label(
        {"china_probe": {
            "colo_counts": {"HKG": 4, "SJC": 2},
            "carrier_colo_counts": {
                "CM": {"HKG": 2},
                "CU": {"HKG": 1, "SJC": 2},
            },
        }}, "hk"
    ) == "中国香港-HKG-CM"

    # Each carrier must independently see HKG at least twice, and HKG must
    # be the clear leading POP within each carrier's own observations.
    assert _region_evidence_label(
        {"china_probe": {
            "colo_counts": {"HKG": 5, "SJC": 7},
            "carrier_colo_counts": {
                "CM": {"HKG": 2},
                "CU": {"HKG": 3, "SJC": 2},
            },
        }}, "hk"
    ) == "中国香港-HKG-CM"


def test_hkg_region_files_separate_mobile_unicom_and_dual_evidence(tmp_path, monkeypatch):
    import json

    monkeypatch.setattr(main, "OUTPUT", tmp_path)
    items = [
        {
            "ip": "2606:4700:57::1", "port": 443,
            "china_mobile_unicom_qualified": True, "china_carrier_qualified": {"CM": True, "CU": True}, "china_median_rtt_ms": 80,
            "china_probe": {
                "colo_counts": {"HKG": 3, "SJC": 7},
                "carrier_colo_counts": {"CM": {"HKG": 3}, "CU": {"SJC": 7}},
            },
        },
        {
            "ip": "2606:4700:57::2", "port": 443,
            "china_mobile_unicom_qualified": True, "china_carrier_qualified": {"CM": True, "CU": True}, "china_median_rtt_ms": 90,
            "china_probe": {
                "colo_counts": {"HKG": 5, "SJC": 1},
                "carrier_colo_counts": {"CM": {"HKG": 3}, "CU": {"HKG": 2}},
            },
        },
        {
            "ip": "2606:4700:57::3", "port": 443,
            "china_mobile_unicom_qualified": True, "china_carrier_qualified": {"CM": True, "CU": True}, "china_median_rtt_ms": 100,
            "china_probe": {
                "colo_counts": {"HKG": 2, "LAX": 2},
                "carrier_colo_counts": {"CM": {"LAX": 2}, "CU": {"HKG": 2}},
            },
        },
        {
            "ip": "2606:4700:57::4", "port": 443,
            "china_mobile_unicom_qualified": False, "china_carrier_qualified": {"CM": False, "CU": True}, "china_median_rtt_ms": 50,
            "china_probe": {
                "colo_counts": {"HKG": 4},
                "carrier_colo_counts": {"CM": {"HKG": 2}, "CU": {"HKG": 2}},
            },
        },
    ]

    counts = main.write_region_subscriptions(6, items)
    region_dir = tmp_path / "ipv6" / "regions"
    hk = (region_dir / "hk.txt").read_text(encoding="utf-8")
    cm = (region_dir / "hk-cm.txt").read_text(encoding="utf-8")
    cu = (region_dir / "hk-cu.txt").read_text(encoding="utf-8")
    dual = (region_dir / "hk-dual.txt").read_text(encoding="utf-8")

    assert counts["hk"] == 2
    assert "[2606:4700:57::1]:443#中国香港-HKG-CM" in hk
    assert "[2606:4700:57::2]:443#中国香港-HKG-CM" in hk
    assert "2606:4700:57::3" not in hk
    assert "2606:4700:57::4" not in hk
    assert "2606:4700:57::1" in cm and "2606:4700:57::3" not in cm
    assert "2606:4700:57::3" in cu and "2606:4700:57::1" not in cu
    assert "2606:4700:57::4" in cu
    assert "2606:4700:57::2" in dual and "2606:4700:57::1" not in dual
    metadata = json.loads((region_dir / "metadata.json").read_text(encoding="utf-8"))
    assert metadata["hkg_minimum_distinct_probe_observations_per_carrier"] == 2
    assert metadata["counts"]["hk_cm"] == 2
    assert metadata["counts"]["hk_cu"] == 3
    assert metadata["counts"]["hk_dual"] == 1


def test_hkg_region_label_fails_closed_for_legacy_aggregate_only_evidence():
    from src.main import _region_evidence_label

    assert _region_evidence_label(
        {"china_probe": {"colo_counts": {"HKG": 4, "SJC": 1}}},
        "hk",
    ) == ""
