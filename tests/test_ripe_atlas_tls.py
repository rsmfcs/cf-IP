from src.ripe_atlas_tls import (
    build_measurement_payload,
    certificate_matches_hostname,
    run_ipv6_tls_scan,
    hostname_matches_certificate_info,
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
