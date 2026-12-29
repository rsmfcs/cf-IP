from __future__ import annotations

import argparse
import ipaddress
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from statistics import median
from typing import Any

API = "https://api.globalping.io/v1"
USER_AGENT = "cf-IP-residential-research/0.2"
SHORTLIST = Path("residential/data/isp-candidate-shortlist.json")
COUNTRY_CODES = {
    "Canada": "CA",
    "France": "FR",
    "Sweden": "SE",
    "Thailand": "TH",
    "United States": "US",
}
BASE_PROBE_COUNTRIES = ("US", "DE", "JP", "BR")
TIME_RE = re.compile(r"time[=<]\s*([0-9.]+)\s*ms", re.IGNORECASE)


def _request_json(url: str, payload: dict[str, Any] | None = None, timeout: int = 25) -> dict[str, Any]:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    request = urllib.request.Request(
        url,
        data=data,
        headers={
            "Accept": "application/json",
            "Content-Type": "application/json",
            "User-Agent": USER_AGENT,
        },
        method="POST" if data is not None else "GET",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = response.read(2 * 1024 * 1024 + 1)
    except urllib.error.HTTPError as exc:
        detail = exc.read(4096).decode("utf-8", "replace")
        raise RuntimeError(f"Globalping HTTP {exc.code}: {detail[:500]}") from exc
    if len(body) > 2 * 1024 * 1024:
        raise ValueError("Globalping response exceeded 2 MiB")
    value = json.loads(body.decode("utf-8"))
    if not isinstance(value, dict):
        raise ValueError("Globalping returned a non-object response")
    return value


def _endpoint(candidate: dict[str, Any]) -> tuple[str, int, int]:
    address = ipaddress.ip_address(str(candidate.get("ip", "")))
    version = int(candidate.get("ip_version", 0))
    if address.version != version or not address.is_global:
        raise ValueError(f"invalid public candidate address: {candidate.get('ip')}")
    endpoints = candidate.get("advertised_remote_addrs") or []
    port = None
    for value in endpoints:
        if not isinstance(value, str):
            continue
        try:
            if value.startswith("["):
                parsed = urllib.parse.urlsplit("//" + value)
                host, candidate_port = parsed.hostname, parsed.port
            else:
                host, raw_port = value.rsplit(":", 1)
                candidate_port = int(raw_port)
            if host == str(address) and 1 <= int(candidate_port) <= 65535:
                port = int(candidate_port)
                break
        except (ValueError, TypeError):
            continue
    if port is None:
        raise ValueError(f"no advertised port found for {address}")
    return str(address), version, port


def _locations(candidate: dict[str, Any]) -> list[dict[str, Any]]:
    countries = list(BASE_PROBE_COUNTRIES)
    local_code = COUNTRY_CODES.get(str(candidate.get("country")))
    if local_code and local_code not in countries:
        countries.append(local_code)
    locations = [{"country": country, "limit": 1} for country in countries]
    # Explicit China-side checks: AS9808 is China Mobile; country-level CN is
    # a fallback to any available mainland probe when no AS9808 probe is online.
    locations.append({"magic": "AS9808", "limit": 1})
    if "CN" not in countries:
        locations.append({"country": "CN", "limit": 1})
    return locations


def _create_measurement(candidate: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    ip, version, port = _endpoint(candidate)
    request = {
        "type": "ping",
        "target": ip,
        "locations": _locations(candidate),
        "measurementOptions": {
            "protocol": "TCP",
            "port": port,
            "packets": 3,
            # A literal IP target already fixes the address family. Globalping
            # rejects ipVersion when target is an IP literal (it is for domains).
        },
    }
    response = _request_json(f"{API}/measurements", request)
    measurement_id = response.get("id")
    if not isinstance(measurement_id, str) or not measurement_id:
        raise RuntimeError(f"Globalping did not return a measurement id for {ip}:{port}: {response}")
    return candidate, {"id": measurement_id, "ip": ip, "port": port, "ip_version": version}


def _poll_measurement(measurement: dict[str, Any], max_wait_seconds: int = 90) -> dict[str, Any]:
    deadline = time.monotonic() + max_wait_seconds
    last: dict[str, Any] = {}
    while time.monotonic() < deadline:
        last = _request_json(f"{API}/measurements/{measurement['id']}")
        status = str(last.get("status", "")).lower().replace("_", "-")
        if status not in {"in-progress", "pending", "running"}:
            return last
        time.sleep(0.6)
    raise TimeoutError(f"Globalping measurement {measurement['id']} did not finish in time")


def _result_row(candidate: dict[str, Any], measurement: dict[str, Any], payload: dict[str, Any]) -> dict[str, Any]:
    probe_results = []
    rtts: list[float] = []
    countries: set[str] = set()
    results = payload.get("results")
    if not isinstance(results, list):
        results = []
    for entry in results:
        if not isinstance(entry, dict):
            continue
        probe = entry.get("probe") if isinstance(entry.get("probe"), dict) else {}
        result = entry.get("result") if isinstance(entry.get("result"), dict) else {}
        raw = str(result.get("rawOutput") or result.get("output") or "")
        match = TIME_RE.search(raw)
        reachable = bool(match)
        rtt = float(match.group(1)) if match else None
        if rtt is not None:
            rtts.append(rtt)
        country = probe.get("country")
        if reachable and isinstance(country, str):
            countries.add(country)
        probe_results.append({
            "probe_country": country,
            "probe_city": probe.get("city"),
            "probe_asn": probe.get("asn"),
            "probe_network": probe.get("network"),
            "reachable": reachable,
            "rtt_ms": rtt,
            "result_status": result.get("status"),
            "error": result.get("error"),
            "raw_output": raw[:1200],
        })
    success_count = sum(1 for item in probe_results if item["reachable"])
    if success_count == 0 and probe_results:
        endpoint_status = "not_reachable_from_test_probes"
    elif success_count > 0 and len(countries) >= 2:
        endpoint_status = "multi_region_reachable"
    elif success_count > 0:
        endpoint_status = "reachable_from_one_region"
    else:
        endpoint_status = "no_probe_results"
    return {
        "ip": measurement["ip"],
        "ip_version": measurement["ip_version"],
        "port": measurement["port"],
        "source": candidate.get("source"),
        "country": candidate.get("country"),
        "city": candidate.get("city"),
        "asn": candidate.get("asn"),
        "network_name": candidate.get("network_name"),
        "cluster_id": candidate.get("cluster_id"),
        "globalping_measurement_id": measurement["id"],
        "measurement_status": payload.get("status"),
        "endpoint_status": endpoint_status,
        "successful_probe_count": success_count,
        "probe_result_count": len(probe_results),
        "reachable_probe_countries": sorted(countries),
        "median_rtt_ms": round(median(rtts), 2) if rtts else None,
        "probe_results": probe_results,
        "residential_status": "unverified",
        "actual_exit_ip_status": "not_verified",
    }


def run_probe(shortlist: dict[str, Any]) -> dict[str, Any]:
    candidates = [x for x in shortlist.get("candidates", []) if x.get("source") == "sentinel"]
    rows = []
    errors = []
    created = []
    # Keep creation sequential and bounded to stay comfortably within the public free allowance.
    for candidate in candidates:
        try:
            created.append(_create_measurement(candidate))
        except Exception as exc:
            errors.append({"ip": candidate.get("ip"), "error": str(exc)[:500]})

    for candidate, measurement in created:
        try:
            payload = _poll_measurement(measurement)
            rows.append(_result_row(candidate, measurement, payload))
        except Exception as exc:
            errors.append({"ip": measurement["ip"], "measurement_id": measurement["id"], "error": str(exc)[:500]})

    rows.sort(key=lambda x: (x["country"] or "", x["city"] or "", x["ip_version"], x["ip"]))
    reachable = sum(x["endpoint_status"] in {"multi_region_reachable", "reachable_from_one_region"} for x in rows)
    return {
        "schema_version": 1,
        "source": "Globalping public community probes",
        "fetched_at": datetime.now(timezone.utc).isoformat(),
        "test_type": "TCP ping to each Sentinel-advertised endpoint port; 3 packets per probe",
        "probe_locations": "US, DE, JP, BR, candidate country, China Mobile AS9808, and mainland China fallback; one probe per location",
        "candidate_count": len(candidates),
        "measurement_count": len(created),
        "result_count": len(rows),
        "reachable_endpoint_count": reachable,
        "ipv4_result_count": sum(x["ip_version"] == 4 for x in rows),
        "ipv6_result_count": sum(x["ip_version"] == 6 for x in rows),
        "errors": errors,
        "results": rows,
        "warning": "TCP reachability verifies only the advertised Sentinel endpoint and port from public probes. It does not verify tunnel operation, actual exit IP, household hosting, or ISP subscriber identity. No candidate is promoted to residential_verified.",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Independently probe Sentinel advertised endpoints using Globalping.")
    parser.add_argument("--input", type=Path, default=SHORTLIST)
    parser.add_argument("--output", type=Path, default=Path("residential/data/sentinel-globalping-probes.json"))
    args = parser.parse_args()
    shortlist = json.loads(args.input.read_text(encoding="utf-8"))
    result = run_probe(shortlist)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(
        "Sentinel Globalping verification completed: "
        f"{result['result_count']}/{result['candidate_count']} results, "
        f"{result['reachable_endpoint_count']} reachable endpoints, "
        f"{result['ipv4_result_count']} IPv4 and {result['ipv6_result_count']} IPv6."
    )
    if result["errors"]:
        print(f"Measurement errors: {len(result['errors'])}")
        for error in result["errors"]:
            print("Globalping probe error: " + json.dumps(error, ensure_ascii=False))
    return 0 if result["result_count"] == result["candidate_count"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
