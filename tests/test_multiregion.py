import ipaddress
from src.multiregion import in_ranges, merge, parse_cfnew, parse_wetest_v4, sample_ranges

def test_cfnew_both_families():
    rows=parse_cfnew({"defaultIpv4":[{"ip":"104.16.1.2"},{"ip":"bad"}],"defaultIpv6":[{"ip":"2606:4700::1"}]})
    assert {x["ip"] for x in rows}=={"104.16.1.2","2606:4700::1"}

def test_wetest_only_public_ipv4():
    assert [x["ip"] for x in parse_wetest_v4("104.16.1.2 127.0.0.1 999.1.1.1 2606:4700::1")]==["104.16.1.2"]

def test_official_range_gate_and_merge():
    ranges={4:[ipaddress.ip_network("104.16.0.0/13")],6:[ipaddress.ip_network("2606:4700::/32")]}
    rows=merge([{"ip":"104.16.1.2","source":"CFnew"},{"ip":"104.16.1.2","source":"WeTest"},
                {"ip":"8.8.8.8","source":"CFnew"},{"ip":"2606:4700::1","source":"CFnew"}],ranges)
    assert len(rows)==2
    assert any(set(x["sources"])=={"CFnew","WeTest"} for x in rows)
    assert in_ranges("104.16.1.2",ranges) and not in_ranges("8.8.8.8",ranges)

def test_sampling_deterministic():
    nets=[ipaddress.ip_network("104.16.0.0/24")]
    a=sample_ranges(nets,20,123)
    assert a==sample_ranges(nets,20,123) and len(a)==20


def test_regional_candidate_selection_balances_ip_families_and_skips_recent():
    from src.multiregion import select_regional_candidates
    candidates = [
        {"ip":"104.16.1.1","version":4},
        {"ip":"104.16.1.2","version":4},
        {"ip":"104.16.1.3","version":4},
        {"ip":"2606:4700::1","version":6},
        {"ip":"2606:4700::2","version":6},
        {"ip":"2606:4700::3","version":6},
    ]
    local = [{"ip":"104.16.1.1","latency_ms":20,"ok":True}]
    selected = select_regional_candidates(candidates,local,3,{"104.16.1.1":1000},now=2000)
    assert len(selected)==3
    assert sum(x["version"]==6 for x in selected)==1
    assert "104.16.1.1" not in {x["ip"] for x in selected}
