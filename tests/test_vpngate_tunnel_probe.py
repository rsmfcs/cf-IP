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
