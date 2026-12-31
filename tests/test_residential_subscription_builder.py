from __future__ import annotations

import json
from datetime import datetime, timezone

from residential.subscription_builder import build_trial_subscription, write_trial_subscription

NOW = datetime(2026, 12, 31, 12, 0, tzinfo=timezone.utc)


def sample(**changes):
    value = {
        "authorized": True, "test_type": "protocol_tunnel", "protocol": "openvpn",
        "exit_ip_verified": True, "exit_ip": "60.99.101.110",
        "tested_at": "2026-12-31T10:00:00Z", "success": True,
        "latency_ms": 980.0, "download_mbps": 12.5, "request_failure_pct": 0.0,
    }
    value.update(changes)
    return value


def test_builds_trial_only_for_fresh_matching_openvpn_sample_and_safe_profile():
    ledger = {"records": {"60.99.101.110": {"tests": [sample()]}}}
    live = [{"IP": "60.99.101.110", "CountryLong": "Japan", "CountryShort": "JP"}]
    result = build_trial_subscription(ledger, live, now=NOW, profile_loader=lambda *_: "client\n")
    assert result["trial_count"] == 1
    assert result["profiles"][0]["status"] == "trial"
    assert result["profiles"][0]["residential_identity"] == "unverified"


def test_rejects_stale_low_speed_failed_and_mismatched_samples():
    ledger = {"records": {"60.99.101.110": {"tests": [
        sample(tested_at="2026-12-28T10:00:00Z"), sample(download_mbps=1.99),
        sample(request_failure_pct=20.1), sample(exit_ip="1.1.1.1"), sample(success=False),
    ]}}}
    result = build_trial_subscription(ledger, [{"IP": "60.99.101.110"}], now=NOW, profile_loader=lambda *_: "client\n")
    assert result["trial_count"] == 0


def test_requires_current_live_candidate_and_validated_profile():
    ledger = {"records": {"60.99.101.110": {"tests": [sample()]}}}
    assert build_trial_subscription(ledger, [], now=NOW)["trial_count"] == 0
    live = [{"IP": "60.99.101.110"}]
    bad_profile = lambda *_: (_ for _ in ()).throw(ValueError("unsafe profile"))
    assert build_trial_subscription(ledger, live, now=NOW, profile_loader=bad_profile)["trial_count"] == 0


def test_writes_annotated_profile_and_index(tmp_path):
    publication = {
        "generated_at": "2026-12-31T12:00:00Z", "trial_count": 1, "stable_count": 0,
        "profiles": [{
            "relay_ip": "60.99.101.110", "label": "家宽候选·试用（住宅身份未核实）",
            "validated_at": "2026-12-31T10:00:00Z", "country": "Japan",
            "latency_ms": 980.0, "download_mbps": 12.5, "https_request_failure_pct": 0.0,
            "profile": "client\n",
        }],
    }
    write_trial_subscription(publication, tmp_path)
    config = (tmp_path / "60.99.101.110.ovpn").read_text()
    assert "# 家宽候选·试用（住宅身份未核实）" in config
    assert "# Residential identity: UNVERIFIED" in config
    index = json.loads((tmp_path / "index.json").read_text())
    assert index["profiles"][0]["profile_file"] == "60.99.101.110.ovpn"
    assert "Cloudflare" in (tmp_path / "README.md").read_text()
