"""Discover Cloudflare address space from observed BGP origin routes.

This module consumes routing announcements, not curated/optimized IP lists.
Individual candidate IPs are generated locally by the scanner.
"""
from __future__ import annotations

import ipaddress
import json
import time
from collections import defaultdict
from urllib.request import Request, urlopen

ASN = 13335
ROUTEVIEWS = "https://api.routeviews.org/asn/13335?af={family}"
RIPESTAT = "https://stat.ripe.net/data/announced-prefixes/data.json?resource=AS13335"
USER_AGENT = "CF-IP-BGP-Discovery/1.0"


def fetch_json(url: str, timeout: int = 25):
    request = Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    with urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def _normalize_prefix(value):
    try:
        network = ipaddress.ip_network(str(value).strip(), strict=False)
    except ValueError:
        return None
    if not network.network_address.is_global:
        return None
    if network.version == 4 and not 8 <= network.prefixlen <= 32:
        return None
    if network.version == 6 and not 19 <= network.prefixlen <= 128:
        return None
    return network


def _routeviews_prefixes(payload):
    if not isinstance(payload, list):
        return []
    return [network for item in payload if (network := _normalize_prefix(item))]


def _ripestat_prefixes(payload):
    if not isinstance(payload, dict):
        return []
    data = payload.get("data") or {}
    rows = data.get("prefixes") or []
    result = []
    for row in rows:
        if isinstance(row, dict):
            network = _normalize_prefix(row.get("prefix"))
            if network:
                result.append(network)
    return result


def discover_prefixes(fetcher=None):
    """Return {4: [IPv4Network], 6: [IPv6Network]} and provenance metadata.

    RouteViews and RIPE RIS are independent BGP observation systems. The union
    is used so a temporary blind spot in one collector does not erase routes
    seen by the other. No third-party per-IP candidate catalog is consumed.
    """
    get_json = fetcher or fetch_json
    by_source = defaultdict(set)
    errors = {}

    for family in (4, 6):
        source = f"routeviews_v{family}"
        try:
            payload = get_json(ROUTEVIEWS.format(family=family))
            by_source[source].update(_routeviews_prefixes(payload))
        except Exception as exc:
            errors[source] = f"{type(exc).__name__}: {exc}"
        if family == 4:
            time.sleep(1.1)  # Guest RouteViews API is limited to one request/second.

    try:
        payload = get_json(RIPESTAT)
        by_source["ripe_ris"].update(_ripestat_prefixes(payload))
    except Exception as exc:
        errors["ripe_ris"] = f"{type(exc).__name__}: {exc}"

    all_networks = set().union(*by_source.values()) if by_source else set()
    if not all_networks:
        raise RuntimeError(f"No globally routed AS{ASN} prefixes discovered; refusing to fall back to curated IP lists. Errors: {errors}")

    ranges = {
        4: sorted((n for n in all_networks if n.version == 4), key=lambda n: (int(n.network_address), n.prefixlen)),
        6: sorted((n for n in all_networks if n.version == 6), key=lambda n: (int(n.network_address), n.prefixlen)),
    }
    metadata = {
        "method": "BGP-origin-prefix-discovery",
        "origin_asn": ASN,
        "sources": {
            name: {
                "prefixes": len(prefixes),
                "ipv4": sum(n.version == 4 for n in prefixes),
                "ipv6": sum(n.version == 6 for n in prefixes),
            }
            for name, prefixes in sorted(by_source.items())
        },
        "union": {"prefixes": len(all_networks), "ipv4": len(ranges[4]), "ipv6": len(ranges[6])},
        "source_errors": errors,
        "candidate_ip_generation": "local deterministic random sampling inside globally routed AS13335 prefixes",
    }
    return ranges, metadata
