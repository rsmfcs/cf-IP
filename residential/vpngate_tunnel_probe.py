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
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

from residential.vpngate_collector import fetch_payload, parse_vpngate_csv
from residential.vpngate_failure_cooldown import load_cooling_down_relay_ips
from residential.vpngate_profile_preflight import (
    extract_safe_profile,
    select_country_candidates,
)


PROBE_HOSTS = ("api.ipify.org", "checkip.amazonaws.com", "speed.cloudflare.com")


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
    if host in {"api.ipify.org", "checkip.amazonaws.com"}:
        return {"ip": str(ipaddress.ip_address(raw))}
    raise ValueError(f"unsupported plain-IP response host: {host}")


def _measure_tunnel_quality(interface: str, resolved: dict[str, str]) -> dict[str, Any]:
    """Run five bounded HTTPS latency requests and one capped 5 MB download."""
    host = "api.ipify.org"
    address = resolved[host]
    samples: list[float] = []
    attempts = 5
    for _ in range(attempts):
        try:
            elapsed = _run([
                "curl", "--fail", "--silent", "--show-error",
                "--connect-timeout", "5", "--max-time", "12",
                "--interface", interface, "--resolve", f"{host}:443:{address}",
                "--output", os.devnull, "--write-out", "%{time_total}",
                f"https://{host}/",
            ], timeout=15)
            samples.append(float(elapsed) * 1000.0)
        except Exception as exc:
            print(f"Latency request failed: {type(exc).__name__}", flush=True)

    download_host = "speed.cloudflare.com"
    download_address = resolved[download_host]
    download_mbps: float | None = None
    download_bytes = 0
    download_seconds = 0.0
    try:
        measured = _run([
            "curl", "--fail", "--silent", "--show-error",
            "--connect-timeout", "8", "--max-time", "35",
            "--max-filesize", "5500000",
            "--interface", interface,
            "--resolve", f"{download_host}:443:{download_address}",
            "--output", os.devnull, "--write-out", "%{size_download} %{time_total}",
            f"https://{download_host}/__down?bytes=5000000",
        ], timeout=38)
        size_text, seconds_text = measured.split()
        download_bytes = int(float(size_text))
        download_seconds = float(seconds_text)
        if download_bytes > 0 and download_seconds > 0:
            download_mbps = download_bytes * 8 / download_seconds / 1_000_000
    except Exception as exc:
        print(f"Bounded download test failed: {type(exc).__name__}", flush=True)

    return {
        "latency_attempts": attempts,
        "latency_successes": len(samples),
        "latency_samples_ms": [round(value, 2) for value in samples],
        "latency_ms": round(statistics.median(samples), 2) if samples else None,
        "request_failure_pct": round((attempts - len(samples)) / attempts * 100, 2),
        "download_url_host": download_host,
        "download_bytes": download_bytes,
        "download_seconds": round(download_seconds, 3),
        "download_mbps": round(download_mbps, 2) if download_mbps is not None else None,
        "download_limit_bytes": 5_000_000,
    }


def _authentication_modes(profile_requires_auth: bool) -> list[bool]:
    """Try the profile-declared mode first, then the alternate VPN Gate auth mode."""
    return [profile_requires_auth, not profile_requires_auth]


def _failure_category(log_contents: str, error: Exception | None = None) -> str:
    upper = log_contents.upper()
    if "AUTH_FAILED" in upper:
        return "authentication_rejected"
    if "TLS ERROR" in upper or "TLS HANDSHAKE FAILED" in upper or "TLS KEY NEGOTIATION FAILED" in upper:
        return "tls_handshake_failed"
    if "CONNECTION TIMED OUT" in upper or "INACTIVITY TIMEOUT" in upper:
        return "connection_timeout"
    if "RETURNED NON-ZERO EXIT STATUS 22" in upper or ("CURL" in upper and "HTTP" in upper):
        return "https_request_failed"
    if error is not None and "timed out" in str(error).lower():
        return "connection_timeout"
    return "openvpn_connection_failed"


