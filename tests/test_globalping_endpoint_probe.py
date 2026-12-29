from residential.globalping_endpoint_probe import _endpoint, _locations, _result_row


def test_endpoint_parses_ipv4_and_ipv6_advertised_ports():
    v4 = {"ip": "173.206.105.157", "ip_version": 4, "advertised_remote_addrs": ["173.206.105.157:35273"]}
    v6 = {"ip": "2a01:e0a:eaa:4f60:dea6:32ff:fedc:d2cf", "ip_version": 6, "advertised_remote_addrs": ["[2a01:e0a:eaa:4f60:dea6:32ff:fedc:d2cf]:41596"]}
    assert _endpoint(v4) == ("173.206.105.157", 4, 35273)
    assert _endpoint(v6) == ("2a01:e0a:eaa:4f60:dea6:32ff:fedc:d2cf", 6, 41596)


def test_probe_locations_include_candidate_country_and_global_regions():
    candidate = {"country": "France"}
    locations = _locations(candidate)
    assert [x["country"] for x in locations if "country" in x] == ["US", "DE", "JP", "BR", "FR", "CN"]
    assert {"magic": "AS9808", "limit": 1} in locations


def test_result_row_marks_multi_region_tcp_reachability_without_residential_upgrade():
    candidate = {"ip": "173.206.105.157", "ip_version": 4, "source": "sentinel", "country": "Canada", "city": "Toronto", "asn": "11814"}
    measurement = {"id": "measurement-1", "ip": candidate["ip"], "port": 35273, "ip_version": 4}
    payload = {
        "status": "finished",
        "results": [
            {"probe": {"country": "US", "city": "Dallas", "asn": 1}, "result": {"rawOutput": "64 bytes from 173.206.105.157: time=42.1 ms"}},
            {"probe": {"country": "DE", "city": "Berlin", "asn": 2}, "result": {"rawOutput": "64 bytes from 173.206.105.157: time=105.2 ms"}},
        ],
    }
    row = _result_row(candidate, measurement, payload)
    assert row["endpoint_status"] == "multi_region_reachable"
    assert row["successful_probe_count"] == 2
    assert row["median_rtt_ms"] == 73.65
    assert row["residential_status"] == "unverified"
    assert row["actual_exit_ip_status"] == "not_verified"


def test_result_row_does_not_call_connection_refused_reachable():
    candidate = {"ip": "173.206.105.157", "ip_version": 4}
    measurement = {"id": "measurement-2", "ip": candidate["ip"], "port": 35273, "ip_version": 4}
    payload = {"status": "finished", "results": [{"probe": {"country": "US"}, "result": {"rawOutput": "Connection refused"}}]}
    row = _result_row(candidate, measurement, payload)
    assert row["endpoint_status"] == "not_reachable_from_test_probes"
    assert row["successful_probe_count"] == 0
