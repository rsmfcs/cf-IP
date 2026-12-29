from __future__ import annotations

import json

import pytest

from residential.publish_inventory import build_publication, write_outputs


def inventory(ip: str) -> dict:
    return {"candidate_count": 1, "candidates": [{"ip": ip, "source_note": "test"}]}


def test_builds_separate_candidate_and_tunnel_outputs_without_home_claim():
    inventories = {"vpngate": inventory("59.135.146.174")}
    ledger = {
        "records": {
            "59.135.146.174": {
                "validation_level": "tunnel_verified",
                "residential_status": "unverified",
                "attempts": [{
                    "status": "connected_and_verified",
                    "validation_level": "tunnel_verified",
                    "exit_ip": "59.135.146.174",
                    "validated_at": "2026-12-28T10:20:00Z",
                    "default_route_unchanged": True,
                    "probe_routes": {"api.ipify.org": "tun0", "ipinfo.io": "tun0"},
                }],
            }
        }
    }

    result = build_publication(inventories, ledger)

    assert result["unique_candidate_count"] == 1
    assert result["tunnel_verified_count"] == 1
    assert result["residential_verified_count"] == 0
    assert result["candidate_inventory"][0]["validation_level"] == "tunnel_verified"
    assert result["tunnel_verified"][0]["ip"] == "59.135.146.174"
    assert result["residential_verified"] == []


def test_rejects_candidate_count_mismatch():
    with pytest.raises(ValueError, match="invalid candidate inventory count"):
        build_publication({"nym": {"candidate_count": 2, "candidates": []}}, {"records": {}})


def test_rejects_non_global_candidate():
    with pytest.raises(ValueError, match="not globally routable"):
        build_publication({"sentinel": inventory("192.168.1.1")}, {"records": {}})


def test_tunnel_record_requires_tunnel_routes_and_unchanged_default_route():
    ledger = {
        "records": {
            "59.135.146.174": {
                "attempts": [{
                    "status": "connected_and_verified",
                    "validation_level": "tunnel_verified",
                    "exit_ip": "59.135.146.174",
                    "default_route_unchanged": False,
                    "probe_routes": {"api.ipify.org": "tun0", "ipinfo.io": "eth0"},
                }]
            }
        }
    }
    result = build_publication({"vpngate": inventory("59.135.146.174")}, ledger)
    assert result["tunnel_verified_count"] == 0


def test_residential_output_requires_explicit_review_and_evidence():
    ledger = {
        "records": {
            "59.135.146.174": {
                "validation_level": "residential_verified",
                "residential_status": "verified",
                "residential_evidence": ["independent operator confirmation"],
                "residential_review_status": "approved",
                "verified_exit_ip": "59.135.146.174",
            }
        }
    }
    result = build_publication({"vpngate": inventory("59.135.146.174")}, ledger)
    assert result["residential_verified_count"] == 1
    assert result["residential_verified"][0]["ip"] == "59.135.146.174"


def test_writes_only_approved_residential_ips_to_subscription_text_files(tmp_path):
    publication = {
        "candidate_inventory": [{"ip": "59.135.146.174"}],
        "tunnel_verified": [],
        "residential_verified": [
            {"ip": "59.135.146.174", "ip_version": 4},
            {"ip": "2001:4860:4860::8888", "ip_version": 6},
        ],
        "source_record_count": 1,
        "unique_candidate_count": 1,
        "tunnel_verified_count": 0,
        "residential_verified_count": 2,
    }
    write_outputs(publication, tmp_path)
    assert (tmp_path / "residential-ipv4.txt").read_text() == "59.135.146.174\n"
    assert (tmp_path / "residential-ipv6.txt").read_text() == "2001:4860:4860::8888\n"
    assert json.loads((tmp_path / "summary.json").read_text())["residential_verified_count"] == 2

# Regression coverage for explicit residential review approval.
