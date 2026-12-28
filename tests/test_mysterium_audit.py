from residential.mysterium_audit import IP_TYPES, build_summary


def test_summary_keeps_counts_and_does_not_claim_raw_ips():
    def fake_fetch(ip_type):
        return {"JP": 5, "US": 3} if ip_type == "residential" else {}
    result = build_summary(fetcher=fake_fetch)
    assert result["status"] == "ok"
    assert result["count_unit"] == "public_service_proposals_not_unique_nodes_or_exit_ips"
    assert result["country_totals"]["residential"] == 8
    assert len(IP_TYPES) == 6
    assert any("not unique node counts or public exit IP addresses" in item for item in result["limitations"])
    assert any("broker_addresses are rendezvous brokers" in item for item in result["limitations"])


def test_partial_failure_is_reported_without_losing_successful_types():
    def fake_fetch(ip_type):
        if ip_type == "hosting":
            raise OSError("temporary failure")
        return {"JP": 1}
    result = build_summary(fetcher=fake_fetch)
    assert result["status"] == "partial"
    assert "hosting" in result["errors"]
    assert result["country_totals"]["residential"] == 1
