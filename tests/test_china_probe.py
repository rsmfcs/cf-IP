import sys
from pathlib import Path

# Ensure the repository root is importable when pytest uses importlib mode.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.china_probe import _parse_probe_result


def test_parse_probe_result_accepts_cloudflare_trace():
    item = {
        "probe": {"asn": 4134, "network": "China Telecom"},
        "result": {
            "status": "finished",
            "statusCode": 200,
            "rawBody": "fl=abc\nh=www.cloudflare.com\ncolo=HKG\n",
            "timings": {"tcp": 82.3, "total": 119.7},
        },
    }
    parsed = _parse_probe_result(item)
    assert parsed is not None
    assert parsed["isp"] == "CT"
    assert parsed["ok"] is True
    assert parsed["rtt_ms"] == 82.3
    assert parsed["colo"] == "HKG"


def test_parse_probe_result_rejects_non_trace_response():
    item = {
        "probe": {"asn": 4837},
        "result": {
            "status": "finished",
            "statusCode": 200,
            "rawBody": "<html>not Cloudflare trace</html>",
            "timings": {"tcp": 50},
        },
    }
    parsed = _parse_probe_result(item)
    assert parsed is not None
    assert parsed["isp"] == "CU"
    assert parsed["ok"] is False
    assert parsed["rtt_ms"] is None


def test_parse_probe_result_maps_mobile_asn():
    item = {
        "probe": {"asn": 9808},
        "result": {
            "status": "finished",
            "statusCode": 200,
            "rawBody": "fl=abc\ncolo=LAX\n",
            "timings": {"tcp": 130},
        },
    }
    parsed = _parse_probe_result(item)
    assert parsed["isp"] == "CM"
    assert parsed["ok"] is True


def test_carrier_status_requires_two_successful_probes_and_latency_gate():
    from src.china_probe import _carrier_status

    one_probe = [{"probe_key": "cn|east|city-a|as4134", "ok": True, "rtt_ms": 80}]
    assert _carrier_status(one_probe)["qualified"] is False

    two_fast_probes = [
        {"probe_key": "cn|east|city-a|as4134", "ok": True, "rtt_ms": 180},
        {"probe_key": "cn|south|city-b|as4134", "ok": True, "rtt_ms": 240},
    ]
    status = _carrier_status(two_fast_probes)
    assert status["qualified"] is True
    assert status["rtt_ms"] == 210.0

    two_slow_probes = [
        {"probe_key": "cn|east|city-a|as4134", "ok": True, "rtt_ms": 180},
        {"probe_key": "cn|south|city-b|as4134", "ok": True, "rtt_ms": 520},
    ]
    assert _carrier_status(two_slow_probes)["qualified"] is False


def test_carrier_status_deduplicates_same_probe_location():
    from src.china_probe import _carrier_status

    repeated = [
        {"probe_key": "cn|east|city-a|as4134", "ok": True, "rtt_ms": 100, "at": "2026-11-27T00:00:00+00:00"},
        {"probe_key": "cn|east|city-a|as4134", "ok": True, "rtt_ms": 110, "at": "2026-11-27T01:00:00+00:00"},
    ]
    assert _carrier_status(repeated)["qualified"] is False

def test_carrier_status_keeps_older_success_when_new_probe_fails():
    from src.china_probe import _carrier_status

    samples = [
        {"probe_key": "probe-a", "ok": True, "rtt_ms": 80, "at": "2026-12-18T00:00:00+00:00"},
        {"probe_key": "probe-b", "ok": True, "rtt_ms": 120, "at": "2026-12-18T01:00:00+00:00"},
        {"probe_key": "probe-c", "ok": False, "rtt_ms": None, "at": "2026-12-18T02:00:00+00:00"},
    ]
    status = _carrier_status(samples)
    assert status["probe_count"] == 3
    assert status["success_probe_count"] == 2
    assert status["rtt_ms"] == 100.0
    assert status["qualified"] is True


def test_carrier_status_uses_all_latest_successful_distinct_probes_for_median():
    from src.china_probe import _carrier_status

    samples = [
        {"probe_key": "probe-a", "ok": True, "rtt_ms": 80, "at": "2026-12-18T00:00:00+00:00"},
        {"probe_key": "probe-b", "ok": True, "rtt_ms": 100, "at": "2026-12-18T01:00:00+00:00"},
        {"probe_key": "probe-c", "ok": True, "rtt_ms": 500, "at": "2026-12-18T02:00:00+00:00"},
    ]
    status = _carrier_status(samples)
    assert status["success_probe_count"] == 3
    assert status["rtt_ms"] == 100.0
    assert status["qualified"] is True



def test_create_measurement_uses_ipv6_literal_target(monkeypatch):
    from src import china_probe

    captured = {}

    def fake_request(url, method="GET", body=None, timeout=12.0):
        captured["url"] = url
        captured["method"] = method
        captured["body"] = body
        return {"id": "measurement-id", "probesCount": 6}

    monkeypatch.setattr(china_probe, "_request", fake_request)
    china_probe._create_measurement(
        "2606:4700:4700::1111",
        china_probe.ISP_LOCATIONS,
    )

    assert captured["method"] == "POST"
    assert captured["body"]["target"] == "2606:4700:4700::1111"
    assert "ipVersion" not in captured["body"]["measurementOptions"]


def test_probe_budget_uses_one_carrier_measurement_per_ip_per_run():
    from src.china_probe import PROBES_PER_ISP, ISP_LOCATIONS, GLOBALPING_CREDITS_PER_IP

    assert PROBES_PER_ISP == 1
    assert [location["limit"] for location in ISP_LOCATIONS] == [1, 1, 1]
    assert GLOBALPING_CREDITS_PER_IP == 1


def test_mobile_probe_is_prioritized_before_unicom_for_local_candidates():
    from src.china_probe import _next_carrier_to_probe

    ip = "2606:4700::abcd"
    rows = [{"ip": ip, "isp": "CU", "colo": "SJC", "ok": True, "rtt_ms": 100,
             "probe_key": "cu-a", "at": "2026-12-20T00:00:00+00:00"}]
    assert _next_carrier_to_probe(ip, rows) == "CM"


