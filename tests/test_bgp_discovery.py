import ipaddress

from src.bgp_discovery import discover_prefixes, _normalize_prefix


def test_normalize_rejects_non_global_and_default_routes():
    assert _normalize_prefix("0.0.0.0/0") is None
    assert _normalize_prefix("10.0.0.0/8") is None
    assert _normalize_prefix("::/0") is None
    assert _normalize_prefix("104.16.0.0/13") == ipaddress.ip_network("104.16.0.0/13")
    assert _normalize_prefix("2606:4700::/32") == ipaddress.ip_network("2606:4700::/32")


def test_discover_prefixes_unions_raw_bgp_sources(monkeypatch):
    import src.bgp_discovery as module
    monkeypatch.setattr(module.time, "sleep", lambda _: None)

    def fake_fetch(url):
        if "routeviews" in url and "af=4" in url:
            return ["104.16.0.0/13", "10.0.0.0/8"]
        if "routeviews" in url and "af=6" in url:
            return ["2606:4700::/32"]
        if "stat.ripe.net" in url:
            return {"data": {"prefixes": [
                {"prefix": "104.16.0.0/13"},
                {"prefix": "172.64.0.0/13"},
                {"prefix": "2001:db8::/32"},
            ]}}
        raise AssertionError(url)

    ranges, meta = discover_prefixes(fake_fetch)
    assert set(ranges[4]) == {
        ipaddress.ip_network("104.16.0.0/13"),
        ipaddress.ip_network("172.64.0.0/13"),
    }
    assert set(ranges[6]) == {ipaddress.ip_network("2606:4700::/32")}
    assert meta["sources"]["routeviews_v4"]["prefixes"] == 1
    assert meta["sources"]["ripe_ris"]["prefixes"] == 2
    assert meta["union"]["prefixes"] == 3


def test_discovery_fails_closed_when_bgp_sources_unavailable(monkeypatch):
    import src.bgp_discovery as module
    monkeypatch.setattr(module.time, "sleep", lambda _: None)

    def fail(_):
        raise OSError("offline")

    try:
        discover_prefixes(fail)
    except RuntimeError as exc:
        assert "refusing to fall back to curated IP lists" in str(exc)
    else:
        raise AssertionError("expected fail-closed behavior")
