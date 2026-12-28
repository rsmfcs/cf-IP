from residential.vpngate_collector import build_inventory, is_known_official_relay, parse_vpngate_csv

SAMPLE = """# comment
#HostName,IP,Score,Ping,Speed,CountryLong,CountryShort,NumVpnSessions,Uptime,Operator
node-a,8.8.8.8,100,20,1000000,United States,US,2,3600,Volunteer A
public-vpn-test,1.1.1.1,90,30,500000,Japan,JP,1,1200,Official
node-b,219.100.37.10,90,30,500000,Japan,JP,1,1200,Official
node-c,192.168.1.2,80,10,1000,Private,XX,1,10,Invalid
"""


def test_parse_csv_skips_comments_and_invalid_addresses():
    rows = parse_vpngate_csv(SAMPLE)
    assert [row["IP"] for row in rows] == ["8.8.8.8", "1.1.1.1", "219.100.37.10"]


def test_known_official_relays_are_excluded():
    rows = parse_vpngate_csv(SAMPLE)
    assert is_known_official_relay(rows[1])
    assert is_known_official_relay(rows[2])
    assert not is_known_official_relay(rows[0])


def test_inventory_never_claims_residential_verification():
    result = build_inventory(parse_vpngate_csv(SAMPLE), fetched_at="2026-12-28T00:00:00+00:00")
    assert result["candidate_count"] == 1
    candidate = result["candidates"][0]
    assert candidate["ip"] == "8.8.8.8"
    assert candidate["residential_status"] == "unverified"
    assert candidate["validation_status"] == "candidate_only"
    assert "OpenVPN" not in candidate
