from __future__ import annotations

import csv
import html
import ipaddress
import json
import math
import os
import re
import socket
import ssl
import statistics
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from http.client import HTTPResponse
from pathlib import Path
from typing import Any
from urllib.request import Request, urlopen

import yaml

from src.benchmark_learning import BENCHMARK_PREFIXES, sample_benchmark_prefixes

ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = ROOT / "config" / "config.yaml"
OUTPUT = ROOT / "output"

# Cloudflare's public API is the primary authoritative source. The legacy
# plain-text endpoints remain as a fallback if the API is temporarily blocked.
CF_IPS_URLS = {
    4: (
        "https://api.cloudflare.com/client/v4/ips",
        "https://www.cloudflare.com/ips-v4",
    ),
    6: (
        "https://api.cloudflare.com/client/v4/ips",
        "https://www.cloudflare.com/ips-v6",
    ),
}
EGRESS_TEST_IPS = {
    4: ("1.1.1.1", 443),
}


COUNTRY_API_URL = "http://ip-api.com/batch?fields=status,countryCode,country,city,query"
HOSTMONIT_API_URL = "https://api.hostmonit.com/get_optimization_ip"
HOSTMONIT_API_KEY = "o1zrmHAF"
WETEST_IPV4_URL = "https://www.wetest.vip/page/cloudflare/address_v4.html"
CFNEW_PREFERRED_CATALOG_URL = "https://raw.githubusercontent.com/byJoey/cfnew-panel/preferred-data/preferred-catalog.json"


def country_flag(country_code: str | None) -> str:
    """Convert an ISO 3166-1 alpha-2 code to its flag emoji."""
    code = (country_code or "").strip().upper()
    if len(code) != 2 or not code.isalpha() or not code.isascii():
        return "🌐"
    return "".join(chr(0x1F1E6 + ord(char) - ord("A")) for char in code)



COUNTRY_NAMES_ZH = {
    "US": "美国", "CA": "加拿大", "MX": "墨西哥", "BR": "巴西", "AR": "阿根廷",
    "CL": "智利", "CO": "哥伦比亚", "PE": "秘鲁", "GB": "英国", "IE": "爱尔兰",
    "FR": "法国", "DE": "德国", "NL": "荷兰", "BE": "比利时", "LU": "卢森堡",
    "CH": "瑞士", "AT": "奥地利", "ES": "西班牙", "PT": "葡萄牙", "IT": "意大利",
    "SE": "瑞典", "NO": "挪威", "DK": "丹麦", "FI": "芬兰", "IS": "冰岛",
    "PL": "波兰", "CZ": "捷克", "SK": "斯洛伐克", "HU": "匈牙利", "RO": "罗马尼亚",
    "BG": "保加利亚", "GR": "希腊", "UA": "乌克兰", "RU": "俄罗斯", "TR": "土耳其",
    "IL": "以色列", "AE": "阿联酋", "SA": "沙特阿拉伯", "QA": "卡塔尔", "BH": "巴林",
    "IN": "印度", "PK": "巴基斯坦", "BD": "孟加拉国", "LK": "斯里兰卡", "NP": "尼泊尔",
    "CN": "中国", "HK": "中国香港", "MO": "中国澳门", "TW": "中国台湾", "JP": "日本",
    "KR": "韩国", "SG": "新加坡", "MY": "马来西亚", "TH": "泰国", "VN": "越南",
    "ID": "印度尼西亚", "PH": "菲律宾", "KH": "柬埔寨", "AU": "澳大利亚", "NZ": "新西兰",
    "ZA": "南非", "EG": "埃及", "NG": "尼日利亚", "KE": "肯尼亚", "MA": "摩洛哥",
    "GH": "加纳", "ET": "埃塞俄比亚", "KZ": "哈萨克斯坦", "UZ": "乌兹别克斯坦",
    "GE": "格鲁吉亚", "AM": "亚美尼亚", "AZ": "阿塞拜疆", "CY": "塞浦路斯",
    "HR": "克罗地亚", "SI": "斯洛文尼亚", "RS": "塞尔维亚", "LT": "立陶宛",
    "LV": "拉脱维亚", "EE": "爱沙尼亚", "MT": "马耳他", "AL": "阿尔巴尼亚",
    "MK": "北马其顿", "ME": "黑山", "BA": "波斯尼亚和黑塞哥维那",
}
CITY_NAMES_ZH = {
    "Los Angeles": "洛杉矶", "San Francisco": "旧金山", "San Jose": "圣何塞",
    "Seattle": "西雅图", "New York": "纽约", "Chicago": "芝加哥",
    "Dallas": "达拉斯", "Miami": "迈阿密", "Washington": "华盛顿",
    "Ashburn": "阿什本", "Atlanta": "亚特兰大", "Boston": "波士顿",
    "London": "伦敦", "Manchester": "曼彻斯特", "Frankfurt": "法兰克福",
    "Berlin": "柏林", "Paris": "巴黎", "Amsterdam": "阿姆斯特丹",
    "Tokyo": "东京", "Osaka": "大阪", "Singapore": "新加坡",
    "Hong Kong": "香港", "Taipei": "台北", "Seoul": "首尔",
    "Sydney": "悉尼", "Melbourne": "墨尔本", "Toronto": "多伦多",
    "Vancouver": "温哥华", "Montreal": "蒙特利尔", "Mumbai": "孟买",
    "Delhi": "新德里", "Bangalore": "班加罗尔", "Dubai": "迪拜",
    "Sao Paulo": "圣保罗", "Mexico City": "墨西哥城",
}


def region_label(item: dict[str, Any]) -> str:
    """Build a concise Chinese GeoIP label, with city when available."""
    code = str(item.get("country_code") or "").upper()
    country = COUNTRY_NAMES_ZH.get(code, "未知地区")
    city = str(item.get("city") or "").strip()
    city_zh = CITY_NAMES_ZH.get(city, "")
    return f"{country}-{city_zh}" if city_zh else country


def enrich_country_info(results: list[dict[str, Any]]) -> None:
    """Add approximate country codes in batches; never fail a scan on GeoIP errors."""
    if not results:
        return
    ip_to_country: dict[str, dict[str, str]] = {}
    addresses = list(dict.fromkeys(str(item["ip"]) for item in results))
    for offset in range(0, len(addresses), 100):
        batch = addresses[offset:offset + 100]
        try:
            body = json.dumps(batch).encode("utf-8")
            request = Request(
                COUNTRY_API_URL,
                data=body,
                headers={
                    "Content-Type": "application/json",
                    "User-Agent": "Cloudflare-IP-Auto/3.2",
                },
                method="POST",
            )
            with urlopen(request, timeout=20.0) as response:
                payload = json.loads(response.read().decode("utf-8"))
            if isinstance(payload, list):
                for entry in payload:
                    if entry.get("status") == "success":
                        ip_to_country[str(entry.get("query", ""))] = {
                            "country_code": str(entry.get("countryCode", "")).upper(),
                            "city": str(entry.get("city", "") or "").strip(),
                        }
        except Exception as exc:
            print(f"GeoIP lookup batch {offset // 100 + 1} failed: {type(exc).__name__}: {exc}")

    for item in results:
        geo = ip_to_country.get(str(item["ip"]), {})
        item["country_code"] = geo.get("country_code", "") or "ZZ"
        item["city"] = geo.get("city", "")
        item["region_zh"] = region_label(item)
        

