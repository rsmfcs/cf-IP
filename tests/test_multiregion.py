import ipaddress
from src.multiregion import in_ranges, merge, sample_ranges

def test_official_range_gate_and_merge():
    ranges={4:[ipaddress.ip_network("104.16.0.0/13")],6:[ipaddress.ip_network("2606:4700::/32")]}
    rows=merge([{"ip":"104.16.1.2","source":"routeviews-bgp"},{"ip":"104.16.1.2","source":"ripe-ris-bgp"},
                {"ip":"8.8.8.8","source":"routeviews-bgp"},{"ip":"2606:4700::1","source":"ripe-ris-bgp"}],ranges)
    assert len(rows)==2
    assert any(set(x["sources"])=={"routeviews-bgp","ripe-ris-bgp"} for x in rows)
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
    assert sum(x["version"]==6 for x in selected)==2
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
    assert set(tested) == {"104.16.1.2|HK","2606:4700:4700::1111|TW"}
    assert all(len(regional[ip]) == 1 for ip in regional)
    assert {regional[ip][0]["region"] for ip in regional} == {call["locations"][0]["country"] for call in calls}
    assert all("|" in key for key in tested)
    assert all(x["colo_region"] == x["region"] for values in regional.values() for x in values)
    assert sum(meta["reachable_by_region"].values()) == len(tested)
    assert all(call["type"]=="http" and call["measurementOptions"]["protocol"]=="HTTPS" for call in calls)
    assert {call["target"] for call in calls} == {key.split("|",1)[0] for key in tested}
    assert meta["probes_per_candidate"] == 2
    assert all(len(call["locations"]) == 1 for call in calls)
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


def test_regional_candidate_budget_protects_primary_scan_and_caps_anonymous(monkeypatch):
    import src.multiregion as scanner
    assert scanner.regional_candidate_budget(250, "token") == 20
    assert scanner.regional_candidate_budget(224, "token") == 20
    assert scanner.regional_candidate_budget(296, "token") == 20
    assert scanner.regional_candidate_budget(191, "token") == 20
    assert scanner.regional_candidate_budget(40, "token") == 0
    assert scanner.GLOBALPING_MAIN_SCAN_RESERVE == 48
    assert scanner.regional_candidate_budget(250, "anonymous") == 8
    assert scanner.regional_candidate_budget(60, "anonymous") == 8


def test_globalping_token_quota_is_used_without_anonymous_fallback(monkeypatch):
    import src.multiregion as scanner
    monkeypatch.setattr(scanner, "globalping_remaining", lambda token: 250)
    monkeypatch.setattr(scanner, "globalping_request", lambda *args, **kwargs: {"id":"token-measurement"})
    monkeypatch.setattr(scanner, "globalping_wait", lambda *args, **kwargs: None)
    monkeypatch.setattr(scanner, "time", type("Clock", (), {
        "sleep": staticmethod(lambda seconds: None),
        "monotonic": staticmethod(lambda: 0),
        "time": staticmethod(lambda: 2000000),
    }))
    candidates = [
        {"ip":"104.16.1.1","version":4,"sources":["bgp-as13335"]},
        {"ip":"104.16.1.2","version":4,"sources":["bgp-as13335"]},
        {"ip":"2606:4700::1","version":6,"sources":["bgp-as13335"]},
        {"ip":"2606:4700::2","version":6,"sources":["bgp-as13335"]},
    ]
    _, meta, _ = scanner.globalping_regional_scan(candidates, [], {}, "valid-token")
    assert meta["auth_mode"] == "token"
    assert meta["token_rate_limit_remaining"] == 250
    assert meta["token_budget_before_fallback"] == 20
    assert meta["candidate_budget"] == 20
    assert meta["reserved_for_main_scan"] == 48
    assert meta.get("fallback_reason") is None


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
    assert meta["candidate_budget"]==8
    assert meta["reserved_for_main_scan"]==0
    assert meta["anonymous_rate_limit_remaining"]==250
    assert meta["fallback_reason"]=="token_quota_lookup_failed"
    assert tested==["104.16.1.9|HK"]
    assert regional["104.16.1.9"][0]["region"]=="HK"


