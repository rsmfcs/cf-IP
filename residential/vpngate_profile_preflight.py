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


def select_country_candidates(
    records: list[dict[str, str]], country_code: str, limit: int = 3,
    excluded_ips: set[str] | None = None,
) -> list[str]:
    """Return a bounded, ranked list of distinct live candidates for one country."""
    country = country_code.strip().upper()
    if len(country) != 2 or not country.isalpha():
        raise ValueError("country code must be a two-letter ISO code")
    if limit < 1:
        raise ValueError("candidate limit must be positive")
    eligible = [
        row for row in records
        if row.get("CountryShort", "").upper() == country
        and not is_known_official_relay(row)
        and row.get("OpenVPN_ConfigData_Base64")
        and str(row.get("IP", "")) not in (excluded_ips or set())
    ]
    eligible.sort(
        key=lambda row: (
            int(float(row.get("Score") or 0)),
            int(float(row.get("Speed") or 0)),
        ),
        reverse=True,
    )
    result: list[str] = []
    for row in eligible:
        address = str(ipaddress.ip_address(row["IP"]))
        if address not in result:
            result.append(address)
        if len(result) >= limit:
            break
    if not result:
        raise ValueError(f"no eligible VPN Gate candidate with a profile for country {country}")
    return result


def select_country_candidate(records: list[dict[str, str]], country_code: str) -> str:
    """Backward-compatible single-candidate selector."""
    return select_country_candidates(records, country_code, limit=1)[0]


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
    selection = parser.add_mutually_exclusive_group(required=True)
    selection.add_argument("--ip", help="Exact candidate IP from the current inventory")
    selection.add_argument("--country", help="Select the highest-scoring live candidate in a country")
    args = parser.parse_args(argv)

    records = parse_vpngate_csv(fetch_payload())
    candidate_ip = args.ip or select_country_candidate(records, args.country)
    safe_profile = extract_safe_profile(records, candidate_ip)
    remote_line = next(line for line in safe_profile.splitlines() if line.lower().startswith("remote "))
    print(f"Profile preflight passed for {candidate_ip}")
    print(f"Validated endpoint: {remote_line}")
    print("No VPN connection was made; no profile or credentials were written to disk.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"VPN Gate profile preflight rejected: {exc}", file=sys.stderr)
        raise SystemExit(1)
