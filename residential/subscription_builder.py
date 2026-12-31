from __future__ import annotations

import argparse
import ipaddress
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

from residential.vpngate_collector import fetch_payload, is_known_official_relay, parse_vpngate_csv
from residential.vpngate_profile_preflight import extract_safe_profile

MAX_SAMPLE_AGE_HOURS = 36.0
MIN_TRIAL_DOWNLOAD_MBPS = 2.0
MAX_TRIAL_REQUEST_FAILURE_PCT = 20.0


def _timestamp(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed.astimezone(timezone.utc) if parsed.tzinfo else None


def eligible_trial_samples(relay_ip: str, tests: Any, now: datetime) -> list[dict[str, Any]]:
    """A provisional gate; this does not establish residential identity. Daily runs rebuild from fresh live relays."""
    try:
        relay_ip = str(ipaddress.ip_address(relay_ip))
    except ValueError:
        return []
    if not isinstance(tests, list):
        return []
    cutoff = now - timedelta(hours=MAX_SAMPLE_AGE_HOURS)
    eligible = []
    for sample in tests:
        if not isinstance(sample, dict):
            continue
        if sample.get("authorized") is not True or sample.get("test_type") != "protocol_tunnel":
            continue
        if sample.get("protocol") != "openvpn" or sample.get("success") is not True:
            continue
        if sample.get("exit_ip_verified") is not True:
            continue
        try:
            exit_ip = str(ipaddress.ip_address(sample.get("exit_ip", "")))
            speed = float(sample.get("download_mbps"))
            failure = float(sample.get("request_failure_pct"))
            latency = float(sample.get("latency_ms"))
        except (TypeError, ValueError):
            continue
        tested_at = _timestamp(sample.get("tested_at"))
        if exit_ip != relay_ip or tested_at is None or not cutoff <= tested_at <= now:
            continue
        if speed < MIN_TRIAL_DOWNLOAD_MBPS or not 0 <= failure <= MAX_TRIAL_REQUEST_FAILURE_PCT or latency < 0:
            continue
        eligible.append({
            "tested_at": tested_at,
            "download_mbps": speed,
            "request_failure_pct": failure,
            "latency_ms": latency,
        })
    return sorted(eligible, key=lambda item: item["tested_at"])


def build_trial_subscription(
    quality_ledger: dict[str, Any],
    live_records: list[dict[str, str]],
    now: datetime | None = None,
    profile_loader: Callable[[list[dict[str, str]], str], str] = extract_safe_profile,
) -> dict[str, Any]:
    now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    records = quality_ledger.get("records", {})
    if not isinstance(records, dict):
        raise ValueError("quality ledger records must be an object")
    live_by_ip = {}
    for row in live_records:
        if is_known_official_relay(row):
            continue
        try:
            ip = str(ipaddress.ip_address(row.get("IP", "")))
        except ValueError:
            continue
        live_by_ip[ip] = row

    profiles = []
    for raw_ip, record in records.items():
        if not isinstance(record, dict):
            continue
        try:
            ip = str(ipaddress.ip_address(raw_ip))
        except ValueError:
            continue
        live = live_by_ip.get(ip)
        if live is None:
            continue
        samples = eligible_trial_samples(ip, record.get("tests"), now)
        if not samples:
            continue
        latest = samples[-1]
        try:
            profile = profile_loader(live_records, ip)
        except (ValueError, RuntimeError):
            continue
        profiles.append({
            "relay_ip": ip,
            "exit_ip": ip,
            "ip_version": ipaddress.ip_address(ip).version,
            "country": live.get("CountryLong") or None,
            "country_code": live.get("CountryShort") or None,
            "operator": live.get("Operator") or None,
            "status": "trial",
            "label": "家宽候选·试用（住宅身份未核实）",
            "protocol": "OpenVPN",
            "validated_at": latest["tested_at"].isoformat().replace("+00:00", "Z"),
            "latency_ms": round(latest["latency_ms"], 2),
            "download_mbps": round(latest["download_mbps"], 2),
            "https_request_failure_pct": round(latest["request_failure_pct"], 2),
            "residential_identity": "unverified",
            "profile": profile,
        })
    profiles.sort(key=lambda item: (-item["download_mbps"], item["latency_ms"], item["relay_ip"]))
    return {
        "schema_version": 1,
        "generated_at": now.isoformat().replace("+00:00", "Z"),
        "purpose": "Independent OpenVPN trial subscription; never mixed with Cloudflare edge-IP subscription.",
        "trial_count": len(profiles),
        "stable_count": 0,
        "trial_gate": {
            "minimum_download_mbps": MIN_TRIAL_DOWNLOAD_MBPS,
            "maximum_https_request_failure_pct": MAX_TRIAL_REQUEST_FAILURE_PCT,
            "maximum_sample_age_hours": MAX_SAMPLE_AGE_HOURS,
            "minimum_fresh_successful_samples": 1,
            "note": "Trial status is provisional. Residential identity is unverified; stable status requires multi-day quality evidence and separate residential review.",
        },
        "profiles": profiles,
    }


def write_trial_subscription(publication: dict[str, Any], output_dir: Path) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    index_profiles = []
    for item in publication["profiles"]:
        filename = re.sub(r"[^0-9A-Za-z.-]", "-", item["relay_ip"]) + ".ovpn"
        header = (
            f"# {item['label']}\n"
            f"# Protocol: OpenVPN\n"
            f"# Relay/exit: {item['relay_ip']}\n"
            f"# Country: {item.get('country') or 'Unknown'}\n"
            f"# Last validated (UTC): {item['validated_at']}\n"
            f"# GitHub-runner HTTPS latency: {item['latency_ms']} ms (not China Mobile end-to-end RTT)\n"
            f"# Download: {item['download_mbps']} Mbps; HTTPS request failures: {item['https_request_failure_pct']}%\n"
            "# Residential identity: UNVERIFIED; volunteer relay, trial only.\n"
        )
        (output_dir / filename).write_text(header + item["profile"].lstrip(), encoding="utf-8")
        index_profiles.append({key: value for key, value in item.items() if key != "profile"} | {"profile_file": filename})
    index = {key: value for key, value in publication.items() if key != "profiles"}
    index["profiles"] = index_profiles
    (output_dir / "index.json").write_text(json.dumps(index, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    readme = (
        "# 独立家宽候选 OpenVPN 试用订阅\n\n"
        "本目录与 Cloudflare IP 订阅完全分离。每个 .ovpn 文件是一个独立 VPN Gate OpenVPN 配置。\n\n"
        "## 状态说明\n\n"
        "- 家宽候选·试用：近期至少一次真实 OpenVPN 隧道成功、出口 IP 独立核验一致，下载速度达到门槛且 HTTPS 请求失败率受控。\n"
        "- 住宅身份未核实：VPN Gate 是志愿者中继网络；连接成功或 ASN 信息都不能证明住宅宽带身份。\n"
        "- 稳定：需要跨日多次质量样本，并通过独立住宅证据审核；未满足前不会列入稳定订阅。\n\n"
        "## 导入说明\n\n"
        "在支持 OpenVPN 的客户端中逐个导入 .ovpn 文件。若客户端询问 VPN Gate 公共账号，用户名和密码均为 vpn。公共志愿者节点可能随时离线或撤回。\n\n"
        "## 测速说明\n\n"
        "延迟和下载数据来自 GitHub Actions 测试环境，只用于初筛，不代表中国移动九江本地网络的实际体验。延迟是 HTTPS 请求耗时，不是 ICMP RTT；请求失败率也不是丢包率。\n"
    )
    (output_dir / "README.md").write_text(readme, encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Build a separate annotated OpenVPN trial subscription.")
    parser.add_argument("--quality-ledger", type=Path, default=Path("residential/data/quality-results.json"))
    parser.add_argument("--output-dir", type=Path, default=Path("residential/output/openvpn-trial"))
    args = parser.parse_args()
    quality = json.loads(args.quality_ledger.read_text(encoding="utf-8")) if args.quality_ledger.exists() else {"records": {}}
    publication = build_trial_subscription(quality, parse_vpngate_csv(fetch_payload()))
    write_trial_subscription(publication, args.output_dir)
    print(f"OpenVPN trial subscription generated: {publication['trial_count']} profiles; 0 stable.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