def _spread_candidates(items: list[dict[str, Any]], count: int) -> list[dict[str, Any]]:
    """Choose a deterministic, address-space-wide sample instead of the first completed probes."""
    unique: dict[str, dict[str, Any]] = {}
    for item in items:
        ip = str(item.get("ip") or "")
        try:
            address = ipaddress.ip_address(ip)
        except ValueError:
            continue
        unique[ip] = item
    ordered = sorted(unique.values(), key=lambda item: int(ipaddress.ip_address(str(item["ip"]))))
    count = max(0, int(count))
    if count == 0:
        return []
    if len(ordered) <= count:
        return ordered
    if count == 1:
        return [ordered[len(ordered) // 2]]
    last = len(ordered) - 1
    indexes = sorted({(index * last) // (count - 1) for index in range(count)})
    return [ordered[index] for index in indexes]



def select_country_top_candidates(
    candidates: list[dict[str, Any]],
    per_country_limit: int = 50,
) -> list[dict[str, Any]]:
    """Keep strong candidates per GeoIP country without dropping protected IPv6 targets.

    GeoIP is only a coarse grouping hint. Previously qualified addresses,
    locally benchmarked IPv6 neighborhoods, and HKG/NRT/KIX/SIN source-colo
    hints are retained even when a country exceeds its ordinary top-N limit.
    All still require mainland carrier verification.
    """
    limit = max(0, int(per_country_limit))
    grouped: dict[str, list[dict[str, Any]]] = {}
    for item in candidates:
        code = str(item.get("country_code") or "ZZ").strip().upper() or "ZZ"
        grouped.setdefault(code, []).append(item)

    from .china_probe import FOCUS_COLO_CODES

    focus_codes = FOCUS_COLO_CODES

    def source_hints(item: dict[str, Any]) -> set[str]:
        values = item.get("source_colos") or []
        if isinstance(values, str):
            values = [values]
        if item.get("source_colo"):
            values = [*values, item["source_colo"]]
        return {
            str(value).strip().upper()[-3:]
            for value in values
            if len(str(value).strip()) >= 3
            and str(value).strip()[-3:].isalpha()
        }

    def is_protected(item: dict[str, Any]) -> bool:
        sources = item.get("source") or []
        if isinstance(sources, str):
            sources = [sources]
        return bool(
            item.get("priority_history")
            or "previously_qualified" in sources
            or item.get("priority_local_benchmark")
            or "local-benchmark-prefix-sample" in sources
            or source_hints(item) & focus_codes
        )

    def quality_key(item: dict[str, Any]) -> tuple[Any, ...]:
        score = item.get("score")
        success = item.get("success_rate")
        latency = item.get("latency_ms")
        jitter = item.get("jitter_ms")
        speed = item.get("speed_mbps")
        sources = item.get("source") or []
        if isinstance(sources, str):
            sources = [sources]
        return (
            0 if item.get("priority_history") or "previously_qualified" in sources else 1,
            0 if item.get("priority_local_benchmark") or "local-benchmark-prefix-sample" in sources else 1,
            0 if source_hints(item) & focus_codes else 1,
            -float(score) if score is not None else 0.0,
            -float(success) if success is not None else 0.0,
            float(latency) if latency is not None else float("inf"),
            float(jitter) if jitter is not None else float("inf"),
            -float(speed) if speed is not None else 0.0,
            str(item.get("ip") or ""),
        )

    selected: list[dict[str, Any]] = []
    for code in sorted(grouped):
        ordered = sorted(grouped[code], key=quality_key)
        protected = [item for item in ordered if is_protected(item)]
        ordinary = [item for item in ordered if not is_protected(item)]
        # Keep every historical/focus candidate in the discovery pool, then
        # add the normal per-country top-N sample for broader exploration.
        selected.extend(protected)
        selected.extend(ordinary[:limit])

    # Deduplicate addresses that may have been merged from several sources.
    unique: dict[str, dict[str, Any]] = {}
    for item in selected:
        ip = str(item.get("ip") or "")
        if ip:
            unique.setdefault(ip, item)
    return list(unique.values())


def select_region_candidates(
    candidates: list[dict[str, Any]],
    region_targets: dict[str, int],
    multiplier: int = 3,
    fallback_count: int = 60,
    priority_networks: list[str] | None = None,
    priority_per_network: int = 30,
    priority_ips: list[str] | None = None,
    exploration_count: int = 0,
) -> list[dict[str, Any]]:
    """Keep a geographically spread sample for target regions and non-target fallbacks."""
    selected: list[dict[str, Any]] = []
    preferred = {str(code).upper(): max(0, int(count)) for code, count in region_targets.items()}
    for code, target in preferred.items():
        region_items = [item for item in candidates if str(item.get("country_code") or "ZZ").upper() == code]
        selected.extend(_spread_candidates(region_items, target * max(1, int(multiplier))))
    fallback = [
        item for item in candidates
        if str(item.get("country_code") or "ZZ").upper() not in preferred
    ]
    selected.extend(_spread_candidates(fallback, max(0, int(fallback_count))))

    # Preserve a geographically distributed sample from every locally promising
    # IPv4 range even when GeoIP labels it outside the preferred regions.
    for raw_network in priority_networks or []:
        network = ipaddress.ip_network(raw_network, strict=False)
        matching = []
        for item in candidates:
            try:
                address = ipaddress.ip_address(str(item["ip"]))
            except ValueError:
                continue
            if address.version == network.version and address in network:
                matching.append(item)
        selected.extend(_spread_candidates(matching, max(0, int(priority_per_network))))

    # Exact locally-tested seeds are retained whenever they pass the initial
    # TCP/TLS/HTTP stages, independent of their GeoIP region.
    seed_set = {str(ip) for ip in (priority_ips or [])}
    selected.extend(item for item in candidates if str(item["ip"]) in seed_set)

    # GeoIP is not Cloudflare Anycast edge location. Keep a separate,
    # deterministic exploration slice across ALL countries to avoid excluding
    # HKG/NRT/KIX/SIN edges merely because an IP is labelled CA/US/etc.
    exploration = _spread_candidates(candidates, max(0, int(exploration_count)))
    exploration_ips = {str(item["ip"]) for item in exploration}
    selected.extend(exploration)
    selected_ips = {str(item["ip"]) for item in selected}
    output = []
    for item in candidates:
        if str(item["ip"]) in selected_ips:
            row = dict(item)
            if str(item["ip"]) in exploration_ips:
                row["region_exploration_sample"] = True
            output.append(row)
    return output


def parse_colo_code(body: str) -> str | None:
    """Extract the Cloudflare colo code from /cdn-cgi/trace output."""
    for line in body.splitlines():
        if line.startswith("colo="):
            code = line.split("=", 1)[1].strip().upper()
            if len(code) == 3 and code.isascii() and code.isalpha():
                return code
    return None


def fetch_colo_code(ip: str, port: int, timeout: float, user_agent: str) -> str | None:
    """Query Cloudflare trace through a pinned IP and return its observed colo."""
    sock = make_socket(ip, port, 4, timeout)
    tls_sock: ssl.SSLSocket | None = None
    response: HTTPResponse | None = None
    try:
        sock.connect((ip, port))
        context = ssl.create_default_context()
        tls_sock = context.wrap_socket(sock, server_hostname="www.cloudflare.com")
        tls_sock.settimeout(timeout)
        request = (
            "GET /cdn-cgi/trace HTTP/1.1\r\n"
            "Host: www.cloudflare.com\r\n"
            f"User-Agent: {user_agent}\r\n"
            "Accept: */*\r\n"
            "Connection: close\r\n\r\n"
        )
        tls_sock.sendall(request.encode("ascii"))
        response = HTTPResponse(tls_sock)
        response.begin()
        if not 200 <= response.status < 400:
            return None
        body = response.read(65536).decode("utf-8", errors="replace")
        return parse_colo_code(body)
    except (OSError, ssl.SSLError, TimeoutError):
        return None
    finally:
        if response is not None:
            try:
                response.close()
            except OSError:
                pass
        if tls_sock is not None:
            try:
                tls_sock.close()
            except OSError:
                pass
        else:
            try:
                sock.close()
            except OSError:
                pass


def enrich_colo_info(results: list[dict[str, Any]], config: dict[str, Any]) -> None:
    """Attach the observed Cloudflare colo code without failing the scan."""
    if not results:
        return
    scan = config["scan"]
    timeout = float(scan["timeout_seconds"])
    workers = int(scan["workers"])
    user_agent = str(scan.get("user_agent", "Cloudflare-IP-Auto/3.2"))
    with ThreadPoolExecutor(max_workers=workers) as executor:
        futures = {
            executor.submit(fetch_colo_code, str(item["ip"]), int(item.get("port", 443)), timeout, user_agent): item
            for item in results
        }
        for future in as_completed(futures):
            item = futures[future]
            try:
                item["colo"] = future.result() or ""
            except Exception as exc:
                item["colo"] = ""
                print(f"Cloudflare colo lookup failed for {item['ip']}: {type(exc).__name__}: {exc}")


def subscription_line(
    item: dict[str, Any], region_label_override: str | None = None
) -> str:
    # Prefer the edge actually observed by mainland carrier probes; GeoIP is
    # only a fallback and must never be presented as proof of an edge location.
    region = str(
        region_label_override
        or item.get("china_edge_region")
        or item.get("region_zh")
        or region_label(item)
    )
    address = str(item["ip"])
    endpoint = f"[{address}]" if ipaddress.ip_address(address).version == 6 else address
    return f"{endpoint}:{int(item.get('port', 443))}#{region}"


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def fetch_text(url: str, timeout: float = 20.0) -> str:
    request = Request(url, headers={"User-Agent": "Cloudflare-IP-Auto/3.1"})
    with urlopen(request, timeout=timeout) as response:
        return response.read().decode("utf-8")


def fetch_wetest_ipv4(
    networks: list[ipaddress._BaseNetwork],
    timeout: float = 20.0,
    max_candidates: int = 100,
) -> tuple[list[str], dict[str, Any]]:
    """Fetch WeTest IPv4 rows as untrusted seeds; accept only official Cloudflare IPs."""
    metadata: dict[str, Any] = {
        "source": "WeTest",
        "url": WETEST_IPV4_URL,
        "fetched_at": utc_now(),
        "rows_parsed": 0,
        "cloudflare_accepted": 0,
        "rejected_non_cloudflare": 0,
        "candidate_count": 0,
        "quality_status": "source_candidate_unverified",
    }
    raw = fetch_text(WETEST_IPV4_URL, timeout=timeout)
    rows = re.findall(r"<tr\b[^>]*>.*?</tr>", raw, flags=re.IGNORECASE | re.DOTALL)
    accepted: list[str] = []
    seen: set[str] = set()
    for row in rows:
        ip_match = re.search(
            r'<td\b[^>]*data-label="优选地址"[^>]*>(.*?)</td>',
            row, flags=re.IGNORECASE | re.DOTALL,
        )
        if not ip_match:
            continue
        value = html.unescape(re.sub(r"<[^>]+>", "", ip_match.group(1))).strip()
        try:
            address = ipaddress.ip_address(value)
        except ValueError:
            continue
        if address.version != 4 or not address.is_global:
            continue
        ip = str(address)
        metadata["rows_parsed"] += 1
        if not any(address in network for network in networks if network.version == 4):
            metadata["rejected_non_cloudflare"] += 1
            continue
        if ip not in seen:
            seen.add(ip)
            accepted.append(ip)
    accepted = accepted[:max(0, int(max_candidates))]
    metadata["cloudflare_accepted"] = len(seen)
    metadata["candidate_count"] = len(accepted)
    metadata["note"] = "WeTest addresses are candidate seeds only; all existing TCP/TLS/HTTP, stability, speed and mainland carrier gates still apply."
    return accepted, metadata


def fetch_cfnew_ipv4(
    networks: list[ipaddress._BaseNetwork],
    timeout: float = 20.0,
    max_candidates: int = 100,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Fetch CFnew IPv4 seeds, retaining source colo hints after official-CF validation."""
    metadata: dict[str, Any] = {
        "source": "CFnew",
        "url": CFNEW_PREFERRED_CATALOG_URL,
        "fetched_at": utc_now(),
        "rows_parsed": 0,
        "cloudflare_accepted": 0,
        "rejected_non_cloudflare": 0,
        "candidate_count": 0,
        "source_colo_counts": {},
        "quality_status": "source_candidate_unverified",
    }
    payload = json.loads(fetch_text(CFNEW_PREFERRED_CATALOG_URL, timeout=timeout))
    rows = payload.get("defaultIpv4") if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        raise ValueError("CFnew catalog is missing the defaultIpv4 list")

    merged: dict[str, dict[str, Any]] = {}
    official_networks = [network for network in networks if network.version == 4]
    for row in rows:
        if not isinstance(row, dict):
            continue
        try:
            address = ipaddress.ip_address(str(row.get("ip") or "").strip())
        except ValueError:
            continue
        if address.version != 4 or not address.is_global:
            continue
        metadata["rows_parsed"] += 1
        if not any(address in network for network in official_networks):
            metadata["rejected_non_cloudflare"] += 1
            continue
        ip = str(address)
        item = merged.setdefault(ip, {
            "ip": ip, "source": "CFnew", "source_colos": [], "source_carriers": [],
        })
        colo = str(row.get("colo") or "").strip().upper()
        if len(colo) == 3 and colo.isascii() and colo.isalpha() and colo not in item["source_colos"]:
            item["source_colos"].append(colo)
        carrier_names = {"移动": "CM", "联通": "CU", "电信": "CT"}
        raw_carrier = str(row.get("isp") or "").strip()
        carrier = carrier_names.get(raw_carrier, raw_carrier if raw_carrier in ("CM", "CU", "CT") else "")
        if carrier and carrier not in item["source_carriers"]:
            item["source_carriers"].append(carrier)

    candidates = list(merged.values())[:max(0, int(max_candidates))]
    metadata["cloudflare_accepted"] = len(merged)
    metadata["candidate_count"] = len(candidates)
    metadata["source_colo_counts"] = {
        code: sum(1 for item in candidates if code in item["source_colos"])
        for code in sorted({code for item in candidates for code in item["source_colos"]})
    }
    metadata["note"] = (
        "CFnew rows are unverified Cloudflare candidate seeds. Non-Cloudflare addresses "
        "are rejected, source colo labels are scheduling hints only, and every candidate "
        "must pass this project's TCP/TLS/HTTP, stability and mainland carrier gates."
    )
    return candidates, metadata


def fetch_hostmonit_ipv6(timeout: float = 25.0) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Fetch HostMonit IPv6 candidates; this does not require IPv6 network egress."""
    request = Request(
        HOSTMONIT_API_URL,
        data=json.dumps({"key": HOSTMONIT_API_KEY, "type": "v6"}).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "User-Agent": "Cloudflare-IP-Auto/3.6",
        },
        method="POST",
    )
    with urlopen(request, timeout=timeout) as response:
        payload = json.loads(response.read().decode("utf-8"))

    if not isinstance(payload, dict) or payload.get("code") != 200:
        raise ValueError(f"HostMonit returned an unexpected response: {str(payload)[:300]}")

    info = payload.get("info")
    if not isinstance(info, dict):
        raise ValueError("HostMonit response is missing the info object")

    candidates: list[dict[str, Any]] = []
    seen: set[str] = set()
    source_counts: dict[str, int] = {}
    for carrier, entries in info.items():
        if not isinstance(entries, list):
            continue
        accepted = 0
        for entry in entries:
            if isinstance(entry, dict) and str(entry.get("node") or "").upper() == "NETCUP":
                continue
            raw_ip = entry.get("ip") if isinstance(entry, dict) else entry
            if not isinstance(raw_ip, str):
                continue
            try:
                address = ipaddress.ip_address(raw_ip.strip())
            except ValueError:
                continue
            if address.version != 6 or not address.is_global:
                continue
            normalized = address.compressed
            if normalized in seen:
                continue
            seen.add(normalized)
            candidates.append({
                "ip": normalized,
                "version": 6,
                "port": 443,
                "source": str(carrier),
                "country_code": "ZZ",
                "city": "",
                "region_zh": "未知地区",
                "quality_status": "source_candidate_unverified",
            })
            accepted += 1
        source_counts[str(carrier)] = accepted

    metadata = {
        "source": "HostMonit",
        "api": HOSTMONIT_API_URL,
        "fetched_at": utc_now(),
        "source_counts": source_counts,
        "candidate_count": len(candidates),
        "quality_status": "source_candidate_unverified",
        "note": "Collected and validated from HostMonit; not connectivity-tested by this GitHub Actions runner.",
    }
    return candidates, metadata


def _carrier_is_qualified(item: dict[str, Any], carrier: str) -> bool:
    """Read one carrier's independent qualification without borrowing another carrier's proof."""
    mapping = item.get("china_carrier_qualified") or {}
    if isinstance(mapping, dict) and carrier in mapping:
        return bool(mapping[carrier])
    field = {"CM": "china_cm_qualified", "CU": "china_cu_qualified", "CT": "china_ct_qualified"}.get(carrier)
    if field and field in item:
        return bool(item[field])
    return bool(item.get("china_mobile_unicom_qualified", item.get("china_qualified")))


def write_ipv6_source_outputs(
    candidates: list[dict[str, Any]],
    ranked: list[dict[str, Any]],
    metadata: dict[str, Any],
) -> None:
    """Publish CM-first IPv6 output plus independent CU and dual-carrier lists."""
    output_dir = OUTPUT / "ipv6"
    output_dir.mkdir(parents=True, exist_ok=True)
    qualified = [item for item in ranked if _carrier_is_qualified(item, "CM")]
    dual_qualified = [item for item in ranked if _carrier_is_qualified(item, "CM") and _carrier_is_qualified(item, "CU")]
    region_counts = write_region_subscriptions(6, ranked)
    write_json(output_dir / "source.json", {"metadata": metadata, "items": candidates})
    write_json(output_dir / "all.json", ranked)
    write_json(output_dir / "qualified.json", qualified)

    source_lines = [subscription_line(item) for item in candidates]
    source_payload = "\n".join(source_lines) + ("\n" if source_lines else "")
    (output_dir / "source.txt").write_text(source_payload, encoding="utf-8")
    def non_hkg_fallback_label(item: dict[str, Any]) -> str:
        # Do not inherit an aggregate HKG label into a carrier-specific file:
        # the other carrier may have reached HKG while this carrier reached SJC/LAX.
        return str(item.get("region_zh") or region_label(item))

    qualified_lines = [
        subscription_line(
            item,
            region_label_override=(
                "中国香港-HKG-CM+CU"
                if _hkg_carrier_evidence_label(item, "CM") and _hkg_carrier_evidence_label(item, "CU")
                else _hkg_carrier_evidence_label(item, "CM") or non_hkg_fallback_label(item)
            ),
        )
        for item in qualified
    ]
    qualified_payload = "\n".join(qualified_lines) + ("\n" if qualified_lines else "")
    (output_dir / "all.txt").write_text(qualified_payload, encoding="utf-8")

    for isp in ("CT", "CU", "CM"):
        carrier_items = [item for item in ranked if (item.get("china_carrier_qualified") or {}).get(isp)]
        rtt_field = {"CT": "ct_rtt_ms", "CU": "cu_rtt_ms", "CM": "cm_rtt_ms"}[isp]
        carrier_items.sort(key=lambda item: (float((item.get("china_probe") or {}).get(rtt_field) or 999999), -float(item.get("score") or 0)))
        lines = [
            subscription_line(
                item,
                region_label_override=(
                    _hkg_carrier_evidence_label(item, isp)
                    if isp in ("CM", "CU") and _hkg_carrier_evidence_label(item, isp)
                    else non_hkg_fallback_label(item)
                ),
            )
            for item in carrier_items
        ]
        payload = "\n".join(lines) + ("\n" if lines else "")
        (output_dir / f"china-{isp.lower()}-ipv6.txt").write_text(payload, encoding="utf-8")
        root_path = ROOT / f"china-{isp.lower()}.txt"
        ipv4_path = OUTPUT / "ipv4" / f"china-{isp.lower()}.txt"
        ipv4_lines = ipv4_path.read_text(encoding="utf-8").splitlines() if ipv4_path.exists() else []
        combined = ipv4_lines + lines
        root_path.write_text("\n".join(combined) + ("\n" if combined else ""), encoding="utf-8")

    dual_path = ROOT / "china-cu-cm.txt"
    dual_ipv4_path = OUTPUT / "ipv4" / "china-cu-cm.txt"
    dual_ipv4 = dual_ipv4_path.read_text(encoding="utf-8").splitlines() if dual_ipv4_path.exists() else []
    dual_lines = [subscription_line(item) for item in dual_qualified]
    dual = dual_ipv4 + dual_lines
    dual_payload = "\n".join(dual) + ("\n" if dual else "")
    dual_path.write_text(dual_payload, encoding="utf-8")

    # all.txt is the compatibility alias for the primary China Mobile list.
    mobile_path = ROOT / "china-cm.txt"
    mobile_payload = mobile_path.read_text(encoding="utf-8") if mobile_path.exists() else ""
    (ROOT / "all.txt").write_text(mobile_payload, encoding="utf-8")

    metadata = {
        **metadata,
        "candidate_count": len(candidates),
        "qualified_count": len(qualified),
        "mobile_qualified_count": len(qualified),
        "unicom_qualified_count": sum(1 for item in ranked if _carrier_is_qualified(item, "CU")),
        "dual_carrier_qualified_count": len(dual_qualified),
        "primary_subscription_carrier": "CM",
        "carrier_qualified_counts": {isp: sum(1 for item in ranked if _carrier_is_qualified(item, isp)) for isp in ("CT", "CU", "CM")},
        "quality_status": "domestic_mobile_verified" if qualified else "no_domestic_mobile_qualified_ipv6",
        "region_subscription_counts": region_counts,
    }
    write_json(output_dir / "metadata.json", metadata)

def load_config() -> dict[str, Any]:
    with CONFIG_PATH.open("r", encoding="utf-8") as handle:
        config = yaml.safe_load(handle) or {}
    scan = config.setdefault("scan", {})

    env_overrides = {
        "SCAN_LIMIT": ("max_candidates_per_family", int),
        "ROUNDS": ("rounds", int),
        "SPEED_TESTS": ("speed_tests", int),
        "MAX_SPEED_CANDIDATES": ("max_speed_candidates", int),
        "WORKERS": ("workers", int),
        "TIMEOUT": ("timeout_seconds", float),
        "PRELIMINARY_ROUNDS": ("preliminary_rounds", int),
    }
    for env_name, (key, converter) in env_overrides.items():
        raw = os.getenv(env_name)
        if raw:
            scan[key] = converter(raw)

    # The measured IPv4 pipeline remains TCP 443 only. IPv6 is source-sync only.
    scan["ports"] = [443]
    validate_config(config)
    return config


def validate_config(config: dict[str, Any]) -> None:
    scan = config.get("scan", {})
    positive_ints = (
        "max_candidates_per_family", "workers", "rounds",
        "max_speed_candidates", "speed_tests", "speed_test_bytes",
        "samples_per_network", "preliminary_rounds",
    )
    for key in positive_ints:
        value = int(scan.get(key, 0))
        if value <= 0:
            raise ValueError(f"config.scan.{key} must be greater than zero")
    if float(scan.get("timeout_seconds", 0)) <= 0:
        raise ValueError("config.scan.timeout_seconds must be greater than zero")
    success = float(scan.get("min_success_rate", 0))
    if not 0 <= success <= 1:
        raise ValueError("config.scan.min_success_rate must be between 0 and 1")
    if not scan.get("ports"):
        raise ValueError("config.scan.ports must contain at least one port")
    for port in scan["ports"]:
        if not 1 <= int(port) <= 65535:
            raise ValueError(f"invalid TCP port: {port}")
    targets = scan.get("region_target_counts", {"HK": 15, "US": 15, "SG": 10, "JP": 10})
    if not isinstance(targets, dict) or not targets:
        raise ValueError("config.scan.region_target_counts must be a non-empty mapping")
    if any(int(value) < 0 for value in targets.values()):
        raise ValueError("region target counts must not be negative")
    if int(scan.get("region_candidate_multiplier", 3)) <= 0:
        raise ValueError("region_candidate_multiplier must be greater than zero")
    if int(scan.get("region_fallback_candidates", 60)) < 0:
        raise ValueError("region_fallback_candidates must not be negative")


def parse_custom_networks(version: int, values: list[str]) -> list[ipaddress._BaseNetwork]:
    parsed: list[ipaddress._BaseNetwork] = []
    for value in values or []:
        item = str(value).strip()
        if not item:
            continue
        try:
            address = ipaddress.ip_address(item)
            if address.version != version:
                continue
            parsed.append(ipaddress.ip_network(f"{address}/{address.max_prefixlen}", strict=False))
        except ValueError:
            network = ipaddress.ip_network(item, strict=False)
            if network.version == version:
                parsed.append(network)
    return parsed


def fetch_networks(version: int, custom: list[str]) -> list[ipaddress._BaseNetwork]:
    """Fetch authoritative Cloudflare ranges, with the plain-text endpoint as fallback."""
    if version not in (4, 6):
        raise ValueError(f"unsupported IP version: {version}")

    errors: list[str] = []
    networks: list[ipaddress._BaseNetwork] = []
    for url in CF_IPS_URLS[version]:
        try:
            raw = fetch_text(url)
            if raw.lstrip().startswith("{"):
                payload = json.loads(raw)
                if not isinstance(payload, dict) or payload.get("success") is not True:
                    raise ValueError("Cloudflare IP API returned an unsuccessful response")
                result = payload.get("result") or {}
                key = "ipv4_cidrs" if version == 4 else "ipv6_cidrs"
                cidrs = result.get(key)
                if not isinstance(cidrs, list) or not cidrs:
                    raise ValueError(f"Cloudflare IP API response has no {key}")
                lines = [str(item).strip() for item in cidrs]
            else:
                lines = [line.strip() for line in raw.splitlines() if line.strip()]

            parsed = [ipaddress.ip_network(line, strict=False) for line in lines]
            networks = [network for network in parsed if network.version == version]
            if not networks:
                raise ValueError(f"source returned no IPv{version} networks")
            print(f"Loaded {len(networks)} official IPv{version} Cloudflare ranges from {url}")
            break
        except Exception as exc:
            message = f"{url}: {type(exc).__name__}: {exc}"
            errors.append(message)
            print(f"Cloudflare IPv{version} range source failed: {message}")

    if not networks:
        raise RuntimeError(
            f"All official Cloudflare IPv{version} range sources failed: " + " | ".join(errors)
        )

    networks.extend(parse_custom_networks(version, custom))
    unique = {str(network): network for network in networks if network.version == version}
    return [unique[key] for key in sorted(unique, key=lambda x: (int(unique[x].network_address), unique[x].prefixlen))]


def candidate_ips(
    networks: list[ipaddress._BaseNetwork],
    limit: int,
    samples_per_network: int = 24,
    priority_networks: list[str] | None = None,
    priority_samples_per_network: int = 300,
    extra_candidates: list[str] | None = None,
    benchmark_sample_ratio: float = 0.65,
) -> list[str]:
    """Prioritize locally benchmarked prefixes, then priority aggregates and broad BGP ranges."""
    if limit <= 0:
        return []

    priority = [
        ipaddress.ip_network(value, strict=False)
        for value in (priority_networks or [])
    ]
    priority = [network for network in priority if network.version == 4]
    priority_candidates: list[str] = []
    for raw_ip in extra_candidates or []:
        try:
            address = ipaddress.ip_address(str(raw_ip).strip())
        except ValueError:
            continue
        if address.version == 4 and address.is_global and any(address in network for network in networks if network.version == 4):
            priority_candidates.append(str(address))
    # Local benchmark neighborhoods are the primary sampling pool. They are
    # still constrained by the currently published Cloudflare CIDR set.
    ratio = min(0.90, max(0.0, float(benchmark_sample_ratio)))
    local_budget = max(0, int(limit * ratio) - len(set(priority_candidates)))
    priority_candidates.extend(sample_benchmark_prefixes(networks, local_budget))
    regular_networks: list[ipaddress._BaseNetwork] = []

    for network in networks:
        parent = next(
            (item for item in priority if network.version == item.version and network.subnet_of(item)),
            None,
        )
        if parent is not None:
            # Keep exact custom /32 seed addresses, while the parent CIDR supplies
            # the larger deterministic sample below.
            if network.prefixlen == network.max_prefixlen:
                priority_candidates.extend(str(address) for address in network.hosts() if address.is_global)
        else:
            regular_networks.append(network)

    def sample_network(network: ipaddress._BaseNetwork, sample_count: int) -> list[str]:
        if network.num_addresses <= 2:
            addresses = list(network.hosts())
        else:
            first = int(network.network_address) + 1
            last = int(network.broadcast_address) - (1 if network.version == 4 else 0)
            count = max(0, last - first + 1)
            if count <= 0:
                return []
            sample_count = min(max(1, sample_count), count)
            if sample_count == 1:
                selected = [first + (count - 1) // 2]
            else:
                selected = sorted({
                    first + (index * (count - 1)) // (sample_count - 1)
                    for index in range(sample_count)
                })
            addresses = [ipaddress.ip_address(number) for number in selected]
        return [str(address) for address in addresses if address.is_global]

    effective_priority_samples = (
        priority_samples_per_network if ratio == 0.0
        else max(1, int(limit * 0.15 / max(1, len(priority))))
    )
    for network in priority:
        if any(network == existing for existing in networks):
            priority_candidates.extend(sample_network(network, effective_priority_samples))

    priority_candidates = list(dict.fromkeys(priority_candidates))
    if len(priority_candidates) >= limit:
        return priority_candidates[:limit]

    remaining_budget = limit - len(priority_candidates)
    regular_candidates: list[str] = []
    if regular_networks and remaining_budget > 0:
        per_network = max(
            1,
            min(samples_per_network, math.ceil(remaining_budget / len(regular_networks))),
        )
        for network in regular_networks:
            regular_candidates.extend(sample_network(network, per_network))

    regular_candidates = list(dict.fromkeys(
        ip for ip in regular_candidates if ip not in set(priority_candidates)
    ))
    if len(regular_candidates) > remaining_budget:
        if remaining_budget == 1:
            regular_candidates = [regular_candidates[len(regular_candidates) // 2]]
        else:
            last = len(regular_candidates) - 1
            indexes = sorted({
                (index * last) // (remaining_budget - 1)
                for index in range(remaining_budget)
            })
            regular_candidates = [regular_candidates[index] for index in indexes]

    return priority_candidates + regular_candidates


def make_socket(ip: str, port: int, version: int, timeout: float) -> socket.socket:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(timeout)
    return sock


def tcp_connect_probe(ip: str, port: int, timeout: float, version: int = 4) -> bool:
    """Stage 1: verify that the candidate accepts a TCP connection."""
    sock = make_socket(ip, port, version, timeout)
    try:
        sock.connect((ip, port))
        return True
    except OSError:
        return False
    finally:
        sock.close()


def tls_handshake_probe(
    ip: str, port: int, timeout: float, version: int = 4
) -> bool:
    """Stage 2: verify a certificate-checked TLS handshake with Cloudflare SNI."""
    sock = make_socket(ip, port, version, timeout)
    tls_sock: ssl.SSLSocket | None = None
    try:
        sock.connect((ip, port))
        context = ssl.create_default_context()
        tls_sock = context.wrap_socket(sock, server_hostname="www.cloudflare.com")
        tls_sock.settimeout(timeout)
        return tls_sock.version() is not None
    except (OSError, ssl.SSLError):
        return False
    finally:
        if tls_sock is not None:
            tls_sock.close()
        else:
            sock.close()


def http_response_probe(
    ip: str, port: int, timeout: float, version: int, user_agent: str
) -> bool:
    """Stage 3: verify that the pinned IP serves a valid Cloudflare HTTP response."""
    sock = make_socket(ip, port, version, timeout)
    tls_sock: ssl.SSLSocket | None = None
    response: HTTPResponse | None = None
    try:
        sock.connect((ip, port))
        context = ssl.create_default_context()
        tls_sock = context.wrap_socket(sock, server_hostname="www.cloudflare.com")
        tls_sock.settimeout(timeout)
        request = (
            "GET /cdn-cgi/trace HTTP/1.1\r\n"
            "Host: www.cloudflare.com\r\n"
            f"User-Agent: {user_agent}\r\n"
            "Accept: */*\r\n"
            "Connection: close\r\n\r\n"
        )
        tls_sock.sendall(request.encode("ascii"))
        response = HTTPResponse(tls_sock)
        response.begin()
        return 200 <= response.status < 400
    except (OSError, ssl.SSLError, TimeoutError):
        return False
    finally:
        if response is not None:
            try:
                response.close()
            except OSError:
                pass
        if tls_sock is not None:
            try:
                tls_sock.close()
            except OSError:
                pass
        else:
            try:
                sock.close()
            except OSError:
                pass


def run_probe_stages(
    candidates: list[str], config: dict[str, Any]
) -> list[str]:
    """Progressively filter candidates through TCP, TLS, and HTTP before retesting."""
    scan = config["scan"]
    port = 443
    timeout = float(scan["timeout_seconds"])
    workers = int(scan["workers"])
    user_agent = str(scan.get("user_agent", "Cloudflare-IP-Auto/3.2"))
    stages = (
        ("TCP", lambda ip: tcp_connect_probe(ip, port, timeout, 4)),
        ("TLS", lambda ip: tls_handshake_probe(ip, port, timeout, 4)),
        ("HTTP", lambda ip: http_response_probe(ip, port, timeout, 4, user_agent)),
    )
    survivors = list(candidates)
    for stage_name, probe in stages:
        passed: list[str] = []
        completed = 0
        with ThreadPoolExecutor(max_workers=workers) as executor:
            futures = {executor.submit(probe, ip): ip for ip in survivors}
            for future in as_completed(futures):
                completed += 1
                try:
                    if future.result():
                        passed.append(futures[future])
                except Exception as exc:
                    print(f"IPv4 {stage_name} stage error {futures[future]}: {type(exc).__name__}: {exc}")
                if completed % 100 == 0 or completed == len(futures):
                    print(f"IPv4 {stage_name} stage: {completed}/{len(futures)}; passed={len(passed)}")
        survivors = passed
        print(f"IPv4 {stage_name} stage complete: {len(survivors)} candidates remain")
        if not survivors:
            break
    return survivors


def https_probe(
    ip: str,
    port: int,
    timeout: float,
    version: int,
    user_agent: str,
) -> tuple[bool, float, str | None]:
    """Probe a pinned Cloudflare edge IP using verified TLS and Cloudflare SNI."""
    sock = make_socket(ip, port, version, timeout)
    address = (ip, port)
    started = time.perf_counter()
    tls_sock: ssl.SSLSocket | None = None
    response: HTTPResponse | None = None
    try:
        sock.connect(address)
        context = ssl.create_default_context()
        tls_sock = context.wrap_socket(sock, server_hostname="www.cloudflare.com")
        tls_sock.settimeout(timeout)
        request = (
            "GET /cdn-cgi/trace HTTP/1.1\r\n"
            "Host: www.cloudflare.com\r\n"
            f"User-Agent: {user_agent}\r\n"
            "Accept: */*\r\n"
            "Connection: close\r\n\r\n"
        )
        tls_sock.sendall(request.encode("ascii"))
        response = HTTPResponse(tls_sock)
        response.begin()
        elapsed_ms = (time.perf_counter() - started) * 1000
        status_line = f"HTTP {response.status} {response.reason}".strip()
        # A successful TLS handshake plus a valid 2xx/3xx response confirms
        # the edge can serve the requested Cloudflare hostname.
        if 200 <= response.status < 400:
            return True, elapsed_ms, status_line
        return False, elapsed_ms, status_line
    except ssl.SSLCertVerificationError:
        return False, 0.0, "SSLCertVerificationError"
    except ssl.SSLError as exc:
        return False, 0.0, f"SSLError:{getattr(exc, 'reason', '') or type(exc).__name__}"
    except socket.timeout:
        return False, 0.0, "Timeout"
    except OSError as exc:
        return False, 0.0, f"{type(exc).__name__}:{getattr(exc, 'errno', '')}"
    except Exception as exc:
        return False, 0.0, f"{type(exc).__name__}"
    finally:
        if response is not None:
            try:
                response.close()
            except OSError:
                pass
        if tls_sock is not None:
            try:
                tls_sock.close()
            except OSError:
                pass
        else:
            try:
                sock.close()
            except OSError:
                pass


def download_speed(
    ip: str,
    port: int,
    size: int,
    timeout: float,
    version: int,
    user_agent: str,
) -> float | None:
    """Download a bounded test payload through a pinned IP with valid TLS/SNI."""
    sock = make_socket(ip, port, version, timeout * 4)
    address = (ip, port)
    started = time.perf_counter()
    tls_sock: ssl.SSLSocket | None = None
    response: HTTPResponse | None = None
    try:
        sock.connect(address)
        context = ssl.create_default_context()
        tls_sock = context.wrap_socket(sock, server_hostname="speed.cloudflare.com")
        request = (
            f"GET /__down?bytes={size} HTTP/1.1\r\n"
            "Host: speed.cloudflare.com\r\n"
            f"User-Agent: {user_agent}\r\n"
            "Accept: */*\r\n"
            "Accept-Encoding: identity\r\n"
            "Connection: close\r\n\r\n"
        )
        tls_sock.sendall(request.encode("ascii"))
        response = HTTPResponse(tls_sock)
        response.begin()
        if response.status != 200:
            return None
        payload = response.read(size)
        elapsed = time.perf_counter() - started
        if not payload or elapsed <= 0:
            return None
        return (len(payload) * 8 / elapsed) / 1_000_000
    except (OSError, ssl.SSLError, TimeoutError):
        return None
    finally:
        if response is not None:
            try:
                response.close()
            except OSError:
                pass
        if tls_sock is not None:
            try:
                tls_sock.close()
            except OSError:
                pass
        else:
            try:
                sock.close()
            except OSError:
                pass


def summarize_samples(samples: list[float]) -> dict[str, float]:
    if not samples:
        return {"avg": 0.0, "median": 0.0, "jitter": 0.0, "p95": 0.0}
    ordered = sorted(samples)
    p95_index = min(len(ordered) - 1, max(0, math.ceil(len(ordered) * 0.95) - 1))
    return {
        "avg": round(statistics.mean(samples), 2),
        "median": round(statistics.median(samples), 2),
        "jitter": round(statistics.pstdev(samples), 2) if len(samples) > 1 else 0.0,
        "p95": round(ordered[p95_index], 2),
    }


def probe_candidate(
    ip: str, version: int, config: dict[str, Any]
) -> tuple[dict[str, Any] | None, dict[str, int]]:
    """Probe all configured ports and return both a usable result and diagnostics."""
    scan = config["scan"]
    timeout = float(scan["timeout_seconds"])
    rounds = int(scan["rounds"])
    user_agent = str(scan.get("user_agent", "Cloudflare-IP-Auto/3.1"))
    port_results: list[dict[str, Any]] = []
    failure_reasons: dict[str, int] = {}

    for port_value in scan["ports"]:
        port = int(port_value)
        latencies: list[float] = []
        errors: dict[str, int] = {}
        successes = 0
        for _ in range(rounds):
            ok, latency, detail = https_probe(ip, port, timeout, version, user_agent)
            if ok:
                successes += 1
                latencies.append(latency)
            else:
                reason = detail or "probe_failed"
                errors[reason] = errors.get(reason, 0) + 1
                failure_reasons[reason] = failure_reasons.get(reason, 0) + 1

        success_rate = successes / rounds
        if successes:
            stats = summarize_samples(latencies)
            port_results.append({
                "port": port,
                "success_rate": round(success_rate, 4),
                "successful_rounds": successes,
                "total_rounds": rounds,
                "latency_ms": stats["avg"],
                "median_latency_ms": stats["median"],
                "jitter_ms": stats["jitter"],
                "p95_latency_ms": stats["p95"],
                "errors": errors,
            })

    if not port_results:
        return None, failure_reasons

    min_success = float(scan["min_success_rate"])
    eligible_ports = [item for item in port_results if item["success_rate"] >= min_success]
    if not eligible_ports:
        failure_reasons["below_min_success_rate"] = failure_reasons.get("below_min_success_rate", 0) + 1
        return None, failure_reasons

    best = min(
        eligible_ports,
        key=lambda item: (-item["success_rate"], item["latency_ms"], item["jitter_ms"], item["port"]),
    )
    return {
        "ip": ip,
        "version": version,
        "port": best["port"],
        "latency_ms": best["latency_ms"],
        "median_latency_ms": best["median_latency_ms"],
        "jitter_ms": best["jitter_ms"],
        "p95_latency_ms": best["p95_latency_ms"],
        "success_rate": best["success_rate"],
        "successful_rounds": best["successful_rounds"],
        "total_rounds": best["total_rounds"],
        "speed_mbps": None,
        "speed_tested": False,
        "speed_samples_mbps": [],
        "score": 0.0,
        "port_results": port_results,
        "tested_at": utc_now(),
    }, failure_reasons


def preliminary_score(item: dict[str, Any]) -> float:
    latency_component = max(0.0, 1.0 - min(item["latency_ms"], 1000.0) / 1000.0)
    reliability_component = item["success_rate"]
    jitter_component = max(0.0, 1.0 - min(item["jitter_ms"], 300.0) / 300.0)
    return 0.50 * latency_component + 0.30 * reliability_component + 0.20 * jitter_component


def final_score(item: dict[str, Any]) -> float:
    latency_component = max(0.0, 1.0 - min(item["latency_ms"], 1000.0) / 1000.0)
    speed = float(item["speed_mbps"] or 0.0)
    speed_component = min(math.log1p(max(0.0, speed)) / math.log1p(100.0), 1.0)
    reliability_component = float(item["success_rate"])
    jitter_component = max(0.0, 1.0 - min(float(item["jitter_ms"]), 300.0) / 300.0)
    score = (
        0.35 * latency_component
        + 0.30 * speed_component
        + 0.20 * reliability_component
        + 0.15 * jitter_component
    )
    return round(score * 100, 2)


def run_speed_tests(results: list[dict[str, Any]], version: int, config: dict[str, Any]) -> None:
    scan = config["scan"]
    count = min(int(scan["max_speed_candidates"]), len(results))
    # Give exact user seeds and their parent ranges first access to the limited
    # speed-test slots; ordinary candidates fill the remaining slots by score.
    candidates = sorted(
        results,
        key=lambda item: (
            0 if item.get("priority_seed") else 1,
            0 if item.get("priority_ipv4") else 1,
            -preliminary_score(item),
            item["latency_ms"],
        ),
    )[:count]
    print(f"IPv{version}: running download tests for {len(candidates)} candidates (exact seeds and priority ranges first)")

    for index, item in enumerate(candidates, start=1):
        samples: list[float] = []
        for _ in range(int(scan["speed_tests"])):
            value = download_speed(
                item["ip"],
                int(item["port"]),
                int(scan["speed_test_bytes"]),
                float(scan["timeout_seconds"]),
                version,
                str(scan.get("user_agent", "Cloudflare-IP-Auto/3.1")),
            )
            if value is not None:
                samples.append(round(value, 3))
        item["speed_samples_mbps"] = samples
        item["speed_tested"] = bool(samples)
        item["speed_mbps"] = round(statistics.median(samples), 3) if samples else None
        print(f"IPv{version} speed {index}/{len(candidates)}: {item['ip']} -> {item['speed_mbps']} Mbps")


def sort_and_score(
    results: list[dict[str, Any]],
    preferred_country_codes: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Use overseas quality for candidate order; GeoIP is only a tie-breaker."""
    preferred = {
        str(code).strip().upper()
        for code in (preferred_country_codes or ["HK", "US", "SG", "JP"])
    }
    for item in results:
        item["score"] = final_score(item)
        item["region_priority"] = 0 if str(item.get("country_code") or "").upper() in preferred else 1
    return sorted(
        results,
        key=lambda item: (
            -item["score"],
            item["region_priority"],
            item["latency_ms"],
            -item["success_rate"],
            item["ip"],
        ),
    )



# China mainland carrier probes (Globalping). These measurements, not the
# GitHub Actions runner's overseas RTT, drive the final subscription order.
def apply_china_probes(results: list[dict[str, Any]], ip_version: int = 4) -> list[dict[str, Any]]:
    from .china_probe import probe_and_rank

    history_name = "history.json" if ip_version == 4 else "ipv6-history.json"
    try:
        return probe_and_rank(results, OUTPUT / "china-probe" / history_name, ip_version=ip_version)
    except Exception as exc:
        print(f"IPv{ip_version} China carrier probing unavailable; fail closed: {type(exc).__name__}: {exc}")
        return results

def write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    temp.replace(path)


def _hkg_carrier_evidence_label(item: dict[str, Any], carrier: str) -> str:
    """Return HKG only when one carrier independently and repeatedly observed it.

    Anycast routing can differ between China Mobile and China Unicom. Compare
    HKG against competing POPs within the same carrier, never against the
    aggregate counts from another carrier.
    """
    carrier = str(carrier or "").upper()
    if carrier not in {"CM", "CU"}:
        return ""
    probe = item.get("china_probe") or {}
    carrier_counts = probe.get("carrier_colo_counts")
    if not isinstance(carrier_counts, dict):
        return ""
    per_carrier = carrier_counts.get(carrier)
    if not isinstance(per_carrier, dict):
        return ""
    normalized = {
        str(code).upper(): max(0, int(value or 0))
        for code, value in per_carrier.items()
    }
    hkg_count = normalized.get("HKG", 0)
    if hkg_count < 2:
        return ""
    other_region_max = max(
        (count for colo, count in normalized.items() if colo != "HKG"),
        default=0,
    )
    if hkg_count <= other_region_max:
        return ""
    return f"中国香港-HKG-{carrier}"


def _region_evidence_label(item: dict[str, Any], region_code: str) -> str:
    """Return a region label only when mainland-observed colo evidence is clear.

    Hong Kong is labeled per carrier because the same Anycast IP can reach HKG
    on one Chinese carrier and SJC/LAX/AMS on another. The suffix records which
    carrier(s) actually observed HKG; the generic region list is their union.
    """
    from .china_probe import REGION_COLO_GROUPS

    label, colos = REGION_COLO_GROUPS[region_code]
    probe = item.get("china_probe") or {}
    if region_code == "hk":
        verified = [carrier for carrier in ("CM",) if _hkg_carrier_evidence_label(item, carrier)]
        if not verified:
            return ""
        return f"{label}-HKG-{'+' .join(verified)}"

    carrier_counts = probe.get("carrier_colo_counts") or {}
    counts = carrier_counts.get("CM") if isinstance(carrier_counts, dict) else None
    if not isinstance(counts, dict):
        counts = probe.get("colo_counts")
    if isinstance(counts, dict):
        normalized = {
            str(code).upper(): max(0, int(value or 0))
            for code, value in counts.items()
        }
        matched = [
            (normalized.get(colo, 0), colo)
            for colo in colos
            if normalized.get(colo, 0) >= 2
        ]
        if not matched:
            return ""
        best_count, best_colo = max(matched)
        return f"{label}-{best_colo}"

    edge_region = str(item.get("china_edge_region") or "")
    return edge_region if edge_region.startswith(label) else ""


def write_region_subscriptions(
    version: int, qualified_items: list[dict[str, Any]]
) -> dict[str, int]:
    """Publish regional files from repeated mainland-observed Cloudflare colos.

    General region files require CM qualification. Hong Kong publishes separate
    CM, CU and dual-carrier lists so one carrier's route never stands in for another.
    """
    from .china_probe import REGION_COLO_GROUPS

    family = "ipv4" if version == 4 else "ipv6"
    region_dir = OUTPUT / family / "regions"
    region_dir.mkdir(parents=True, exist_ok=True)
    counts: dict[str, int] = {}

    def sort_items(items: list[tuple[dict[str, Any], str]]) -> list[tuple[dict[str, Any], str]]:
        return sorted(items, key=lambda pair: (
            float(pair[0].get("china_median_rtt_ms") or pair[0].get("median_latency_ms")
                  or pair[0].get("latency_ms") or 999999),
            -float(pair[0].get("score") or 0),
            str(pair[0].get("ip") or ""),
        ))

    def write_items(filename: str, items: list[tuple[dict[str, Any], str]]) -> None:
        payload = "\n".join(
            subscription_line(item, region_label_override=label)
            for item, label in sort_items(items)
        )
        if payload:
            payload += "\n"
        (region_dir / filename).write_text(payload, encoding="utf-8")

    all_items = qualified_items
    eligible = [item for item in all_items if _carrier_is_qualified(item, "CM")]

    for code in REGION_COLO_GROUPS:
        items = [
            (item, observed_label)
            for item in eligible
            if (observed_label := _region_evidence_label(item, code))
        ]
        write_items(f"{code}.txt", items)
        counts[code] = len(items)

    hkg_cm: list[tuple[dict[str, Any], str]] = []
    hkg_cu: list[tuple[dict[str, Any], str]] = []
    hkg_dual: list[tuple[dict[str, Any], str]] = []
    for item in all_items:
        cm_label = _hkg_carrier_evidence_label(item, "CM")
        cu_label = _hkg_carrier_evidence_label(item, "CU")
        cm_ok = _carrier_is_qualified(item, "CM")
        cu_ok = _carrier_is_qualified(item, "CU")
        if cm_label and cm_ok:
            hkg_cm.append((item, cm_label))
        if cu_label and cu_ok:
            hkg_cu.append((item, cu_label))
        if cm_label and cu_label and cm_ok and cu_ok:
            hkg_dual.append((item, "中国香港-HKG-CM+CU"))

    write_items("hk-cm.txt", hkg_cm)
    write_items("hk-cu.txt", hkg_cu)
    write_items("hk-dual.txt", hkg_dual)
    # Keep the historical return shape stable for callers/tests. Extended
    # HKG carrier counts live in metadata so older consumers remain compatible.
    metadata_counts = {
        **counts,
        "hk_cm": len(hkg_cm),
        "hk_cu": len(hkg_cu),
        "hk_dual": len(hkg_dual),
    }

    write_json(region_dir / "metadata.json", {
        "ip_version": version,
        "qualification": "general region files require CM; hk-cu requires CU; hk-dual requires both",
        "primary_subscription_carrier": "CM",
        "region_evidence": "Cloudflare colo observed by distinct mainland probes",
        "minimum_distinct_probe_observations_per_region": 2,
        "hkg_minimum_distinct_probe_observations_per_carrier": 2,
        "hkg_label_scope": "hk.txt and hk-cm.txt contain CM-qualified HKG nodes; hk-cu is CU-qualified; hk-dual requires both carriers",
        "hkg_files": {
            "mobile_primary": "hk.txt",
            "mobile": "hk-cm.txt",
            "unicom": "hk-cu.txt",
            "dual_carrier_hkg": "hk-dual.txt",
        },
        "multi_region_membership": True,
        "counts": metadata_counts,
    })
    return counts


def write_family_outputs(version: int, results: list[dict[str, Any]], top_n: list[int]) -> None:
    family = "ipv4" if version == 4 else "ipv6"
    output_dir = OUTPUT / family
    carrier_files = ("china-ct.txt", "china-cu.txt", "china-cm.txt", "china-cu-cm.txt")
    if not results:
        write_region_subscriptions(version, [])
        print(f"IPv{version}: no usable IPs")
        if version == 4:
            for name in ("all.txt", "fast.txt", "stable.txt", *carrier_files):
                for base in (ROOT, OUTPUT / "ipv4"):
                    base.mkdir(parents=True, exist_ok=True)
                    (base / name).write_text("", encoding="utf-8")
        return
    output_dir.mkdir(parents=True, exist_ok=True)
    write_json(output_dir / "all.json", results)
    subscription_results = [item for item in results if _carrier_is_qualified(item, "CM")]
    region_counts = write_region_subscriptions(version, results)
    csv_fields = [
        "ip", "version", "port", "country_code", "city", "region_zh", "colo",
        "latency_ms", "median_latency_ms", "jitter_ms", "p95_latency_ms",
        "speed_mbps", "speed_tested", "success_rate", "successful_rounds",
        "china_tested_isps", "china_success_isps", "china_qualified_isps",
        "china_qualified", "china_three_carrier_qualified", "china_mobile_unicom_qualified", "quality_status", "china_ct_rtt_ms",
        "china_cu_rtt_ms", "china_cm_rtt_ms", "china_median_rtt_ms", "total_rounds", "score", "tested_at",
    ]
    with (output_dir / "all.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=csv_fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(results)
    fast_items = [item for item in subscription_results if item.get("speed_mbps") is not None and item["speed_mbps"] >= 25.0]
    stable_items = [item for item in subscription_results if item.get("success_rate", 0) >= 1.0 and item.get("jitter_ms", 9999) <= 50.0]
    for name, items in (("all.txt", subscription_results), ("fast.txt", fast_items), ("stable.txt", stable_items)):
        lines = [subscription_line(item, _hkg_carrier_evidence_label(item, "CM") or None) for item in items]
        payload = "\n".join(lines) + ("\n" if lines else "")
        (ROOT / name).write_text(payload, encoding="utf-8")
        (output_dir / name).write_text(payload, encoding="utf-8")
    for isp, field in (("ct", "china_ct_rtt_ms"), ("cu", "china_cu_rtt_ms"), ("cm", "china_cm_rtt_ms")):
        code = isp.upper()
        items = [item for item in results if (item.get("china_carrier_qualified") or {}).get(code)]
        items.sort(key=lambda item: (float(item.get(field) or 999999), -float(item.get("score") or 0)))
        # Carrier subscriptions must use that carrier's own observed HKG
        # evidence. The aggregate china_edge_region can reflect the other
        # carrier's Anycast route and otherwise mislabel real HKG nodes.
        lines = []
        for item in items:
            carrier_hkg = (
                _hkg_carrier_evidence_label(item, code)
                if code in ("CM", "CU") else ""
            )
            lines.append(subscription_line(item, carrier_hkg or None))
        payload = "\n".join(lines)
        payload += "\n" if payload else ""
        (ROOT / f"china-{isp}.txt").write_text(payload, encoding="utf-8")
        (output_dir / f"china-{isp}.txt").write_text(payload, encoding="utf-8")
    dual_items = [item for item in results if (item.get("china_carrier_qualified") or {}).get("CU") and (item.get("china_carrier_qualified") or {}).get("CM")]
    dual_items.sort(key=lambda item: (max(float(item.get("china_cu_rtt_ms") or 999999), float(item.get("china_cm_rtt_ms") or 999999)), -float(item.get("score") or 0)))
    dual_payload = "\n".join(subscription_line(item) for item in dual_items)
    dual_payload += "\n" if dual_payload else ""
    (ROOT / "china-cu-cm.txt").write_text(dual_payload, encoding="utf-8")
    (output_dir / "china-cu-cm.txt").write_text(dual_payload, encoding="utf-8")
    write_json(OUTPUT / "summary.json", {
        "project": "Cloudflare-IP-Auto", "version": "4.0", "generated_at": utc_now(),
        "ip_family": "IPv4 + IPv6 carrier subscriptions", "port": 443,
        "ranked_count": len(subscription_results), "all_count": len(results),
        "fast_count": len(fast_items), "fast_min_mbps": 25.0,
        "stable_count": len(stable_items), "stable_rule": "success_rate=100% and jitter<=50ms",
        "carrier_qualified_counts": {isp: sum(1 for item in results if (item.get("china_carrier_qualified") or {}).get(isp)) for isp in ("CT", "CU", "CM")},
        "primary_subscription_carrier": "CM",
        "mobile_qualified_count": len(subscription_results),
        "mobile_unicom_qualified_count": len(dual_items),
        "region_subscription_counts": region_counts,
        "region_subscription_dir": f"output/{family}/regions/",
    })

def check_egress(version: int, timeout: float = 3.0) -> dict[str, Any]:
    ip, port = EGRESS_TEST_IPS[version]
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(timeout)
    started = time.perf_counter()
    try:
        address = (ip, port)
        sock.connect(address)
        return {
            "available": True,
            "target": f"{ip}:{port}",
            "connect_ms": round((time.perf_counter() - started) * 1000, 2),
        }
    except OSError as exc:
        return {
            "available": False,
            "target": f"{ip}:{port}",
            "error": f"{type(exc).__name__}: {exc}",
        }
    finally:
        sock.close()


IPV4_RECOVERY_SEEDS_PATH = OUTPUT / "china-probe" / "ipv4-qualified-seeds.json"


def load_ipv4_recovery_seeds(now: datetime | None = None) -> list[str]:
    """Load still-valid previously qualified IPv4 addresses for mandatory retesting."""
    now = now or datetime.now(timezone.utc)
    try:
        payload = json.loads(IPV4_RECOVERY_SEEDS_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    selected = []
    for row in payload.get("items", []) if isinstance(payload, dict) else []:
        if not isinstance(row, dict):
            continue
        try:
            address = ipaddress.ip_address(str(row.get("ip") or ""))
            expiry = datetime.fromisoformat(str(row.get("expires_at") or "").replace("Z", "+00:00"))
        except (ValueError, TypeError):
            continue
        if address.version == 4 and address.is_global and expiry.tzinfo and expiry > now:
            selected.append(str(address))
    return list(dict.fromkeys(selected))


def save_ipv4_recovery_seeds(
    qualified_items: list[dict[str, Any]], now: datetime | None = None,
) -> None:
    """Retain candidate addresses only while their domestic evidence is within 7 days."""
    now = now or datetime.now(timezone.utc)
    expiry_by_ip: dict[str, datetime] = {}
    try:
        payload = json.loads(IPV4_RECOVERY_SEEDS_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        payload = {}
    for row in payload.get("items", []) if isinstance(payload, dict) else []:
        if not isinstance(row, dict):
            continue
        try:
            ip = str(ipaddress.IPv4Address(str(row.get("ip") or "")))
            expiry = datetime.fromisoformat(str(row.get("expires_at") or "").replace("Z", "+00:00"))
        except (ValueError, TypeError):
            continue
        if expiry.tzinfo and expiry > now:
            expiry_by_ip[ip] = expiry
    for item in qualified_items:
        try:
            ip = str(ipaddress.IPv4Address(str(item.get("ip") or "")))
            age_hours = float(item.get("china_evidence_age_hours"))
        except (ValueError, TypeError):
            continue
        if not _carrier_is_qualified(item, "CM"):
            continue
        if not math.isfinite(age_hours) or age_hours < 0 or age_hours > 168:
            continue
        evidence_at = now - timedelta(hours=age_hours)
        expiry_by_ip[ip] = evidence_at + timedelta(hours=168)
    IPV4_RECOVERY_SEEDS_PATH.parent.mkdir(parents=True, exist_ok=True)
    write_json(IPV4_RECOVERY_SEEDS_PATH, {
        "updated_at": now.isoformat(timespec="seconds"),
        "retention_hours": 168,
        "items": [
            {"ip": ip, "expires_at": expiry.isoformat(timespec="seconds")}
            for ip, expiry in sorted(expiry_by_ip.items())
            if expiry > now
        ],
    })


def run_ipv4(config: dict[str, Any]) -> dict[str, Any]:
    scan = config["scan"]
    egress = check_egress(4)
    print(f"IPv4 egress: {egress}")

    networks = fetch_networks(4, scan.get("custom_ipv4", []))
    try:
        wetest_ips, wetest_metadata = fetch_wetest_ipv4(networks)
        print("WeTest IPv4 source: " + json.dumps(wetest_metadata, ensure_ascii=False))
    except Exception as exc:
        wetest_ips = []
        wetest_metadata = {
            "source": "WeTest", "url": WETEST_IPV4_URL, "fetched_at": utc_now(),
            "candidate_count": 0, "status": "source_failed",
            "error": f"{type(exc).__name__}: {exc}",
            "note": "WeTest failure is isolated; official Cloudflare range scanning continues.",
        }
        print(f"WeTest IPv4 source unavailable; continue official scan: {type(exc).__name__}: {exc}")
    try:
        cfnew_ipv4_items, cfnew_ipv4_metadata = fetch_cfnew_ipv4(networks)
        print("CFnew IPv4 source: " + json.dumps(cfnew_ipv4_metadata, ensure_ascii=False))
    except Exception as exc:
        cfnew_ipv4_items = []
        cfnew_ipv4_metadata = {
            "source": "CFnew", "url": CFNEW_PREFERRED_CATALOG_URL, "fetched_at": utc_now(),
            "candidate_count": 0, "status": "source_failed",
            "error": f"{type(exc).__name__}: {exc}",
            "note": "CFnew failure is isolated; official Cloudflare range scanning continues.",
        }
        print(f"CFnew IPv4 source unavailable; continue official scan: {type(exc).__name__}: {exc}")
    cfnew_ipv4_ips = [str(item["ip"]) for item in cfnew_ipv4_items]
    recovery_seed_ips = [
        ip for ip in load_ipv4_recovery_seeds()
        if any(ipaddress.ip_address(ip) in network for network in networks if network.version == 4)
    ]
    candidates = candidate_ips(
        networks,
        int(scan["max_candidates_per_family"]),
        int(scan["samples_per_network"]),
        scan.get("priority_ipv4_networks", []),
        int(scan.get("priority_samples_per_network", 300)),
        extra_candidates=wetest_ips + cfnew_ipv4_ips + recovery_seed_ips,
        benchmark_sample_ratio=float(scan.get("benchmark_sample_ratio", 0.65)),
    )
    custom_seed_set = {str(ip) for ip in scan.get("custom_ipv4", [])}
    wetest_seed_set = set(wetest_ips)
    cfnew_seed_set = set(cfnew_ipv4_ips)
    recovery_seed_set = set(recovery_seed_ips).intersection(candidates)
    local_benchmark_ips = {
        ip for ip in candidates
        if any(ipaddress.ip_address(ip) in prefix for prefix in BENCHMARK_PREFIXES[4])
    }
    candidate_source_ips = {
        "cloudflare_official_ranges": set(candidates),
        "local_benchmark_prefixes": local_benchmark_ips,
        "custom_ipv4": custom_seed_set.intersection(candidates),
        "WeTest": wetest_seed_set.intersection(candidates),
        "CFnew": cfnew_seed_set.intersection(candidates),
        "previously_qualified_recovery": recovery_seed_set,
    }
    candidate_source_colos: dict[str, list[str]] = {}
    for source_item in cfnew_ipv4_items:
        ip = str(source_item["ip"])
        values = candidate_source_colos.setdefault(ip, [])
        for colo in source_item.get("source_colos") or []:
            if colo not in values:
                values.append(colo)
    print(
        f"IPv4: {len(networks)} networks, {len(candidates)} candidate addresses "
        f"(priority ranges: {', '.join(scan.get('priority_ipv4_networks', []))}); TCP 443 only"
    )

    # Stages 1-3: progressively require TCP, verified TLS, and HTTP success.
    failure_reasons: dict[str, int] = {}
    preliminary = run_probe_stages(candidates, config)

    # GeoIP is a practical region label, not proof of the actual edge location.
    geo_candidates = [{"ip": ip} for ip in preliminary]
    enrich_country_info(geo_candidates)
    region_targets = {
        str(code).upper(): int(count)
        for code, count in scan.get(
            "region_target_counts", {"HK": 15, "US": 15, "SG": 10, "JP": 10}
        ).items()
    }
    selected_geo = select_region_candidates(
        geo_candidates,
        region_targets,
        int(scan.get("region_candidate_multiplier", 3)),
        int(scan.get("region_fallback_candidates", 60)),
        list(scan.get("priority_ipv4_networks", [])) + [str(prefix) for prefix in BENCHMARK_PREFIXES[4]],
        int(scan.get("priority_region_candidates_per_network", 30)),
        list(custom_seed_set | wetest_seed_set | cfnew_seed_set | recovery_seed_set),
        int(scan.get("region_exploration_candidates", 120)),
    )
    geo_by_ip = {str(item["ip"]): item for item in geo_candidates}
    selected_ips = [str(item["ip"]) for item in selected_geo]
    # Previously qualified addresses are retested even when the current
    # GeoIP sample would otherwise omit them from the regional retest quota.
    selected_ips = list(dict.fromkeys(
        selected_ips + [ip for ip in recovery_seed_ips if ip in set(preliminary)]
    ))
    selected_ip_set = set(selected_ips)
    priority_selected_counts = {}
    for raw_network in scan.get("priority_ipv4_networks", []):
        network = ipaddress.ip_network(raw_network, strict=False)
        priority_selected_counts[str(network)] = sum(
            1 for ip in selected_ips if ipaddress.ip_address(ip) in network
        )
    seed_selected_count = sum(
        1 for ip in scan.get("custom_ipv4", []) if str(ip) in selected_ip_set
    )
    print(
        "IPv4 region candidate selection: "
        + json.dumps(
            {code: sum(1 for item in selected_geo if item.get("country_code") == code)
             for code in region_targets},
            ensure_ascii=False,
        )
        + f"; fallback={sum(1 for item in selected_geo if item.get('country_code') not in region_targets)}"
        + f"; priority_ranges={json.dumps(priority_selected_counts)}; exact_seeds={seed_selected_count}/8"
    )

    # Stage 4: repeat the complete TLS + HTTP probe for region-selected candidates.
    print(f"IPv4: stability retest for {len(selected_ips)} region-selected candidates")
    results: list[dict[str, Any]] = []
    completed = 0
    with ThreadPoolExecutor(max_workers=int(scan["workers"])) as executor:
        futures = {executor.submit(probe_candidate, ip, 4, config): ip for ip in selected_ips}
        for future in as_completed(futures):
            completed += 1
            try:
                item, reasons = future.result()
                if item is not None:
                    geo = geo_by_ip.get(str(item["ip"]), {})
                    item["country_code"] = geo.get("country_code", "ZZ")
                    item["city"] = geo.get("city", "")
                    item["region_zh"] = geo.get("region_zh", "未知地区")
                    address = ipaddress.ip_address(str(item["ip"]))
                    item["priority_seed"] = str(item["ip"]) in (custom_seed_set | wetest_seed_set | cfnew_seed_set | recovery_seed_set)
                    item["candidate_sources"] = [name for name, ips in candidate_source_ips.items() if str(item["ip"]) in ips]
                    item["priority_local_benchmark"] = "local_benchmark_prefixes" in item["candidate_sources"]
                    item["source_colos"] = candidate_source_colos.get(str(item["ip"]), [])
                    item["priority_ipv4"] = any(
                        address in ipaddress.ip_network(value, strict=False)
                        for value in scan.get("priority_ipv4_networks", [])
                    ) or any(address in prefix for prefix in BENCHMARK_PREFIXES[4]) or item["priority_seed"]
                    results.append(item)
                for reason, count in reasons.items():
                    failure_reasons[reason] = failure_reasons.get(reason, 0) + count
            except Exception as exc:
                reason = f"stability_worker_{type(exc).__name__}"
                failure_reasons[reason] = failure_reasons.get(reason, 0) + 1
                print(f"IPv4 stability error {futures[future]}: {type(exc).__name__}: {exc}")
            if completed % 100 == 0 or completed == len(futures):
                print(f"IPv4 stability progress: {completed}/{len(futures)}; usable={len(results)}")

    print(f"IPv4 failure reasons: {json.dumps(failure_reasons, ensure_ascii=False, sort_keys=True)}")
    run_speed_tests(results, 4, config)
    enrich_colo_info(results, config)
    ranked = sort_and_score(results, scan.get("preferred_country_codes", ["HK", "US", "SG", "JP"]))
    # Do not cap IPv4 by GeoIP country before mainland qualification. GeoIP is
    # approximate for Cloudflare Anycast and this cap was reducing the pool
    # before the already-limited China probe rotation could select candidates.
    print("IPv4 country distribution before China probes: " + json.dumps({
        code: sum(1 for item in ranked if str(item.get("country_code") or "ZZ").upper() == code)
        for code in sorted({str(item.get("country_code") or "ZZ").upper() for item in ranked})
    }, ensure_ascii=False))
    ranked = apply_china_probes(ranked)
    save_ipv4_recovery_seeds(
        [item for item in ranked if _carrier_is_qualified(item, "CM")],
    )
    china_verified = sum(1 for item in ranked if item.get("china_qualified"))
    china_carrier_counts = {
        isp: sum(1 for item in ranked if (item.get("china_carrier_qualified") or {}).get(isp))
        for isp in ("CT", "CU", "CM")
    }
    priority_network_summary = {}
    for raw_network in scan.get("priority_ipv4_networks", []):
        network = ipaddress.ip_network(raw_network, strict=False)
        def in_network(item):
            return ipaddress.ip_address(str(item["ip"])) in network
        priority_network_summary[str(network)] = {
            "selected_for_retest": sum(1 for ip in selected_ips if ipaddress.ip_address(ip) in network),
            "stability_passed": sum(1 for item in results if in_network(item)),
            "china_cm_qualified": sum(1 for item in ranked if in_network(item) and _carrier_is_qualified(item, "CM")),
            "china_cu_cm_qualified": sum(
                1 for item in ranked
                if in_network(item) and item.get("china_mobile_unicom_qualified")
            ),
        }
    seed_set = {str(ip) for ip in scan.get("custom_ipv4", [])}
    priority_seed_summary = {
        "selected_for_retest": sum(1 for ip in selected_ips if ip in seed_set),
        "stability_passed": sum(1 for item in results if str(item["ip"]) in seed_set),
        "china_cm_qualified": sum(1 for item in ranked if str(item["ip"]) in seed_set and _carrier_is_qualified(item, "CM")),
        "china_cu_cm_qualified": sum(
            1 for item in ranked
            if str(item["ip"]) in seed_set and item.get("china_mobile_unicom_qualified")
        ),
    }
    print("IPv4 priority verification summary: " + json.dumps({
        "ranges": priority_network_summary, "exact_seeds": priority_seed_summary
    }, ensure_ascii=False))
    region_counts: dict[str, int] = {}
    colo_counts: dict[str, int] = {}
    china_edge_region_counts: dict[str, int] = {}
    china_edge_region_qualified_counts: dict[str, int] = {}
    for item in ranked:
        code = str(item.get("country_code") or "ZZ")
        region_counts[code] = region_counts.get(code, 0) + 1
        colo = str(item.get("colo") or "")
        if colo:
            colo_counts[colo] = colo_counts.get(colo, 0) + 1
        edge_region = str(item.get("china_edge_region") or "")
        if edge_region:
            china_edge_region_counts[edge_region] = china_edge_region_counts.get(edge_region, 0) + 1
            if _carrier_is_qualified(item, "CM"):
                china_edge_region_qualified_counts[edge_region] = (
                    china_edge_region_qualified_counts.get(edge_region, 0) + 1
                )
    top_n = [int(value) for value in scan["top_n"]]
    write_family_outputs(4, ranked, top_n)

    return {
        "family": "ipv4",
        "status": "ok" if china_verified else "no_domestic_qualified_ip",
        "egress_check": egress,
        "network_count": len(networks),
        "candidate_count": len(candidates),
        "candidate_sources": {
            name: {
                "candidate_count": len(ips),
                "http_pass_count": len(ips.intersection(preliminary)),
                "selected_for_retest": len(ips.intersection(selected_ip_set)),
                "stability_passed": sum(1 for item in results if str(item["ip"]) in ips),
                "china_cm_qualified": sum(1 for item in ranked if str(item["ip"]) in ips and _carrier_is_qualified(item, "CM")),
                "china_cu_cm_qualified": sum(
                    1 for item in ranked
                    if str(item["ip"]) in ips and item.get("china_mobile_unicom_qualified")
                ),
            }
            for name, ips in candidate_source_ips.items()
        },
        "wetest_source": wetest_metadata,
        "cfnew_ipv4_source": cfnew_ipv4_metadata,
        "preliminary_pass_count": len(preliminary),
        "tcp_tls_http_pass_count": len(preliminary),
        "usable_count": len(results),
        "speed_tested_count": sum(1 for item in results if item["speed_tested"]),
        "china_verified_count": china_verified,
        "china_qualified_count": china_verified,
        "china_three_carrier_qualified_count": sum(1 for item in ranked if item.get("china_three_carrier_qualified")),
        "china_carrier_counts": china_carrier_counts,
        "china_probe_isps": ["CT", "CU", "CM"],
        "priority_ipv4": priority_network_summary,
        "local_benchmark_prefixes": {
            "configured": len(BENCHMARK_PREFIXES[4]),
            "candidate_count": len(local_benchmark_ips),
            "selected_for_retest": sum(1 for ip in selected_ips if ip in local_benchmark_ips),
            "stability_passed": sum(1 for item in results if str(item["ip"]) in local_benchmark_ips),
            "china_cm_qualified": sum(1 for item in ranked if str(item["ip"]) in local_benchmark_ips and _carrier_is_qualified(item, "CM")),
            "china_cu_cm_qualified": sum(1 for item in ranked if str(item["ip"]) in local_benchmark_ips and item.get("china_mobile_unicom_qualified")),
            "china_probe_selected_this_run": sum(1 for item in ranked if str(item["ip"]) in local_benchmark_ips and item.get("china_probe_selected_this_run")),
            "china_probe_selected_and_cm_qualified": sum(1 for item in ranked if str(item["ip"]) in local_benchmark_ips and item.get("china_probe_selected_this_run") and _carrier_is_qualified(item, "CM")),

            "sampling_ratio": float(scan.get("benchmark_sample_ratio", 0.65)),
        },
        "priority_exact_seeds": priority_seed_summary,
        "domestic_gate": {
            "primary_carrier": "CM",
            "primary_required_carriers": ["CM"],
            "independent_carrier_subscriptions": ["CM", "CU", "CT"],
            "dual_carrier_requires": ["CM", "CU"],
            "min_successful_probes_per_isp": 2,
            "max_median_tcp_rtt_ms": 300,
            "three_carrier_is_bonus": True,
        },
        "ranked_count": china_verified,
        "region_targets": region_targets,
        "region_exploration_candidates": int(scan.get("region_exploration_candidates", 120)),
        "region_exploration_selected": sum(1 for item in selected_geo if item.get("region_exploration_sample")),
        "region_counts": region_counts,
        "colo_counts": colo_counts,
        "china_probe_edge_region_counts": china_edge_region_counts,
        "china_probe_edge_region_qualified_counts": china_edge_region_qualified_counts,
        "geoip_note": "GeoIP is approximate; general region subscriptions require China Mobile qualification and at least two distinct mainland-probe observations of a matching Cloudflare colo. China Unicom and dual-carrier Hong Kong lists are independently qualified. One Anycast IP may appear in multiple region files when routes differ.",
        "top_ip": next((item["ip"] for item in ranked if item.get("china_qualified")), None),
        "failure_reasons": failure_reasons,
        "output_dir": "output/ipv4/",
        "subscription_format": "IPv4:443",
    }


def main() -> None:
    config = load_config()
    scan = config["scan"]
    OUTPUT.mkdir(parents=True, exist_ok=True)
    summary: dict[str, Any] = {
        "project": "Cloudflare-IP-Auto",
        "version": "4.0",
        "generated_at": utc_now(),
        "schedule": "primary: 17 3,7,11,15,19,23 * * * UTC; watchdog: */15 * * * * UTC (dispatch scan only when summary age >= 4h15m; skips when a scan is already queued or running)",
        "ip_family": "IPv4 + IPv6 domestic carrier verification",
        "ports": [443],
        "families": {},
    }

    # Run IPv4 first: it is the primary subscription and includes eight exact
    # user-supplied seed IPs. Preserve Globalping credits for those probes before
    # the smaller IPv6 pool can consume the shared quota.
    try:
        summary["families"]["ipv4"] = run_ipv4(config)
    except Exception as exc:
        message = f"{type(exc).__name__}: {exc}"
        print(f"IPv4 scan failed: {message}")
        summary["families"]["ipv4"] = {"family": "ipv4", "status": "scan_failed", "error": message}
        write_json(OUTPUT / "summary.json", summary)
        raise

    # Carry forward HKG candidates with real historical probe evidence, not
    # only addresses that already passed the final CU+CM subscription gate.
    # Otherwise a candidate that has one useful carrier/colo observation can
    # disappear from the next run before it has a chance to complete validation.
    previous_ipv6_candidates: list[dict[str, Any]] = []
    previous_ipv6_path = OUTPUT / "ipv6" / "all.json"
    try:
        previous_rows = json.loads(previous_ipv6_path.read_text(encoding="utf-8"))
        if isinstance(previous_rows, list):
            for row in previous_rows:
                if not isinstance(row, dict):
                    continue
                sources = row.get("source") or []
                if isinstance(sources, str):
                    sources = [sources]
                source_colos = row.get("source_colos") or []
                if isinstance(source_colos, str):
                    source_colos = [source_colos]
                colo_counts = ((row.get("china_probe") or {}).get("colo_counts") or {})
                has_hkg_evidence = (
                    "HKG" in {str(value).upper() for value in source_colos}
                    or int(colo_counts.get("HKG", 0) or 0) >= 1
                    or "independent-multiregion-hkg" in sources
                    or "hkg-positive-prefix-sample" in sources
                )
                if has_hkg_evidence:
                    previous_ipv6_candidates.append(row)
    except (OSError, ValueError, TypeError):
        pass

    # IPv6 uses its reserved share of Globalping credits; the healthy-quota
    # default allows up to twenty-four IPv6 measurements after the IPv4 scan.
    from .ipv6_sources import collect_ipv6_candidates

    hostmonit_candidates: list[dict[str, Any]] = []
    hostmonit_metadata: dict[str, Any] = {}
    ipv6_candidates: list[dict[str, Any]] = []
    ipv6_ranked: list[dict[str, Any]] = []
    ipv6_metadata: dict[str, Any] = {}
    ipv6_error: str | None = None
    try:
        try:
            hostmonit_candidates, hostmonit_metadata = fetch_hostmonit_ipv6()
        except Exception as exc:
            hostmonit_metadata = {
                "source": "HostMonit",
                "source_errors": {"HostMonit": f"{type(exc).__name__}: {exc}"},
                "candidate_count": 0,
            }
            print(f"HostMonit IPv6 source unavailable: {type(exc).__name__}: {exc}")

        ipv6_candidates, ipv6_metadata = collect_ipv6_candidates(
            hostmonit_candidates, previous_ipv6_candidates
        )
        for candidate in ipv6_candidates:
            sources = candidate.get("source") or []
            candidate["priority_history"] = "previously_qualified" in sources
            candidate["priority_local_benchmark"] = (
                "local-benchmark-prefix-sample" in sources
            )
            # Exact provenance is needed to prioritize learned HKG-positive
            # prefixes ahead of generic regional hints during mainland probing.
            candidate["priority_hkg_prefix_sample"] = (
                "hkg-positive-prefix-sample" in sources
            )
        ipv6_metadata["hostmonit"] = hostmonit_metadata
        from .china_probe import FOCUS_COLO_CODES
        ipv6_metadata["source_colo_hint_counts"] = {
            code: sum(
                1 for candidate in ipv6_candidates
                if code in set(str(value).upper() for value in (candidate.get("source_colos") or []))
            )
            for code in sorted(FOCUS_COLO_CODES)
        }
        ipv6_metadata["focus_region_candidate_count"] = sum(
            1 for candidate in ipv6_candidates
            if set(str(value).upper() for value in (candidate.get("source_colos") or []))
            & FOCUS_COLO_CODES
        )
        enrich_country_info(ipv6_candidates)
        ipv6_country_candidates = select_country_top_candidates(
            ipv6_candidates, int(scan.get("country_top_n", 50))
        )
        ipv6_metadata["country_top_n"] = int(scan.get("country_top_n", 50))
        ipv6_metadata["country_candidate_counts"] = {
            code: sum(1 for item in ipv6_candidates if str(item.get("country_code") or "ZZ").upper() == code)
            for code in sorted({str(item.get("country_code") or "ZZ").upper() for item in ipv6_candidates})
        }
        ipv6_metadata["country_selected_counts"] = {
            code: sum(1 for item in ipv6_country_candidates if str(item.get("country_code") or "ZZ").upper() == code)
            for code in sorted({str(item.get("country_code") or "ZZ").upper() for item in ipv6_country_candidates})
        }
        ipv6_ranked = apply_china_probes(ipv6_country_candidates, ip_version=6)
    except Exception as exc:
        ipv6_error = f"{type(exc).__name__}: {exc}"
        ipv6_metadata = {
            "source_errors": {"pipeline": ipv6_error},
            "candidate_count": 0,
            "quality_status": "pipeline_failed_no_publication",
        }
        print(f"IPv6 candidate collection or verification failed: {ipv6_error}")

    # Publish IPv6 only after IPv4 files exist; otherwise the later IPv4 writer
    # could overwrite the IPv6 entries just merged into the dual-stack files.
    write_ipv6_source_outputs(ipv6_candidates, ipv6_ranked, ipv6_metadata)

    if ipv6_error:
        summary["families"]["ipv6"] = {
            "family": "ipv6",
            "status": "pipeline_failed",
            "error": ipv6_error,
            "candidate_count": 0,
            "qualified_count": 0,
            "note": "IPv6 subscriptions were cleared because fresh domestic verification did not complete.",
        }
    else:
        ipv6_qualified = [item for item in ipv6_ranked if item.get("china_qualified")]
        carrier_counts = {
            isp: sum(1 for item in ipv6_ranked if (item.get("china_carrier_qualified") or {}).get(isp))
            for isp in ("CT", "CU", "CM")
        }
        summary["families"]["ipv6"] = {
            "family": "ipv6",
            "status": "ok" if ipv6_qualified else "no_domestic_qualified_ip",
            "sources": ipv6_metadata.get("sources", []),
            "source_counts": ipv6_metadata.get("source_counts", {}),
            "hong_kong_multiregion": ipv6_metadata.get("hong_kong_multiregion", {}),
            "hong_kong_hkg_candidates_retained": ipv6_metadata.get("hong_kong_hkg_candidates_retained", 0),
            "source_errors": ipv6_metadata.get("source_errors", {}),
            "previously_qualified_count": sum(
                1 for item in ipv6_candidates
                if "previously_qualified" in item.get("source", [])
            ),
            "candidate_count": len(ipv6_candidates),
            "country_top_n": int(scan.get("country_top_n", 50)),
            "country_candidate_counts": ipv6_metadata.get("country_candidate_counts", {}),
            "country_selected_counts": ipv6_metadata.get("country_selected_counts", {}),
            "qualified_count": len(ipv6_qualified),
            "mobile_qualified_count": len(ipv6_qualified),
            "unicom_qualified_count": carrier_counts.get("CU", 0),
            "dual_carrier_qualified_count": sum(1 for item in ipv6_ranked if item.get("china_mobile_unicom_qualified")),
            "primary_subscription_carrier": "CM",
            "carrier_qualified_counts": carrier_counts,
            "domestic_gate": {
                 "primary_carrier": "CM",
                "primary_required_carriers": ["CM"],
                "dual_carrier_requires": ["CM", "CU"],
                "min_successful_probes_per_isp": 2,
                "max_median_tcp_rtt_ms": 300,
                "three_carrier_is_bonus": True,
            },
            "output_dir": "output/ipv6/",
            "subscription_files": ["china-ct.txt", "china-cu.txt", "china-cm.txt", "china-cu-cm.txt"],
            "subscription_format": "[IPv6]:443",
            "three_carrier_qualified_count": sum(1 for item in ipv6_ranked if item.get("china_three_carrier_qualified")),
            "probe_policy": {
                "measurement_cap": 30,
                # Expanded HKG mode targets 60% local samples to fund up to
                # eight HKG probes; non-expanded mode retains the 75% target.
                "local_benchmark_target_share_percent": 60,
                "local_benchmark_nonexpanded_share_percent": 75,
                "local_benchmark_minimum_prefix_coverage": 13,
                "regional_focus_max_slots": 8,
                "regional_focus_preferred_colos": ["HKG"],
                "regional_focus_expansion_min_candidates": 6,
                "regional_focus_expansion_min_budget": 20,
                "broad_exploration_reserve_slots": 2,
            },
            "probe_selection": {
                "selected_this_run": sum(1 for item in ipv6_ranked if item.get("china_probe_selected_this_run")),
                "local_benchmark_selected_count": sum(
                    1 for item in ipv6_ranked
                    if item.get("china_probe_selected_this_run")
                    and item.get("china_probe_selection_reason") == "local_benchmark"
                ),
                "local_benchmark_selected_share_percent": round(
                    100 * sum(
                        1 for item in ipv6_ranked
                        if item.get("china_probe_selected_this_run")
                        and item.get("china_probe_selection_reason") == "local_benchmark"
                    ) / max(1, sum(1 for item in ipv6_ranked if item.get("china_probe_selected_this_run")))
                ),
                # Count the regional lane by the reason it was selected.
                # A local benchmark candidate can also carry a regional hint;
                # counting every selected hinted IP here inflated this metric.
                "focus_region_selected": sum(
                    1 for item in ipv6_ranked
                    if item.get("china_probe_selected_this_run")
                    and item.get("china_probe_selection_reason") in ("focus_region", "hkg_prefix_sample")
                ),
                # Source-colo hints are discovery metadata, NOT proof that
                # mainland carriers actually reach HKG. Keep the three counts
                # separate so the report cannot confuse candidate selection
                # with observed carrier routing.
                "hkg_source_hint_selected_count": sum(
                    1 for item in ipv6_ranked
                    if item.get("china_probe_selected_this_run")
                    and "HKG" in {str(value).upper() for value in (item.get("source_colos") or [])}
                ),
                "hkg_probe_scheduled_counts": {
                    isp: sum(
                        1 for item in ipv6_ranked
                        if item.get("china_probe_selected_this_run")
                        and item.get("china_probe_carrier_selected_this_run") == isp
                        and "HKG" in {str(value).upper() for value in (item.get("source_colos") or [])}
                    )
                    for isp in ("CU", "CM")
                },
                "hkg_mainland_observed_ip_counts": {
                    isp: sum(
                        1 for item in ipv6_ranked
                        if int(((item.get("china_probe") or {}).get("carrier_colo_counts") or {}).get(isp, {}).get("HKG") or 0) >= 2
                    )
                    for isp in ("CU", "CM")
                },
                "hkg_dual_carrier_observed_ip_count": sum(
                    1 for item in ipv6_ranked
                    if bool((item.get("china_probe") or {}).get("hkg_dual_carrier_verified"))
                ),
                "regional_hint_candidates": sum(1 for item in ipv6_ranked if item.get("priority_focus_region")),
                "selection_reasons": {
                    reason: sum(1 for item in ipv6_ranked if item.get("china_probe_selection_reason") == reason)
                    for reason in (
                        "exact_seed", "local_benchmark", "hkg_prefix_sample",
                        "focus_region", "regional_history", "history_refresh",
                        "general_exploration",
                    )
                },
            },
            "note": "IPv6 uses up to 30 Globalping measurements per run when quota permits. Local benchmark prefixes are China Mobile-origin evidence and receive first priority. HKG source-colo metadata is discovery-only, not proof of mainland routing. Hong Kong carrier counts report independently observed mainland probe results; each carrier requires its own distinct successful HKG observations and normal quality gates.",
        }

    write_json(OUTPUT / "summary.json", summary)
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()