def test_hkg_candidate_continues_probing_carrier_without_hkg_evidence():
    from src.china_probe import _next_carrier_to_probe

    rows = [
        {"ip": "2606:4700::1", "isp": "CM", "colo": "HKG", "ok": True,
         "rtt_ms": 70, "probe_key": "cm-a", "at": "2026-12-20T00:00:00+00:00"},
        {"ip": "2606:4700::1", "isp": "CM", "colo": "HKG", "ok": True,
         "rtt_ms": 75, "probe_key": "cm-b", "at": "2026-12-20T01:00:00+00:00"},
        {"ip": "2606:4700::1", "isp": "CU", "colo": "SJC", "ok": True,
         "rtt_ms": 180, "probe_key": "cu-a", "at": "2026-12-20T02:00:00+00:00"},
        {"ip": "2606:4700::1", "isp": "CU", "colo": "SJC", "ok": True,
         "rtt_ms": 190, "probe_key": "cu-b", "at": "2026-12-20T03:00:00+00:00"},
    ]
    # Both carriers pass the generic RTT gate, but CU has no HKG evidence.
    # The HKG lane must continue testing CU instead of moving on to CT.
    assert _next_carrier_to_probe("2606:4700::1", rows, target_colo="HKG") == "CU"

    rows.extend([
        {"ip": "2606:4700::1", "isp": "CU", "colo": "HKG", "ok": True,
         "rtt_ms": 85, "probe_key": "cu-c", "at": "2026-12-20T04:00:00+00:00"},
        {"ip": "2606:4700::1", "isp": "CU", "colo": "HKG", "ok": True,
         "rtt_ms": 90, "probe_key": "cu-d", "at": "2026-12-20T05:00:00+00:00"},
    ])
    # Once both ISPs have two independent HKG observations, normal carrier
    # balancing resumes; CT is still not allowed to bypass either requirement.
    assert _next_carrier_to_probe("2606:4700::1", rows, target_colo="HKG") == "CT"


def test_hkg_probe_allocation_balances_fresh_candidates_across_mobile_and_unicom():
    from src.china_probe import _next_carrier_to_probe

    run_counts = {}
    selected = []
    for index in range(6):
        carrier = _next_carrier_to_probe(
            f"2606:4700:abcd::{index + 1}",
            [],
            [],
            run_counts,
            target_colo="HKG",
        )
        selected.append(carrier)
        run_counts[carrier] = run_counts.get(carrier, 0) + 1

    assert selected == ["CM", "CU", "CM", "CU", "CM", "CU"]


def test_next_carrier_probe_balances_mobile_and_unicom_before_telecom_bonus():
    from src.china_probe import _next_carrier_to_probe

    # Fresh candidates start with the repository primary carrier, CM.
    assert _next_carrier_to_probe("198.51.100.1", []) == "CM"
    assert _next_carrier_to_probe(
        "198.51.100.2", [], run_counts={"CU": 1}
    ) == "CM"

    rows = [
        {"ip": "198.51.100.1", "isp": "CU", "ok": True, "rtt_ms": 80,
         "probe_key": "cu-a", "at": "2026-12-17T00:00:00+00:00"}
    ]
    # A candidate with CU evidence but no CM evidence must start CM, rather
    # than repeatedly spending credits on CU.
    assert _next_carrier_to_probe("198.51.100.1", rows) == "CM"
    rows.extend([
        {"ip": "198.51.100.1", "isp": "CU", "ok": True, "rtt_ms": 90,
         "probe_key": "cu-b", "at": "2026-12-17T01:00:00+00:00"},
        {"ip": "198.51.100.1", "isp": "CM", "ok": True, "rtt_ms": 100,
         "probe_key": "cm-a", "at": "2026-12-17T02:00:00+00:00"},
    ])
    assert _next_carrier_to_probe("198.51.100.1", rows) == "CM"
    rows.append(
        {"ip": "198.51.100.1", "isp": "CM", "ok": True, "rtt_ms": 110,
         "probe_key": "cm-b", "at": "2026-12-17T03:00:00+00:00"}
    )
    # CT is eligible only after both required carriers pass the full gate.
    assert _next_carrier_to_probe("198.51.100.1", rows) == "CT"


def test_next_carrier_never_spends_telecom_bonus_when_required_carrier_fails_latency():
    from src.china_probe import _next_carrier_to_probe

    rows = [
        {"ip": "198.51.100.3", "isp": "CU", "ok": True, "rtt_ms": 420,
         "probe_key": "cu-a", "at": "2026-12-17T00:00:00+00:00"},
        {"ip": "198.51.100.3", "isp": "CU", "ok": True, "rtt_ms": 430,
         "probe_key": "cu-b", "at": "2026-12-17T01:00:00+00:00"},
        {"ip": "198.51.100.3", "isp": "CM", "ok": True, "rtt_ms": 80,
         "probe_key": "cm-a", "at": "2026-12-17T02:00:00+00:00"},
        {"ip": "198.51.100.3", "isp": "CM", "ok": True, "rtt_ms": 90,
         "probe_key": "cm-b", "at": "2026-12-17T03:00:00+00:00"},
    ]
    # CU has two successes but fails <=300ms; it is still mandatory and CT
    # must not be selected as a bonus probe.
    assert _next_carrier_to_probe("198.51.100.3", rows) == "CU"


def test_subscription_gate_requires_mobile_and_unicom_but_not_telecom():
    from src.china_probe import is_mobile_unicom_qualified

    assert is_mobile_unicom_qualified({"CU": True, "CM": True, "CT": False}) is True
    assert is_mobile_unicom_qualified({"CU": True, "CM": True, "CT": True}) is True
    assert is_mobile_unicom_qualified({"CU": True, "CM": False, "CT": True}) is False
    assert is_mobile_unicom_qualified({"CU": False, "CM": True, "CT": True}) is False
    assert is_mobile_unicom_qualified({"CU": True, "CM": False}) is False



def test_exact_user_seed_ips_rank_ahead_of_priority_ranges_and_general_pool():
    from datetime import datetime, timezone
    from src.china_probe import _probe_target_sort_key

    oldest = datetime.min.replace(tzinfo=timezone.utc)
    last_tested = {}
    seed = {"ip": "104.21.85.45", "priority_seed": True, "priority_ipv4": True, "score": 1}
    priority_range = {"ip": "104.16.82.50", "priority_ipv4": True, "score": 999}
    ordinary = {"ip": "198.41.213.200", "score": 1000}

    ordered = sorted(
        [ordinary, priority_range, seed],
        key=lambda item: _probe_target_sort_key(item, last_tested, oldest),
    )
    assert [item["ip"] for item in ordered] == [
        "104.21.85.45",
        "104.16.82.50",
        "198.41.213.200",
    ]



def test_globalping_budget_reserves_ipv6_and_safety_credits():
    from src.china_probe import calculate_probe_budget, GLOBALPING_CREDITS_PER_IP

    assert GLOBALPING_CREDITS_PER_IP == 1
    assert calculate_probe_budget(20, 24, reserve_credits=7) == 13
    assert calculate_probe_budget(8, 12, reserve_credits=1) == 7
    assert calculate_probe_budget(4, 12, reserve_credits=1) == 3
    assert calculate_probe_budget(3, 12, reserve_credits=1) == 2
    assert calculate_probe_budget(68, 24, reserve_credits=7) == 24




def test_exact_seeds_receive_a_dedicated_domestic_probe_share():
    from datetime import datetime, timezone
    from src.china_probe import select_probe_targets

    candidates = [
        {"ip": "104.21.85.45", "priority_seed": True},
        {"ip": "104.21.84.237", "priority_seed": True},
    ] + [
        {"ip": f"104.18.39.{index}", "priority_local_benchmark": True}
        for index in range(1, 7)
    ] + [
        {"ip": f"198.51.100.{index}"}
        for index in range(1, 7)
    ]
    selected = select_probe_targets(
        candidates, {}, datetime.min.replace(tzinfo=timezone.utc), 5
    )
    assert len(selected) == 5
    assert sum(bool(item.get("priority_seed")) for item in selected) == 2
    assert sum(bool(item.get("priority_local_benchmark")) for item in selected) == 2