def test_regional_candidate_selection_prioritizes_ipv6_exploration():
    from src.multiregion import select_regional_candidates
    candidates=([{"ip":f"104.16.2.{i}","version":4} for i in range(1,31)] +
                [{"ip":f"2606:4700::{i}","version":6} for i in range(1,31)])
    selected=select_regional_candidates(candidates,[],24,{},now=2000000)
    assert len(selected)==24
    assert sum(x["version"]==6 for x in selected)==16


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
    assert tested==["104.16.1.10|HK"]
    assert regional["104.16.1.10"]==[]
    assert meta["http_reachable_by_probe_region"]["HK"]==1
    assert meta["colo_region_matches_by_probe_region"]["HK"]==0
    assert meta["family_diagnostics"][4]["http_200_with_colo"]==1
    assert meta["family_diagnostics"][4]["colo_region_match"]==0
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

def test_normalize_globalping_token_accepts_raw_or_bearer_prefixed_secret():
    from src.multiregion import normalize_globalping_token
    assert normalize_globalping_token("token-value")=="token-value"
    assert normalize_globalping_token(" Bearer token-value ")=="token-value"

def test_regional_cache_preserves_successful_regions_after_empty_recheck():
    from src.multiregion import update_regional_cache
    ip="2606:4700::1"
    cache={ip:{"candidate":{"ip":ip,"version":6,"sources":["bgp-as13335"]},
               "regional_probes":[{"region":"HK","colo":"HKG"},{"region":"TW","colo":"TPE"}],
               "geo_country":"","probe_version":"https-trace-v4","tested_at":100}}
    updated=update_regional_cache(cache,[ip],{}, {ip:cache[ip]["candidate"]},{},{},now=200)
    assert {x["region"] for x in updated[ip]["regional_probes"]}=={"HK","TW"}
    assert updated[ip]["last_attempt_status"]=="no_new_success"


def test_regional_cache_replaces_only_regions_with_new_success():
    from src.multiregion import update_regional_cache
    ip="2606:4700::2"
    cache={ip:{"candidate":{"ip":ip,"version":6},"regional_probes":[
        {"region":"HK","colo":"HKG","latency_ms":20},
        {"region":"TW","colo":"TPE","latency_ms":25}],
        "probe_version":"https-trace-v4","tested_at":100}}
    updated=update_regional_cache(cache,[ip],{ip:[{"region":"HK","colo":"HKG","latency_ms":12}]},
                                  {ip:cache[ip]["candidate"]},{},{},now=200)
    by_region={x["region"]:x for x in updated[ip]["regional_probes"]}
    assert by_region["HK"]["latency_ms"]==12
    assert by_region["TW"]["latency_ms"]==25


def test_regional_cache_clears_ip_after_cloudflare_edge_restriction():
    from src.multiregion import update_regional_cache
    ip="2606:4700::3"
    cache={ip:{"candidate":{"ip":ip,"version":6},"regional_probes":[{"region":"HK","colo":"HKG"}],
               "probe_version":"https-trace-v4","tested_at":100}}
    diagnostics={ip:{"cloudflare_error_codes":{"1034":6}}}
    updated=update_regional_cache(cache,[ip],{}, {ip:cache[ip]["candidate"]},{},diagnostics,now=200)
    assert updated[ip]["regional_probes"]==[]
    assert updated[ip]["last_attempt_status"]=="edge_ip_restricted"

def test_regional_candidate_selection_spreads_budget_across_bgp_prefixes():
    from src.multiregion import select_regional_candidates
    candidates=[
        {"ip":"104.16.1.1","version":4,"bgp_prefix":"104.16.0.0/20","sources":["local-benchmark-prefix-sample"]},
        {"ip":"104.16.1.2","version":4,"bgp_prefix":"104.16.0.0/20","sources":["local-benchmark-prefix-sample"]},
        {"ip":"104.17.1.1","version":4,"bgp_prefix":"104.17.0.0/20","sources":["bgp-as13335"]},
        {"ip":"104.18.1.1","version":4,"bgp_prefix":"104.18.0.0/20","sources":["bgp-as13335"]},
    ]
    local=[
        {"ip":"104.16.1.1","version":4,"latency_ms":20,"ok":True},
        {"ip":"104.16.1.2","version":4,"latency_ms":22,"ok":True},
    ]
    selected=select_regional_candidates(candidates,local,3,{},now=2_000_000)
    assert len(selected)==3
    assert len({row["bgp_prefix"] for row in selected})==3


