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
    local = [{"ip":"104.16.1.1","version":4,"latency_ms":20,"ok":True}]
    selected = select_regional_candidates(candidates,local,3,{"104.16.1.1":950000},now=1000000)
    assert len(selected)==3
    assert sum(x["version"]==6 for x in selected)==1
    assert "104.16.1.1" not in {x["ip"] for x in selected}


def test_globalping_regional_scan_uses_probe_country_and_tcp_success(monkeypatch):
    import src.multiregion as scanner
    monkeypatch.setattr(scanner, "globalping_remaining", lambda token: 500)
    monkeypatch.setattr(scanner, "globalping_request", lambda *args, **kwargs: {"id":"measurement-1"})
    monkeypatch.setattr(scanner, "time", type("Clock", (), {
        "sleep": staticmethod(lambda seconds: None),
        "monotonic": staticmethod(lambda: 0),
        "time": staticmethod(lambda: 1000000),
    }))
    countries = ("HK","TW","JP","KR","SG","US")
    results = []
    for country in countries:
        results.append({
            "probe":{"country":country,"asn":12345,"network":"Test ISP"},
            "result":{"status":"finished","stats":{"loss":0,"rcv":1,"avg":35}}
        })
    monkeypatch.setattr(scanner, "globalping_wait", lambda *args, **kwargs: {"status":"finished","results":results})
    candidate={"ip":"104.16.1.2","version":4,"port":443,"sources":["official-cidr-sample"]}
    regional,meta,tested=scanner.globalping_regional_scan([candidate],[],{},"test-token")
    assert tested == ["104.16.1.2"]
    assert {x["region"] for x in regional["104.16.1.2"]} == set(countries)
    assert meta["reachable_by_region"] == {country:1 for country in countries}


def test_regional_selection_keeps_exploration_slots_for_runner_failures():
    from src.multiregion import select_regional_candidates
    candidates=[{"ip":f"104.16.1.{i}","version":4} for i in range(1,5)]
    local=[{"ip":f"104.16.1.{i}","version":4,"latency_ms":i,"ok":True} for i in range(1,4)]
    selected=select_regional_candidates(candidates,local,3,{},now=1000000)
    selected_ips={x["ip"] for x in selected}
    assert len(selected)==3
    assert len(selected_ips & {x["ip"] for x in local})==2
    assert "104.16.1.4" in selected_ips


def test_format_endpoint_brackets_ipv6():
    from src.multiregion import format_endpoint
    assert format_endpoint("2001:db8::1", 443) == "[2001:db8::1]:443"
    assert format_endpoint("104.16.1.1", 443) == "104.16.1.1:443"


def test_globalping_uses_anonymous_fallback_when_token_limits_are_forbidden(monkeypatch):
    import src.multiregion as scanner
    def remaining(token):
        if token:
            raise RuntimeError("HTTP 403")
        return 250
    monkeypatch.setattr(scanner, "globalping_remaining", remaining)
    monkeypatch.setattr(scanner, "globalping_request", lambda *args, **kwargs: {"id":"anonymous-measurement"})
    monkeypatch.setattr(scanner, "time", type("Clock", (), {
        "sleep": staticmethod(lambda seconds: None),
        "monotonic": staticmethod(lambda: 0),
        "time": staticmethod(lambda: 1000000),
    }))
    result={"status":"finished","results":[
        {"probe":{"country":"HK","asn":45102,"network":"Probe"},
         "result":{"status":"finished","stats":{"loss":0,"rcv":1,"avg":5}}}
    ]}
    monkeypatch.setattr(scanner, "globalping_wait", lambda *args, **kwargs: result)
    candidate={"ip":"104.16.1.9","version":4,"port":443,"sources":["official-cidr-sample"]}
    regional,meta,tested=scanner.globalping_regional_scan([candidate],[],{},"bad-token")
    assert meta["auth_mode"]=="anonymous-fallback"
    assert tested==["104.16.1.9"]
    assert regional["104.16.1.9"][0]["region"]=="HK"


def test_regional_candidate_selection_reserves_half_for_ipv6():
    from src.multiregion import select_regional_candidates
    candidates=([{"ip":f"104.16.2.{i}","version":4} for i in range(1,31)] +
                [{"ip":f"2606:4700::{i}","version":6} for i in range(1,31)])
    selected=select_regional_candidates(candidates,[],24,{},now=1000000)
    assert len(selected)==24
    assert sum(x["version"]==6 for x in selected)==12