def test_probe_target_selection_explores_general_pool_each_run():
    from datetime import datetime, timezone, timedelta
    from src.china_probe import select_probe_targets

    now = datetime(2026, 11, 30, tzinfo=timezone.utc)
    candidates = [
        {"ip": f"104.16.0.{index}", "priority_ipv4": True, "score": 99}
        for index in range(1, 9)
    ] + [
        {"ip": f"198.51.100.{index}", "priority_ipv4": False, "score": 10}
        for index in range(1, 9)
    ]
    selected = select_probe_targets(candidates, {}, now - timedelta(days=1), 8)

    assert len(selected) == 8
    assert sum(bool(item.get("priority_ipv4")) for item in selected) == 4
    assert sum(not item.get("priority_ipv4") for item in selected) == 4


def test_probe_target_selection_prefers_oldest_test_before_seed_priority():
    from datetime import datetime, timezone, timedelta
    from src.china_probe import select_probe_targets

    now = datetime(2026, 11, 30, tzinfo=timezone.utc)
    candidates = [
        {"ip": "104.16.0.1", "priority_seed": True, "priority_ipv4": True},
        {"ip": "198.51.100.1", "priority_ipv4": False},
    ]
    last_tested = {"104.16.0.1": now - timedelta(hours=1)}
    selected = select_probe_targets(candidates, last_tested, now - timedelta(days=1), 2)
    assert selected[0]["ip"] == "198.51.100.1"


def test_mainland_observed_colo_region_requires_two_observations():
    from src.china_probe import _edge_region_from_colos

    assert _edge_region_from_colos({"HKG": 1}) == ""
    assert _edge_region_from_colos({"HKG": 2, "LAX": 1}) == "中国香港-HKG"
    assert _edge_region_from_colos({"LAX": 2, "HKG": 1}) == "美国-LAX"
    assert _edge_region_from_colos({"NRT": 1}) == ""
    assert _edge_region_from_colos({"NRT": 2, "KIX": 1}) == "日本-NRT"
    assert _edge_region_from_colos({"KIX": 2}) == "日本-KIX"
    assert _edge_region_from_colos({"SIN": 1}) == ""
    assert _edge_region_from_colos({"SIN": 2}) == "新加坡-SIN"
    assert _edge_region_from_colos({"SIN": 2, "NRT": 3}) == "日本-NRT"
    assert _edge_region_from_colos({"YYZ": 4}) == ""


def test_ipv4_dynamic_reserve_never_starves_one_affordable_ipv4_probe():
    from src.china_probe import (
        calculate_probe_budget, dynamic_ipv6_reserve,
        GLOBALPING_CREDITS_PER_IP, GLOBALPING_SAFETY_RESERVE_CREDITS,
    )
    assert GLOBALPING_CREDITS_PER_IP == 1
    # At 22 credits, reserve two IPv6 checks and keep the remaining budget for IPv4.
    reserve = dynamic_ipv6_reserve(22)
    assert reserve == 2
    ipv4 = calculate_probe_budget(22, 24, GLOBALPING_SAFETY_RESERVE_CREDITS + reserve)
    ipv6 = calculate_probe_budget(22 - ipv4, 12, GLOBALPING_SAFETY_RESERVE_CREDITS)
    assert (ipv4, ipv6) == (19, 2)
    # At 7 credits, two IPv6 checks remain affordable without starving IPv4.
    reserve = dynamic_ipv6_reserve(7)
    ipv4 = calculate_probe_budget(7, 24, GLOBALPING_SAFETY_RESERVE_CREDITS + reserve)
    assert (reserve, ipv4) == (2, 4)
    # With only two credits, IPv4 must yield its slot so IPv6 can still run
    # after the one-credit safety reserve.
    reserve = dynamic_ipv6_reserve(2)
    ipv4 = calculate_probe_budget(2, 24, GLOBALPING_SAFETY_RESERVE_CREDITS + reserve)
    ipv6 = calculate_probe_budget(2 - ipv4, 30, GLOBALPING_SAFETY_RESERVE_CREDITS)
    assert (reserve, ipv4, ipv6) == (1, 0, 1)
    # One remaining credit is below the safe spending threshold.
    assert dynamic_ipv6_reserve(1) == 0
    # With a healthy quota, IPv6's configured cap applies after IPv4 allocation.
    reserve = dynamic_ipv6_reserve(93)
    ipv4 = calculate_probe_budget(93, 24, GLOBALPING_SAFETY_RESERVE_CREDITS + reserve)
    ipv6 = calculate_probe_budget(93 - ipv4, 24, GLOBALPING_SAFETY_RESERVE_CREDITS)
    assert (reserve, ipv4, ipv6) == (2, 24, 24)
    assert ipv4 + ipv6 + GLOBALPING_SAFETY_RESERVE_CREDITS <= 93



def test_ipv6_history_priority_does_not_consume_new_candidate_exploration():
    from datetime import datetime, timezone, timedelta
    from src.china_probe import select_probe_targets
    now = datetime(2026, 12, 4, tzinfo=timezone.utc)
    history_ip = {"ip": "2606:4700::1", "priority_history": True}
    fresh_ip = {"ip": "2606:4700::2"}
    last_tested = {"2606:4700::1": now - timedelta(hours=1)}
    selected = select_probe_targets(
        [fresh_ip, history_ip], last_tested, now - timedelta(days=1), 2
    )
    assert [item["ip"] for item in selected] == [
        "2606:4700::1", "2606:4700::2"
    ]



def test_probe_target_selection_prefers_mainland_observed_target_colos():
    from datetime import datetime, timezone
    from src.china_probe import _probe_target_sort_key

    oldest = datetime.min.replace(tzinfo=timezone.utc)
    regional = {"ip": "198.41.200.1", "priority_edge_region": True}
    ordinary = {"ip": "198.41.200.2", "priority_edge_region": False}
    assert _probe_target_sort_key(regional, {}, oldest) < _probe_target_sort_key(ordinary, {}, oldest)


def test_evidence_freshness_tiers_do_not_change_domestic_gate(monkeypatch, tmp_path):
    from datetime import datetime, timezone, timedelta
    from src import china_probe

    now = datetime.now(timezone.utc)
    history = {"cursor": 0, "records": []}
    for ip, age in (("198.41.200.1", 12), ("198.41.200.2", 96)):
        for isp, asn in (("CU", 4837), ("CM", 9808)):
            for index in range(2):
                history["records"].append({
                    "ip": ip, "isp": isp, "ok": True, "rtt_ms": 80 + index,
                    "probe_key": f"{isp}-{index}", "at": (now - timedelta(hours=age)).isoformat(),
                    "colo": "HKG", "asn": asn,
                })
    path = tmp_path / "history.json"
    path.write_text(__import__("json").dumps(history), encoding="utf-8")
    monkeypatch.setattr(china_probe, "_request", lambda *a, **k: {"rateLimit":{"measurements":{"create":{"remaining":0}}}})
    items = china_probe.probe_and_rank([
        {"ip":"198.41.200.1","score":50}, {"ip":"198.41.200.2","score":60}
    ], path, ip_version=4)
    by_ip = {x["ip"]:x for x in items}
    assert by_ip["198.41.200.1"]["china_evidence_freshness"] == "fresh_0_48h"
    assert by_ip["198.41.200.2"]["china_evidence_freshness"] == "aging_48_168h"
    assert by_ip["198.41.200.1"]["china_mobile_unicom_qualified"] is True
    assert by_ip["198.41.200.2"]["china_mobile_unicom_qualified"] is True



