"""Aggregate China-oriented Cloudflare IPv6 candidate sources.

External lists are candidate discovery only. Every address must still pass
our own Globalping HTTPS checks from China Telecom, Unicom and Mobile probes.
"""
from __future__ import annotations

import ipaddress
import json
import re
from html.parser import HTMLParser
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from src.benchmark_learning import BENCHMARK_PREFIXES, sample_benchmark_prefixes
from urllib.request import Request, urlopen

WETEST_IPV6_URL = "https://www.wetest.vip/page/cloudflare/address_v6.html"
CFNEW_PREFERRED_CATALOG_URL = "https://raw.githubusercontent.com/byJoey/cfnew-panel/preferred-data/preferred-catalog.json"
FOURCE_URLS = ("https://api.4ce.cn/api/bestCFIP", "http://api.4ce.cn/api/bestCFIP")
TERMUX_URLS = (
    "https://cdn.jsdelivr.net/gh/LeilaoMi/cf-termux-pick@main/best-ips.txt",
    "https://raw.githubusercontent.com/LeilaoMi/cf-termux-pick/main/best-ips.txt",
)
BESTCFIP_URLS = (
    "https://cdn.jsdelivr.net/gh/joname1/BestCFip@main/ipv6.txt",
    "https://raw.githubusercontent.com/joname1/BestCFip/main/ipv6.txt",
)
IPDB_IPV6_URLS = (
    "https://cdn.jsdelivr.net/gh/ymyuuu/IPDB@main/BestCF/bestcfv6.txt",
    "https://raw.githubusercontent.com/ymyuuu/IPDB/main/BestCF/bestcfv6.txt",
)
# Keep the 400 locally benchmarked IPv6 candidates intact, while expanding
# the shared pool so historical and independently observed HKG candidates
# are not truncated before the rotating mainland carrier-verification stage.
MAX_IPV6_CANDIDATES = 650
LOCAL_BENCHMARK_CANDIDATE_BUDGET = 400
CMLIU_MOBILE_IPV6_URL = "https://addressesapi.090227.xyz/cmcc-ipv6"
CLOUDFLARE_IPV6_RANGES_URL = "https://www.cloudflare.com/ips-v6"
USER_AGENT = "Cloudflare-IP-Auto/3.9"
MULTIREGION_OUTPUT_DIR = Path(__file__).resolve().parents[1] / "output" / "multiregion"
MULTIREGION_MAX_AGE_HOURS = 36


def _fetch_text(url: str, timeout: float = 20.0) -> str:
    request = Request(url, headers={"User-Agent": USER_AGENT})
    with urlopen(request, timeout=timeout) as response:
        return response.read().decode("utf-8", errors="replace")


