def test_batch_probe_visits_each_eligible_inventory_ip_and_categorizes_skips(monkeypatch, tmp_path):
    import json
    import residential.vpngate_batch_probe as batch

    inventory = {
        "candidates": [
            {"ip": "8.8.8.8", "score": 100, "country_name": "US"},
            {"ip": "1.1.1.1", "score": 90, "country_name": "US"},
            {"ip": "9.9.9.9", "score": 80, "country_name": "US"},
            {"ip": "4.2.2.2", "score": 70, "country_name": "US"},
            {"ip": "208.67.222.222", "score": 60, "country_name": "US"},
            {"ip": "8.26.56.26", "score": 50, "country_name": "US"},
        ]
    }
    inventory_path = tmp_path / "inventory.json"
    inventory_path.write_text(json.dumps(inventory), encoding="utf-8")

    monkeypatch.setattr(batch.os, "geteuid", lambda: 0)
    monkeypatch.setattr(batch.shutil, "which", lambda _: "/usr/bin/tool")
    monkeypatch.setattr(batch, "fetch_payload", lambda: "fresh-api")
    monkeypatch.setattr(batch, "parse_vpngate_csv", lambda _: [
        {"IP": ip, "Score": str(score)} for ip, score in (
            ("8.8.8.8", 100), ("1.1.1.1", 90), ("9.9.9.9", 80),
            ("4.2.2.2", 70), ("208.67.222.222", 60), ("4.4.4.4", 55)
        )
    ])
    monkeypatch.setattr(batch, "load_verified_relay_ips", lambda: {"4.2.2.2"})
    monkeypatch.setattr(batch, "load_cooling_down_relay_ips", lambda: {"208.67.222.222"})
    monkeypatch.setattr(batch, "resolve_probe_hosts", lambda: {
        "api.ipify.org": "1.0.0.1",
        "checkip.amazonaws.com": "8.8.4.4",
        "speed.cloudflare.com": "1.1.1.1",
    })
    monkeypatch.setattr(batch, "_run", lambda *_args, **_kwargs: "default route")
    monkeypatch.setattr(batch, "extract_safe_profile", lambda *_args: "client\nremote test 1194\n")
    visited = []

    def fake_probe(ip, *_args, **_kwargs):
        visited.append(ip)
        if ip == "1.1.1.1":
            raise RuntimeError("authentication_rejected: AUTH_FAILED")
        return {
            "status": "connected_and_verified",
            "relay_ip": ip,
            "exit_ip": ip,
            "exit_matches_relay": True,
            "quality_measurement": {
                "latency_ms": 120,
                "download_mbps": 5,
                "request_failure_pct": 0,
                "latency_successes": 5,
            },
        }

    monkeypatch.setattr(batch, "_probe_one_candidate", fake_probe)
    result = batch.run_batch(inventory_path)

    assert visited == ["8.8.8.8", "1.1.1.1", "1.1.1.1", "9.9.9.9", "4.2.2.2", "4.4.4.4"]
    assert len(result["successful_results"]) == 4
    assert len(result["failed_candidates"]) == 2
    assert {item["relay_ip"] for item in result["failed_candidates"]} == {"1.1.1.1"}
    assert result["skipped_candidates"] == [
        {"relay_ip": "208.67.222.222", "reason": "active_failure_cooldown"},
    ]
    assert result["candidate_selection"]["previously_verified_retested_count"] == 1
    assert result["not_listed_candidates"] == [
        {"relay_ip": "8.26.56.26", "reason": "not_present_in_fresh_live_vpngate_api"}
    ]
    assert result["candidate_selection"]["live_candidate_count"] == 6
    assert result["status"] == "batch_completed"