def test_focus_region_candidates_get_one_ipv6_exploration_slot():
    from datetime import datetime, timezone, timedelta
    from src.china_probe import select_probe_targets

    now = datetime(2026, 12, 14, tzinfo=timezone.utc)
    candidates = [
        {"ip": "2606:4700::1", "priority_history": True},
        {"ip": "2606:4700::2", "priority_history": True},
        {"ip": "2606:4700::3", "priority_history": True},
        {"ip": "2606:4700::4", "priority_focus_region": True, "source_colos": ["HKG"]},
        {"ip": "2606:4700::5"},
        {"ip": "2606:4700::6"},
    ]
    selected = select_probe_targets(candidates, {}, now - timedelta(days=1), 4)
    assert len(selected) == 4
    assert any(item["ip"] == "2606:4700::4" for item in selected)
    assert sum(bool(item.get("priority_focus_region")) for item in selected) == 1

def test_ipv6_focus_region_respects_regional_quota_without_displacing_exploration():
    from datetime import datetime, timezone, timedelta
    from src.china_probe import select_probe_targets

    now = datetime(2026, 12, 15, tzinfo=timezone.utc)
    focus = [
        {"ip": f"2606:4700:1::{index}", "priority_focus_region": True,
         "source_colos": ["HKG", "NRT", "KIX", "SIN"][index % 4]}
        for index in range(1, 7)
    ]
    history = [
        {"ip": f"2606:4700:2::{index}", "priority_history": True}
        for index in range(1, 9)
    ]
    general = [
        {"ip": f"2606:4700:3::{index}"}
        for index in range(1, 9)
    ]
    selected = select_probe_targets(
        focus + history + general, {}, now - timedelta(days=1), 12
    )

    assert len(selected) == 12
    # The standard 12-slot budget reserves four regional slots and splits
    # the remainder between history and broad exploration.
    assert sum(bool(item.get("priority_focus_region")) for item in selected) == 4
    assert sum(bool(item.get("priority_history")) for item in selected) == 4
    assert sum(not item.get("priority_focus_region") and not item.get("priority_history")
               for item in selected) == 4


def test_source_colo_hints_normalize_termux_region_codes():
    from src.china_probe import _source_colo_hints

    assert _source_colo_hints({"source_colos": ["CN-HKG", "SIN", "LAX"]}) == {"HKG", "SIN", "LAX"}
    assert _source_colo_hints({"source_colo": "NRT"}) == {"NRT"}
    assert _source_colo_hints({"source_colos": ["LAX"]}) == {"LAX"}



def test_six_ipv6_measurements_prioritize_three_focus_and_preserve_other_categories():
    from datetime import datetime, timezone
    from src.china_probe import select_probe_targets

    focus = [
        {"ip": f"2606:4700:1::{index}", "priority_focus_region": True}
        for index in range(1, 5)
    ]
    history = [
        {"ip": f"2606:4700:2::{index}", "priority_history": True}
        for index in range(1, 5)
    ]
    general = [
        {"ip": f"2606:4700:3::{index}"}
        for index in range(1, 5)
    ]
    selected = select_probe_targets(
        focus + history + general, {},
        datetime.min.replace(tzinfo=timezone.utc), 6
    )

    assert len(selected) == 6
    assert sum(bool(item.get("priority_focus_region")) for item in selected) == 4
    assert sum(bool(item.get("priority_history")) for item in selected) == 1
    assert sum(not item.get("priority_focus_region") and not item.get("priority_history")
               for item in selected) == 1


def test_region_subscriptions_require_qualified_mainland_observed_edge(tmp_path, monkeypatch):
    from src import main

    monkeypatch.setattr(main, "ROOT", tmp_path)
    monkeypatch.setattr(main, "OUTPUT", tmp_path / "output")
    items = [
        {
            "ip": "198.51.100.1", "port": 443, "china_edge_region": "中国香港-HKG",
            "china_mobile_unicom_qualified": True, "china_median_rtt_ms": 40, "score": 80,
            "china_probe": {
                "colo_counts": {"HKG": 4, "SJC": 1},
                "carrier_colo_counts": {"CU": {"HKG": 2}, "CM": {"HKG": 2}},
            },
            "china_probe": {
                "colo_counts": {"HKG": 4, "SJC": 1},
                "carrier_colo_counts": {"CU": {"HKG": 2}, "CM": {"HKG": 2}},
            },
        },
        {
            "ip": "198.51.100.2", "port": 443, "china_edge_region": "美国-LAX",
            "china_mobile_unicom_qualified": True, "china_median_rtt_ms": 90, "score": 70,
        },
        {
            "ip": "198.51.100.3", "port": 443, "country_code": "JP",
            "region_zh": "日本-东京", "china_mobile_unicom_qualified": False, "score": 99,
        },
    ]
    counts = main.write_region_subscriptions(4, items)

    assert counts == {
        "hk": 1, "tw": 0, "jp": 0, "kr": 0, "sg": 0, "us": 1,
    }
    assert (tmp_path / "output/ipv4/regions/hk.txt").read_text(encoding="utf-8") == (
        "198.51.100.1:443#中国香港-HKG-CM\n"
    )
    assert (tmp_path / "output/ipv4/regions/tw.txt").read_text(encoding="utf-8") == ""
    assert (tmp_path / "output/ipv4/regions/kr.txt").read_text(encoding="utf-8") == ""
    assert (tmp_path / "output/ipv4/regions/jp.txt").read_text(encoding="utf-8") == ""


def test_region_subscriptions_publish_every_corroborated_anycast_region(tmp_path, monkeypatch):
    from src import main

    monkeypatch.setattr(main, "ROOT", tmp_path)
    monkeypatch.setattr(main, "OUTPUT", tmp_path / "output")
    item = {
        "ip": "198.51.100.4",
        "port": 443,
        "china_edge_region": "美国-LAX",
        "china_mobile_unicom_qualified": True,
        "china_median_rtt_ms": 160,
        "score": 80,
        "china_probe": {
            # NRT, TPE, ICN and LAX have each been seen by at least two
            # distinct mainland probes. The dominant label remains LAX.
            "colo_counts": {"NRT": 2, "TPE": 2, "ICN": 2, "LAX": 7, "SIN": 2}
        },
    }
    counts = main.write_region_subscriptions(4, [item])

    assert counts == {
        "hk": 0, "tw": 1, "jp": 1, "kr": 1, "sg": 1, "us": 1,
    }
    expected = {
        "tw": "198.51.100.4:443#中国台湾-TPE\n",
        "jp": "198.51.100.4:443#日本-NRT\n",
        "kr": "198.51.100.4:443#韩国-ICN\n",
        "sg": "198.51.100.4:443#新加坡-SIN\n",
        "us": "198.51.100.4:443#美国-LAX\n",
    }
    for code, payload in expected.items():
        assert (tmp_path / f"output/ipv4/regions/{code}.txt").read_text(encoding="utf-8") == payload