def _probe_one_candidate(
    selected_ip: str,
    records: list[dict[str, str]],
    resolved: dict[str, str],
    default_routes_before: str,
    root: Path,
    attempt_index: int,
    auth_required_override: bool | None = None,
) -> dict[str, Any]:
    profile = extract_safe_profile(records, selected_ip)
    auth_required = any(
        shlex.split(line, comments=True, posix=True)[:1] == ["auth-user-pass"]
        for line in profile.splitlines()
        if line.strip() and not line.lstrip().startswith(("#", ";"))
    )
    profile_auth_required = auth_required
    if auth_required_override is not None:
        auth_required = auth_required_override
    auth_path = root / f"auth-{attempt_index}.txt"
    config_path = root / f"client-{attempt_index}.ovpn"
    auth_file: str | None = None
    if auth_required:
        auth_path.write_text("vpn\nvpn\n", encoding="ascii")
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
        try:
            deadline = time.monotonic() + 75
            while time.monotonic() < deadline:
                log.flush()
                contents = log_path.read_text(encoding="utf-8", errors="replace")
                if process.poll() is not None:
                    category = _failure_category(contents)
                    raise RuntimeError(
                        f"{category}: {_safe_openvpn_log_tail(log_path, limit=12)}"
                    )
                device_match = re.search(r"TUN/TAP device (tun[0-9]+) opened", contents)
                if "Initialization Sequence Completed" in contents and device_match:
                    interface = device_match.group(1)
                    break
                time.sleep(1)

            if not interface:
                contents = log_path.read_text(encoding="utf-8", errors="replace")
                category = _failure_category(contents, RuntimeError("connection timed out"))
                raise RuntimeError(
                    f"{category}: {_safe_openvpn_log_tail(log_path, limit=12)}"
                )

            default_routes_after = _run(["ip", "-4", "route", "show", "default"])
            if default_routes_after != default_routes_before:
                raise RuntimeError("default route changed; refusing to send probe traffic")

            devices = {host: _route_device(address) for host, address in resolved.items()}
            if any(device != interface for device in devices.values()):
                raise RuntimeError(f"probe route escaped tunnel interface: {devices}")

            ipify = _curl_json("api.ipify.org", resolved["api.ipify.org"], interface)
            checkip = _curl_json(
                "checkip.amazonaws.com", resolved["checkip.amazonaws.com"], interface
            )
            if ipify["ip"] != checkip["ip"]:
                raise RuntimeError("independent exit-IP checks disagreed")

            quality = _measure_tunnel_quality(interface, resolved)

            return {
                "quality_measurement": quality,
                "status": "connected_and_verified",
                "auth_required_by_profile": profile_auth_required,
                "auth_mode": "vpn/vpn" if auth_required else "no credentials",
                "relay_ip": selected_ip,
                "relay_port": next(
                    (part for line in profile.splitlines() if line.lower().startswith("remote ")
                     for part in line.split()[2:3]), None
                ),
                "tunnel_interface": interface,
                "exit_ip": ipify["ip"],
                "exit_matches_relay": ipify["ip"] == selected_ip,
                "exit_ip_check_services": ["api.ipify.org", "checkip.amazonaws.com"],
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


def load_verified_relay_ips(ledger_path: Path = Path("residential/data/validation-results.json")) -> set[str]:
    """Return relay IPs already proven to establish a tunnel; explicit --ip can recheck them."""
    if not ledger_path.exists():
        return set()
    try:
        ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"could not read tunnel validation ledger: {exc}") from exc
    records = ledger.get("records", {})
    if not isinstance(records, dict):
        raise RuntimeError("tunnel validation ledger has an invalid records section")
    return {
        str(relay_ip)
        for relay_ip, record in records.items()
        if isinstance(record, dict) and record.get("validation_level") == "tunnel_verified"
    }


class CandidateProbeFailure(RuntimeError):
    def __init__(self, message: str, failed_candidates: list[dict[str, str]]):
        super().__init__(message)
        self.failed_candidates = failed_candidates


