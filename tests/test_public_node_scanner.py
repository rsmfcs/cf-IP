from src.public_node_scanner import decode_feed, parse_vless, remark_region

def test_decode_plain_and_base64_subscription():
    plain="vless://uuid@1.2.3.4:443?security=tls&type=ws#HK"
    import base64
    assert decode_feed(plain.encode()).startswith("vless://")
    encoded=base64.b64encode(plain.encode())
    assert decode_feed(encoded).startswith("vless://")

def test_parse_tls_websocket_vless_and_region():
    text=("vless://uuid@example.com:443?security=tls&type=ws&sni=cdn.example.com"
          "&host=cdn.example.com&path=%2Fws#Tokyo-JP")
    rows=parse_vless(text,"test")
    assert len(rows)==1
    assert rows[0]["port"]==443 and rows[0]["sni"]=="cdn.example.com"
    assert rows[0]["path"]=="/ws" and rows[0]["remark_region"]=="JP"

def test_non_tls_or_non_ws_is_ignored():
    assert parse_vless("vless://uuid@example.com:443?security=none&type=tcp#HK","test")==[]

def test_region_keyword_matching():
    assert remark_region("Singapore 01")=="SG"
    assert remark_region("Hong Kong node")=="HK"
    assert remark_region("random")==""


def test_chinese_region_aliases():
    assert remark_region("香港专线") == "HK"
    assert remark_region("日本东京") == "JP"
    assert remark_region("新加坡节点") == "SG"


def test_globalping_candidate_selection_spreads_regions():
    from src.public_node_scanner import select_globalping_candidates
    rows = [
        {"ip": f"104.16.0.{i+1}", "port": 443, "sni": "a", "path": "/", "remark_region": region}
        for i, region in enumerate(["HK", "HK", "HK", "JP", "JP", "SG", "US"])
    ]
    selected = select_globalping_candidates(rows, limit=4)
    assert len(selected) == 4
    assert {x["remark_region"] for x in selected} >= {"HK", "JP", "SG"}


def test_globalping_verification_uses_safe_anonymous_mode_without_token(monkeypatch):
    from src.public_node_scanner import globalping_verify
    monkeypatch.delenv("GLOBALPING_TOKEN", raising=False)
    verified, meta = globalping_verify([])
    assert verified == {}
    assert meta["enabled"] is True
    assert meta["auth_mode"] == "anonymous"
    assert meta["tested"] == 0
    assert meta["reason"] == "no candidates"


def test_globalping_budget_preserves_main_scan_capacity():
    from src.public_node_scanner import calculate_globalping_candidate_budget
    assert calculate_globalping_candidate_budget(500, True) == 12
    assert calculate_globalping_candidate_budget(250, False) == 6
    assert calculate_globalping_candidate_budget(200, True) == 0
    assert calculate_globalping_candidate_budget(None, True) == 0


def test_parse_html_escaped_vless_and_source_region():
    from src.public_node_scanner import parse_vless
    line = ("vless://uuid@104.16.1.2:443?security=tls&amp;type=ws&amp;"
            "sni=cdn.example.com&amp;host=cdn.example.com&amp;path=%2Fws"
            "#[123][HK][0][VLESS]")
    rows = parse_vless(line, "kamaji-HK")
    assert len(rows) == 1
    assert rows[0]["sni"] == "cdn.example.com"
    assert rows[0]["source_region"] == "HK"
    assert rows[0]["remark_region"] == "HK"


def test_cloudflare_anycast_uses_regional_hint_not_geoip():
    from src.public_node_scanner import classify_region
    assert classify_region("US", "AS13335 Cloudflare, Inc.", "HK", "HK") == ("HK", "cloudflare-anycast-hint")
    assert classify_region("JP", "AS64500 Example", "", "SG") == ("JP", "geoip")
    assert classify_region("", "", "", "TW") == ("TW", "source-hint")

def test_parse_vmess_tls_and_plaintext_websocket():
    import base64, json
    from src.public_node_scanner import parse_vless

    tls_node = {
        "add": "jp.example.net", "port": "443", "net": "ws", "tls": "tls",
        "sni": "cdn.example.net", "host": "ws.example.net", "path": "/v2",
        "ps": "Tokyo JP"
    }
    plain_node = {
        "add": "hk.example.net", "port": "80", "net": "ws", "tls": "",
        "host": "hk.example.net", "path": "/ws", "ps": "香港节点"
    }
    def share(obj):
        raw = json.dumps(obj).encode()
        return "vmess://" + base64.b64encode(raw).decode()

    rows = parse_vless("\n".join([share(tls_node), share(plain_node)]), "test")
    assert len(rows) == 2
    by_host = {row["host"]: row for row in rows}
    assert by_host["jp.example.net"]["tls"] is True
    assert by_host["jp.example.net"]["sni"] == "cdn.example.net"
    assert by_host["jp.example.net"]["ws_host"] == "ws.example.net"
    assert by_host["hk.example.net"]["tls"] is False
    assert by_host["hk.example.net"]["remark_region"] == "HK"


def test_parse_plaintext_vless_websocket():
    from src.public_node_scanner import parse_vless
    rows = parse_vless(
        "vless://uuid@192.0.2.10:80?security=none&type=ws&host=ws.example.net&path=%2Fws#HK",
        "kamaji-HK"
    )
    assert len(rows) == 1
    assert rows[0]["tls"] is False
    assert rows[0]["port"] == 80


def test_expand_ips_preserves_node_metadata(monkeypatch):
    import src.public_node_scanner as scanner
    monkeypatch.setattr(scanner, "resolve_endpoint", lambda host: ["104.16.1.2"])
    rows = scanner.expand_ips([{"host":"example.test","port":443,"sni":"example.test","version":4}])
    assert len(rows) == 1
    assert rows[0]["ip"] == "104.16.1.2"
    assert rows[0]["port"] == 443 and rows[0]["sni"] == "example.test"


def test_public_endpoint_formatter_brackets_ipv6():
    from src.public_node_scanner import format_endpoint
    assert format_endpoint("2001:db8::1", 443) == "[2001:db8::1]:443"
    assert format_endpoint("104.16.1.1", 443) == "104.16.1.1:443"
