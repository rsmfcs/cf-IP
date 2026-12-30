from residential.vpngate_tunnel_probe import build_probe_profile


def test_probe_profile_routes_only_fixed_public_probe_ips_and_uses_temp_auth_file():
    source = """client
dev tun
proto udp
remote 198.51.100.25 1194
auth-user-pass
"""
    result = build_probe_profile(
        source,
        "/tmp/private-auth.txt",
        ["1.1.1.1", "8.8.8.8"],
    )
    assert "route 1.1.1.1 255.255.255.255" in result
    assert "route 8.8.8.8 255.255.255.255" in result
    assert "route-nopull" in result
    assert "auth-nocache" in result
    assert "auth-user-pass /tmp/private-auth.txt" in result
    assert "remote-cert-tls server" in result
    assert "verify-x509-name opengw.net name" in result
    assert result.count("auth-user-pass") == 1


def test_probe_profile_does_not_invent_credentials_when_profile_has_no_auth():
    source = """client
dev tun
proto udp
remote 198.51.100.25 1194
"""
    result = build_probe_profile(source, None, ["1.1.1.1"])
    assert "auth-user-pass" not in result
    assert "auth-nocache" not in result
    assert "verify-x509-name opengw.net name" in result


def test_probe_profile_rejects_non_public_or_ipv6_probe_routes():
    import pytest

    source = """client
dev tun
proto udp
remote 198.51.100.25 1194
"""
    with pytest.raises(ValueError, match="public IPv4"):
        build_probe_profile(source, None, ["127.0.0.1"])
    with pytest.raises(ValueError, match="public IPv4"):
        build_probe_profile(source, None, ["2001:4860:4860::8888"])


from residential.vpngate_tunnel_probe import _failure_category


def test_classifies_authentication_rejection_without_fallback_auth_guessing():
    assert _failure_category("AUTH: Received control message: AUTH_FAILED") == "authentication_rejected"


def test_classifies_tls_and_timeout_failures():
    assert _failure_category("TLS Error: TLS key negotiation failed") == "tls_handshake_failed"
    assert _failure_category("Inactivity timeout (--ping-restart)") == "connection_timeout"



def test_profile_authentication_mode_order_includes_official_fallback():
    from residential.vpngate_tunnel_probe import _authentication_modes

    assert _authentication_modes(True) == [True, False]
    assert _authentication_modes(False) == [False, True]


def test_load_verified_relay_ips_reads_only_tunnel_verified_records(tmp_path):
    import json
    from residential.vpngate_tunnel_probe import load_verified_relay_ips

    ledger = tmp_path / "ledger.json"
    ledger.write_text(json.dumps({"records": {
        "175.199.235.10": {"validation_level": "tunnel_verified"},
        "198.51.100.10": {"validation_level": "candidate_only"},
    }}), encoding="utf-8")
    assert load_verified_relay_ips(ledger) == {"175.199.235.10"}


def test_load_verified_relay_ips_returns_empty_for_missing_ledger(tmp_path):
    from residential.vpngate_tunnel_probe import load_verified_relay_ips

    assert load_verified_relay_ips(tmp_path / "missing.json") == set()



def test_country_probe_uses_exactly_one_candidate_from_the_fresh_live_api(monkeypatch):
    import base64
    import residential.vpngate_tunnel_probe as probe

    profile_template = """client
dev tun
proto udp
remote {ip} 1194
nobind
remote-cert-tls server
"""
    rows = []
    for ip, score in (("8.8.8.8", "100"), ("1.1.1.1", "90")):
        rows.append({
            "IP": ip,
            "CountryShort": "JP",
            "Score": score,
            "Speed": "100",
            "HostName": "volunteer-node",
            "OpenVPN_ConfigData_Base64": base64.b64encode(
                profile_template.format(ip=ip).encode()
            ).decode(),
        })

    monkeypatch.setattr(probe.os, "geteuid", lambda: 0)
    monkeypatch.setattr(probe.shutil, "which", lambda _: "/usr/bin/tool")
    monkeypatch.setattr(probe, "fetch_payload", lambda: "fresh-api-payload")
    monkeypatch.setattr(probe, "parse_vpngate_csv", lambda _: rows)
    monkeypatch.setattr(probe, "load_verified_relay_ips", lambda: set())
    monkeypatch.setattr(probe, "load_cooling_down_relay_ips", lambda: set())
    monkeypatch.setattr(
        probe, "resolve_probe_hosts",
        lambda: {
            "api.ipify.org": "1.1.1.1",
            "ipinfo.io": "1.0.0.1",
            "speed.cloudflare.com": "8.8.8.8",
        },
    )
    monkeypatch.setattr(probe, "_run", lambda *_args, **_kwargs: "default via 192.0.2.1")
    attempted = []

    def fake_probe_one(selected_ip, *_args, **_kwargs):
        attempted.append(selected_ip)
        return {"status": "connected_and_verified", "relay_ip": selected_ip}

    monkeypatch.setattr(probe, "_probe_one_candidate", fake_probe_one)

    result = probe.run_probe("", "JP")

    assert attempted == ["8.8.8.8"]
    assert result["candidate_attempts"] == 1
    assert result["candidate_selection"]["mode"] == "fresh_live_api_single_country_candidate"
    assert result["candidate_selection"]["country_code"] == "JP"
    assert result["candidate_selection"]["live_api_candidate_count"] == 2
    assert result["candidate_selection"]["selected_candidate_count"] == 1
    assert result["candidate_selection"]["live_api_fetched_at"]



def test_curl_json_parses_independent_plain_ip_check_services(monkeypatch):
    import residential.vpngate_tunnel_probe as probe

    monkeypatch.setattr(probe, "_run", lambda *_args, **_kwargs: "203.0.113.9\n")
    assert probe._curl_json("api.ipify.org", "1.1.1.1", "tun0") == {"ip": "203.0.113.9"}
    assert probe._curl_json("checkip.amazonaws.com", "1.0.0.1", "tun0") == {"ip": "203.0.113.9"}


def test_classifies_http_probe_failure_separately_from_tunnel_failure():
    from residential.vpngate_tunnel_probe import _failure_category

    assert _failure_category("Command curl returned non-zero exit status 22.") == "https_request_failed"
