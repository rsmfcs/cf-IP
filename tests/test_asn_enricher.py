from residential.asn_enricher import _origin_query_name, classify_network_hint, enrich_candidate


def test_ipv4_origin_query_name():
    assert _origin_query_name("1.2.3.4") == "4.3.2.1.origin.asn.cymru.com"


def test_ipv6_origin_query_name_uses_reversed_full_nibbles():
    name = _origin_query_name("2001:4860:4860::8888")
    assert name.endswith(".origin6.asn.cymru.com")
    assert len(name.split(".")[0]) == 1
    assert name.count(".") == 35\n    assert len(name.split(".")[:32]) == 32


def test_network_hints_are_conservative():
    assert classify_network_hint("Example Hosting LLC")[0] == "hosting_or_cloud_hint"
    assert classify_network_hint("Example Mobile Network")[0] == "mobile_or_wireless_hint"
    assert classify_network_hint("Unknown Network")[0] == "unknown"


def test_failed_lookup_never_marks_residential(monkeypatch):
    def fail(_name, timeout=12):
        raise OSError("offline")
    monkeypatch.setattr("residential.asn_enricher._dns_txt", fail)
    result = enrich_candidate({"ip": "8.8.8.8", "residential_status": "unverified", "validation_status": "candidate_only"})
    assert result["asn_lookup_status"] == "error"
    assert result["residential_status"] == "unverified"
    assert result["validation_status"] == "candidate_only"
