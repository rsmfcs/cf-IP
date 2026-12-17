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
    selected = select_regional_candidates(candidates,local,3,{"104.16.1.1":1950000},now=2000000)
    assert len(selected)==3
    assert sum(x["version"]==6 for x in selected)==1
    assert "104.16.1.1" not in {x["ip"] for x in selected}


def test_globalping_regional_scan_uses_https_trace_and_accepts_ipv6(monkeypatch):
    import src.multiregion as scanner
    monkeypatch.setattr(scanner, "globalping_remaining", lambda token: 500)
    calls=[]
    def fake_request(url,token,method,body,timeout):
        calls.append(body)
        return {"id":"measurement-1"}
    monkeypatch.setattr(scanner, "globalping_request", fake_request)
    monkeypatch.setattr(scanner, "time", type("Clock", (), {
        "sleep": staticmethod(lambda seconds: None),
        "monotonic": staticmethod(lambda: 0),
        "time": staticmethod(lambda: 2000000),
    }))
    countries = ("HK","TW","JP","KR","SG","US")
    results = []
    colos={"HK":"HKG","TW":"TPE","JP":"NRT","KR":"ICN","SG":"SIN","US":"LAX"}
    for country in countries:
        results.append({
            "probe":{"country":country,"asn":12345,"network":"Test ISP"},
            "result":{"statusCode":200,"rawBody":f"fl=1\ncolo={colos[country]}\n","timings":{"total":35}}
        })
    monkeypatch.setattr(scanner, "globalping_wait", lambda *args, **kwargs: {"status":"finished","results":results})
    candidates=[
        {"ip":"104.16.1.2","version":4,"port":443,"sources":["official-cidr-sample"]},
        {"ip":"2606:4700:4700::1111","version":6,"port":443,"sources":["official-cidr-sample"]},
    ]
    regional,meta,tested=scanner.globalping_regional_scan(candidates,[],{},"test-token")
    assert set(tested) == {"104.16.1.2","2606:4700:4700::1111"}
    assert all({x["region"] for x in regional[ip]} == set(countries) for ip in tested)
    assert all(x["colo_region"] == x["region"] for values in regional.values() for x in values)
    assert meta["reachable_by_region"] == {country:2 for country in countries}
    assert all(call["type"]=="http" and call["measurementOptions"]["protocol"]=="HTTPS" for call in calls)
    assert {call["target"] for call in calls} == set(tested)
    assert meta["probes_per_candidate"] == 12
    assert all(location["limit"] == 2 for call in calls for location in call["locations"])


def test_regional_selection_keeps_exploration_slots_for_runner_failures():
    from src.multiregion import select_regional_candidates
    candidates=[{"ip":f"104.16.1.{i}","version":4} for i in range(1,5)]
    local=[{"ip":f"104.16.1.{i}","version":4,"latency_ms":i,"ok":True} for i in range(1,4)]
    selected=select_regional_candidates(candidates,local,3,{},now=2000000)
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
        "time": staticmethod(lambda: 2000000),
    }))
    result={"status":"finished","results":[
        {"probe":{"country":"HK","asn":45102,"network":"Probe"},
         "result":{"statusCode":200,"rawBody":"colo=HKG\n","timings":{"total":5}}}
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
    selected=select_regional_candidates(candidates,[],24,{},now=2000000)
    assert len(selected)==24
    assert sum(x["version"]==6 for x in selected)==12


def test_cfnew_ipv6_sources_are_prioritized_for_regional_sampling():
    from src.multiregion import select_regional_candidates
    candidates=[{"ip":f"2606:4700::{i}","version":6,"sources":["official-cidr-sample"]} for i in range(1,20)]
    candidates.append({"ip":"2606:4700:83b3::53f4:e2ff","version":6,"sources":["CFnew"]})
    candidates.extend([{"ip":f"104.16.1.{i}","version":4,"sources":["official-cidr-sample"]} for i in range(1,20)])
    selected=select_regional_candidates(candidates,[],6,{},now=2000000)
    assert any(x["sources"]==["CFnew"] for x in selected if x["version"]==6)


def test_globalping_rejects_https_success_when_cloudflare_colo_is_wrong_region(monkeypatch):
    import src.multiregion as scanner
    monkeypatch.setattr(scanner, "globalping_remaining", lambda token: 500)
    monkeypatch.setattr(scanner, "globalping_request", lambda *args, **kwargs: {"id":"wrong-colo"})
    monkeypatch.setattr(scanner, "time", type("Clock", (), {
        "sleep": staticmethod(lambda seconds: None),
        "monotonic": staticmethod(lambda: 0),
        "time": staticmethod(lambda: 2000000),
    }))
    result={"status":"finished","results":[
        {"probe":{"country":"HK","asn":45102,"network":"Probe"},
         "result":{"statusCode":200,"rawBody":"colo=MAA\n","timings":{"total":80}}}
    ]}
    monkeypatch.setattr(scanner, "globalping_wait", lambda *args, **kwargs: result)
    candidate={"ip":"104.16.1.10","version":4,"port":443,"sources":["official-cidr-sample"]}
    regional,meta,tested=scanner.globalping_regional_scan([candidate],[],{},"test-token")
    assert tested==["104.16.1.10"]
    assert regional["104.16.1.10"]==[]
    assert meta["http_reachable_by_probe_region"]["HK"]==1
    assert meta["reachable_by_region"]["HK"]==0

def test_sample_ranges_spreads_candidates_across_announced_prefixes():
    import ipaddress
    from src.multiregion import sample_ranges
    networks=[ipaddress.ip_network(f"10.20.{i}.0/24") for i in range(8)]
    sampled=sample_ranges(networks,6,seed=12345)
    matched={str(next(network for network in networks if ipaddress.ip_address(ip) in network)) for ip in sampled}
    assert len(sampled)==6
    assert len(matched)==6


def test_merge_preserves_most_specific_bgp_prefix():
    import ipaddress
    from src.multiregion import merge
    ranges={4:[ipaddress.ip_network("104.16.0.0/13"),ipaddress.ip_network("104.16.1.0/24")],6:[]}
    rows=[{"ip":"104.16.1.9","source":"bgp-as13335","bgp_prefix":"104.16.0.0/13"},
          {"ip":"104.16.1.9","source":"bgp-as13335","bgp_prefix":"104.16.1.0/24"}]
    merged=merge(rows,ranges)
    assert merged[0]["bgp_prefix"]=="104.16.1.0/24"