def test_ipv6_focus_probe_slots_spread_across_distinct_region_hints():
    from datetime import datetime, timezone
    from src.china_probe import select_probe_targets

    focus = [
        {"ip": f"2606:4700:1::{index}", "priority_focus_region": True,
         "source_colos": [colo]}
        for index, colo in enumerate(("SIN", "SIN", "NRT", "HKG", "KIX"), 1)
    ]
    history = [
        {"ip": f"2606:4700:2::{index}", "priority_history": True}
        for index in range(1, 5)
    ]
    general = [
        {"ip": f"2606:4700:3::{index}"}
        for index in range(1, 5)
    ]
    selected = select_probe_targets(
        focus + history + general, {},
        datetime.min.replace(tzinfo=timezone.utc), 12
    )
    selected_focus = [
        item for item in selected if item.get("priority_focus_region")
    ]
    selected_colos = {
        next(iter(item.get("source_colos") or []))
        for item in selected_focus if item.get("source_colos")
    }
    assert len(selected_focus) == 4
    assert selected_colos == {"HKG", "NRT", "KIX", "SIN"}



def test_edge_region_classifier_recognizes_taiwan_and_korea_colos():
    from src.china_probe import _edge_region_from_colos

    assert _edge_region_from_colos({"TPE": 2}) == "中国台湾-TPE"
    assert _edge_region_from_colos({"ICN": 2}) == "韩国-ICN"


def test_ipv6_region_probe_rotation_covers_all_six_target_regions():
    from datetime import datetime, timezone
    from src.china_probe import select_probe_targets

    candidates = [
        {"ip": f"2606:4700:1::{index}", "priority_focus_region": True,
         "source_colos": [colo]}
        for index, colo in enumerate(("HKG", "TPE", "NRT", "ICN", "SIN", "LAX"), 1)
    ]
    oldest = datetime.min.replace(tzinfo=timezone.utc)
    first = select_probe_targets(candidates, {}, oldest, 7, region_cursor=0)
    second = select_probe_targets(candidates, {}, oldest, 7, region_cursor=4)
    first_colos = {next(iter(item["source_colos"])) for item in first if item.get("priority_focus_region")}
    second_colos = {next(iter(item["source_colos"])) for item in second if item.get("priority_focus_region")}

    assert {"HKG", "TPE", "NRT", "ICN"}.issubset(first_colos)
    assert {"SIN", "LAX"}.issubset(second_colos)


def test_ipv6_small_budget_reserves_half_for_regional_discovery():
    from datetime import datetime, timezone
    from src.china_probe import select_probe_targets

    focus = [
        {"ip": f"2606:4700:1::{index}", "priority_focus_region": True,
         "source_colos": [colo]}
        for index, colo in enumerate(("HKG", "NRT", "KIX", "SIN"), 1)
    ]
    history = [
        {"ip": f"2606:4700:2::{index}", "priority_history": True}
        for index in range(1, 5)
    ]
    general = [{"ip": f"2606:4700:3::{index}"} for index in range(1, 5)]
    selected = select_probe_targets(
        focus + history + general, {},
        datetime.min.replace(tzinfo=timezone.utc), 7
    )
    assert len(selected) == 7
    assert sum(bool(item.get("priority_focus_region")) for item in selected) == 4



def test_local_benchmark_candidates_receive_primary_probe_budget():
    from datetime import datetime, timezone
    from src.china_probe import select_probe_targets

    local = [
        {"ip": f"104.17.61.{index}", "priority_local_benchmark": True}
        for index in range(1, 11)
    ]
    focus = [
        {"ip": f"2606:4700:1::{index}", "priority_focus_region": True,
         "source_colos": [colo]}
        for index, colo in enumerate(("HKG", "NRT", "SIN", "LAX"), 1)
    ]
    broad = [
        {"ip": f"198.51.100.{index}"}
        for index in range(1, 11)
    ]
    selected = select_probe_targets(
        local + focus + broad, {},
        datetime.min.replace(tzinfo=timezone.utc), 8
    )
    assert len(selected) == 8
    assert sum(bool(item.get("priority_local_benchmark")) for item in selected) == 6
    assert sum(bool(item.get("priority_focus_region")) for item in selected) == 1
    assert sum(not item.get("priority_local_benchmark") and not item.get("priority_focus_region")
               for item in selected) == 1



def test_local_benchmark_share_scales_up_with_a_larger_probe_budget():
    from datetime import datetime, timezone
    from src.china_probe import select_probe_targets

    local = [
        {"ip": f"104.17.62.{index}", "priority_local_benchmark": True}
        for index in range(1, 31)
    ]
    focus = [
        {"ip": f"2606:4700:2::{index}", "priority_focus_region": True,
         "source_colos": [colo]}
        for index, colo in enumerate(("HKG", "NRT", "SIN", "LAX"), 1)
    ]
    broad = [
        {"ip": f"198.51.100.{index}"}
        for index in range(1, 11)
    ]
    selected = select_probe_targets(
        local + focus + broad, {},
        datetime.min.replace(tzinfo=timezone.utc), 30
    )
    assert len(selected) == 30
    # A 30-slot budget retains a broad exploration lane while giving
    # locally measured neighborhoods the largest share.
    assert sum(bool(item.get("priority_local_benchmark")) for item in selected) == 23
    assert sum(bool(item.get("priority_focus_region")) for item in selected) == 4
    assert sum(not item.get("priority_local_benchmark") and not item.get("priority_focus_region")
               for item in selected) == 3



def test_local_ipv6_probe_selection_round_robins_across_user_benchmark_prefixes():
    from datetime import datetime, timezone
    from src.china_probe import select_probe_targets

    prefixes = [
        "2606:4700:0057:a39b",
        "2606:4700:9767:b89c",
        "2606:4700:90da:095e",
        "2606:4700:9641:5bca",
        "2606:4700:90d6:786f",
        "2606:4700:9b0b:fe51",
        "2606:4700:8ca4:757c",
        "2606:4700:83b2:1eb6",
        "2606:4700:9b0d:48e8",
        "2606:4700:8d7b:214d",
        "2606:4700:310c:9706",
        "2a06:98c1:310c:234a",
        "2803:f800:51:542e",
    ]
    candidates = []
    for prefix in prefixes:
        candidates.extend([
            {"ip": f"{prefix}::1", "priority_local_benchmark": True},
            {"ip": f"{prefix}::2", "priority_local_benchmark": True},
        ])
    selected = select_probe_targets(
        candidates, {}, datetime.min.replace(tzinfo=timezone.utc), 16
    )
    selected_prefixes = {
        ":".join(item["ip"].split(":")[:4]) for item in selected
    }
    assert len(selected) == 16
    # 16 slots should touch every one of the 13 locally measured /64s
    # before any neighborhood receives a third measurement.
    assert len(selected_prefixes) == 13
    counts = {}
    for item in selected:
        prefix = ":".join(item["ip"].split(":")[:4])
        counts[prefix] = counts.get(prefix, 0) + 1
    assert max(counts.values()) <= 2



