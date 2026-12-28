import ipaddress
import sqlite3

from residential.openasn_enricher import lookup_ip, enrich_inventory


def make_db():
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    cols = "asn,as_org,category,network_role,bad_asn,vpn_provider,mobile_carrier,enterprise_gw,cdn,hosting_extra,vpn_range,datacenter_range,core_verdict,core_sources"
    db.execute(f"CREATE TABLE v4(start INTEGER PRIMARY KEY,end INTEGER,{cols})")
    db.execute(f"CREATE TABLE v6(start BLOB PRIMARY KEY,end BLOB,{cols}) WITHOUT ROWID")
    values = (15169, "Google", "hosting", "content_network", 0, 0, 0, 0, 1, 0, 0, 1, "hosting", '["x4b_dc"]')
    db.execute(f"INSERT INTO v4 VALUES ({','.join('?' for _ in range(16))})",
               (int(ipaddress.ip_address("8.8.8.0")), int(ipaddress.ip_address("8.8.8.255")), *values))
    db.execute(f"INSERT INTO v6 VALUES ({','.join('?' for _ in range(16))})",
               (sqlite3.Binary(ipaddress.ip_address("2606:4700::").packed),
                sqlite3.Binary(ipaddress.ip_address("2606:4700::ffff").packed), *values))
    return db


def test_ipv4_ipv6_and_mapped_ipv6_lookup():
    db = make_db()
    assert lookup_ip(db, "8.8.8.8")["asn"] == 15169
    assert lookup_ip(db, "2606:4700::1")["lookup_status"] == "matched"
    assert lookup_ip(db, "::ffff:8.8.8.8")["asn"] == 15169
    db.close()


def test_unrouted_and_non_global_are_distinct():
    db = make_db()
    assert lookup_ip(db, "1.1.1.1")["lookup_status"] == "unrouted"
    assert lookup_ip(db, "192.168.1.1")["lookup_status"] == "non_global"
    db.close()


def test_openasn_never_verifies_residential_status():
    db = make_db()
    result = enrich_inventory({"candidates": [{"ip": "8.8.8.8", "residential_status": "verified"}]},
                              db, "2026-12-27T00:00:00Z")
    assert result["candidates"][0]["openasn"]["verdict"] == "hosting"
    assert result["candidates"][0]["openasn"]["sources"] == ["x4b_dc"]
    assert result["candidates"][0]["residential_status"] == "unverified"
    db.close()


def test_nym_isp_claim_conflicts_are_explicitly_flagged():
    db = make_db()
    result = enrich_inventory(
        {"candidates": [{"ip": "8.8.8.8", "network_type_hint": "isp_classified"}]},
        db, "2026-12-27T00:00:00Z"
    )
    candidate = result["candidates"][0]
    assert candidate["classification_crosscheck"]["status"] == "conflict"
    assert candidate["classification_crosscheck"]["openasn_verdict"] == "hosting"
    assert result["openasn_enrichment"]["nym_crosscheck_counts"]["conflict"] == 1
    db.close()


def test_sentnodes_residential_label_is_crosschecked_without_claiming_home_status():
    db = make_db()
    result = enrich_inventory(
        {"candidates": [{
            "ip": "8.8.8.8",
            "network_type_hint": "sentnodes_residential_label",
            "residential_status": "unverified",
        }]},
        db, "2026-12-27T00:00:00Z"
    )
    candidate = result["candidates"][0]
    assert candidate["classification_crosscheck"]["source_claim"] == "sentnodes_isResidential_third_party_label"
    assert candidate["classification_crosscheck"]["status"] == "conflict"
    assert candidate["residential_status"] == "unverified"
    assert result["openasn_enrichment"]["classification_crosscheck_counts"]["conflict"] == 1
    db.close()


def test_enrichment_recomputes_stale_candidate_count():
    db = make_db()
    result = enrich_inventory(
        {"candidate_count": 1, "candidates": [
            {"ip": "8.8.8.8"},
            {"ip": "2606:4700::1"},
        ]},
        db, "2026-12-27T00:00:00Z"
    )
    assert result["candidate_count"] == 2
    assert result["candidate_count"] == len(result["candidates"])
    db.close()
