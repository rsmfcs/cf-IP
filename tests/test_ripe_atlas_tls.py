from src.ripe_atlas_tls import (
    build_measurement_payload,
    certificate_matches_hostname,
    run_ipv6_tls_scan,
    hostname_matches_certificate_info,
    select_atlas_candidates,
)


def test_ripe_atlas_payload_requests_ipv6_sni_and_country_probes():
    payload = build_measurement_payload("2400:cb00::1234", "HK")
    assert "description" in payload
    definition = payload["definitions"][0]
    assert definition["type"] == "sslcert"
    assert definition["af"] == 6
    assert definition["port"] == 443
    assert definition["hostname"] == "www.cloudflare.com"
    assert payload["probes"][0]["type"] == "countries"
    assert payload["probes"][0]["value"] == "HK"
    assert "system-ipv6-works" in payload["probes"][0]["tags_include"]
    assert payload["is_public"] is False


def test_ripe_atlas_tls_backend_skips_cleanly_without_api_key():
    result = run_ipv6_tls_scan([{"ip": "2400:cb00::1234", "version": 6}], "")
    assert result["enabled"] is False
    assert result["measurement_count"] == 0
    assert result["results"] == []


def test_empty_certificate_never_counts_as_hostname_verified():
    assert certificate_matches_hostname("", "www.cloudflare.com") is False

def test_certificate_hostname_matching_supports_exact_and_single_label_wildcards():
    exact = {"subjectAltName": [("DNS", "www.cloudflare.com")]}
    wildcard = {"subjectAltName": [("DNS", "*.cloudflare.com")]}
    assert hostname_matches_certificate_info(exact, "www.cloudflare.com")
    assert hostname_matches_certificate_info(wildcard, "www.cloudflare.com")
    assert not hostname_matches_certificate_info(wildcard, "cloudflare.com")
    assert not hostname_matches_certificate_info(wildcard, "a.b.cloudflare.com")

def test_atlas_candidate_selection_falls_back_when_globalping_has_no_quota():
    candidates=[
        {"ip":"2606:4700::1","version":6,"bgp_prefix":"2606:4700::/32"},
        {"ip":"2606:4700::2","version":6,"bgp_prefix":"2606:4700::/32"},
        {"ip":"2606:4700::3","version":6,"bgp_prefix":"2606:4700::/32"},
        {"ip":"2606:4700::4","version":6,"bgp_prefix":"2606:4700::/32"},
        {"ip":"104.16.1.1","version":4,"bgp_prefix":"104.16.0.0/13"},
    ]
    selected=select_atlas_candidates(candidates,set(),{},set(),{},max_candidates=3,seed=7)
    assert len(selected)==3
    assert all(row["version"]==6 for row in selected)


def test_atlas_candidate_selection_skips_1034_and_restricted_prefixes():
    candidates=[
        {"ip":"2606:4700::1","version":6,"bgp_prefix":"2606:4700::/32"},
        {"ip":"2606:4700::2","version":6,"bgp_prefix":"2606:4700::/32"},
        {"ip":"2606:4700::3","version":6,"bgp_prefix":"2606:4700:1::/48"},
    ]
    diagnostics={"2606:4700::1":{"cloudflare_error_codes":{"1034":6}}}
    selected=select_atlas_candidates(candidates,set(),diagnostics,{"2606:4700::/32"}, {},max_candidates=6)
    assert [row["ip"] for row in selected]==["2606:4700::3"]

def test_atlas_candidate_selection_spreads_small_budget_across_bgp_prefixes():
    candidates=[
        {"ip":"2606:4700::1","version":6,"bgp_prefix":"2606:4700::/32"},
        {"ip":"2606:4700::2","version":6,"bgp_prefix":"2606:4700::/32"},
        {"ip":"2606:4700:1::1","version":6,"bgp_prefix":"2606:4700:1::/48"},
        {"ip":"2606:4700:2::1","version":6,"bgp_prefix":"2606:4700:2::/48"},
        {"ip":"2606:4700:2::2","version":6,"bgp_prefix":"2606:4700:2::/48"},
    ]
    selected=select_atlas_candidates(candidates,set(),{},set(),{},max_candidates=3,seed=7)
    assert len(selected)==3
    assert len({row["bgp_prefix"] for row in selected})==3


def test_atlas_candidate_selection_fills_remaining_slots_after_prefix_diversity():
    candidates=[
        {"ip":"2606:4700::1","version":6,"bgp_prefix":"2606:4700::/32"},
        {"ip":"2606:4700::2","version":6,"bgp_prefix":"2606:4700::/32"},
        {"ip":"2606:4700:1::1","version":6,"bgp_prefix":"2606:4700:1::/48"},
    ]
    selected=select_atlas_candidates(candidates,set(),{},set(),{},max_candidates=4,seed=7)
    assert len(selected)==3
    assert len({row["ip"] for row in selected})==3