def test_carrier_probe_allocation_balances_fresh_ips_across_mobile_and_unicom():
    from src.china_probe import _next_carrier_to_probe

    run_counts = {}
    selected = []
    for index in range(6):
        carrier = _next_carrier_to_probe(
            f"2606:4700:abcd::{index + 1}", [], [], run_counts
        )
        selected.append(carrier)
        run_counts[carrier] = run_counts.get(carrier, 0) + 1

    assert selected == ["CM", "CM", "CM", "CM", "CM", "CM"]


def test_carrier_probe_allocation_switches_after_failed_attempt():
    from src.china_probe import _next_carrier_to_probe

    attempts = [
        {"ip": "2606:4700:abcd::1", "isp": "CU", "status": "timeout",
         "at": "2026-12-17T00:00:00+00:00"},
    ]
    assert _next_carrier_to_probe(
        "2606:4700:abcd::1", [], attempts, {}
    ) == "CM"


def test_carrier_probe_allocation_balances_isp_evidence_even_if_run_was_skewed():
    from src.china_probe import _next_carrier_to_probe

    records = [
        {"ip": "2606:4700:abcd::1", "isp": "CU", "ok": True,
         "rtt_ms": 80, "probe_key": "cu-probe-1", "at": "2026-12-17T00:00:00+00:00"},
    ]
    attempts = [
        {"ip": "2606:4700:abcd::1", "isp": "CU", "status": "completed",
         "at": "2026-12-17T00:00:00+00:00"},
    ]
    # Current-run allocation is already CU-heavy, and CM has no successful
    # evidence; continue with CM to prevent repeating the previous skew.
    assert _next_carrier_to_probe(
        "2606:4700:abcd::1", records, attempts, {"CU": 8, "CM": 2}
    ) == "CM"


def test_carrier_probe_allocation_uses_telecom_only_after_mobile_unicom_gate():
    from src.china_probe import _next_carrier_to_probe

    records = []
    attempts = []
    for isp in ("CU", "CM"):
        for index in range(2):
            records.append({
                "ip": "2606:4700:abcd::1", "isp": isp, "ok": True,
                "rtt_ms": 70 + index, "probe_key": f"{isp}-{index}",
                "at": f"2026-12-17T00:0{index}:00+00:00",
            })
            attempts.append({
                "ip": "2606:4700:abcd::1", "isp": isp, "status": "completed",
                "at": f"2026-12-17T00:0{index}:00+00:00",
            })

    assert _next_carrier_to_probe(
        "2606:4700:abcd::1", records, attempts, {"CU": 1, "CM": 1}
    ) == "CT"


def test_probe_selection_finishes_partially_verified_ips_before_fresh_exploration():
    from datetime import datetime, timezone
    from src.china_probe import select_probe_targets

    candidates = [
        {
            "ip": f"2606:4700:abcd::{index}",
            "priority_local_benchmark": True,
            "priority_continue_verification": index <= 3,
            "china_probe_success_progress": 4 - index if index <= 3 else 0,
        }
        for index in range(1, 9)
    ]
    selected = select_probe_targets(
        candidates, {}, datetime.min.replace(tzinfo=timezone.utc), 4
    )

    assert len(selected) == 4
    assert [item["china_probe_success_progress"] for item in selected] == [3, 2, 1, 0]



def test_mobile_probe_locations_rotate_across_known_mobile_asns():
    from src.china_probe import ISP_LOCATIONS_BY_CARRIER, _location_for_attempt

    locations = ISP_LOCATIONS_BY_CARRIER["CM"]
    assert [location["asn"] for location in locations] == [9808, 24445]
    attempts = []
    selected = []
    for _ in range(len(locations) + 1):
        location = _location_for_attempt("CM", "2001:db8::1", attempts)
        selected.append(location["asn"])
        attempts.append({"ip": "2001:db8::1", "isp": "CM", "status": "empty_result"})
    assert selected[:-1] == [location["asn"] for location in locations]
    assert selected[-1] == locations[0]["asn"]


def test_mobile_probe_rotation_is_per_ip_and_per_carrier():
    from src.china_probe import _location_for_attempt

    attempts = [
        {"ip": "2001:db8::1", "isp": "CM", "status": "empty_result"},
        {"ip": "2001:db8::1", "isp": "CM", "status": "completed"},
        {"ip": "2001:db8::2", "isp": "CM", "status": "completed"},
        {"ip": "2001:db8::1", "isp": "CU", "status": "completed"},
    ]
    assert _location_for_attempt("CM", "2001:db8::1", attempts)["asn"] == 9808
    assert _location_for_attempt("CM", "2001:db8::2", attempts)["asn"] == 24445


def test_hkg_ipv6_candidates_get_all_focus_probe_slots_before_region_rotation():
    from datetime import datetime, timezone
    from src.china_probe import select_probe_targets

    candidates = [
        {"ip": f"2606:4700:49::{index}", "source_colos": ["HKG"],
         "priority_focus_region": True}
        for index in range(1, 5)
    ] + [
        {"ip": "2606:4700:3036::1", "source_colos": ["NRT"],
         "priority_focus_region": True},
        {"ip": "2606:4700:3036::2", "source_colos": ["SIN"],
         "priority_focus_region": True},
        {"ip": "2606:4700:3036::3", "source_colos": ["TPE"],
         "priority_focus_region": True},
    ]
    selected = select_probe_targets(
        candidates, {}, datetime.min.replace(tzinfo=timezone.utc), 6,
        region_cursor=3,
    )
    assert len(selected) == 6
    assert sum("HKG" in (item.get("source_colos") or []) for item in selected) >= 4


def test_hkg_source_hint_is_demoted_only_after_two_distinct_non_hkg_mainland_probes():
    from src.china_probe import _hkg_hint_disproved_by_mainland_probes

    ip = "2606:4700:49::1"
    records = [
        {"ip": ip, "probe_key": "cm|probe-a", "colo": "LAX", "ok": True},
        # A repeat from the same probe is not independent evidence.
        {"ip": ip, "probe_key": "cm|probe-a", "colo": "SJC", "ok": True},
    ]
    assert not _hkg_hint_disproved_by_mainland_probes(ip, records)

    records.append({"ip": ip, "probe_key": "cu|probe-b", "colo": "LAX", "ok": True})
    assert _hkg_hint_disproved_by_mainland_probes(ip, records)

    # Any genuine mainland HKG observation keeps the HKG hint alive.
    records.append({"ip": ip, "probe_key": "cm|probe-c", "colo": "HKG", "ok": True})
    assert not _hkg_hint_disproved_by_mainland_probes(ip, records)



