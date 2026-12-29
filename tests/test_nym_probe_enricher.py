from datetime import datetime, timezone
from unittest.mock import MagicMock, Mock, patch

from residential.nym_probe_enricher import enrich_probe_status, fetch_gateway_status, normalize_probe_status


def test_normalize_nym_probe_keeps_ipv4_ipv6_and_wireguard_dimensions():
    payload = {
        "last_probe": {
            "last_updated_utc": "2026-12-29T10:00:00Z",
            "outcome": {
                "as_exit": {
                    "can_connect": True,
                    "can_route_ip_external_v4": True,
                    "can_route_ip_external_v6": False,
                },
                "wg": {
                    "can_register": True,
                    "can_handshake_v4": True,
                    "can_handshake_v6": False,
                    "download_duration_milliseconds_v4": 1200,
                    "downloaded_file_size_bytes_v4": 1048576,
                },
            },
        }
    }
    result = normalize_probe_status(
        payload, now=datetime(2026, 12, 29, 11, 0, tzinfo=timezone.utc)
    )
    assert result["status"] == "available"
    assert result["is_stale"] is False
    assert result["exit"]["can_route_ip_external_v4"] is True
    assert result["exit"]["can_route_ip_external_v6"] is False
    assert result["wireguard"]["can_handshake_v4"] is True
    assert result["wireguard"]["can_handshake_v6"] is False
    assert result["wireguard"]["downloaded_file_size_bytes_v4"] == 1048576



def test_normalize_current_gateway_last_probe_result_with_root_timestamp():
    payload = {
        "gateway_identity_key": "node-a",
        "last_updated_utc": "2026-12-29T10:00:00Z",
        "last_probe_result": {
            "outcome": {
                "as_exit": {
                    "can_route_ip_external_v4": True,
                    "can_route_ip_external_v6": True,
                },
                "wg": {
                    "can_register": True,
                    "can_handshake_v4": True,
                    "can_handshake_v6": True,
                    "download_duration_milliseconds_v6": 1800,
                    "downloaded_file_size_bytes_v6": 1048576,
                },
            }
        },
    }
    result = normalize_probe_status(
        payload, now=datetime(2026, 12, 29, 11, 0, tzinfo=timezone.utc)
    )
    assert result["status"] == "available"
    assert result["probe_path"] == "$.last_probe_result"
    assert result["outcome_path"] == "$.last_probe_result.outcome"
    assert result["last_updated_utc"] == "2026-12-29T10:00:00Z"
    assert result["exit"]["can_route_ip_external_v6"] is True
    assert result["wireguard"]["can_handshake_v6"] is True
    assert result["wireguard"]["download_duration_milliseconds_v6"] == 1800


def test_last_probe_result_without_probe_dimensions_is_incomplete():
    result = normalize_probe_status({
        "last_updated_utc": "2026-12-29T10:00:00Z",
        "last_probe_result": {"message": "probe data unavailable"},
    })
    assert result["status"] == "incomplete"

def test_probe_freshness_is_marked_stale_after_six_hours():
    result = normalize_probe_status(
        {"last_probe": {"last_updated_utc": "2026-12-29T00:00:00Z", "outcome": {}}},
        now=datetime(2026, 12, 29, 7, 0, tzinfo=timezone.utc),
    )
    assert result["is_stale"] is True


def test_missing_or_invalid_probe_timestamp_is_not_treated_as_success():
    assert normalize_probe_status({})["status"] == "missing"
    result = normalize_probe_status({"last_probe": {"last_updated_utc": "bad", "outcome": {}}})
    assert result["status"] == "invalid_timestamp"
    assert result["is_stale"] is None


def test_probe_enrichment_deduplicates_identity_lookups_and_preserves_errors():
    candidates = [
        {"ip": "2001:db8::1", "nym_identity_key": "node-a"},
        {"ip": "198.51.100.1", "nym_identity_key": "node-a"},
        {"ip": "203.0.113.1", "nym_identity_key": "node-b"},
    ]
    calls = []

    def lookup(identity):
        calls.append(identity)
        if identity == "node-b":
            raise TimeoutError("probe API timeout")
        return {"last_probe": {"last_updated_utc": "2026-12-29T10:00:00Z", "outcome": {}}}

    counts = enrich_probe_status(
        candidates, lookup=lookup,
        now=datetime(2026, 12, 29, 11, 0, tzinfo=timezone.utc),
    )
    assert sorted(calls) == ["node-a", "node-b"]
    # A timestamp alone is not a usable probe: require actual exit/WireGuard dimensions.
    assert candidates[0]["nym_probe"]["status"] == "incomplete"
    assert candidates[1]["nym_probe"]["status"] == "incomplete"
    assert candidates[2]["nym_probe"]["status"] == "lookup_error"
    assert counts == {"available": 0, "missing": 0, "lookup_error": 1, "invalid_timestamp": 0, "incomplete": 2}



def test_normalize_probe_finds_last_probe_in_nested_api_envelopes():
    payload = {
        "data": {
            "gateway": {
                "identity_key": "node-a",
                "details": {
                    "last_probe": {
                        "last_updated_utc": "2026-12-29T10:00:00Z",
                        "outcome": {
                            "as_exit": {"can_route_ip_external_v6": True},
                            "wg": {"can_handshake_v6": True},
                        },
                    }
                },
            }
        }
    }
    result = normalize_probe_status(
        payload, now=datetime(2026, 12, 29, 11, 0, tzinfo=timezone.utc)
    )
    assert result["status"] == "available"
    assert result["probe_path"] == "$.data.gateway.details.last_probe"
    assert result["exit"]["can_route_ip_external_v6"] is True
    assert result["wireguard"]["can_handshake_v6"] is True


def test_missing_probe_reports_bounded_response_shape_for_schema_diagnostics():
    result = normalize_probe_status({"data": {"gateway": {"identity_key": "node-a"}}})
    assert result["status"] == "missing"
    assert any("$.data.gateway" in path for path in result["response_shape"])



def test_fetch_gateway_status_preserves_probe_sibling_to_nested_identity_metadata():
    response_payload = {
        "gateway": {"identity_key": "node-a"},
        "last_probe": {
            "last_updated_utc": "2026-12-29T10:00:00Z",
            "outcome": {"as_exit": {"can_route_ip_external_v6": True}},
        },
    }
    response = MagicMock()
    response.__enter__.return_value = response
    response.read.return_value = __import__("json").dumps(response_payload).encode("utf-8")
    with patch("residential.nym_probe_enricher.urllib.request.urlopen", return_value=response):
        payload = fetch_gateway_status("node-a")
    normalized = normalize_probe_status(
        payload, now=datetime(2026, 12, 29, 11, 0, tzinfo=timezone.utc)
    )
    assert normalized["status"] == "available"
    assert normalized["exit"]["can_route_ip_external_v6"] is True