def run_probe(candidate_ip: str, country: str | None = None) -> dict[str, Any]:
    if os.geteuid() != 0:
        raise RuntimeError("tunnel probe must run as root on the isolated GitHub-hosted runner")
    if not shutil.which("openvpn") or not shutil.which("curl") or not shutil.which("ip"):
        raise RuntimeError("openvpn, curl, and iproute2 must be installed")

    records = parse_vpngate_csv(fetch_payload())
    api_fetched_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    if country:
        verified_ips = load_verified_relay_ips()
        cooling_ips = load_cooling_down_relay_ips()
        excluded_ips = verified_ips | cooling_ips
        # A probe run is deliberately bounded to one current relay. Never walk
        # down a stale or failing list of volunteer nodes in a single run.
        candidates = select_country_candidates(
            records, country, limit=1, excluded_ips=excluded_ips
        )
        selection_mode = "fresh_live_api_single_country_candidate"
        if verified_ips:
            print(
                f"Skipping {len(verified_ips)} previously tunnel-verified relay(s); "
                "use --ip to explicitly recheck one.",
                flush=True,
            )
        if cooling_ips:
            print(
                f"Skipping {len(cooling_ips)} relay(s) still inside the 2-hour failure cooldown.",
                flush=True,
            )
    else:
        candidates = [str(ipaddress.ip_address(candidate_ip))]
        selection_mode = "exact_ip_from_live_api"
    resolved = resolve_probe_hosts()
    default_routes_before = _run(["ip", "-4", "route", "show", "default"])
    failures: list[dict[str, str]] = []

    with tempfile.TemporaryDirectory(prefix="vpngate-probe-") as temp_dir:
        root = Path(temp_dir)
        for attempt_index, selected_ip in enumerate(candidates, start=1):
            print(
                f"VPN Gate probe candidate {attempt_index}/{len(candidates)}: {selected_ip}",
                flush=True,
            )
            try:
                profile = extract_safe_profile(records, selected_ip)
                profile_auth_required = any(
                    shlex.split(line, comments=True, posix=True)[:1] == ["auth-user-pass"]
                    for line in profile.splitlines()
                    if line.strip() and not line.lstrip().startswith(("#", ";"))
                )
                auth_modes = _authentication_modes(profile_auth_required)
                for auth_index, use_credentials in enumerate(auth_modes, start=1):
                    mode_name = "vpn/vpn" if use_credentials else "no credentials"
                    print(
                        f"Candidate {selected_ip}: trying authentication mode "
                        f"{auth_index}/2 ({mode_name}).",
                        flush=True,
                    )
                    try:
                        result = _probe_one_candidate(
                            selected_ip, records, resolved, default_routes_before, root,
                            attempt_index * 2 + auth_index, auth_required_override=use_credentials,
                        )
                        result["candidate_attempts"] = attempt_index
                        result["failed_candidates"] = failures
                        result["candidate_selection"] = {
                            "mode": selection_mode,
                            "country_code": country.upper() if country else None,
                            "live_api_fetched_at": api_fetched_at,
                            "live_api_candidate_count": len(records),
                            "selected_candidate_count": len(candidates),
                        }
                        return result
                    except Exception as exc:
                        message = str(exc)
                        category = message.split(":", 1)[0] if ":" in message else "probe_failed"
                        failures.append({
                            "relay_ip": selected_ip,
                            "auth_mode": mode_name,
                            "failure_category": category,
                            "diagnostic": message[:1200],
                        })
                        diagnostic = message.replace("\n", " | ")
                        print(
                            f"Candidate {selected_ip} failed ({category}) using {mode_name}; "
                            f"diagnostic: {diagnostic[:600]}",
                            flush=True,
                        )
                        if category != "authentication_rejected":
                            break
                print(
                    f"Candidate {selected_ip} exhausted authentication modes; "
                    f"{len(candidates) - attempt_index} candidate(s) remain.",
                    flush=True,
                )
            except Exception as exc:
                message = str(exc)
                category = message.split(":", 1)[0] if ":" in message else "probe_failed"
                failures.append({
                    "relay_ip": selected_ip,
                    "failure_category": category,
                    "diagnostic": message[:1200],
                })
                print(
                    f"Candidate {selected_ip} could not be prepared ({category}); "
                    f"{len(candidates) - attempt_index} candidate(s) remain.",
                    flush=True,
                )

    summary = "; ".join(
        f"{item['relay_ip']}={item['failure_category']}" for item in failures
    )
    raise CandidateProbeFailure(
        f"all {len(candidates)} candidate(s) failed; no validation result recorded: {summary}",
        failures,
    )

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Connect to one VPN Gate volunteer relay and verify its real tunnel egress."
    )
    selection = parser.add_mutually_exclusive_group(required=True)
    selection.add_argument("--ip", help="Exact current VPN Gate candidate IP")
    selection.add_argument("--country", help="Choose one highest-scoring current candidate by ISO country code")
    parser.add_argument("--output", help="Optional path for a machine-readable validation result")
    args = parser.parse_args(argv)
    try:
        result = run_probe(args.ip or "", args.country)
    except CandidateProbeFailure as exc:
        if args.output:
            failure_result = {
                "status": "candidate_probe_failed",
                "attempted_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                "failed_candidates": exc.failed_candidates,
            }
            output_path = Path(args.output)
            output_path.parent.mkdir(parents=True, exist_ok=True)
            temporary_path = output_path.with_suffix(output_path.suffix + ".tmp")
            temporary_path.write_text(
                json.dumps(failure_result, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            temporary_path.replace(output_path)
        raise
    result["validated_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    result["validation_level"] = "tunnel_verified"
    result["residential_status"] = "unverified"
    rendered = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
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
