from __future__ import annotations

import argparse
import ipaddress
import json
import os
import re
import shutil
import signal
import shlex
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

from residential.vpngate_collector import fetch_payload, parse_vpngate_csv
from residential.vpngate_profile_preflight import (
    extract_safe_profile,
    select_country_candidate,
)


PROBE_HOSTS = ("api.ipify.org", "ipinfo.io")


def resolve_probe_hosts(hosts: tuple[str, ...] = PROBE_HOSTS) -> dict[str, str]:
    """Resolve fixed HTTPS probe hosts before connecting; only their /32 routes enter the tunnel."""
    resolved: dict[str, str] = {}
    for host in hosts:
        addresses = sorted({
            str(ipaddress.ip_address(item[4][0]))
            for item in socket.getaddrinfo(host, 443, socket.AF_INET, socket.SOCK_STREAM)
            if ipaddress.ip_address(item[4][0]).version == 4
        })
        if not addresses:
            raise RuntimeError(f"no IPv4 address resolved for probe host {host}")
        resolved[host] = addresses[0]
    return resolved


def build_probe_profile(validated_profile: str, auth_file: str | None, probe_ips: list[str]) -> str:
    """Constrain routing and enforce server identity while preserving profile auth requirements."""
    lines: list[str] = []
    has_server_eku = False
    for line in validated_profile.splitlines():
        try:
            parts = shlex.split(line, comments=True, posix=True)
        except ValueError as exc:
            raise ValueError("validated profile unexpectedly contains invalid quoting") from exc
        if not parts:
            lines.append(line)
            continue
        directive = parts[0].lower()
        if directive == "auth-user-pass":
            continue
        if directive == "remote-cert-tls" and parts[1:] == ["server"]:
            has_server_eku = True
        lines.append(line)

    if not has_server_eku:
        lines.append("remote-cert-tls server")
    # VPN Gate relay certificates use this common name; fail closed on a mismatch.
    lines.append("verify-x509-name opengw.net name")

    for address in probe_ips:
        ip = ipaddress.ip_address(address)
        if ip.version != 4 or not ip.is_global:
            raise ValueError("probe route targets must be public IPv4 addresses")
        lines.append(f"route {ip} 255.255.255.255")
    lines.append("route-nopull")
    if auth_file is not None:
        lines.extend(("auth-nocache", f"auth-user-pass {auth_file}"))
    return chr(10).join(lines) + chr(10)


def _safe_openvpn_log_tail(path: Path, limit: int = 30) -> str:
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    blocked = ("password", "username", "auth-user-pass", "-----begin", "private key")
    safe = [line for line in lines if not any(token in line.lower() for token in blocked)]
    return chr(10).join(safe[-limit:]) or "(no non-sensitive OpenVPN diagnostics)"


def _run(command: list[str], timeout: int = 15) -> str:
    result = subprocess.run(
        command, check=True, capture_output=True, text=True, timeout=timeout
    )
    return result.stdout.strip()


def _route_device(address: str) -> str:
    output = _run(["ip", "-4", "route", "get", address])
    match = re.search(r"\bdev\s+(\S+)", output)
    if not match:
        raise RuntimeError(f"no route device found for probe target {address}")
    return match.group(1)


def _curl_json(host: str, address: str, interface: str) -> dict[str, Any]:
    raw = _run([
        "curl", "--fail", "--silent", "--show-error",
        "--connect-timeout", "8", "--max-time", "18",
        "--interface", interface,
        "--resolve", f"{host}:443:{address}",
        f"https://{host}/json" if host == "ipinfo.io" else f"https://{host}",
    ], timeout=22)
    if host == "api.ipify.org":
        return {"ip": str(ipaddress.ip_address(raw))}
    data = json.loads(raw)
    data["ip"] = str(ipaddress.ip_address(data["ip"]))
    return data


