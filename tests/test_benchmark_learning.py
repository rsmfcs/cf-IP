import ipaddress

from src.benchmark_learning import (
    BENCHMARK_PREFIXES,
    benchmark_prefix_metadata,
    sample_benchmark_prefixes,
)
from src.multiregion import select_regional_candidates


def test_benchmark_sampling_is_limited_to_announced_bgp_prefixes():
    announced = [ipaddress.ip_network("104.16.0.0/13")]
    samples = sample_benchmark_prefixes(announced, 40, seed=7)
    assert samples
    assert len(samples) <= 40
    assert all(any(ipaddress.ip_address(ip) in route for route in announced)
               for ip in samples)
    assert all(any(ipaddress.ip_address(ip) in hint
                   for hint in BENCHMARK_PREFIXES[4]) for ip in samples)


def test_ipv6_benchmark_samples_use_ipv6_only_and_are_deterministic():
    announced = [ipaddress.ip_network("2606:4700::/32")]
    a = sample_benchmark_prefixes(announced, 25, seed=99)
    b = sample_benchmark_prefixes(announced, 25, seed=99)
    assert a == b
    assert len(a) == 25
    assert all(ipaddress.ip_address(ip).version == 6 for ip in a)


def test_uncovered_benchmark_prefixes_are_not_sampled():
    announced = [ipaddress.ip_network("198.51.100.0/24")]
    assert sample_benchmark_prefixes(announced, 20, seed=1) == []
    meta = benchmark_prefix_metadata(announced)
    assert meta["benchmark_prefixes_covered_by_live_bgp"] == 0



def test_regional_exploration_prefers_broad_bgp_when_hints_are_not_locally_verified():
    candidates = [
        {"ip": "198.41.1.1", "version": 4, "sources": ["bgp-as13335"]},
        {"ip": "198.41.1.2", "version": 4,
         "sources": ["local-benchmark-prefix-sample"]},
        {"ip": "2606:4700::1", "version": 6, "sources": ["bgp-as13335"]},
        {"ip": "2606:4700::2", "version": 6,
         "sources": ["local-benchmark-prefix-sample"]},
        {"ip": "2606:4700::3", "version": 6, "sources": ["bgp-as13335"]},
    ]
    selected = select_regional_candidates(
        candidates, local_alive=[], limit=3, tried_state={}, now=1_800_000_000
    )
    selected_ips = {row["ip"] for row in selected}
    # With no locally verified candidates, the exploration share must sample
    # broad BGP neighborhoods instead of unverified benchmark hints.
    assert "198.41.1.1" in selected_ips
    assert "2606:4700::1" in selected_ips
    assert "2606:4700::3" in selected_ips
    assert "198.41.1.2" not in selected_ips
    assert "2606:4700::2" not in selected_ips



def test_small_regional_budget_keeps_both_families_when_available():
    candidates = [
        {"ip": "198.41.1.1", "version": 4, "sources": ["bgp-as13335"]},
        {"ip": "2606:4700::1", "version": 6, "sources": ["bgp-as13335"]},
        {"ip": "2606:4700::2", "version": 6, "sources": ["bgp-as13335"]},
        {"ip": "198.41.1.2", "version": 4, "sources": ["bgp-as13335"]},
    ]
    for budget in (2, 3, 4):
        selected = select_regional_candidates(
            candidates, local_alive=[], limit=budget, tried_state={}, now=1_800_000_000
        )
        families = {row["version"] for row in selected}
        assert families == {4, 6}
        assert len(selected) == budget


def test_single_candidate_budget_uses_available_ipv6_priority():
    candidates = [
        {"ip": "198.41.1.1", "version": 4, "sources": ["bgp-as13335"]},
        {"ip": "2606:4700::1", "version": 6, "sources": ["bgp-as13335"]},
    ]
    selected = select_regional_candidates(
        candidates, local_alive=[], limit=1, tried_state={}, now=1_800_000_000
    )
    assert len(selected) == 1
    assert selected[0]["version"] == 6


def test_locally_verified_benchmark_hints_remain_preferred():
    candidates = [
        {"ip": "198.41.1.1", "version": 4, "sources": ["bgp-as13335"]},
        {"ip": "198.41.1.2", "version": 4,
         "sources": ["local-benchmark-prefix-sample"]},
        {"ip": "198.41.1.3", "version": 4, "sources": ["bgp-as13335"]},
    ]
    local_alive = [
        {"ip": "198.41.1.2", "version": 4, "latency_ms": 18, "ok": True},
    ]
    selected = select_regional_candidates(
        candidates, local_alive=local_alive, limit=2, tried_state={}, now=1_800_000_000
    )
    selected_ips = {row["ip"] for row in selected}
    assert "198.41.1.2" in selected_ips
    assert len(selected_ips) == 2
