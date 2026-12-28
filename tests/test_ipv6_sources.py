import sys
import ipaddress
import json
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src import ipv6_sources


def test_parse_wetest_ipv6_maps_carrier_and_deduplicates():
    html = """
    <table>
      <tr><td>移动</td><td>2606:4700:9a92::4b74:61ef</td><td>5 MB</td></tr>
      <tr><td>联通</td><td>2a06:98c1:3101::fc07:ce85</td><td>5 MB</td></tr>
      <tr><td>电信</td><td>2606:4700:440f::6e2c:c20e</td><td>5 MB</td></tr>
      <tr><td>移动</td><td>2606:4700:9a92::4b74:61ef</td><td>5 MB</td></tr>
    </table>
    """
    items = ipv6_sources.parse_wetest_ipv6(html)
    assert items == [
        {"ip": "2606:4700:9a92::4b74:61ef", "source": "WeTest", "source_carrier": "CM"},
        {"ip": "2a06:98c1:3101::fc07:ce85", "source": "WeTest", "source_carrier": "CU"},
        {"ip": "2606:4700:440f::6e2c:c20e", "source": "WeTest", "source_carrier": "CT"},
    ]


def test_parse_plain_ipv6_rejects_non_global_and_ipv4():
    items = ipv6_sources.parse_plain_ipv6(
        "2606:4700:4700::1111\nfe80::1\n192.0.2.1\n2606:4700:4700::1111",
        source="CMLiu",
        carrier="CM",
    )
    assert items == [
        {"ip": "2606:4700:4700::1111", "source": "CMLiu", "source_carrier": "CM"}
    ]


def test_collect_ipv6_candidates_enforces_official_cloudflare_ranges(monkeypatch):
    # Keep this source-merging test independent of checked-in discovery outputs.
    monkeypatch.setattr(
        ipv6_sources, "load_multiregion_hk_ipv6_candidates",
        lambda: ([], {"status": "isolated-test"}),
    )

    def fake_fetch(url):
        if url == ipv6_sources.WETEST_IPV6_URL:
            return """
            <table>
              <tr><td>移动</td><td>2606:4700:9a92::4b74:61ef</td></tr>
              <tr><td>电信</td><td>2001:db8::1</td></tr>
            </table>
            """
        if url == ipv6_sources.CMLIU_MOBILE_IPV6_URL:
            return "2606:4700:4700::1111\n2001:db8::2"
        if url == ipv6_sources.CLOUDFLARE_IPV6_RANGES_URL:
            return "2606:4700::/32\n2a06:98c0::/29"
        raise AssertionError(url)

    monkeypatch.setattr(ipv6_sources, "_fetch_text", fake_fetch)
    candidates, metadata = ipv6_sources.collect_ipv6_candidates([
        {"ip": "2606:4700:4700::1111", "source": "CM"},
        {"ip": "2001:db8::3", "source": "CT"},
    ])

    assert {
        "2606:4700:9a92::4b74:61ef",
        "2606:4700:4700::1111",
    }.issubset({item["ip"] for item in candidates})
    assert metadata["local_benchmark_candidates_retained"] > 0
    assert metadata["local_benchmark_candidate_budget"] == 400
    assert metadata["local_benchmark_sampling_ratio"] == round(400 / 650, 4)
    assert metadata["candidate_count"] <= 650
    assert metadata["local_benchmark_samples_generated"] == 400
    assert all(ipaddress.ip_address(item["ip"]) not in ipaddress.ip_network("2001:db8::/32")
               for item in candidates)
    merged = next(item for item in candidates if item["ip"] == "2606:4700:4700::1111")
    assert {"HostMonit", "CMLiu"}.issubset(set(merged["source"]))
    assert metadata["candidate_count"] == len(candidates)


def test_parse_4ce_termux_and_bestcfip_ipv6_sources():
    fource = ipv6_sources.parse_4ce_ipv6({
        "data": {"items": [
            {"ip": "2606:4700::1", "line": "CU"},
            {"ip": "2606:4700::1", "line": "CM"},
            {"ip": "1.1.1.1", "line": "CT"},
            {"ip": "fe80::1", "line": "CT"},
        ]}
    })
    assert fource == [
        {"ip": "2606:4700::1", "source": "4ce", "source_carrier": "CU"}
    ]
    termux = ipv6_sources.parse_termux_ipv6(
        "[2606:4700::2]:443#CN-HKG-120ms-3.5MB\n"
        "[2606:4700::2]:443#CN-HKG-120ms-3.5MB-old\n"
        "[192.0.2.1]:443#CN-HKG-10ms-2MB"
    )
    assert termux == [{
        "ip": "2606:4700::2", "source": "Termux",
        "source_carrier": "", "source_colo": "HKG",
    }]
    best = ipv6_sources.parse_bestcfip_ipv6(
        "[2606:4700::3]:443#US 🇺🇸\n2606:4700::4\n1.1.1.1:443#US"
    )
    assert [item["ip"] for item in best] == ["2606:4700::3", "2606:4700::4"]