class _TableRows(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.rows: list[list[str]] = []
        self._row: list[str] | None = None
        self._cell: list[str] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        if tag == "tr":
            self._row = []
        elif tag in ("td", "th") and self._row is not None:
            self._cell = []

    def handle_data(self, data: str) -> None:
        if self._cell is not None:
            self._cell.append(data)

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag in ("td", "th") and self._cell is not None and self._row is not None:
            self._row.append(" ".join("".join(self._cell).split()))
            self._cell = None
        elif tag == "tr" and self._row is not None:
            if self._row:
                self.rows.append(self._row)
            self._row = None
            self._cell = None


def _valid_global_v6(value: str) -> str | None:
    try:
        address = ipaddress.ip_address(value.strip().strip("[](),;"))
    except ValueError:
        return None
    if address.version != 6 or not address.is_global:
        return None
    return address.compressed


def parse_wetest_ipv6(html: str) -> list[dict[str, str]]:
    """Parse WeTest's carrier-labelled IPv6 table without trusting its ranking."""
    parser = _TableRows()
    parser.feed(html)
    carrier_names = {"移动": "CM", "联通": "CU", "电信": "CT"}
    items: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for row in parser.rows:
        if len(row) < 2:
            continue
        carrier = next((carrier_names[name] for name in carrier_names if name in row[0]), None)
        if not carrier:
            continue
        ip = next((_valid_global_v6(cell) for cell in row[1:] if _valid_global_v6(cell)), None)
        if not ip or (ip, carrier) in seen:
            continue
        seen.add((ip, carrier))
        items.append({"ip": ip, "source": "WeTest", "source_carrier": carrier})
    return items


def parse_plain_ipv6(text: str, *, source: str, carrier: str) -> list[dict[str, str]]:
    """Extract IPv6 literals and trustworthy-format colo hints from plain-text feeds.

    A trailing label such as '#JP-NRT' or '#HK-HKG' is retained only as a
    scheduling hint. It never represents domestic verification or region proof.
    """
    items: list[dict[str, str]] = []
    seen: set[str] = set()
    for line in text.splitlines():
        matches = re.findall(
            r"(?<![0-9A-Fa-f:])(?:[0-9A-Fa-f]{0,4}:){2,}[0-9A-Fa-f:]{2,}(?![0-9A-Fa-f:])",
            line,
        )
        if not matches:
            continue
        label = line.upper()
        colo_match = re.search(
            r"(?<![A-Z])(HKG|TPE|KHH|NRT|KIX|FUK|OKA|ICN|SIN)(?![A-Z])",
            label,
        )
        colo = colo_match.group(1) if colo_match else ""
        for candidate in matches:
            ip = _valid_global_v6(candidate)
            if not ip or ip in seen:
                continue
            seen.add(ip)
            item = {"ip": ip, "source": source, "source_carrier": carrier}
            if colo:
                item["source_colo"] = colo
            items.append(item)
    return items



def parse_cfnew_catalog_ipv6(payload: Any) -> list[dict[str, str]]:
    """Import CFnew's published IPv6 shortlist as unverified candidates only.

    Upstream catalog labels are scheduling hints, never domestic qualification.
    Source attribution: byJoey/cfnew-panel preferred-data/preferred-catalog.json.
    """
    rows = payload.get("defaultIpv6") if isinstance(payload, dict) else None
    carrier_names = {"移动": "CM", "联通": "CU", "电信": "CT"}
    items: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict):
            continue
        ip = _valid_global_v6(str(row.get("ip") or ""))
        if not ip:
            continue
        isp = str(row.get("isp") or "").strip()
        carrier = carrier_names.get(isp, isp if isp in ("CM", "CU", "CT") else "")
        key = (ip, carrier)
        if key in seen:
            continue
        seen.add(key)
        item = {"ip": ip, "source": "CFnew", "source_carrier": carrier}
        colo = str(row.get("colo") or "").strip().upper()
        if len(colo) == 3 and colo.isalpha():
            item["source_colo"] = colo
        items.append(item)
    return items


def _fetch_first(urls: tuple[str, ...], timeout: float = 15.0) -> str:
    errors = []
    for url in urls:
        try:
            return _fetch_text(url, timeout=timeout)
        except Exception as exc:
            errors.append(f"{url}: {type(exc).__name__}: {exc}")
    raise OSError("; ".join(errors) or "no source URLs configured")


def parse_4ce_ipv6(payload: Any) -> list[dict[str, str]]:
    """Parse 4ce best-CF-IP JSON, retaining only IPv6 addresses."""
    data = payload.get("data") if isinstance(payload, dict) else None
    rows = data.get("items") if isinstance(data, dict) else None
    items: list[dict[str, str]] = []
    seen: set[str] = set()
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict):
            continue
        ip = _valid_global_v6(str(row.get("ip") or ""))
        if not ip or ip in seen:
            continue
        seen.add(ip)
        line = str(row.get("line") or "").upper()
        carrier = line if line in ("CT", "CU", "CM") else ""
        items.append({"ip": ip, "source": "4ce", "source_carrier": carrier})
    return items


def parse_termux_ipv6(text: str) -> list[dict[str, str]]:
    """Parse cf-termux-pick rows; its two-letter prefix is country, not carrier."""
    pattern = re.compile(
        r"^\[([0-9a-fA-F:]+)\]:(\d+)#([A-Z]{2})-([A-Z]{3})-(\d+)ms-([\d.]+)MB(?:-old)?$",
        re.IGNORECASE,
    )
    items: list[dict[str, str]] = []
    seen: set[str] = set()
    for line in text.splitlines():
        match = pattern.match(line.strip())
        if not match:
            continue
        ip = _valid_global_v6(match.group(1))
        if not ip or ip in seen:
            continue
        seen.add(ip)
        items.append({
            "ip": ip, "source": "Termux", "source_carrier": "",
            "source_colo": match.group(4).upper(),
        })
    return items


