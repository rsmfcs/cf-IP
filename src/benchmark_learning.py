"""Prefix-learning hints derived from the user's own local benchmark results.

These are sampling hints, not trusted IPs or region claims. Every generated
address must still belong to a currently observed AS13335 BGP route and pass
the normal independent probes.
"""
from __future__ import annotations

import ipaddress
import random

# Host observations are generalized to /24 (IPv4) and /48 (IPv6) sampling
# neighborhoods. They are intentionally small, conservative hints, not
# assertions that every address in a neighborhood is good.
BENCHMARK_PREFIXES = {
    4: tuple(ipaddress.ip_network(x) for x in (
        "172.64.145.0/24", "104.17.61.0/24", "104.17.110.0/24",
        "104.18.39.0/24", "104.19.34.0/24", "104.21.68.0/24",
        "172.67.148.0/24", "104.19.134.0/24", "104.16.116.0/24",
        "104.27.41.0/24", "104.25.84.0/24", "104.29.126.0/24",
        "162.159.156.0/24", "162.159.150.0/24", "172.67.216.0/24",
    )),
    6: tuple(ipaddress.ip_network(x) for x in (
        "2606:4700:0057:a39b::/64", "2606:4700:9767:b89c::/64",
        "2606:4700:90da:095e::/64", "2606:4700:9641:5bca::/64",
        "2606:4700:90d6:786f::/64", "2606:4700:9b0b:fe51::/64",
        "2606:4700:8ca4:757c::/64", "2606:4700:83b2:1eb6::/64",
        "2606:4700:9b0d:48e8::/64", "2606:4700:8d7b:214d::/64",
        "2606:4700:310c:9706::/64", "2a06:98c1:310c:234a::/64",
        "2803:f800:51:542e::/64",
    )),
}


def sample_benchmark_prefixes(announced, count: int, seed: int = 0):
    """Sample locally from benchmark neighborhoods covered by live BGP routes."""
    if count <= 0:
        return []
    announced = list(announced or [])
    eligible = []
    for hint in BENCHMARK_PREFIXES.get(announced[0].version if announced else 0, ()):
        if any(hint.subnet_of(route) for route in announced):
            eligible.append(hint)
    if not eligible:
        return []
    rng = random.Random(seed)
    rng.shuffle(eligible)
    result = set()
    # Guarantee broad neighborhood coverage before taking extra samples.
    for network in eligible[:count]:
        result.add(str(network.network_address + rng.randrange(1, network.num_addresses - 1)))
    tries = 0
    while len(result) < min(count, max(count, len(eligible))) and tries < count * 30:
        tries += 1
        network = rng.choice(eligible)
        result.add(str(network.network_address + rng.randrange(1, network.num_addresses - 1)))
    return sorted(result, key=lambda value: int(ipaddress.ip_address(value)))


def benchmark_prefix_metadata(announced):
    announced = list(announced or [])
    version = announced[0].version if announced else 0
    eligible = [hint for hint in BENCHMARK_PREFIXES.get(version, ())
                if any(hint.subnet_of(route) for route in announced)]
    return {
        "benchmark_prefixes_configured": len(BENCHMARK_PREFIXES.get(version, ())),
        "benchmark_prefixes_covered_by_live_bgp": len(eligible),
        "sampling_granularity": "/24" if version == 4 else ("/64" if version == 6 else None),
        "evidence": "user-local-speedtest-sample",
    }