def test_collect_ipv6_sources_are_isolated_and_previous_qualified_is_priority(monkeypatch):
    # Checked-in multi-region output is mutable generated data; isolate it so
    # the test validates only the explicitly mocked source feeds below.
    monkeypatch.setattr(
        ipv6_sources, "load_multiregion_hk_ipv6_candidates",
        lambda: ([], {"status": "isolated-test"}),
    )

    def fake_fetch(url, timeout=20.0):
        if url == ipv6_sources.WETEST_IPV6_URL:
            raise OSError("WeTest unavailable")
        if "api.4ce.cn" in url:
            return '{"data":{"items":[{"ip":"2606:4700::1","line":"CU"}]}}'
        if url in ipv6_sources.TERMUX_URLS:
            return "[2606:4700::2]:443#CN-HKG-120ms-3.5MB"
        if url in ipv6_sources.BESTCFIP_URLS:
            return "[2606:4700::3]:443#US"
        if url == ipv6_sources.CMLIU_MOBILE_IPV6_URL:
            return "2606:4700::4"
        if url == ipv6_sources.CLOUDFLARE_IPV6_RANGES_URL:
            return "2606:4700::/32"
        raise AssertionError(url)

    monkeypatch.setattr(ipv6_sources, "_fetch_text", fake_fetch)
    candidates, metadata = ipv6_sources.collect_ipv6_candidates(
        [{"ip": "2606:4700::5", "source": "CM", "node": "CN"}],
        [
            {"ip": "2606:4700::6", "china_cm_qualified": True, "china_mobile_unicom_qualified": False},
            {"ip": "2606:4700::7", "china_cm_qualified": False, "china_mobile_unicom_qualified": False},

        ],
    )
    assert metadata["source_counts"].get("4ce") == 1, metadata
    by_ip = {item["ip"]: item for item in candidates}
    assert {
        "2606:4700::1", "2606:4700::2", "2606:4700::3",
        "2606:4700::4", "2606:4700::5", "2606:4700::6",
    }.issubset(set(by_ip))
    assert metadata["local_benchmark_candidates_retained"] > 0
    assert by_ip["2606:4700::6"]["source"] == ["previously_qualified"]
    assert "CM" in by_ip["2606:4700::6"]["source_carriers"]
    assert "WeTest" in metadata["source_errors"]


def test_parse_plain_ipv6_preserves_all_six_region_colo_hints():
    items = ipv6_sources.parse_plain_ipv6(
        "2606:4700:3036::1#HK-HKG\n"
        "2606:4700:3036::2#TW-TPE\n"
        "2606:4700:3036::3#TW-KHH\n"
        "2606:4700:3036::4#JP-NRT\n"
        "2606:4700:3036::5#JP-KIX\n"
        "2606:4700:3036::6#JP-FUK\n"
        "2606:4700:3036::7#JP-OKA\n"
        "2606:4700:3036::8#KR-ICN\n"
        "2606:4700:3036::9#SG-SIN",
        source="IPDB",
        carrier="",
    )
    by_ip = {item["ip"]: item for item in items}
    assert [by_ip[f"2606:4700:3036::{index}"]["source_colo"] for index in range(1, 10)] == [
        "HKG", "TPE", "KHH", "NRT", "KIX", "FUK", "OKA", "ICN", "SIN",
    ]