def parse_bestcfip_ipv6(text: str) -> list[dict[str, str]]:
    """Parse BestCFip IPv6 endpoint lists, including bracketed subscription rows."""
    items: list[dict[str, str]] = []
    seen: set[str] = set()
    for line in text.splitlines():
        value = line.strip()
        if not value or value.startswith("#"):
            continue
        endpoint = value.split("#", 1)[0].strip()
        if endpoint.startswith("[") and "]" in endpoint:
            raw_ip = endpoint[1:endpoint.index("]")]
        else:
            raw_ip = endpoint
        ip = _valid_global_v6(raw_ip)
        if not ip or ip in seen:
            continue
        seen.add(ip)
        items.append({"ip": ip, "source": "BestCFip", "source_carrier": ""})
    return items


def load_multiregion_hk_ipv6_candidates(
    output_dir: Path | None = None,
    *,
    now: datetime | None = None,
    max_age_hours: int = MULTIREGION_MAX_AGE_HOURS,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Bridge independently observed HKG IPv6 edges into the China-verification pool.

    The regional engine has already confirmed HTTP 200 and colo=HKG from Hong
    Kong probes. That is discovery evidence only: the primary pipeline still
    applies its own official-prefix check and mainland CU+CM qualification.
    """
    directory = output_dir or MULTIREGION_OUTPUT_DIR
    metadata: dict[str, Any] = {
        "source": "independent-multiregion-hkg",
        "status": "unavailable",
        "candidate_count": 0,
        "max_age_hours": int(max_age_hours),
    }
    try:
        summary = json.loads((directory / "summary.json").read_text(encoding="utf-8"))
        details = json.loads((directory / "regional-details.json").read_text(encoding="utf-8"))
        generated_at = datetime.fromisoformat(str(summary.get("generated_at") or "").replace("Z", "+00:00"))
        if generated_at.tzinfo is None:
            generated_at = generated_at.replace(tzinfo=timezone.utc)
        current = now or datetime.now(timezone.utc)
        age_hours = (current - generated_at).total_seconds() / 3600
        metadata["generated_at"] = generated_at.isoformat(timespec="seconds")
        metadata["age_hours"] = round(age_hours, 2)
        if age_hours < -1 or age_hours > max_age_hours:
            metadata["status"] = "stale"
            return [], metadata
        rows = details.get("HK", []) if isinstance(details, dict) else []
        candidates: list[dict[str, Any]] = []
        seen: set[str] = set()
        for row in rows if isinstance(rows, list) else []:
            if not isinstance(row, dict):
                continue
            if int(row.get("version") or 0) != 6:
                continue
            if str(row.get("colo") or "").upper() != "HKG":
                continue
            if str(row.get("colo_region") or "").upper() != "HK":
                continue
            if int(row.get("status_code") or 0) != 200:
                continue
            ip = _valid_global_v6(str(row.get("ip") or ""))
            if not ip or ip in seen:
                continue
            seen.add(ip)
            regional_sources = row.get("sources") or []
            if isinstance(regional_sources, str):
                regional_sources = [regional_sources]
            candidates.append({
                "ip": ip,
                "source": "independent-multiregion-hkg",
                "source_carrier": "",
                "source_colo": "HKG",
                "regional_sources": [str(value) for value in regional_sources if value],
                "bgp_prefix": str(row.get("bgp_prefix") or ""),
                "regional_probe_count": int(row.get("probe_count") or 0),
                "regional_latency_ms": row.get("latency_ms"),
            })
        metadata.update({
            "status": "ok",
            "candidate_count": len(candidates),
            "evidence": "Globalping probe in Hong Kong received HTTP 200 and Cloudflare colo=HKG",
            "qualification": "discovery-only; primary mainland CU+CM probes remain mandatory",
        })
        return candidates, metadata
    except (OSError, ValueError, TypeError, AttributeError) as exc:
        metadata["error"] = f"{type(exc).__name__}: {exc}"
        return [], metadata


def collect_ipv6_candidates(
    hostmonit_items: list[dict[str, Any]],
    previous_qualified_items: list[dict[str, Any]] | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Merge independent IPv6 feeds and history; every candidate must match official CF CIDRs."""
    candidates: list[dict[str, Any]] = []
    errors: dict[str, str] = {}
    source_counts: dict[str, int] = {}

    for item in hostmonit_items:
        if str(item.get("node") or "").upper() == "NETCUP":
            continue
        ip = _valid_global_v6(str(item.get("ip") or ""))
        if ip:
            candidates.append({"ip": ip, "source": "HostMonit",
                               "source_carrier": str(item.get("source") or "")})

    source_fetchers = [
        ("WeTest", lambda: parse_wetest_ipv6(_fetch_text(WETEST_IPV6_URL))),
        ("CFnew", lambda: parse_cfnew_catalog_ipv6(json.loads(_fetch_text(CFNEW_PREFERRED_CATALOG_URL)))),
        ("4ce", lambda: parse_4ce_ipv6(json.loads(_fetch_first(FOURCE_URLS)))),
        ("Termux", lambda: parse_termux_ipv6(_fetch_first(TERMUX_URLS))),
        ("BestCFip", lambda: parse_bestcfip_ipv6(_fetch_first(BESTCFIP_URLS))),
        ("IPDB", lambda: parse_plain_ipv6(
            _fetch_first(IPDB_IPV6_URLS), source="IPDB", carrier=""
        )),
        ("CMLiu", lambda: parse_plain_ipv6(
            _fetch_text(CMLIU_MOBILE_IPV6_URL), source="CMLiu", carrier="CM"
        )),
    ]
    for source, fetcher in source_fetchers:
        try:
            candidates.extend(fetcher())
        except Exception as exc:
            errors[source] = f"{type(exc).__name__}: {exc}"

    regional_hk_items, regional_hk_metadata = load_multiregion_hk_ipv6_candidates()
    candidates.extend(regional_hk_items)

    for item in previous_qualified_items or []:
        if not isinstance(item, dict):
            continue
        ip = _valid_global_v6(str(item.get("ip") or ""))
        if not ip:
            continue
        sources = item.get("source") or []
        if isinstance(sources, str):
            sources = [sources]
        source_colos = item.get("source_colos") or []
        if isinstance(source_colos, str):
            source_colos = [source_colos]
        colo_counts = ((item.get("china_probe") or {}).get("colo_counts") or {})
        has_hkg_history = (
            "HKG" in {str(value).upper() for value in source_colos}
            or int(colo_counts.get("HKG", 0) or 0) >= 1
            or "independent-multiregion-hkg" in sources
            or "hkg-positive-prefix-sample" in sources
        )
        # Previously qualified means China Mobile passed, because CM is the
        # primary subscription carrier. CU-only and dual status stay separate.
        qualified = bool(item.get("china_cm_qualified", item.get("china_qualified")))
        if not qualified and not has_hkg_history:
            continue
        # Preserve provenance as scheduling metadata only. These records still
        # pass the complete fresh CU+CM verification gate before publication.
        candidates.append({
            "ip": ip,
            "source": "previously_qualified" if qualified else "previously_seen_hkg_candidate",
            "source_carrier": "CM" if qualified else "",
            "source_colos": source_colos,
            "regional_sources": [
                value for value in sources
                if value in {"independent-multiregion-hkg", "hkg-positive-prefix-sample"}
            ],
        })

    prefixes_text = _fetch_text(CLOUDFLARE_IPV6_RANGES_URL)
    networks = [ipaddress.ip_network(line.strip()) for line in prefixes_text.splitlines()
                if line.strip() and ":" in line]
    if not networks:
        raise ValueError("Cloudflare official IPv6 prefix list was empty")

    # The user's measured /64 neighborhoods are a primary IPv6 discovery pool,
    # not trusted results. Only sample neighborhoods covered by official CF
    # prefixes, then subject every address to the normal China carrier gates.
    local_budget = min(MAX_IPV6_CANDIDATES, LOCAL_BENCHMARK_CANDIDATE_BUDGET)
    local_samples = sample_benchmark_prefixes(networks, local_budget, seed=20261217)
    for ip in local_samples:
        candidates.append({"ip": ip, "source": "local-benchmark-prefix-sample",
                           "source_carrier": "CM"})

    merged: dict[str, dict[str, Any]] = {}
    for item in candidates:
        ip = _valid_global_v6(str(item.get("ip") or ""))
        if not ip:
            continue
        address = ipaddress.ip_address(ip)
        if not any(address in network for network in networks):
            continue
        row = merged.setdefault(ip, {
            "ip": ip, "version": 6, "port": 443, "source": [],
            "source_carriers": [], "source_colos": [],
            "country_code": "ZZ", "city": "", "region_zh": "未知地区",
            "quality_status": "source_candidate_unverified",
        })
        source = str(item.get("source") or "unknown")
        carrier = str(item.get("source_carrier") or "")
        colo = str(item.get("source_colo") or "")
        source_colos = item.get("source_colos") or []
        if isinstance(source_colos, str):
            source_colos = [source_colos]
        regional_sources = item.get("regional_sources") or []
        if isinstance(regional_sources, str):
            regional_sources = [regional_sources]
        if source not in row["source"]:
            row["source"].append(source)
        for regional_source in regional_sources:
            value = str(regional_source)
            if value and value not in row["source"]:
                row["source"].append(value)
        if carrier and carrier not in row["source_carriers"]:
            row["source_carriers"].append(carrier)
        for source_colo in [*source_colos, colo]:
            value = str(source_colo or "").strip().upper()
            if value and value not in row["source_colos"]:
                row["source_colos"].append(value)
        prefix = str(item.get("bgp_prefix") or "")
        if prefix:
            row["regional_bgp_prefixes"] = list(dict.fromkeys([
                *(row.get("regional_bgp_prefixes") or []), prefix
            ]))
        source_counts[source] = source_counts.get(source, 0) + 1

    result = list(merged.values())
    result.sort(key=lambda row: (
        0 if "local-benchmark-prefix-sample" in row["source"] else
        1 if "previously_qualified" in row["source"] else
        2 if "previously_seen_hkg_candidate" in row["source"] else
        3 if "independent-multiregion-hkg" in row["source"] else 4,
        row["ip"],
    ))
    result = result[:MAX_IPV6_CANDIDATES]
    metadata = {
        "sources": ["local-benchmark-prefix-sample", "independent-multiregion-hkg", "HostMonit", "WeTest", "CFnew", "4ce", "Termux", "BestCFip", "IPDB", "CMLiu", "previously_qualified"],
        "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source_counts": source_counts, "source_errors": errors,
        "hong_kong_multiregion": regional_hk_metadata,
        "hong_kong_hkg_candidates_retained": sum(1 for row in result if "independent-multiregion-hkg" in row["source"]),
        "official_prefix_validation": CLOUDFLARE_IPV6_RANGES_URL,
        "candidate_count": len(result), "candidate_limit": MAX_IPV6_CANDIDATES,
        "local_benchmark_source_carrier": "CM",
        "local_benchmark_prefixes_configured": len(BENCHMARK_PREFIXES[6]),
        "local_benchmark_samples_generated": len(local_samples),
        "local_benchmark_candidates_retained": sum(1 for row in result if "local-benchmark-prefix-sample" in row["source"]),
        "local_benchmark_candidate_budget": local_budget,
        "local_benchmark_sampling_ratio": round(local_budget / MAX_IPV6_CANDIDATES, 4),
        "candidate_pool_policy": "retain up to 400 China-Mobile local benchmark IPv6 candidates, with remaining capacity reserved for previously qualified and HKG-observed candidates",
        "quality_status": "source_candidate_unverified",
        "note": "Local benchmark prefixes are from China Mobile tests and receive CM-first priority. Every address remains an unverified candidate until China Mobile Globalping evidence meets the two-distinct-probe and 300ms rules; China Unicom is verified independently and is required only for the dual-carrier subscription.",
    }
    return result, metadata

