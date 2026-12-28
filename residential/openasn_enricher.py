from __future__ import annotations

import argparse
import gzip
import hashlib
import ipaddress
import io
import json
import sqlite3
import sys
import tempfile
import urllib.request
from pathlib import Path
from typing import Any

BASE = "https://github.com/openasn/openasn/releases/download/latest"
MAX_GZIP = 20 * 1024 * 1024
MAX_DB = 80 * 1024 * 1024
SOURCE = "OpenASN core-v1 SQLite export"
FIELDS = ("asn", "as_org", "category", "network_role", "bad_asn", "vpn_provider",
          "mobile_carrier", "enterprise_gw", "cdn", "hosting_extra", "vpn_range",
          "datacenter_range", "core_verdict", "core_sources")


def _get(url: str, limit: int) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "cf-IP-residential-audit/0.1"})
    with urllib.request.urlopen(req, timeout=45) as response:
        data = response.read(limit + 1)
    if len(data) > limit:
        raise ValueError(f"download exceeds size limit: {url}")
    return data


def load_database(directory: Path) -> tuple[Path, str]:
    manifest = json.loads(_get(f"{BASE}/manifest.json", 2 * 1024 * 1024))
    matches = [f for f in manifest.get("files", []) if f.get("name") == "openasn.sqlite.gz"]
    if len(matches) != 1:
        raise ValueError("manifest must contain exactly one openasn.sqlite.gz")
    entry = matches[0]
    export = entry.get("export") or {}
    expected = {"format": "sqlite", "schema_version": 1, "schema_revision": 0,
                "classification_profile": "core-v1", "lookup_policy_version": 1,
                "scope": "tier_a", "tier_b_included": False}
    for key, value in expected.items():
        if export.get(key) != value:
            raise ValueError(f"unsupported OpenASN export identity: {key}")
    compressed = _get(f"{BASE}/openasn.sqlite.gz", MAX_GZIP)
    if len(compressed) != entry.get("bytes") or hashlib.sha256(compressed).hexdigest() != entry.get("sha256"):
        raise ValueError("OpenASN compressed asset hash/size mismatch")
    decoded = export.get("uncompressed") or {}
    if decoded.get("name") != "openasn.sqlite":
        raise ValueError("unexpected OpenASN decoded filename")
    path = directory / "openasn.sqlite"
    digest = hashlib.sha256()
    total = 0
    with gzip.GzipFile(fileobj=io.BytesIO(compressed)) as stream, path.open("wb") as out:
        while chunk := stream.read(1024 * 1024):
            total += len(chunk)
            if total > min(MAX_DB, int(decoded.get("bytes", MAX_DB))):
                raise ValueError("OpenASN SQLite exceeds decoded size limit")
            digest.update(chunk)
            out.write(chunk)
    if total != decoded.get("bytes") or digest.hexdigest() != decoded.get("sha256"):
        raise ValueError("OpenASN decoded asset hash/size mismatch")
    build_id = manifest.get("build_id")
    if not build_id:
        raise ValueError("OpenASN manifest missing build_id")
    return path, str(build_id)


def open_database(path: Path, expected_build: str) -> sqlite3.Connection:
    db = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    try:
        if db.execute("PRAGMA user_version").fetchone()[0] != 1:
            raise ValueError("unsupported OpenASN SQLite user_version")
        if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise ValueError("OpenASN SQLite integrity_check failed")
        meta = dict(db.execute("SELECT k,v FROM meta"))
        expected = {"schema_version": "1", "schema_revision": "0",
                    "classification_profile": "core-v1", "lookup_policy_version": "1",
                    "edition": "core", "scope": "tier_a", "tier_b_included": "false",
                    "build_id": expected_build}
        for key, value in expected.items():
            if meta.get(key) != value:
                raise ValueError(f"OpenASN database metadata mismatch: {key}")
        return db
    except Exception:
        db.close()
        raise


def lookup_ip(db: sqlite3.Connection, ip: str) -> dict[str, Any]:
    address = ipaddress.ip_address(ip)
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped:
        address = address.ipv4_mapped
    if not address.is_global:
        return {"lookup_status": "non_global", "verdict": "unknown", "sources": ["not_public_global"]}
    cols = ", ".join(FIELDS)
    if address.version == 4:
        value = int(address)
        row = db.execute(f"SELECT {cols}, end FROM v4 WHERE start<=? ORDER BY start DESC LIMIT 1", (value,)).fetchone()
        if row is None or row["end"] < value:
            return {"lookup_status": "unrouted", "verdict": "unknown", "sources": ["unrouted"]}
    else:
        value = address.packed
        row = db.execute(f"SELECT {cols}, end FROM v6 WHERE start<=? ORDER BY start DESC LIMIT 1",
                         (sqlite3.Binary(value),)).fetchone()
        if row is None or bytes(row["end"]) < value:
            return {"lookup_status": "unrouted", "verdict": "unknown", "sources": ["unrouted"]}
    result = {key: row[key] for key in FIELDS if key != "core_sources"}
    result["sources"] = json.loads(row["core_sources"])
    result["verdict"] = result.pop("core_verdict")
    result["lookup_status"] = "matched"
    return result