def test_hkg_positive_prefix_samples_lead_generic_hkg_candidates_in_expanded_lane():
    from datetime import datetime, timezone
    from src.china_probe import select_probe_targets

    local = [
        {"ip": f"2606:4700:10::{index}", "priority_local_benchmark": True}
        for index in range(1, 19)
    ]
    learned_hkg = [
        {"ip": f"2606:4700:57::{index}", "priority_focus_region": True,
         "priority_hkg_prefix_sample": True, "source_colos": ["HKG"], "score": 1}
        for index in range(1, 7)
    ]
    generic_hkg = [
        {"ip": f"2606:4700:90::{index}", "priority_focus_region": True,
         "source_colos": ["HKG"], "score": 100}
        for index in range(1, 7)
    ]
    broad = [
        {"ip": f"2606:4700:ff::{index}", "score": 10}
        for index in range(1, 9)
    ]
    selected = select_probe_targets(
        local + generic_hkg + learned_hkg + broad, {},
        datetime.min.replace(tzinfo=timezone.utc), 24
    )

    assert len(selected) == 24
    # Expanded mode reserves a larger HKG lane while retaining a local majority.
    assert sum(bool(item.get("priority_local_benchmark")) for item in selected) == 15
    assert sum(bool(item.get("priority_focus_region")) for item in selected) == 7
    assert sum(bool(item.get("priority_hkg_prefix_sample")) for item in selected) == 6



def test_hkg_partial_verification_is_prioritized_over_fresh_learned_prefixes():
    from datetime import datetime, timezone
    from src.china_probe import select_probe_targets

    partially_verified = [
        {
            "ip": f"2606:4700:49::{index}",
            "priority_focus_region": True,
            "source_colos": ["HKG"],
            "priority_continue_verification": True,
            "china_probe_success_progress": 1,
        }
        for index in range(1, 4)
    ]
    fresh_learned = [
        {
            "ip": f"2606:4700:57::{index}",
            "priority_focus_region": True,
            "priority_hkg_prefix_sample": True,
            "source_colos": ["HKG"],
            "china_probe_success_progress": 0,
        }
        for index in range(1, 7)
    ]
    broad = [{"ip": f"2606:4700:ff::{index}"} for index in range(1, 9)]

    selected = select_probe_targets(
        partially_verified + fresh_learned + broad, {},
        datetime.min.replace(tzinfo=timezone.utc), 24,
    )
    selected_hkg = [
        item for item in selected
        if item.get("priority_focus_region") and "HKG" in (item.get("source_colos") or [])
    ]

    # The expanded eight-slot HKG lane must first complete existing
    # candidates, then admit fresh learned-prefix samples.
    assert len(selected_hkg) == 8
    assert all(item in selected_hkg for item in partially_verified)
    assert sum(bool(item.get("priority_continue_verification")) for item in selected_hkg) == 3
    assert sum(bool(item.get("priority_hkg_prefix_sample")) for item in selected_hkg) == 5


def test_hkg_probe_selection_excludes_mainland_disproved_hints_and_keeps_learned_prefixes_first():
    from datetime import datetime, timezone
    from src.china_probe import select_probe_targets

    local = [
        {"ip": f"2606:4700:10::{index}", "priority_local_benchmark": True}
        for index in range(1, 19)
    ]
    learned_hkg = [
        {"ip": f"2606:4700:57::{index}", "priority_focus_region": True,
         "priority_hkg_prefix_sample": True, "source_colos": ["HKG"]}
        for index in range(1, 3)
    ]
    generic_hkg = [
        {"ip": f"2606:4700:90::{index}", "priority_focus_region": True,
         "source_colos": ["HKG"], "priority_history": True}
        for index in range(1, 3)
    ]
    disproved_hkg = [
        {"ip": f"2606:4700:49::{index}", "priority_focus_region": True,
         "source_colos": ["HKG"], "hkg_source_hint_disproved_by_mainland": True}
        for index in range(1, 3)
    ]
    broad = [
        {"ip": f"2606:4700:99::{index}"}
        for index in range(1, 3)
    ]
    selected = select_probe_targets(
        local + generic_hkg + disproved_hkg + learned_hkg + broad, {},
        datetime.min.replace(tzinfo=timezone.utc), 22,
    )
    selected_ips = {item["ip"] for item in selected}

    assert len(selected) == 22
    assert all(item["ip"] in selected_ips for item in learned_hkg)
    assert all(item["ip"] not in selected_ips for item in disproved_hkg)
    # Without a large HKG pool, the original 75% local target remains.
    assert sum(bool(item.get("priority_local_benchmark")) for item in selected) == 17


def test_large_hkg_candidate_pool_expands_hong_kong_probe_share_without_losing_local_prefix_coverage():
    from datetime import datetime, timezone
    from src.china_probe import select_probe_targets

    local = [
        {"ip": f"2606:4700:{index:x}::1", "priority_local_benchmark": True}
        for index in range(1, 31)
    ]
    hkg = [
        {"ip": f"2606:4700:57::{index}", "priority_focus_region": True,
         "priority_hkg_prefix_sample": True, "source_colos": ["HKG"]}
        for index in range(1, 11)
    ]
    broad = [
        {"ip": f"2606:4700:99::{index}"}
        for index in range(1, 11)
    ]

    selected = select_probe_targets(
        local + hkg + broad, {},
        datetime.min.replace(tzinfo=timezone.utc), 30,
    )
    selected_ips = {item["ip"] for item in selected}

    assert len(selected) == 30
    # With a full 30-measurement budget, local samples remain the majority,
    # the regional lane can use all eight HKG slots, and broad exploration remains.
    assert sum(bool(item.get("priority_local_benchmark")) for item in selected) == 18
    assert sum(bool(item.get("priority_focus_region")) for item in selected) == 8
    assert sum(not item.get("priority_local_benchmark") and not item.get("priority_focus_region")
               for item in selected) == 4
    selected_local_prefixes = {
        ":".join(item["ip"].split(":")[:3])
        for item in selected if item.get("priority_local_benchmark")
    }
    assert len(selected_local_prefixes) >= 13

def test_unicom_probe_asns_rotate_across_known_networks():
    from src.china_probe import ISP_LOCATIONS_BY_CARRIER, _location_for_attempt
    locations = ISP_LOCATIONS_BY_CARRIER["CU"]
    # Only ASNs with usable Globalping probe coverage belong in the rotation.
    # Unsupported AS17622/AS17623/AS9929 repeatedly returned HTTP 422 in Actions.
    assert [item["asn"] for item in locations] == [4837, 17621, 4808]
    attempts = []
    chosen = []
    for index in range(len(locations) + 1):
        chosen.append(_location_for_attempt("CU", "2001:db8::1", attempts)["asn"])
        attempts.append({"ip": "2001:db8::1", "isp": "CU"})
    assert chosen == [4837, 17621, 4808, 4837]


