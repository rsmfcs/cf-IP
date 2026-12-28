import json

import pytest

from residential.validate_inventory import (
    summarize_cross_source_ips,
    validate_inventory,
    validate_file,
)


def test_validate_inventory_accepts_consistent_counts():
    data = {
        "candidate_count": 2,
        "candidates": [{"ip": "1.1.1.1"}, {"ip": "2606:4700::1"}],
        "asn_enrichment": {"lookup_count": 2},
        "openasn_enrichment": {"lookup_count": 2},
    }
    assert validate_inventory(data) == 2


@pytest.mark.parametrize(
    "data,expected",
    [
        (
            {"candidate_count": 1, "candidates": [{"ip": "1.1.1.1"}, {"ip": "8.8.8.8"}]},
            "candidate_count",
        ),
        (
            {
                "candidate_count": 2,
                "candidates": [{"ip": "1.1.1.1"}, {"ip": "8.8.8.8"}],
                "asn_enrichment": {"lookup_count": 1},
            },
            "asn_enrichment.lookup_count",
        ),
        (
            {
                "candidate_count": 2,
                "candidates": [{"ip": "1.1.1.1"}, {"ip": "8.8.8.8"}],
                "openasn_enrichment": {"lookup_count": 3},
            },
            "openasn_enrichment.lookup_count",
        ),
    ],
)
def test_validate_inventory_rejects_mismatched_counts(data, expected):
    with pytest.raises(ValueError, match=expected):
        validate_inventory(data)


def test_validate_file_reads_json_snapshot(tmp_path):
    path = tmp_path / "inventory.json"
    path.write_text(
        json.dumps({"candidate_count": 1, "candidates": [{"ip": "1.1.1.1"}]}),
        encoding="utf-8",
    )
    assert validate_file(path) == 1


def test_summarize_cross_source_ips_reports_unique_and_overlapping_addresses():
    inventories = {
        "vpngate": {"candidates": [{"ip": "1.1.1.1"}, {"ip": "2606:4700::1"}]},
        "nym": {"candidates": [{"ip": "1.1.1.1"}, {"ip": "8.8.8.8"}]},
        "sentinel": {"candidates": [{"ip": "9.9.9.9"}]},
    }
    result = summarize_cross_source_ips(inventories)
    assert result["record_count"] == 5
    assert result["unique_ip_count"] == 4
    assert result["duplicate_ip_count"] == 1
    assert result["duplicates"] == {"1.1.1.1": ["nym", "vpngate"]}