def test_regional_candidate_pairs_rotate_regions_and_allow_other_regions_for_same_ip():
    from src.multiregion import select_regional_candidate_pairs
    candidates=[{"ip":"2606:4700::1","version":6,"bgp_prefix":"2606:4700::/48","sources":["bgp-as13335"]},
                {"ip":"2606:4700::2","version":6,"bgp_prefix":"2606:4700:1::/48","sources":["bgp-as13335"]}]
    now=2_000_000
    selected=select_regional_candidate_pairs(candidates,[],2,{},regional_cache={},now=now)
    assert [x["target_region"] for x in selected]==["HK","TW"]
    again=select_regional_candidate_pairs(candidates,[],2,
        {f"{x['ip']}|{x['target_region']}":now for x in selected},
        regional_cache={},now=now+1)
    assert all(x["target_region"] not in {y["target_region"] for y in selected if y["ip"]==x["ip"]}
               for x in again)


def test_regional_cooldown_is_per_region_even_with_legacy_ip_timestamp():
    from src.multiregion import select_regional_candidate_pairs
    ip="2606:4700::abcd"
    candidates=[{"ip":ip,"version":6,"bgp_prefix":"2606:4700::/48","sources":["bgp-as13335"]}]
    now=2_000_000
    # A recent legacy IP timestamp must not block the other regions once a
    # region-specific attempt exists for this candidate.
    state={ip:now,f"{ip}|HK":now}
    selected=select_regional_candidate_pairs(candidates,[],1,state,regional_cache={},now=now+1)
    assert len(selected)==1
    assert selected[0]["target_region"]=="TW"


def test_local_benchmark_candidates_are_kept_in_regional_cache():
    from src.multiregion import is_bgp_discovery_candidate
    assert is_bgp_discovery_candidate({"sources":["bgp-as13335"]})
    assert is_bgp_discovery_candidate({"sources":["local-benchmark-prefix-sample"]})
    assert is_bgp_discovery_candidate({"sources":["hkg-positive-prefix-sample"]})
    assert not is_bgp_discovery_candidate({"sources":["external-catalog"]})


def test_regional_exploration_limits_unverified_hints_and_keeps_broad_bgp():
    from src.multiregion import select_regional_candidates
    candidates=[
        {"ip":"104.16.1.1","version":4,"bgp_prefix":"104.16.1.0/24","sources":["local-benchmark-prefix-sample"]},
        {"ip":"104.16.2.1","version":4,"bgp_prefix":"104.16.2.0/24","sources":["local-benchmark-prefix-sample"]},
        {"ip":"104.16.3.1","version":4,"bgp_prefix":"104.16.3.0/24","sources":["local-benchmark-prefix-sample"]},
        {"ip":"104.17.1.1","version":4,"bgp_prefix":"104.17.1.0/24","sources":["bgp-as13335"]},
        {"ip":"104.18.1.1","version":4,"bgp_prefix":"104.18.1.0/24","sources":["bgp-as13335"]},
        {"ip":"104.19.1.1","version":4,"bgp_prefix":"104.19.1.0/24","sources":["bgp-as13335"]},
    ]
    local=[
        {"ip":"104.16.1.1","version":4,"latency_ms":20,"ok":True},
        {"ip":"104.16.2.1","version":4,"latency_ms":22,"ok":True},
    ]
    selected=select_regional_candidates(candidates,local,6,{},now=2_000_000)
    selected_ips={row["ip"] for row in selected}
    assert len(selected)==6
    assert {"104.16.1.1","104.16.2.1","104.16.3.1"}.issubset(selected_ips)
    assert {"104.17.1.1","104.18.1.1","104.19.1.1"}.issubset(selected_ips)


