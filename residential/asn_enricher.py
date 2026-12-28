from __future__ import annotations

import argparse
import ipaddress
import json
import sys
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

DNS_JSON_URL = "https://dns.google/resolve"
SOURCE = "Team Cymru IP-to-ASN mapping via Google Public DNS HTTPS"
HOSTING_TERMS = ("HOSTING", "DATACENTER", "DATA CENTER", "CLOUD", "VPS", "SERVER", "AMAZON", "AWS", "GOOGLE CLOUD", "MICROSOFT", "AZURE", "DIGITALOCEAN", "OVH", "HETZNER", "VULTR", "LINODE", "ORACLE CLOUD", "ALIBABA CLOUD", "TENCENT CLOUD", "HUAWEI CLOUD")
MOBILE_TERMS = ("MOBILE", "WIRELESS", "CELLULAR", "LTE", "5G", "4G")
ACCESS_TERMS = ("BROADBAND", "CABLE", "FIBER", "FIBRE", "DSL", "RESIDENTIAL")


def _dns_txt(name: str, timeout: int = 12) -> str | None:
    query = urllib.parse.urlencode({"name": name, "type": "TXT"})
    request = urllib.request.Request(f"{DNS_JSON_URL}?{query}", headers={"Accept": "application/dns-json", "User-Agent": "cf-IP-network-metadata/0.1"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        payload = json.loads(response.read().decode("utf-8"))
    if payload.get("Status") != 0:
        return None
    for answer in payload.get("Answer", []):
        if answer.get("type") == 16:
            return str(answer.get("data", "")).strip().strip('"')
    return None


def _origin_query_name(ip: str) -> str:
    address = ipaddress.ip_address(ip)
    if address.version == 4:
        return ".".join(reversed(str(address).split("."))) + ".origin.asn.cymru.com"
    nibbles = address.exploded.replace(":", "")
    return ".".join(reversed(nibbles)) + ".origin6.asn.cymru.com"


def classify_network_hint(asn_name: str | None) -> tuple[str, str]:
    name = (asn_name or "").upper()
    if not name:
        return "unknown", "ASN description unavailable"
    if any(term in name for term in HOSTING_TERMS):
        return "hosting_or_cloud_hint", "ASN name contains a hosting/cloud keyword"
    if any(term in name for term in MOBILE_TERMS):
        return "mobile_or_wireless_hint", "ASN name contains a mobile/wireless keyword"
    if any(term in name for term in ACCESS_TERMS):
        return "fixed_access_isp_hint", "ASN name contains a fixed-access keyword"
    return "unknown", "ASN name alone does not support a reliable network-type hint"


def enrich_candidate(candidate: dict[str, Any]) -> dict[str, Any]:
    item = dict(candidate)
    try:
        origin = _dns_txt(_origin_query_name(item["ip"]))
        if not origin:
            raise ValueError("No Team Cymru origin TXT answer")
        fields = [part.strip() for part in origin.split("|")]
        if len(fields) < 4 or not fields[0].isdigit():
            raise ValueError(f"Unexpected Team Cymru response: {origin}")
        asn = int(fields[0])
        item["asn"] = asn
        item["bgp_prefix"] = fields[1] or None
        item["bgp_country_code"] = fields[2] or None
        item["asn_registry"] = fields[3] or None
        item["asn_allocated"] = fields[4] if len(fields) > 4 and fields[4] else None
        item["asn_name"] = _dns_txt(f"AS{asn}.asn.cymru.com")
        hint, evidence = classify_network_hint(item["asn_name"])
        item["network_type_hint"] = hint
        item["network_type_evidence"] = evidence
        item["asn_lookup_status"] = "ok"
        item["asn_lookup_source"] = SOURCE
        item["validation_status"] = "asn_classified"
    except Exception as exc:
        item["asn_lookup_status"] = "error"
        item["asn_lookup_error"] = str(exc)[:240]
        item["validation_status"] = "candidate_only"
        item["network_type_hint"] = "unknown"
        item["network_type_evidence"] = "ASN lookup failed; no network-type inference made"
    item["residential_status"] = "unverified"
    return item


def enrich_inventory(inventory: dict[str, Any], workers: int = 6) -> dict[str, Any]:
    result = dict(inventory)
    original = list(inventory.get("candidates", []))
    enriched: list[dict[str, Any] | None] = [None] * len(original)
    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        futures = {pool.submit(enrich_candidate, item): index for index, item in enumerate(original)}
        for future in as_completed(futures):
            enriched[futures[future]] = future.result()
    candidates = [item for item in enriched if item is not None]
    result["schema_version"] = max(2, int(result.get("schema_version", 1)))
    result["candidates"] = candidates
    result["candidate_count"] = len(candidates)
    result["asn_enrichment"] = {
        "source": SOURCE,
        "lookup_count": len(candidates),
        "success_count": sum(c.get("asn_lookup_status") == "ok" for c in candidates),
        "error_count": sum(c.get("asn_lookup_status") != "ok" for c in candidates),
        "warning": "ASN and network-type hints do not verify residential broadband status.",
    }
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Add conservative Team Cymru ASN metadata to VPN Gate candidates.")
    parser.add_argument("--input", type=Path, default=Path("residential/data/vpngate-candidates.json"))
    parser.add_argument("--output", type=Path, default=Path("residential/data/vpngate-candidates.json"))
    parser.add_argument("--workers", type=int, default=6)
    args = parser.parse_args(argv)
    inventory = json.loads(args.input.read_text(encoding="utf-8"))
    enriched = enrich_inventory(inventory, workers=args.workers)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(enriched, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    meta = enriched["asn_enrichment"]
    print(f"ASN enrichment: {meta['success_count']}/{meta['lookup_count']} succeeded; {meta['error_count']} failed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
