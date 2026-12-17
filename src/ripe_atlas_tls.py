"""Optional IPv6 TLS validation through the user's RIPE Atlas account.

This is a measurement backend only. It never supplies candidate IP addresses.
"""
import base64
import json
import os
import ssl
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

API = "https://atlas.ripe.net/api/v2"
SNI_HOST = "www.cloudflare.com"
REGIONS = ("HK", "TW", "JP", "KR", "SG", "US")


def select_atlas_candidates(candidates, selected_ips, candidate_diagnostics,
                            excluded_prefixes, tried_state, max_candidates=6, seed=0):
    selected_set=set(selected_ips or [])
    excluded=set(excluded_prefixes or [])
    diagnostics=candidate_diagnostics or {}
    def eligible(row):
        ip=row.get("ip","")
        diag=diagnostics.get(ip,{})
        errors=diag.get("cloudflare_error_codes",{})
        return (row.get("version")==6 and ip and row.get("bgp_prefix") not in excluded
                and not errors.get("1034",0) and not diag.get("http_200",0))
    preferred=[]; fallback=[]
    seen=set()
    for row in candidates:
        ip=row.get("ip")
        if not eligible(row) or ip in seen: continue
        seen.add(ip)
        if ip in selected_set: preferred.append(row)
        elif ip not in (tried_state or {}): fallback.append(row)
    if max_candidates <= 0:
        return []
    import random
    random.Random(seed).shuffle(fallback)

    # First pass: cover as many independent announced prefixes as possible.
    # Second pass: use remaining slots for additional addresses from prefixes
    # that still have eligible candidates. This makes a small Atlas budget
    # more informative than selecting several neighboring IPs from one prefix.
    ordered=preferred+fallback
    selected=[]
    used_ips=set()
    used_prefixes=set()
    for row in ordered:
        prefix=row.get("bgp_prefix") or f"ip:{row['ip']}"
        if prefix in used_prefixes:
            continue
        selected.append(row)
        used_ips.add(row["ip"])
        used_prefixes.add(prefix)
        if len(selected)>=max_candidates:
            return selected
    for row in ordered:
        if row["ip"] in used_ips:
            continue
        selected.append(row)
        used_ips.add(row["ip"])
        if len(selected)>=max_candidates:
            break
    return selected


def build_measurement_payload(target, country):
    return {
        "description": f"cf-IP independent IPv6 TLS candidate scan {target} from {country}",
        "definitions": [{
            "target": target,
            "description": f"cf-IP IPv6 TLS check {target} from {country}",
            "type": "sslcert",
            "af": 6,
            "port": 443,
            "hostname": SNI_HOST,
        }],
        "probes": [{
            "requested": 1,
            "type": "countries",
            "value": country,
            "tags_include": ["system-ipv6-works"],
        }],
        "is_oneoff": True,
        "is_public": False,
    }


