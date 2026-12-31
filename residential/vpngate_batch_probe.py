from __future__ import annotations

import ipaddress
import json
import os
import shutil
import tempfile
import time
from pathlib import Path
from typing import Any

from residential.vpngate_collector import fetch_payload, is_known_official_relay, parse_vpngate_csv
from residential.vpngate_failure_cooldown import load_cooling_down_relay_ips
from residential.vpngate_tunnel_probe import (
    _authentication_modes,
    _probe_one_candidate,
    extract_safe_profile,
    load_verified_relay_ips,
    resolve_probe_hosts,
    _run,
)


def run_batch(inventory_path: Path = Path("residential/data/vpngate-candidates.json")) -> dict[str, Any]:
    if os.geteuid() != 0:
        raise RuntimeError("tunnel probe must run as root on the isolated GitHub-hosted runner")
    if not shutil.which("openvpn") or not shutil.which("curl") or not shutil.which("ip"):
        raise RuntimeError("openvpn, curl, and iproute2 must be installed")

    inventory = json.loads(inventory_path.read_text(encoding="utf-8"))
    inventory_rows = inventory.get("candidates", [])
    if not isinstance(inventory_rows, list):
        raise RuntimeError("VPN Gate candidate inventory has an invalid candidates list")
    inventory_by_ip: dict[str, dict[str, Any]] = {}
    for row in inventory_rows:
        try:
            address = str(ipaddress.ip_address(row["ip"]))
        except (KeyError, ValueError, TypeError):
            continue
        inventory_by_ip.setdefault(address, row)

    records = parse_vpngate_csv(fetch_payload())
    live_by_ip: dict[str, dict[str, str]] = {}
    for row in records:
        if is_known_official_relay(row):
            continue
        try:
            address = str(ipaddress.ip_address(row.get("IP", "")))
        except ValueError:
            continue
        live_by_ip[address] = row

    records_by_ip = live_by_ip
    fetched_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    verified = load_verified_relay_ips()
    cooling = load_cooling_down_relay_ips()
    # The fresh VPN Gate API is authoritative for this one-pass sweep.
    # The saved inventory may be stale; it is used only to enrich metadata
    # and to report candidates that have disappeared from the live listing.
    candidates = sorted(
        live_by_ip,
        key=lambda ip: (
            -int(float(live_by_ip[ip].get("Score") or 0)),
            ip,
        ),
    )

    attempted: list[dict[str, Any]] = []
    failures: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    not_listed: list[dict[str, Any]] = []
    eligible: list[str] = []

    for ip in candidates:
        # Recheck previously successful relays daily; only active failure cooldowns skip a candidate.
        if ip in cooling:
            skipped.append({"relay_ip": ip, "reason": "active_failure_cooldown"})
        else:
            eligible.append(ip)

    for ip in sorted(set(inventory_by_ip) - set(live_by_ip)):
        not_listed.append({"relay_ip": ip, "reason": "not_present_in_fresh_live_vpngate_api"})

    resolved = resolve_probe_hosts()
    default_routes_before = _run(["ip", "-4", "route", "show", "default"])
    with tempfile.TemporaryDirectory(prefix="vpngate-batch-") as temp_dir:
        root = Path(temp_dir)
        for index, relay_ip in enumerate(eligible, start=1):
            print(f"VPN Gate batch candidate {index}/{len(eligible)}: {relay_ip}", flush=True)
            try:
                profile = extract_safe_profile(records, relay_ip)
                profile_requires_auth = any(
                    line.strip().lower().startswith("auth-user-pass")
                    for line in profile.splitlines()
                    if line.strip() and not line.lstrip().startswith(("#", ";"))
                )
                candidate_failures: list[dict[str, Any]] = []
                success: dict[str, Any] | None = None
                for auth_index, use_credentials in enumerate(_authentication_modes(profile_requires_auth), start=1):
                    auth_mode = "vpn/vpn" if use_credentials else "no credentials"
                    try:
                        success = _probe_one_candidate(
                            relay_ip, records, resolved, default_routes_before, root,
                            index * 2 + auth_index, auth_required_override=use_credentials,
                        )
                        success.update({
                            "validated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                            "validation_level": "tunnel_verified",
                            "residential_status": "unverified",
                            "country": inventory_by_ip.get(relay_ip, {}).get("country_name") or records_by_ip[relay_ip].get("CountryLong"),
                            "country_code": inventory_by_ip.get(relay_ip, {}).get("country_code") or records_by_ip[relay_ip].get("CountryShort"),
                            "network_org": inventory_by_ip.get(relay_ip, {}).get("asn_name") or records_by_ip[relay_ip].get("Operator"),
                        })
                        break
                    except Exception as exc:
                        message = str(exc)
                        category = message.split(":", 1)[0] if ":" in message else "probe_failed"
                        failure = {
                            "relay_ip": relay_ip,
                            "auth_mode": auth_mode,
                            "failure_category": category,
                            "diagnostic": message[:1200],
                        }
                        candidate_failures.append(failure)
                        if category != "authentication_rejected":
                            break
                if success is not None:
                    attempted.append(success)
                    print(f"Candidate {relay_ip}: tunnel verified; residential status remains unverified.", flush=True)
                else:
                    failures.extend(candidate_failures)
                    attempted.append({
                        "relay_ip": relay_ip,
                        "status": "failed",
                        "failure_category": candidate_failures[-1]["failure_category"] if candidate_failures else "probe_failed",
                    })
            except Exception as exc:
                message = str(exc)
                category = message.split(":", 1)[0] if ":" in message else "probe_failed"
                failures.append({"relay_ip": relay_ip, "failure_category": category, "diagnostic": message[:1200]})
                attempted.append({"relay_ip": relay_ip, "status": "failed", "failure_category": category})
            if index < len(eligible):
                time.sleep(2)

    return {
        "schema_version": 1,
        "status": "batch_completed",
        "attempted_at": fetched_at,
        "candidate_selection": {
            "mode": "one_pass_over_fresh_live_vpngate_api",
            "inventory_candidate_count": len(inventory_by_ip),
            "live_candidate_count": len(candidates),
            "fresh_live_api_candidate_count": len(live_by_ip),
            "eligible_attempt_count": len(eligible),
            "previously_verified_retested_count": sum(ip in verified for ip in eligible),
            "cooldown_skipped_count": sum(item["reason"] == "active_failure_cooldown" for item in skipped),
            "not_listed_count": len(not_listed),
        },
        "attempted_candidates": attempted,
        "successful_results": [item for item in attempted if item.get("status") == "connected_and_verified"],
        "failed_candidates": failures,
        "skipped_candidates": skipped,
        "not_listed_candidates": not_listed,
        "residential_status": "unverified",
        "note": "Daily one-pass sweep. Previously verified live relays are rechecked; active failure cooldowns are skipped. Tunnel success is not proof of residential identity.",
    }


def main() -> int:
    import argparse
    parser = argparse.ArgumentParser(description="One-pass tunnel verification of the current VPN Gate project inventory.")
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    result = run_batch()
    path = Path(args.output)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temp.replace(path)
    print(json.dumps(result["candidate_selection"], ensure_ascii=False), flush=True)
    print(f"Batch complete: {len(result['successful_results'])} tunnel-verified, {len(result['failed_candidates'])} failures, {len(result['skipped_candidates'])} skipped, {len(result['not_listed_candidates'])} no longer listed.", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