def test_probe_parser_prefers_stable_globalping_probe_id():
    from src.china_probe import _parse_probe_result
    raw = {
        "probe": {
            "id": "probe-123", "asn": 4837, "country": "CN",
            "region": "east", "city": "Shanghai", "latitude": 31.2,
            "longitude": 121.5,
        },
        "result": {
            "status": "finished", "statusCode": 200,
            "rawBody": "fl=abc\\ncolo=HKG\\n",
            "timings": {"tcp": 80, "total": 100},
        },
    }
    parsed = _parse_probe_result(raw)
    assert parsed["isp"] == "CU"
    assert parsed["probe_key"] == "id:probe-123|4837"
    assert parsed["probe_key_source"] == "globalping_probe_id"
    assert parsed["probe_city"] == "Shanghai"
    assert parsed["probe_latitude"] == 31.2


def test_probe_parser_marks_location_fingerprint_as_heuristic_not_unique_id():
    from src.china_probe import _parse_probe_result

    raw = {
        "probe": {
            "asn": 9808, "country": "CN", "region": "east",
            "city": "Shanghai", "latitude": 31.2, "longitude": 121.5,
        },
        "result": {
            "status": "finished", "statusCode": 200,
            "rawBody": "fl=abc\\ncolo=HKG\\n",
            "timings": {"tcp": 80, "total": 100},
        },
    }
    parsed = _parse_probe_result(raw)
    assert parsed["probe_key_source"] == "globalping_location_fingerprint"
    assert parsed["probe_key"].endswith("|9808")
    assert parsed["probe_city"] == "Shanghai"


def test_unicom_probe_asns_rotate_across_different_candidates():
    from src.china_probe import ISP_LOCATIONS_BY_CARRIER, _location_for_attempt
    attempts = []
    chosen = []
    for index in range(len(ISP_LOCATIONS_BY_CARRIER["CU"]) + 1):
        ip = f"2001:db8::{index + 1}"
        chosen.append(_location_for_attempt("CU", ip, attempts)["asn"])
        attempts.append({"ip": ip, "isp": "CU"})
    assert chosen == [4837, 17621, 4808, 4837]



def test_hkg_unicom_uses_validated_nationwide_asn_rotation_without_city_pin():
    from src.china_probe import ISP_LOCATIONS_BY_CARRIER, _location_for_attempt

    locations = ISP_LOCATIONS_BY_CARRIER["CU"]
    attempts = []
    chosen = []
    for index in range(len(locations)):
        selected = _location_for_attempt(
            "CU", f"2606:4700::{index + 1}", attempts, target_colo="HKG"
        )
        chosen.append(selected)
        assert "city" not in selected
        attempts.append({
            "ip": f"2606:4700::{index + 1}", "isp": "CU",
            "target_colo": "HKG",
            "requested_location": f"CN/any-city/AS{selected['asn']}",
        })

    assert [item["asn"] for item in chosen] == [4837, 17621, 4808]
    # HKG is the edge being tested; it must not pin the Globalping probe city.
    next_location = _location_for_attempt(
        "CU", "2606:4700::99", attempts, target_colo="HKG"
    )
    assert next_location["asn"] == 4837
    assert "city" not in next_location


def test_non_hkg_unicom_attempt_keeps_existing_nationwide_rotation():
    from src.china_probe import ISP_LOCATIONS_BY_CARRIER, _location_for_attempt

    attempts = [{"isp": "CU"}, {"isp": "CU"}]
    selected = _location_for_attempt("CU", "2606:4700::2", attempts)
    assert selected == ISP_LOCATIONS_BY_CARRIER["CU"][2]


def test_hkg_verification_remains_incomplete_until_both_carriers_prove_hkg():
    from src.china_probe import _hkg_verification_incomplete

    # CM has completed, but CU has not: the candidate must remain in the
    # continuation queue so CU can receive its own HKG measurements.
    assert _hkg_verification_incomplete(
        {"HKG"}, {"CM": 2, "CU": 0}, False
    ) is True
    assert _hkg_verification_incomplete(
        {"HKG"}, {"CM": 2, "CU": 1}, False
    ) is True
    assert _hkg_verification_incomplete(
        {"HKG"}, {"CM": 2, "CU": 2}, False
    ) is False
    assert _hkg_verification_incomplete(
        {"HKG"}, {"CM": 2, "CU": 0}, True
    ) is False
    assert _hkg_verification_incomplete(
        {"SJC"}, {"CM": 0, "CU": 0}, False
    ) is False


def test_hkg_continuation_ranks_candidates_by_both_carriers_progress():
    from datetime import datetime, timezone
    from src.china_probe import _probe_target_sort_key

    now = datetime(2026, 12, 28, tzinfo=timezone.utc)
    oldest = datetime.min.replace(tzinfo=timezone.utc)
    last_tested = {}
    cu_incomplete = {
        "ip": "2606:4700::1",
        "priority_continue_verification": True,
        "priority_focus_region": True,
        "priority_hkg_prefix_sample": True,
        "china_probe_success_progress": 2,
        "china_probe_hkg_success_progress": 2,
    }
    cm_incomplete = {
        "ip": "2606:4700::2",
        "priority_continue_verification": True,
        "priority_focus_region": True,
        "priority_hkg_prefix_sample": True,
        "china_probe_success_progress": 2,
        "china_probe_hkg_success_progress": 3,
    }
    # The candidate with three of four carrier-specific HKG proofs should be
    # selected before one with only two, even though both have CM qualified.
    assert _probe_target_sort_key(
        cm_incomplete, last_tested, oldest
    ) < _probe_target_sort_key(cu_incomplete, last_tested, oldest)
    # A real zero HKG count must not fall back to generic CM progress.
    no_hkg_proof = {
        **cu_incomplete,
        "ip": "2606:4700::3",
        "china_probe_hkg_success_progress": 0,
    }
    assert _probe_target_sort_key(
        no_hkg_proof, last_tested, oldest
    ) > _probe_target_sort_key(cu_incomplete, last_tested, oldest)



def test_hkg_verification_stops_after_repeated_non_hkg_carrier_observations():
    from src.china_probe import _hkg_verification_incomplete, HKG_NONMATCH_PROBE_LIMIT

    assert _hkg_verification_incomplete(
        {"HKG"}, {"CM": 2, "CU": 0}, False,
        {"CM": 0, "CU": HKG_NONMATCH_PROBE_LIMIT},
    ) is False
    assert _hkg_verification_incomplete(
        {"HKG"}, {"CM": 2, "CU": 0}, False,
        {"CM": 0, "CU": HKG_NONMATCH_PROBE_LIMIT - 1},
    ) is True
    # Once the non-HKG limit is reached, further HKG-only retries stop
    # even if the carrier had one earlier HKG observation; that observation
    # remains in history but does not justify unbounded retries.
    assert _hkg_verification_incomplete(
        {"HKG"}, {"CM": 2, "CU": 1}, False,
        {"CM": 0, "CU": HKG_NONMATCH_PROBE_LIMIT},
    ) is False
    # Below the limit, an incomplete HKG qualification still continues.
    assert _hkg_verification_incomplete(
        {"HKG"}, {"CM": 2, "CU": 1}, False,
        {"CM": 0, "CU": HKG_NONMATCH_PROBE_LIMIT - 1},
    ) is True