def test_parse_cfnew_catalog_ipv6_keeps_colo_hints_as_unverified_candidates():
    items = ipv6_sources.parse_cfnew_catalog_ipv6({
        "defaultIpv6": [
            {"ip": "2606:4700:440e::7aa8:f6b", "isp": "电信", "colo": "SIN"},
            {"ip": "2606:4700:8ca4::e69f:df23", "isp": "移动", "colo": "BOM"},
            {"ip": "2606:4700:440e::7aa8:f6b", "isp": "电信", "colo": "SIN"},
            {"ip": "2001:db8::1", "isp": "联通", "colo": "HKG"},
            {"ip": "2606:4700:8ca4::e69f:df23", "isp": "联通", "colo": "BOM"},
        ]
    })
    assert items == [
        {"ip": "2606:4700:440e::7aa8:f6b", "source": "CFnew", "source_carrier": "CT", "source_colo": "SIN"},
        {"ip": "2606:4700:8ca4::e69f:df23", "source": "CFnew", "source_carrier": "CM", "source_colo": "BOM"},
        {"ip": "2606:4700:8ca4::e69f:df23", "source": "CFnew", "source_carrier": "CU", "source_colo": "BOM"},
    ]



def test_parse_ipdb_ipv6_plain_text_source():
    items = ipv6_sources.parse_plain_ipv6(
        "[2606:4700:3036::1]:443#JP-NRT\n"
        "2606:4700:3036::2#HK-HKG\n"
        "2001:db8::1",
        source="IPDB",
        carrier="",
    )
    assert [item["ip"] for item in items] == [
        "2606:4700:3036::1",
        "2606:4700:3036::2",
    ]



def test_parse_plain_ipv6_preserves_asia_pacific_colo_hints():
    items = ipv6_sources.parse_plain_ipv6(
        "2606:4700:3036::1#JP-NRT\n"
        "[2606:4700:3036::2]:443#HK-HKG\n"
        "2606:4700:3036::3#SG-SIN\n"
        "2606:4700:3036::4#US-LAX",
        source="IPDB",
        carrier="",
    )
    by_ip = {item["ip"]: item for item in items}
    assert by_ip["2606:4700:3036::1"]["source_colo"] == "NRT"
    assert by_ip["2606:4700:3036::2"]["source_colo"] == "HKG"
    assert by_ip["2606:4700:3036::3"]["source_colo"] == "SIN"
    assert "source_colo" not in by_ip["2606:4700:3036::4"]


def test_collect_ipv6_candidates_imports_recent_independent_hkg_edges(monkeypatch, tmp_path):
    now = datetime.now(timezone.utc)
    (tmp_path / "summary.json").write_text(json.dumps({
        "generated_at": now.isoformat()
    }), encoding="utf-8")
    (tmp_path / "regional-details.json").write_text(json.dumps({
        "HK": [
            {"ip": "2606:4700:49::1", "version": 6, "colo": "HKG",
             "colo_region": "HK", "status_code": 200, "probe_count": 2,
             "latency_ms": 16},
            {"ip": "2606:4700:3038::2", "version": 6, "colo": "HKG",
             "colo_region": "HK", "status_code": 200, "probe_count": 1},
            {"ip": "2606:4700:3038::3", "version": 6, "colo": "LAX",
             "colo_region": "HK", "status_code": 200},
            {"ip": "2606:4700:3038::4", "version": 6, "colo": "HKG",
             "colo_region": "HK", "status_code": 403},
            {"ip": "172.64.145.1", "version": 4, "colo": "HKG",
             "colo_region": "HK", "status_code": 200},
        ]
    }), encoding="utf-8")
    monkeypatch.setattr(ipv6_sources, "MULTIREGION_OUTPUT_DIR", tmp_path)

    def fake_fetch(url, timeout=20.0):
        if url == ipv6_sources.CLOUDFLARE_IPV6_RANGES_URL:
            return "2606:4700::/32"
        raise OSError("optional source unavailable")

    monkeypatch.setattr(ipv6_sources, "_fetch_text", fake_fetch)
    candidates, metadata = ipv6_sources.collect_ipv6_candidates([])
    by_ip = {row["ip"]: row for row in candidates}

    assert "2606:4700:49::1" in by_ip
    assert "2606:4700:3038::2" in by_ip
    assert "2606:4700:3038::3" not in by_ip
    assert "2606:4700:3038::4" not in by_ip
    assert "HKG" in by_ip["2606:4700:49::1"]["source_colos"]
    assert "independent-multiregion-hkg" in by_ip["2606:4700:49::1"]["source"]
    assert metadata["hong_kong_multiregion"]["status"] == "ok"
    assert metadata["hong_kong_hkg_candidates_retained"] == 2