def _request(path, api_key, method="GET", payload=None, timeout=20):
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = Request(
        API + path,
        data=data,
        method=method,
        headers={
            "Authorization": f"Key {api_key}",
            "Accept": "application/json",
            "Content-Type": "application/json",
            "User-Agent": "cf-IP-independent-discovery/1.0",
        },
    )
    with urlopen(req, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def hostname_matches_certificate_info(info, hostname=SNI_HOST):
    names = [value for kind, value in info.get("subjectAltName", ()) if kind == "DNS"]
    if not names:
        names = [
            value
            for rdn in info.get("subject", ())
            for kind, value in rdn
            if kind == "commonName"
        ]
    for pattern in names:
        if pattern.lower() == hostname.lower():
            return True
        if pattern.startswith("*."):
            suffix = pattern[1:].lower()
            if hostname.lower().endswith(suffix) and hostname.count(".") == pattern.count("."):
                return True
    return False


def certificate_matches_hostname(certificate, hostname=SNI_HOST):
    if not certificate:
        return False
    pem = certificate if isinstance(certificate, str) else certificate.decode("ascii", "ignore")
    if "-----BEGIN CERTIFICATE-----" not in pem:
        try:
            der = base64.b64decode(pem)
            pem = "-----BEGIN CERTIFICATE-----\n" + base64.encodebytes(der).decode("ascii") + "-----END CERTIFICATE-----\n"
        except Exception:
            return False
    path = None
    try:
        with tempfile.NamedTemporaryFile("w", encoding="ascii", delete=False) as handle:
            handle.write(pem)
            path = handle.name
        info = ssl._ssl._test_decode_cert(path)
        return hostname_matches_certificate_info(info, hostname)
    except Exception:
        return False
    finally:
        if path:
            try:
                os.unlink(path)
            except OSError:
                pass


def _create_measurement(ip, country, api_key):
    response = _request(
        "/measurements/",
        api_key,
        method="POST",
        payload=build_measurement_payload(ip, country),
    )
    ids = response.get("measurements") or []
    if not ids:
        raise RuntimeError(f"RIPE Atlas did not return a measurement ID for {country}")
    return int(ids[0])


def _fetch_results(measurement_id, api_key):
    response = _request(f"/measurements/{measurement_id}/results/?format=json", api_key)
    if isinstance(response, list):
        return response
    if isinstance(response, dict):
        return response.get("results") or []
    return []


def run_ipv6_tls_scan(candidates, api_key, max_candidates=6, wait_seconds=75):
    """Probe IPv6 candidates from six countries; results are TLS-only, not HTTP proof."""
    if not api_key:
        return {
            "enabled": False,
            "reason": "RIPE_ATLAS_API_KEY is not configured",
            "measurement_count": 0,
            "results_received": 0,
            "verified_by_region": {region: 0 for region in REGIONS},
            "verified_ips_by_region": {region: [] for region in REGIONS},
            "results": [],
            "errors": [],
        }

    selected = []
    seen = set()
    for row in candidates:
        ip = str(row.get("ip", ""))
        if row.get("version") != 6 or not ip or ip in seen:
            continue
        seen.add(ip)
        selected.append(row)
        if len(selected) >= max_candidates:
            break

    jobs = []
    errors = []
    for row in selected:
        for country in REGIONS:
            try:
                measurement_id = _create_measurement(row["ip"], country, api_key)
                jobs.append({
                    "ip": row["ip"],
                    "bgp_prefix": row.get("bgp_prefix"),
                    "country": country,
                    "measurement_id": measurement_id,
                    "results": None,
                })
            except Exception as exc:
                errors.append({
                    "ip": row["ip"],
                    "country": country,
                    "error": f"{type(exc).__name__}: {exc}",
                })

    deadline = time.monotonic() + max(0, wait_seconds)
    pending = list(jobs)
    while pending and time.monotonic() < deadline:
        completed = []
        with ThreadPoolExecutor(max_workers=8) as executor:
            future_map = {
                executor.submit(_fetch_results, job["measurement_id"], api_key): job
                for job in pending
            }
            for future in as_completed(future_map):
                job = future_map[future]
                try:
                    results = future.result()
                except Exception as exc:
                    job["last_error"] = f"{type(exc).__name__}: {exc}"
                    continue
                if results:
                    job["results"] = results
                    completed.append(job)
        pending = [job for job in pending if job not in completed]
        if pending and time.monotonic() < deadline:
            time.sleep(5)

    output = []
    verified = {region: set() for region in REGIONS}
    for job in jobs:
        result_items = job.get("results") or []
        if not result_items and job.get("last_error"):
            errors.append({
                "ip": job["ip"],
                "country": job["country"],
                "error": job["last_error"],
            })
        for item in result_items:
            certificates = item.get("cert") or []
            hostname_ok = any(certificate_matches_hostname(cert) for cert in certificates)
            if hostname_ok:
                verified[job["country"]].add(job["ip"])
            output.append({
                "ip": job["ip"],
                "country": job["country"],
                "bgp_prefix": job.get("bgp_prefix"),
                "measurement_id": job["measurement_id"],
                "probe_id": item.get("prb_id"),
                "probe_source_ip": item.get("src_addr") or item.get("from"),
                "destination_ip": item.get("dst_addr") or item.get("addr"),
                "time_to_connect_ms": item.get("ttc"),
                "tls_response_ms": item.get("rt"),
                "certificate_received": bool(certificates),
                "hostname_match": hostname_ok,
                "alert": item.get("alert"),
            })

    return {
        "enabled": True,
        "sni_hostname": SNI_HOST,
        "qualification": "RIPE_ATLAS_TLS_CERTIFICATE_ONLY; not an HTTP 200 or proxy/WebSocket qualification",
        "candidate_count": len(selected),
        "selected_prefix_count": len({row.get("bgp_prefix") or f"ip:{row['ip']}" for row in selected}),
        "selected_candidates": [
            {"ip": row["ip"], "bgp_prefix": row.get("bgp_prefix"),
             "sources": row.get("sources", [])}
            for row in selected
        ],
        "measurement_count": len(jobs),
        "results_received": len(output),
        "verified_by_region": {region: len(verified[region]) for region in REGIONS},
        "verified_ips_by_region": {region: sorted(verified[region]) for region in REGIONS},
        "results": output,
        "errors": errors[:100],
    }