def run_probe(candidate_ip: str, country: str | None = None) -> dict[str, Any]:
    if os.geteuid() != 0:
        raise RuntimeError("tunnel probe must run as root on the isolated GitHub-hosted runner")
    if not shutil.which("openvpn") or not shutil.which("curl") or not shutil.which("ip"):
        raise RuntimeError("openvpn, curl, and iproute2 must be installed")

    records = parse_vpngate_csv(fetch_payload())
    selected_ip = candidate_ip
    if country:
        selected_ip = select_country_candidate(records, country)
    profile = extract_safe_profile(records, selected_ip)
    auth_required = any(
        shlex.split(line, comments=True, posix=True)[:1] == ["auth-user-pass"]
        for line in profile.splitlines()
        if line.strip() and not line.lstrip().startswith(("#", ";"))
    )
    resolved = resolve_probe_hosts()
    default_routes_before = _run(["ip", "-4", "route", "show", "default"])

    with tempfile.TemporaryDirectory(prefix="vpngate-probe-") as temp_dir:
        root = Path(temp_dir)
        auth_path = root / "auth.txt"
        config_path = root / "client.ovpn"
        auth_modes = [auth_required, not auth_required]
        for attempt_index, use_auth in enumerate(auth_modes):
            auth_file: str | None = None
            if use_auth:
                auth_path.write_text(chr(10).join(("vpn", "vpn")) + chr(10), encoding="ascii")
                os.chmod(auth_path, 0o600)
                auth_file = str(auth_path)
            config = build_probe_profile(profile, auth_file, list(resolved.values()))
            config_path.write_text(config, encoding="utf-8")
            os.chmod(config_path, 0o600)
            log_path = root / f"openvpn-{attempt_index}.log"

            with log_path.open("w+", encoding="utf-8") as log:
                process = subprocess.Popen(
                    ["openvpn", "--config", str(config_path), "--verb", "3"],
                    stdout=log, stderr=subprocess.STDOUT, text=True,
                )
                interface: str | None = None
                auth_failed = False
                try:
                    deadline = time.monotonic() + 75
                    while time.monotonic() < deadline:
                        if process.poll() is not None:
                            log.flush()
                            contents = log_path.read_text(encoding="utf-8", errors="replace")
                            if "AUTH_FAILED" in contents:
                                auth_failed = True
                                break
                            diagnostic = _safe_openvpn_log_tail(log_path)
                            raise RuntimeError(
                                f"OpenVPN exited before tunnel initialization; profile_auth={auth_required}; sanitized log tail:{chr(10)}{diagnostic}"
                            )
                        log.flush()
                        contents = log_path.read_text(encoding="utf-8", errors="replace")
                        device_match = re.search(r"TUN/TAP device (tun[0-9]+) opened", contents)
                        if "Initialization Sequence Completed" in contents and device_match:
                            interface = device_match.group(1)
                            break
                        time.sleep(1)

                    if auth_failed:
                        if attempt_index == 0:
                            print("VPN Gate rejected the first documented auth mode; trying the alternate mode once.", flush=True)
                            continue
                        raise RuntimeError("VPN Gate rejected both documented OpenVPN auth modes (vpn/vpn and no credentials)")
                    if not interface:
                        diagnostic = _safe_openvpn_log_tail(log_path)
                        raise RuntimeError(
                            f"timed out waiting for OpenVPN tunnel initialization; sanitized log tail:{chr(10)}{diagnostic}"
                        )

                    default_routes_after = _run(["ip", "-4", "route", "show", "default"])
                    if default_routes_after != default_routes_before:
                        raise RuntimeError("default route changed; refusing to send probe traffic")

                    devices = {
                        host: _route_device(address) for host, address in resolved.items()
                    }
                    if any(device != interface for device in devices.values()):
                        raise RuntimeError(f"probe route escaped tunnel interface: {devices}")

                    ipify = _curl_json("api.ipify.org", resolved["api.ipify.org"], interface)
                    ipinfo = _curl_json("ipinfo.io", resolved["ipinfo.io"], interface)
                    if ipify["ip"] != ipinfo["ip"]:
                        raise RuntimeError("independent exit-IP checks disagreed")

                    return {
                        "status": "connected_and_verified",
                        "auth_required_by_profile": auth_required,
                        "auth_mode": "vpn/vpn" if use_auth else "no credentials",
                        "relay_ip": selected_ip,
                        "relay_port": next(
                            (part for line in profile.splitlines() if line.lower().startswith("remote ")
                             for part in line.split()[2:3]), None
                        ),
                        "tunnel_interface": interface,
                        "exit_ip": ipify["ip"],
                        "exit_matches_relay": ipify["ip"] == selected_ip,
                        "country": ipinfo.get("country"),
                        "region": ipinfo.get("region"),
                        "city": ipinfo.get("city"),
                        "network_org": ipinfo.get("org"),
                        "hostname": ipinfo.get("hostname"),
                        "probe_routes": devices,
                        "default_route_unchanged": True,
                    }
                finally:
                    if process.poll() is None:
                        process.send_signal(signal.SIGTERM)
                        try:
                            process.wait(timeout=8)
                        except subprocess.TimeoutExpired:
                            process.kill()
                            process.wait(timeout=5)
                    log.flush()

    raise RuntimeError("no authentication mode established the tunnel")

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Connect to one VPN Gate volunteer relay and verify its real tunnel egress."
    )
    selection = parser.add_mutually_exclusive_group(required=True)
    selection.add_argument("--ip", help="Exact current VPN Gate candidate IP")
    selection.add_argument("--country", help="Choose one highest-scoring current candidate by ISO country code")
    parser.add_argument("--output", help="Optional path for a machine-readable validation result")
    args = parser.parse_args(argv)
    result = run_probe(args.ip or "", args.country)
    result["validated_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    result["validation_level"] = "tunnel_verified"
    result["residential_status"] = "unverified"
    rendered = json.dumps(result, ensure_ascii=False, indent=2) + "\\n"
    if args.output:
        output_path = Path(args.output)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        temporary_path = output_path.with_suffix(output_path.suffix + ".tmp")
        temporary_path.write_text(rendered, encoding="utf-8")
        temporary_path.replace(output_path)
    print(rendered, end="")
    print("Temporary profile and credentials were removed after the probe.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"VPN Gate tunnel probe failed: {exc}", file=sys.stderr)
        raise SystemExit(1)