def test_regional_candidate_assignment_gives_hong_kong_half_of_discovery_slots():
    from src.multiregion import REGIONS, select_regional_candidate_pairs

    candidates = [
        {"ip": f"2606:4700:{index:x}::1", "version": 6,
         "bgp_prefix": f"2606:4700:{index:x}::/48", "sources": ["bgp-as13335"]}
        for index in range(1, 11)
    ]
    selected = select_regional_candidate_pairs(
        candidates, [], 10, {}, regional_cache={}, now=2_000_000
    )
    counts = {region: sum(row["target_region"] == region for row in selected)
              for region in REGIONS}
    assert len(selected) == 10
    assert counts == {"HK": 5, "TW": 1, "JP": 1, "KR": 1, "SG": 1, "US": 1}


def test_hkg_weighted_share_is_bounded_per_batch_despite_historical_region_attempts():
    from src.multiregion import REGIONS, select_regional_candidate_pairs

    candidates = [
        {"ip": f"2606:4700:{index:x}::1", "version": 6,
         "bgp_prefix": f"2606:4700:{index:x}::/48", "sources": ["bgp-as13335"]}
        for index in range(1, 21)
    ]
    # Simulate other regions having accumulated more historical attempts.
    history = {
        f"2001:db8:{index:x}::1|{region}": 2_000_000
        for index in range(1, 6)
        for region in REGIONS if region != "HK"
    }
    selected = select_regional_candidate_pairs(
        candidates, [], 20, history, regional_cache={}, now=2_000_001
    )
    counts = {region: sum(row["target_region"] == region for row in selected)
              for region in REGIONS}
    assert len(selected) == 20
    assert counts == {"HK": 10, "TW": 2, "JP": 2, "KR": 2, "SG": 2, "US": 2}


def test_hkg_prefix_learning_requires_two_distinct_hk_hkg_probes_and_live_bgp():
    import ipaddress
    from src.multiregion import confirmed_hkg_ipv6_prefixes, sample_hkg_positive_prefixes

    good = {
        "candidate": {"ip": "2606:4700:57::1", "version": 6,
                      "bgp_prefix": "2606:4700:57::/48"},
        "regional_probes": [
            {"region": "HK", "colo": "HKG", "status_code": 200,
             "probe_asn": 43969, "probe_network": "Prinode"},
            {"region": "HK", "colo": "HKG", "status_code": 200,
             "probe_asn": 9009, "probe_network": "M247"},
        ],
    }
    one_probe = {
        "candidate": {"ip": "2606:4700:58::1", "version": 6,
                      "bgp_prefix": "2606:4700:58::/48"},
        "regional_probes": [
            {"region": "HK", "colo": "HKG", "status_code": 200,
             "probe_asn": 43969, "probe_network": "Prinode"},
        ],
    }
    wrong_colo = {
        "candidate": {"ip": "2606:4700:59::1", "version": 6,
                      "bgp_prefix": "2606:4700:59::/48"},
        "regional_probes": [
            {"region": "HK", "colo": "LAX", "status_code": 200,
             "probe_asn": 43969, "probe_network": "Prinode"},
            {"region": "HK", "colo": "LAX", "status_code": 200,
             "probe_asn": 9009, "probe_network": "M247"},
        ],
    }
    not_announced = {
        "candidate": {"ip": "2606:4701:57::1", "version": 6,
                      "bgp_prefix": "2606:4701:57::/48"},
        "regional_probes": good["regional_probes"],
    }
    cache = {"good": good, "one": one_probe, "wrong": wrong_colo,
             "not-announced": not_announced}
    prefixes, evidence = confirmed_hkg_ipv6_prefixes(
        cache, [ipaddress.ip_network("2606:4700::/32")]
    )
    assert [str(prefix) for prefix in prefixes] == ["2606:4700:57::/48"]
    assert evidence["2606:4700:57::/48"] == 2

    sampled, metadata = sample_hkg_positive_prefixes(
        [ipaddress.ip_network("2606:4700::/32")], cache, 6, seed=7
    )
    assert len(sampled) == 6
    assert len({row["ip"] for row in sampled}) == 6
    assert all(ipaddress.ip_address(row["ip"]) in ipaddress.ip_network("2606:4700:57::/48")
               for row in sampled)
    assert all(row["source"] == "hkg-positive-prefix-sample" for row in sampled)
    assert metadata["confirmed_prefixes"] == 1


