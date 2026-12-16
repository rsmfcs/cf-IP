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
