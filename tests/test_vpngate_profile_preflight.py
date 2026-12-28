import base64

import pytest

from residential.vpngate_profile_preflight import extract_safe_profile


SAFE_PROFILE = """client
dev tun
proto udp
remote 198.51.100.25 1194
nobind
remote-cert-tls server
"""


def _record(ip="198.51.100.25", profile=SAFE_PROFILE):
    return {
        "IP": ip,
        "HostName": "volunteer-node",
        "OpenVPN_ConfigData_Base64": base64.b64encode(profile.encode()).decode(),
    }


def test_extracts_only_a_profile_for_the_exact_candidate():
    result = extract_safe_profile([_record()], "198.51.100.25")
    assert "remote 198.51.100.25 1194" in result


def test_rejects_missing_or_ambiguous_candidate():
    with pytest.raises(ValueError, match="found 0"):
        extract_safe_profile([], "198.51.100.25")
    with pytest.raises(ValueError, match="found 2"):
        extract_safe_profile([_record(), _record()], "198.51.100.25")


def test_rejects_malformed_base64():
    record = _record()
    record["OpenVPN_ConfigData_Base64"] = "not base64!"
    with pytest.raises(ValueError, match="base64 UTF-8"):
        extract_safe_profile([record], "198.51.100.25")


def test_rejects_profile_that_targets_another_host():
    profile = SAFE_PROFILE.replace("198.51.100.25", "198.51.100.26")
    with pytest.raises(ValueError, match="does not match"):
        extract_safe_profile([_record(profile=profile)], "198.51.100.25")


def test_rejects_excluded_official_relay():
    record = _record(ip="219.100.37.10", profile=SAFE_PROFILE.replace("198.51.100.25", "219.100.37.10"))
    with pytest.raises(ValueError, match="excluded official"):
        extract_safe_profile([record], "219.100.37.10")