def test_hkg_positive_prefix_candidates_get_dedicated_hk_probe_slots():
    from src.multiregion import select_regional_candidate_pairs

    candidates = [
        {"ip": f"2606:4700:{index:x}::1", "version": 6,
         "bgp_prefix": f"2606:4700:{index:x}::/48",
         "sources": ["hkg-positive-prefix-sample"]}
        for index in range(1, 9)
    ] + [
        {"ip": f"2606:4700:{index:x}::2", "version": 6,
         "bgp_prefix": f"2606:4700:{index:x}::/48",
         "sources": ["bgp-as13335"]}
        for index in range(9, 17)
    ]
    selected = select_regional_candidate_pairs(
        candidates, [], 12, {}, regional_cache={}, now=2_000_000
    )
    targeted = [row for row in selected
                if "hkg-positive-prefix-sample" in row["sources"]]
    assert len(targeted) == 4
    assert all(row["target_region"] == "HK" for row in targeted)
    assert len(selected) == 12


def test_hkg_positive_prefix_candidates_are_not_sent_to_other_regions_during_hk_cooldown():
    from src.multiregion import select_regional_candidate_pairs

    now = 2_000_000
    ip = "2606:4700:57::1234"
    candidate = {"ip": ip, "version": 6, "bgp_prefix": "2606:4700:57::/48",
                 "sources": ["hkg-positive-prefix-sample"]}
    selected = select_regional_candidate_pairs(
        [candidate], [], 1, {f"{ip}|HK": now}, regional_cache={}, now=now+1
    )
    assert selected == []


def test_hkg_targeted_ipv6_slots_preserve_overall_ipv4_ipv6_family_ratio():
    from src.multiregion import select_regional_candidate_pairs

    candidates = [
        {"ip": f"2606:4700:{index:x}::1", "version": 6,
         "bgp_prefix": f"2606:4700:{index:x}::/48",
         "sources": ["hkg-positive-prefix-sample"]}
        for index in range(1, 9)
    ] + [
        {"ip": f"2606:4700:{index:x}::2", "version": 6,
         "bgp_prefix": f"2606:4700:{index:x}::/48", "sources": ["bgp-as13335"]}
        for index in range(9, 17)
    ] + [
        {"ip": f"104.{index}.1.1", "version": 4,
         "bgp_prefix": f"104.{index}.0.0/16", "sources": ["bgp-as13335"]}
        for index in range(16, 24)
    ]
    selected = select_regional_candidate_pairs(
        candidates, [], 12, {}, regional_cache={}, now=2_000_000
    )
    assert len(selected) == 12
    assert sum(row["version"] == 6 for row in selected) == 8
    assert sum(row["version"] == 4 for row in selected) == 4
    targeted = [row for row in selected
                if "hkg-positive-prefix-sample" in row["sources"]]
    assert len(targeted) == 4
    assert all(row["target_region"] == "HK" for row in targeted)

def test_candidate_pool_expires_after_one_six_hour_discovery_cycle():
    from datetime import datetime, timezone, timedelta
    from src.multiregion import candidate_pool_is_fresh, CANDIDATE_POOL_MAX_AGE_SECONDS, POOL_SOURCE_MODEL
    now = datetime(2026, 12, 22, 12, 0, tzinfo=timezone.utc)
    pool = {
        "source_model": POOL_SOURCE_MODEL,
        "generated_at": (now - timedelta(hours=5, minutes=59)).isoformat(),
        "candidates": [{"ip": "104.16.1.1"}],
    }
    assert CANDIDATE_POOL_MAX_AGE_SECONDS == 6 * 3600
    assert candidate_pool_is_fresh(pool, now)
    pool["generated_at"] = (now - timedelta(hours=6, minutes=1)).isoformat()
    assert not candidate_pool_is_fresh(pool, now)
    pool["generated_at"] = (now + timedelta(minutes=1)).isoformat()
    assert not candidate_pool_is_fresh(pool, now)
    pool["generated_at"] = (now - timedelta(hours=1)).isoformat()
    pool["source_model"] = "obsolete-model"
    assert not candidate_pool_is_fresh(pool, now)