def enrich_inventory(inventory: dict[str, Any], db: sqlite3.Connection, build_id: str) -> dict[str, Any]:
    result = dict(inventory)
    candidates = []
    verdict_counts: dict[str, int] = {}
    crosscheck_counts = {"corroborated": 0, "conflict": 0, "inconclusive": 0, "not_checked": 0}
    for original in inventory.get("candidates", []):
        item = dict(original)
        try:
            item["openasn"] = lookup_ip(db, item["ip"])
            item["openasn_lookup_status"] = item["openasn"]["lookup_status"]
        except Exception as exc:
            item["openasn"] = {"lookup_status": "error", "verdict": "unknown", "sources": []}
            item["openasn_lookup_status"] = "error"
            item["openasn_lookup_error"] = str(exc)[:200]
        if item.get("openasn_lookup_status") == "matched":
            verdict = str(item["openasn"].get("verdict") or "unknown")
            verdict_counts[verdict] = verdict_counts.get(verdict, 0) + 1
        if item.get("network_type_hint") in {"isp_classified", "sentnodes_residential_label"}:
            verdict = item.get("openasn", {}).get("verdict")
            if item.get("openasn_lookup_status") != "matched":
                status = "not_checked"
            elif verdict == "residential_isp":
                status = "corroborated"
            elif verdict in {"hosting", "business", "vpn", "mobile"}:
                status = "conflict"
            else:
                status = "inconclusive"
            claim = (
                "sentnodes_isResidential_third_party_label"
                if item.get("network_type_hint") == "sentnodes_residential_label"
                else "nym_asn_residential_classification"
            )
            item["classification_crosscheck"] = {
                "source_claim": claim,
                "openasn_verdict": verdict or "unknown",
                "status": status,
                "warning": "Network classifications are cross-checks only; neither source proves a physical home connection."
            }
            crosscheck_counts[status] += 1
        item["residential_status"] = "unverified"
        candidates.append(item)
    result["candidates"] = candidates
    result["candidate_count"] = len(candidates)
    result["openasn_enrichment"] = {
        "source": SOURCE, "build_id": build_id, "scope": "tier_a",
        "lookup_count": len(candidates),
        "matched_count": sum(x.get("openasn_lookup_status") == "matched" for x in candidates),
        "unrouted_count": sum(x.get("openasn_lookup_status") == "unrouted" for x in candidates),
        "error_count": sum(x.get("openasn_lookup_status") == "error" for x in candidates),
        "verdict_counts": verdict_counts,
        "classification_crosscheck_counts": crosscheck_counts,
        "nym_crosscheck_counts": crosscheck_counts if any(
            x.get("network_type_hint") == "isp_classified" for x in candidates
        ) else {"corroborated": 0, "conflict": 0, "inconclusive": 0, "not_checked": 0},
        "attribution": "https://github.com/openasn/openasn/blob/main/ATTRIBUTION.md",
        "warning": "Network/ASN classification is not proof of a home broadband connection."
    }
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", type=Path, default=Path("residential/data/vpngate-candidates.json"))
    parser.add_argument("--output", type=Path, default=Path("residential/data/vpngate-candidates.json"))
    args = parser.parse_args(argv)
    inventory = json.loads(args.input.read_text(encoding="utf-8"))
    try:
        with tempfile.TemporaryDirectory(prefix="openasn-") as temp:
            path, build_id = load_database(Path(temp))
            db = open_database(path, build_id)
            try:
                output = enrich_inventory(inventory, db, build_id)
            finally:
                db.close()
        print(f"OpenASN {build_id}: {output['openasn_enrichment']['matched_count']}/{len(output['candidates'])} matched")
    except Exception as exc:
        output = dict(inventory)
        output["candidates"] = [{**x, "openasn_lookup_status": "error",
                                 "openasn_lookup_error": str(exc)[:200],
                                 "residential_status": "unverified"}
                                for x in inventory.get("candidates", [])]
        output["openasn_enrichment"] = {"source": SOURCE, "status": "unavailable",
                                         "error": str(exc)[:300],
                                         "error_count": len(output["candidates"]),
                                         "warning": "Best-effort lookup failed; original candidates retained."}
        print(f"OpenASN enrichment unavailable (non-fatal): {exc}", file=sys.stderr)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
