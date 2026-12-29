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


from residential.vpngate_profile_preflight import select_country_candidate


def test_selects_highest_scoring_candidate_for_country():
    low = _record(ip="198.51.100.27")
    low.update({"CountryShort": "JP", "Score": "10", "Speed": "100"})
    high = _record(ip="198.51.100.28")
    high.update({"CountryShort": "JP", "Score": "20", "Speed": "100"})
    other = _record(ip="198.51.100.29")
    other.update({"CountryShort": "KR", "Score": "99", "Speed": "100"})
    assert select_country_candidate([low, high, other], "JP") == "198.51.100.28"


def test_country_selection_rejects_no_candidate_and_bad_country():
    with pytest.raises(ValueError, match="no eligible"):
        select_country_candidate([], "JP")
    with pytest.raises(ValueError, match="two-letter"):
        select_country_candidate([], "Japan")


from residential.vpngate_profile_preflight import select_country_candidates


def test_country_selection_returns_top_three_distinct_candidates_in_rank_order():
    rows = []
    for ip, score in (
        ("198.51.100.31", "50"),
        ("198.51.100.32", "90"),
        ("198.51.100.33", "70"),
        ("198.51.100.34", "60"),
    ):
        row = _record(ip=ip)
        row.update({"CountryShort": "KR", "Score": score, "Speed": "100"})
        rows.append(row)
    assert select_country_candidates(rows, "KR", limit=3) == [
        "198.51.100.32",
        "198.51.100.33",
        "198.51.100.34",
    ]


def test_country_selection_rejects_non_positive_limit():
    with pytest.raises(ValueError, match="positive"):
        select_country_candidates([], "KR", limit=0)


def test_country_selection_skips_previously_verified_relays():
    rows = []
    for ip, score in (("198.51.100.41", "100"), ("198.51.100.42", "90"), ("198.51.100.43", "80")):
        row = _record(ip=ip)
        row.update({"CountryShort": "KR", "Score": score, "Speed": "100"})
        rows.append(row)
    assert select_country_candidates(
        rows, "KR", limit=2, excluded_ips={"198.51.100.41"}
    ) == ["198.51.100.42", "198.51.100.43"]


def test_country_selection_can_return_ten_fallback_candidates():
    rows = []
    for index in range(12):
        ip = f"198.51.100.{100 + index}"
        row = _record(ip=ip)
        row.update({"CountryShort": "KR", "Score": str(100 - index), "Speed": "100"})
        rows.append(row)
    assert select_country_candidates(rows, "KR", limit=10) == [
        f"198.51.100.{100 + index}" for index in range(10)
    ]
