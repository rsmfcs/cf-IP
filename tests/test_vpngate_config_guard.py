import pytest

from residential.vpngate_config_guard import UnsafeVPNConfig, validate_vpngate_config


SAFE_PROFILE = """client
dev tun
proto udp
remote 203.0.113.8 1194
nobind
persist-key
persist-tun
remote-cert-tls server
<ca>
-----BEGIN CERTIFICATE-----
Zm9v
-----END CERTIFICATE-----
</ca>
"""


def test_accepts_narrow_profile_with_expected_literal_remote():
    result = validate_vpngate_config(SAFE_PROFILE, "203.0.113.8")
    assert "remote 203.0.113.8 1194" in result
    assert "<ca>" in result


@pytest.mark.parametrize(
    "directive",
    [
        "up /tmp/evil.sh",
        "down /tmp/evil.sh",
        "plugin /tmp/evil.so",
        "script-security 2",
        "management 127.0.0.1 7505",
        "config other.ovpn",
        "route 0.0.0.0 0.0.0.0",
        "setenv opt block-outside-dns",
    ],
)
def test_rejects_execution_external_files_and_route_directives(directive):
    profile = SAFE_PROFILE.replace("nobind", f"nobind\n{directive}")
    with pytest.raises(UnsafeVPNConfig):
        validate_vpngate_config(profile, "203.0.113.8")


def test_rejects_hostname_remote():
    profile = SAFE_PROFILE.replace("203.0.113.8", "vpn.example.net")
    with pytest.raises(UnsafeVPNConfig, match="literal IP"):
        validate_vpngate_config(profile, "203.0.113.8")


def test_rejects_remote_ip_mismatch():
    profile = SAFE_PROFILE.replace("203.0.113.8", "203.0.113.9")
    with pytest.raises(UnsafeVPNConfig, match="does not match"):
        validate_vpngate_config(profile, "203.0.113.8")


def test_rejects_non_tun_device():
    profile = SAFE_PROFILE.replace("dev tun", "dev tap")
    with pytest.raises(UnsafeVPNConfig, match="dev tun"):
        validate_vpngate_config(profile, "203.0.113.8")


def test_rejects_unknown_or_unterminated_inline_blocks():
    profile = SAFE_PROFILE.replace("<ca>", "<script>")
    with pytest.raises(UnsafeVPNConfig, match="unsupported inline block"):
        validate_vpngate_config(profile, "203.0.113.8")

    profile = SAFE_PROFILE.replace("</ca>", "")
    with pytest.raises(UnsafeVPNConfig, match="unterminated"):
        validate_vpngate_config(profile, "203.0.113.8")


def test_rejects_external_auth_user_pass_file():
    profile = SAFE_PROFILE.replace("nobind", "nobind" + chr(10) + "auth-user-pass /tmp/credentials")
    with pytest.raises(UnsafeVPNConfig, match="external credential file"):
        validate_vpngate_config(profile, "203.0.113.8")


@pytest.mark.parametrize("port", ["0", "65536", "-1"])
def test_rejects_out_of_range_remote_port(port):
    profile = SAFE_PROFILE.replace("1194", port)
    with pytest.raises(UnsafeVPNConfig, match="between 1 and 65535"):
        validate_vpngate_config(profile, "203.0.113.8")
