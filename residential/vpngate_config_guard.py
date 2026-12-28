from __future__ import annotations

import ipaddress
import shlex


_ALLOWED_DIRECTIVES = {
    "client",
    "dev",
    "proto",
    "remote",
    "resolv-retry",
    "nobind",
    "persist-key",
    "persist-tun",
    "remote-cert-tls",
    "auth",
    "cipher",
    "data-ciphers",
    "verb",
    "mute",
    "key-direction",
    "auth-user-pass",
}
_ALLOWED_BLOCKS = {"ca", "cert", "key", "tls-auth", "tls-crypt"}


class UnsafeVPNConfig(ValueError):
    """Raised when a downloaded VPN profile contains unsupported directives."""


def validate_vpngate_config(config: str, expected_ip: str) -> str:
    """Validate a narrow OpenVPN client subset without executing profile directives."""
    try:
        expected = str(ipaddress.ip_address(expected_ip))
    except ValueError as exc:
        raise UnsafeVPNConfig("expected_ip must be a literal IP address") from exc

    active_block: str | None = None
    seen_remote = seen_client = seen_tun = False
    normalized_lines: list[str] = []

    for line_number, raw_line in enumerate(config.splitlines(), start=1):
        line = raw_line.strip()
        if not line or line.startswith(("#", ";")):
            continue

        if active_block:
            if line.lower() == f"</{active_block}>":
                normalized_lines.append(line)
                active_block = None
                continue
            if line.startswith("<") or line.startswith("</"):
                raise UnsafeVPNConfig(f"nested or malformed inline block at line {line_number}")
            normalized_lines.append(raw_line)
            continue

        if line.startswith("<"):
            if not line.endswith(">") or line.startswith("</"):
                raise UnsafeVPNConfig(f"malformed inline block at line {line_number}")
            block_name = line[1:-1].strip().lower()
            if block_name not in _ALLOWED_BLOCKS:
                raise UnsafeVPNConfig(f"unsupported inline block <{block_name}> at line {line_number}")
            active_block = block_name
            normalized_lines.append(line)
            continue

        try:
            parts = shlex.split(line, comments=True, posix=True)
        except ValueError as exc:
            raise UnsafeVPNConfig(f"invalid quoting at line {line_number}") from exc
        if not parts:
            continue

        directive, args = parts[0].lower(), parts[1:]
        if directive not in _ALLOWED_DIRECTIVES:
            raise UnsafeVPNConfig(f"unsupported directive '{directive}' at line {line_number}")

        if directive == "remote":
            if len(args) not in (1, 2, 3):
                raise UnsafeVPNConfig(f"invalid remote directive at line {line_number}")
            try:
                remote_ip = str(ipaddress.ip_address(args[0]))
            except ValueError as exc:
                raise UnsafeVPNConfig("remote must be the selected literal IP, not a hostname") from exc
            if remote_ip != expected:
                raise UnsafeVPNConfig("remote IP does not match the selected candidate")
            if len(args) >= 2:
                if not args[1].isdigit() or not 1 <= int(args[1]) <= 65535:
                    raise UnsafeVPNConfig("remote port must be between 1 and 65535")
            if len(args) == 3 and args[2].lower() not in {"tcp", "udp", "tcp-client"}:
                raise UnsafeVPNConfig("unsupported remote transport")
            seen_remote = True
        elif directive == "client":
            if args:
                raise UnsafeVPNConfig(f"client takes no arguments at line {line_number}")
            seen_client = True
        elif directive == "dev":
            if args != ["tun"]:
                raise UnsafeVPNConfig("only dev tun is allowed")
            seen_tun = True
        elif directive == "proto":
            if len(args) != 1 or args[0].lower() not in {"udp", "tcp", "tcp-client"}:
                raise UnsafeVPNConfig("unsupported proto directive")
        elif directive == "remote-cert-tls":
            if args != ["server"]:
                raise UnsafeVPNConfig("remote-cert-tls must be server")
        elif directive in {"persist-key", "persist-tun", "nobind"}:
            if args:
                raise UnsafeVPNConfig(f"{directive} takes no arguments")
        elif directive == "auth-user-pass":
            if args:
                raise UnsafeVPNConfig("auth-user-pass must not reference an external credential file")
        elif directive in {"resolv-retry", "verb", "mute", "auth", "cipher", "data-ciphers", "key-direction"}:
            if not args:
                raise UnsafeVPNConfig(f"{directive} requires an argument")

        normalized_lines.append(line)

    if active_block:
        raise UnsafeVPNConfig(f"unterminated inline block <{active_block}>")
    if not (seen_remote and seen_client and seen_tun):
        raise UnsafeVPNConfig("profile must contain remote, client, and dev tun")
    return "\n".join(normalized_lines) + "\n"
