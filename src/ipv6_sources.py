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
MAX_IPV6_CANDIDATES = 500
CMLIU_MOBILE_IPV6_URL = "https://addressesapi.090227.xyz/cmcc-ipv6"
CLOUDFLARE_IPV6_RANGES_URL = "https://www.cloudflare.com/ips-v6"
USER_AGENT = "Cloudflare-IP-Auto/3.9"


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

    for item in previous_qualified_items or []:
        if not isinstance(item, dict):
            continue
        if not item.get("china_mobile_unicom_qualified", item.get("china_qualified")):
            continue
        ip = _valid_global_v6(str(item.get("ip") or ""))
        if ip:
            candidates.append({"ip": ip, "source": "previously_qualified",
                               "source_carrier": ""})

    prefixes_text = _fetch_text(CLOUDFLARE_IPV6_RANGES_URL)
    networks = [ipaddress.ip_network(line.strip()) for line in prefixes_text.splitlines()
                if line.strip() and ":" in line]
    if not networks:
        raise ValueError("Cloudflare official IPv6 prefix list was empty")

    # The user's measured /64 neighborhoods are a primary IPv6 discovery pool,
    # not trusted results. Only sample neighborhoods covered by official CF
    # prefixes, then subject every address to the normal China carrier gates.
    local_budget = min(MAX_IPV6_CANDIDATES, int(MAX_IPV6_CANDIDATES * 0.65))
    local_samples = sample_benchmark_prefixes(networks, local_budget, seed=20261217)
    for ip in local_samples:
        candidates.append({"ip": ip, "source": "local-benchmark-prefix-sample",
                           "source_carrier": ""})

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
        if source not in row["source"]:
            row["source"].append(source)
        if carrier and carrier not in row["source_carriers"]:
            row["source_carriers"].append(carrier)
        if colo and colo not in row["source_colos"]:
            row["source_colos"].append(colo)
        source_counts[source] = source_counts.get(source, 0) + 1

    result = list(merged.values())
    result.sort(key=lambda row: (
        0 if "local-benchmark-prefix-sample" in row["source"] else
        1 if "previously_qualified" in row["source"] else 2,
        row["ip"],
    ))
    result = result[:MAX_IPV6_CANDIDATES]
    metadata = {
        "sources": ["local-benchmark-prefix-sample", "HostMonit", "WeTest", "CFnew", "4ce", "Termux", "BestCFip", "IPDB", "CMLiu", "previously_qualified"],
        "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source_counts": source_counts, "source_errors": errors,
        "official_prefix_validation": CLOUDFLARE_IPV6_RANGES_URL,
        "candidate_count": len(result), "candidate_limit": MAX_IPV6_CANDIDATES,
        "local_benchmark_prefixes_configured": len(BENCHMARK_PREFIXES[6]),
        "local_benchmark_samples_generated": len(local_samples),
        "local_benchmark_candidates_retained": sum(1 for row in result if "local-benchmark-prefix-sample" in row["source"]),
        "local_benchmark_sampling_ratio": 0.65,
        "quality_status": "source_candidate_unverified",
        "note": "All source IPs are unverified candidates. Only fresh/recent China Unicom + Mobile Globalping evidence meeting the existing two-probe and 300ms rules can enter the dual-carrier subscription.",
    }
    return result, metadata