def test_multiregion_hkg_ipv6_candidates_reject_stale_discovery(tmp_path):
    (tmp_path / "summary.json").write_text(json.dumps({
        "generated_at": "2026-12-15T00:00:00+00:00"
    }), encoding="utf-8")
    (tmp_path / "regional-details.json").write_text(json.dumps({
        "HK": [{"ip": "2606:4700:49::1", "version": 6, "colo": "HKG",
                "colo_region": "HK", "status_code": 200}]
    }), encoding="utf-8")
    candidates, metadata = ipv6_sources.load_multiregion_hk_ipv6_candidates(
        tmp_path, now=datetime(2026, 12, 18, 0, 0, tzinfo=timezone.utc)
    )
    assert candidates == []
    assert metadata["status"] == "stale"



def test_multiregion_hkg_bridge_preserves_positive_prefix_provenance(tmp_path, monkeypatch):
    (tmp_path / "summary.json").write_text(json.dumps({
        "generated_at": datetime.now(timezone.utc).isoformat()
    }), encoding="utf-8")
    (tmp_path / "regional-details.json").write_text(json.dumps({
        "HK": [{
            "ip": "2606:4700:49::1", "version": 6, "colo": "HKG",
            "colo_region": "HK", "status_code": 200, "probe_count": 2,
            "sources": ["hkg-positive-prefix-sample"],
            "bgp_prefix": "2606:4700:49::/48",
        }]
    }), encoding="utf-8")
    monkeypatch.setattr(ipv6_sources, "MULTIREGION_OUTPUT_DIR", tmp_path)

    def fake_fetch(url, timeout=20.0):
        if url == ipv6_sources.CLOUDFLARE_IPV6_RANGES_URL:
            return "2606:4700::/32"
        raise OSError("optional source unavailable")

    monkeypatch.setattr(ipv6_sources, "_fetch_text", fake_fetch)
    candidates, _ = ipv6_sources.collect_ipv6_candidates([])
    candidate = next(row for row in candidates if row["ip"] == "2606:4700:49::1")

    assert "independent-multiregion-hkg" in candidate["source"]
    assert "hkg-positive-prefix-sample" in candidate["source"]
    assert "HKG" in candidate["source_colos"]
    assert "2606:4700:49::/48" in candidate["regional_bgp_prefixes"]



def test_collect_ipv6_candidates_preserves_historical_hkg_candidate_and_colo_hint(monkeypatch):
    # Model an expanded pool: keep all 400 local samples and admit fresh
    # HKG discoveries plus history without truncating them at the old 500-row cap.
    def fake_fetch(url, timeout=20):
        if url == ipv6_sources.CLOUDFLARE_IPV6_RANGES_URL:
            return "2606:4700::/32"
        if url == ipv6_sources.WETEST_IPV6_URL:
            return "<table></table>"
        if url == ipv6_sources.CMLIU_MOBILE_IPV6_URL:
            return ""
        raise OSError("optional source unavailable")

    monkeypatch.setattr(ipv6_sources, "_fetch_text", fake_fetch)
    monkeypatch.setattr(ipv6_sources, "_fetch_first", lambda urls: (_ for _ in ()).throw(OSError("offline")))
    monkeypatch.setattr(
        ipv6_sources,
        "sample_benchmark_prefixes",
        lambda networks, budget, seed: [
            f"2606:4700:1::{index:x}" for index in range(1, budget + 1)
        ],
    )
    fresh_hkg = [
        {
            "ip": f"2606:4700:100::{index:x}",
            "source": "independent-multiregion-hkg",
            "source_carrier": "",
            "source_colo": "HKG",
        }
        for index in range(1, 121)
    ]
    monkeypatch.setattr(
        ipv6_sources,
        "load_multiregion_hk_ipv6_candidates",
        lambda: (fresh_hkg, {"status": "isolated-test", "candidate_count": len(fresh_hkg)}),
    )

    previous = [{
        "ip": "2606:4700:57::1234",
        "china_mobile_unicom_qualified": False,
        "source": ["independent-multiregion-hkg"],
        "source_colos": ["HKG"],
        "china_probe": {"colo_counts": {"HKG": 1, "SJC": 1}},
    }]
    candidates, _ = ipv6_sources.collect_ipv6_candidates([], previous)

    row = next(item for item in candidates if item["ip"] == "2606:4700:57::1234")
    assert "previously_seen_hkg_candidate" in row["source"]
    assert "independent-multiregion-hkg" in row["source"]
    assert "HKG" in row["source_colos"]
    assert candidates.index(row) == 400
    assert len(candidates) == 521
    assert sum("independent-multiregion-hkg" in item["source"] for item in candidates) == 121
    assert all(
        "local-benchmark-prefix-sample" in item["source"]
        for item in candidates[:400]
    )
