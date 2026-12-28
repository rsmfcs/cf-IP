from __future__ import annotations

import argparse
import base64
import binascii
import ipaddress
import sys

from residential.vpngate_collector import (
    fetch_payload,
    is_known_official_relay,
    parse_vpngate_csv,
)
from residential.vpngate_config_guard import validate_vpngate_config


def extract_safe_profile(records: list[dict[str, str]], candidate_ip: str) -> str:
    try:
        expected_ip = str(ipaddress.ip_address(candidate_ip))
    except ValueError as exc:
        raise ValueError("candidate IP must be a literal address") from exc

    matches = [row for row in records if row.get("IP") == expected_ip]
    if len(matches) != 1:
        raise ValueError(f"expected exactly one VPN Gate record for {expected_ip}; found {len(matches)}")
    record = matches[0]
    if is_known_official_relay(record):
        raise ValueError("selected address is an excluded official VPN Gate relay")
    encoded = record.get("OpenVPN_ConfigData_Base64", "")
    if not encoded:
        raise ValueError("VPN Gate did not provide an OpenVPN profile for this candidate")
    try:
        decoded = base64.b64decode(encoded, validate=True).decode("utf-8")
    except (binascii.Error, UnicodeDecodeError) as exc:
        raise ValueError("VPN Gate profile is not valid base64 UTF-8") from exc
    return validate_vpngate_config(decoded, expected_ip)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Preflight one VPN Gate profile against a strict, non-executing directive allowlist."
    )
    parser.add_argument("--ip", required=True, help="Exact candidate IP from the current inventory")
    args = parser.parse_args(argv)

    records = parse_vpngate_csv(fetch_payload())
    safe_profile = extract_safe_profile(records, args.ip)
    remote_line = next(line for line in safe_profile.splitlines() if line.lower().startswith("remote "))
    print(f"Profile preflight passed for {args.ip}")
    print(f"Validated endpoint: {remote_line}")
    print("No VPN connection was made; no profile or credentials were written to disk.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"VPN Gate profile preflight rejected: {exc}", file=sys.stderr)
        raise SystemExit(1)
