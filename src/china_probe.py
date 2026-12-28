"""China mainland carrier probing for Cloudflare edge IP ranking.

Uses Globalping's public probes on China Telecom, Unicom and Mobile eyeball
networks. The GitHub Actions runner's own RTT is retained as a fallback only.
"""
from __future__ import annotations

import ipaddress
import json
import os
import statistics
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from typing import Any

API = "https://api.globalping.io/v1"
ISPS = {
    4134: "CT", 4812: "CT", 4809: "CT", 134774: "CT", 136188: "CT",
    4837: "CU", 17621: "CU", 17622: "CU", 17623: "CU", 9929: "CU", 4808: "CU",
    9808: "CM", 24400: "CM", 24445: "CM", 56040: "CM", 56041: "CM",
    56042: "CM", 56044: "CM", 56046: "CM", 56047: "CM", 56048: "CM",
}
KEEP_HOURS = 168  # Only accept domestic evidence from the last 7 days.
DEFAULT_BUDGET = 24
MIN_PROBES_PER_ISP = 2
MAX_CHINA_RTT_MS = 300.0
REQUIRED_SUBSCRIPTION_CARRIERS = ("CU", "CM")
PROBES_PER_ISP = 1
ISP_LOCATIONS = [
    {"country": "CN", "asn": 4134, "tags": ["eyeball-network"], "limit": PROBES_PER_ISP},
    {"country": "CN", "asn": 4837, "tags": ["eyeball-network"], "limit": PROBES_PER_ISP},
    {"country": "CN", "asn": 9808, "tags": ["eyeball-network"], "limit": PROBES_PER_ISP},
]
# One Globalping measurement now probes one carrier for one IP. Carrier evidence
# is accumulated across scheduled runs, reducing the per-IP cost from 3 to 1.
GLOBALPING_CREDITS_PER_IP = 1
ISP_LOCATION_BY_CARRIER = {
    "CT": ISP_LOCATIONS[0],
    "CU": ISP_LOCATIONS[1],
    "CM": ISP_LOCATIONS[2],
}
# Only rotate through China Mobile ASNs that have produced real Globalping
# probe results in this project. Other ASNs in ISPS remain valid classification
# hints for returned probes, but are not assumed to have Globalping probe
# coverage. AS24400 returned HTTP 422 in production and is excluded until
# independently validated. This avoids spending quota on unserviceable targets.
VALIDATED_CM_PROBE_ASNS = (9808, 24445)
# Production history shows Globalping HTTP 422 for AS17622, AS17623 and AS9929;
# only these three Unicom ASNs have returned usable probe results consistently.
VALIDATED_CU_PROBE_ASNS = (4837, 17621, 4808)
ISP_LOCATIONS_BY_CARRIER = {
    "CT": [ISP_LOCATION_BY_CARRIER["CT"]],
    # Do not pin every Unicom attempt to AS4837. Globalping coverage varies
    # by ASN; rotate across known China Unicom networks and classify the
    # returned probe by its observed ASN, never by the requested ASN.
    "CU": [
        {"country": "CN", "asn": asn, "tags": ["eyeball-network"], "limit": 1}
        for asn in VALIDATED_CU_PROBE_ASNS
    ],
    "CM": [
        {"country": "CN", "asn": asn, "tags": ["eyeball-network"], "limit": 1}
        for asn in VALIDATED_CM_PROBE_ASNS
    ],
}


def _location_for_attempt(
    carrier: str, ip: str, attempts: list[dict] | None = None,
    target_colo: str | None = None,
) -> dict:
    """Rotate through validated carrier ASNs; never pin a route to a stale city.

    HKG is a Cloudflare edge target, not a Globalping probe city. A city-pinned
    Nanning+AS4837 request returned HTTP 422 in production and the completed
    requests did not reliably originate in Nanning. Keep the HKG intent in the
    attempt ledger, but choose only validated nationwide carrier ASNs here.
    """
    rows = attempts or []
    locations = ISP_LOCATIONS_BY_CARRIER.get(carrier) or [ISP_LOCATION_BY_CARRIER[carrier]]
    if carrier == "CU":
        prior = sum(1 for row in rows if str(row.get("isp") or "") == carrier)
    else:
        prior = sum(
            1 for row in rows
            if str(row.get("ip") or "") == ip
            and str(row.get("isp") or "") == carrier
        )
    return locations[prior % len(locations)]
GLOBALPING_SAFETY_RESERVE_CREDITS = 1  # Leave one credit unused.
# IPv4 runs first. Reserve at most two IPv6 measurements so low shared quota
# cannot starve IPv4; carrier evidence accumulates across runs.
IPV6_RESERVED_MEASUREMENTS = 2
IPV6_RESERVED_CREDITS = IPV6_RESERVED_MEASUREMENTS * GLOBALPING_CREDITS_PER_IP


def dynamic_ipv6_reserve(remaining_credits: int) -> int:
    """Reserve IPv6 capacity without letting the IPv4-first pipeline consume it.

    With only two credits, keep one safety credit and give the sole usable
    credit to IPv6. There is not enough quota to fund both families in that
    case; IPv6 is preferred because it has been repeatedly starved by the
    IPv4-first execution order. With three or more credits, preserve one
    affordable IPv4 check and reserve up to the configured IPv6 share.
    """
    remaining = max(0, int(remaining_credits))
    spendable_after_safety = max(0, remaining - GLOBALPING_SAFETY_RESERVE_CREDITS)
    if spendable_after_safety <= GLOBALPING_CREDITS_PER_IP:
        return spendable_after_safety
    ipv4_floor = GLOBALPING_CREDITS_PER_IP
    available_for_ipv6 = max(0, spendable_after_safety - ipv4_floor)
    whole_measurements = available_for_ipv6 // GLOBALPING_CREDITS_PER_IP
    return min(IPV6_RESERVED_CREDITS, whole_measurements * GLOBALPING_CREDITS_PER_IP)

# Cloudflare colo codes observed from mainland Globalping probes.
# HKG is the Hong Kong edge; these well-known airport codes identify US metros.
US_COLO_CODES = {
    "ATL", "AUS", "BNA", "BOS", "BUF", "BWI", "CLE", "CLT", "CMH",
    "DAL", "DCA", "DEN", "DFW", "DTW", "EWR", "FLL", "HNL", "IAD",
    "IAH", "IND", "JAX", "JFK", "LAS", "LAX", "MCI", "MCO", "MIA",
    "MKE", "MSP", "MSY", "OAK", "OKC", "OMA", "ORD", "PDX", "PHL",
    "PHX", "PIT", "RDU", "SAN", "SAT", "SDF", "SEA", "SFO", "SJC",
    "SLC", "SMF", "STL", "TPA", "TUL",
}
TAIWAN_COLO_CODES = {"TPE", "KHH"}
JAPAN_COLO_CODES = {"NRT", "KIX", "FUK", "OKA"}
KOREA_COLO_CODES = {"ICN"}
SINGAPORE_COLO_CODES = {"SIN"}

# Region subscriptions use Cloudflare colo evidence observed by mainland
# probes. One address may legitimately appear in more than one region file
# when different mainland routes reach different Cloudflare edges.
REGION_COLO_GROUPS = {
    "hk": ("中国香港", frozenset({"HKG"})),
    "tw": ("中国台湾", frozenset(TAIWAN_COLO_CODES)),
    "jp": ("日本", frozenset(JAPAN_COLO_CODES)),
    "kr": ("韩国", frozenset(KOREA_COLO_CODES)),
    "sg": ("新加坡", frozenset(SINGAPORE_COLO_CODES)),
    "us": ("美国", frozenset(US_COLO_CODES)),
}
FOCUS_REGION_GROUPS = tuple(
    (region, values[1]) for region, values in REGION_COLO_GROUPS.items()
)
FOCUS_COLO_CODES = set().union(*(codes for _, codes in FOCUS_REGION_GROUPS))
TARGET_COLO_CODES = FOCUS_COLO_CODES


def _source_colo_hints(item: dict) -> set[str]:
    """Normalize non-authoritative source colo hints for probe scheduling only."""
    values = item.get("source_colos") or []
    if isinstance(values, str):
        values = [values]
    single = item.get("source_colo")
    if single:
        values = [*values, single]
    hints = set()
    for value in values:
        code = str(value or "").strip().upper()
        if len(code) == 3 and code.isalpha():
            hints.add(code)
        elif len(code) >= 3 and code[-3:].isalpha():
            hints.add(code[-3:])
    return hints


def _hkg_hint_disproved_by_mainland_probes(ip: str, records: list[dict]) -> bool:
    """Demote an HKG source hint only after two distinct mainland probes see other POPs."""
    non_hkg_probe_keys: set[str] = set()
    hkg_probe_keys: set[str] = set()
    for row in records:
        if str(row.get("ip") or "") != str(ip) or not row.get("ok"):
            continue
        colo = str(row.get("colo") or "").strip().upper()
        if not colo:
            continue
        probe_key = str(row.get("probe_key") or "legacy-single-probe")
        if colo == "HKG":
            hkg_probe_keys.add(probe_key)
        else:
            non_hkg_probe_keys.add(probe_key)
    return len(non_hkg_probe_keys) >= 2 and not hkg_probe_keys


HKG_NONMATCH_PROBE_LIMIT = 3


def _hkg_verification_incomplete(
    source_hints: set[str], hkg_probe_counts: dict[str, int],
    hint_disproved: bool = False,
    non_hkg_probe_counts: dict[str, int] | None = None,
) -> bool:
    """Continue HKG checks only while a carrier has not repeatedly seen other POPs.

    Two distinct HKG observations qualify the HKG route. Three distinct
    successful observations at other POPs stop HKG-specific retries for that
    carrier, without affecting its ordinary carrier qualification.
    """
    if hint_disproved or "HKG" not in source_hints:
        return False
    non_hkg_probe_counts = non_hkg_probe_counts or {}
    return any(
        int(hkg_probe_counts.get(carrier, 0) or 0) < MIN_PROBES_PER_ISP
        and int(non_hkg_probe_counts.get(carrier, 0) or 0) < HKG_NONMATCH_PROBE_LIMIT
        for carrier in REQUIRED_SUBSCRIPTION_CARRIERS
    )


def _edge_region_from_colos(colo_counts: dict[str, int]) -> str:
    """Return the dominant corroborated region for the legacy single-label field."""
    counts = {str(code).upper(): int(count) for code, count in colo_counts.items()}
    candidates: list[tuple[int, int, str]] = []
    for priority, (label, colos) in enumerate(REGION_COLO_GROUPS.values()):
        matches = [(counts.get(code, 0), code) for code in colos if counts.get(code, 0) >= 2]
        if matches:
            count, code = max(matches)
            candidates.append((count, -priority, f"{label}-{code}"))
    if not candidates:
        return ""
    return max(candidates, key=lambda row: (row[0], row[1], row[2]))[2]


def calculate_probe_budget(remaining_credits: int, configured_budget: int, reserve_credits: int = 2) -> int:
    """Convert remaining Globalping credits into a safe IP measurement budget."""
    remaining = max(0, int(remaining_credits))
    configured = max(0, int(configured_budget))
    reserve = max(0, int(reserve_credits))
    affordable = max(0, (remaining - reserve) // GLOBALPING_CREDITS_PER_IP)
    return min(configured, affordable)


USER_AGENT = "cf-IP-china-probe (+https://github.com/rsmfcs/cf-IP)"


def _request(url: str, *, method: str = "GET", body: dict | None = None,
             timeout: float = 12.0) -> dict:
    headers = {"User-Agent": USER_AGENT}
    token = os.getenv("GLOBALPING_TOKEN", "").strip()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = None
    if body is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(body).encode("utf-8")
    req = Request(url, data=data, headers=headers, method=method)
    with urlopen(req, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def _create_measurement(ip: str, locations: list | str) -> dict:
    body = {
        "type": "http",
        "target": ip,
        "locations": locations,
        "measurementOptions": {
            "protocol": "HTTPS",
            "port": 443,
            "request": {
                "host": "www.cloudflare.com",
                "path": "/cdn-cgi/trace",
                "method": "GET",
            },
        },
    }
    return _request(f"{API}/measurements", method="POST", body=body, timeout=15)


def _wait_measurement(measurement_id: str, timeout_seconds: int = 24) -> dict | None:
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        time.sleep(1.2)
        try:
            result = _request(f"{API}/measurements/{measurement_id}", timeout=10)
        except (OSError, ValueError):
            continue
        if result.get("status") and result.get("status") != "in-progress":
            return result
    return None


def _parse_probe_result(item: dict) -> dict | None:
    result = item.get("result") or {}
    probe = item.get("probe") or {}
    asn = int(probe.get("asn") or 0)
    isp = ISPS.get(asn)
    if not isp:
        network = str(probe.get("network") or "").lower()
        isp = ("CU" if "unicom" in network else "CM" if "mobile" in network
               else "CT" if "telecom" in network or "chinanet" in network else None)
    if not isp:
        return None

    status_code = int(result.get("statusCode") or 0)
    body = str(result.get("rawBody") or "")
    trace_ok = any(line.startswith("fl=") for line in body.splitlines()) and any(
        line.startswith("colo=") for line in body.splitlines()
    )
    timings = result.get("timings") or {}
    tcp_ms = timings.get("tcp")
    total_ms = timings.get("total")
    ok = (
        result.get("status") == "finished"
        and 200 <= status_code < 400
        and trace_ok
        and tcp_ms is not None
    )
    colo = ""
    for line in body.splitlines():
        if line.startswith("colo="):
            colo = line.split("=", 1)[1].strip().upper()[:3]
    probe_id = str(probe.get("id") or probe.get("probeId") or "").strip().lower()
    fallback_probe_key = "|".join(str(probe.get(key) or "").strip().lower() for key in
                                  ("country", "region", "city", "state", "latitude", "longitude")) + f"|{asn}"
    return {
        "isp": isp,
        "ok": bool(ok),
        "rtt_ms": round(float(tcp_ms), 2) if ok else None,
        "total_ms": round(float(total_ms), 2) if ok and total_ms is not None else None,
        "colo": colo if ok else "",
        "asn": asn,
        # Prefer Globalping's stable probe ID. Location-only keys can merge
        # distinct probes in the same city and undercount independent evidence.
        "probe_key": f"id:{probe_id}|{asn}" if probe_id else fallback_probe_key,
        "probe_key_source": "globalping_probe_id" if probe_id else "globalping_location_fingerprint",
        "probe_country": str(probe.get("country") or "").strip().upper(),
        "probe_region": str(probe.get("region") or "").strip(),
        "probe_city": str(probe.get("city") or "").strip(),
        "probe_latitude": probe.get("latitude"),
        "probe_longitude": probe.get("longitude"),
    }


def _load_history(path: Path) -> dict:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(value, dict):
            return value
    except (OSError, ValueError):
        pass
    return {"cursor": 0, "records": []}


def _save_history(path: Path, history: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(history, ensure_ascii=False, indent=2), encoding="utf-8")
    temp.replace(path)


def _carrier_status(samples: list[dict]) -> dict:
    """Require two distinct successful mainland probes and median TCP RTT <= 300 ms.

    Keep the newest observation for every distinct probe, then evaluate *all*
    currently successful probes. Limiting the calculation to the newest two
    distinct probes made a later failed probe hide an older valid success and
    incorrectly revoke an otherwise qualified address.
    """
    latest_by_probe = {}
    for sample in sorted(samples, key=lambda x: str(x.get("at") or ""), reverse=True):
        key = str(sample.get("probe_key") or "legacy-single-probe")
        latest_by_probe.setdefault(key, sample)
    successful = [
        float(x["rtt_ms"]) for x in latest_by_probe.values()
        if x.get("ok") and x.get("rtt_ms") is not None
    ]
    median_rtt = round(statistics.median(successful), 2) if successful else None
    return {
        "rtt_ms": median_rtt,
        "probe_count": len(latest_by_probe),
        "success_probe_count": len(successful),
        "qualified": (
            len(successful) >= MIN_PROBES_PER_ISP
            and median_rtt is not None
            and median_rtt <= MAX_CHINA_RTT_MS
        ),
    }


def _next_carrier_to_probe(
    ip: str,
    records: list[dict],
    attempts: list[dict] | None = None,
    run_counts: dict[str, int] | None = None,
    target_colo: str | None = None,
) -> str:
    """Balance CU/CM attempts per IP and across the current scan.

    The old selector always returned CU for every fresh IP and retried CU after
    failures because it considered successful evidence only. This starved CM.
    Scheduling uses both successful evidence and persisted attempt history;
    qualification still uses only distinct successful probe evidence.
    """
    rows = [row for row in records if str(row.get("ip") or "") == ip]
    attempt_rows = [
        row for row in (attempts or [])
        if str(row.get("ip") or "") == ip
    ]
    successes: dict[str, int] = {}
    attempt_counts: dict[str, int] = {}
    for isp in ("CU", "CM", "CT"):
        latest_by_probe: dict[str, dict] = {}
        for row in sorted(rows, key=lambda x: str(x.get("at") or ""), reverse=True):
            if str(row.get("isp") or "") != isp:
                continue
            key = str(row.get("probe_key") or "legacy-single-probe")
            latest_by_probe.setdefault(key, row)
        successes[isp] = sum(
            1 for row in latest_by_probe.values()
            if row.get("ok") and row.get("rtt_ms") is not None
        )
        persisted_attempts = sum(
            1 for row in attempt_rows if str(row.get("isp") or "") == isp
        )
        # Backfill scheduling history for older records created before the
        # explicit attempt ledger was introduced.
        attempt_counts[isp] = persisted_attempts or sum(
            1 for row in rows if str(row.get("isp") or "") == isp
        )

    run_counts = run_counts or {}
    # CM is the primary network; complete its evidence before CU.
    required = ("CM", "CU")
    # For HKG-hinted candidates, ordinary carrier qualification is not enough:
    # both China Unicom and China Mobile must independently observe the HKG
    # edge. Otherwise an address with CM->HKG and CU->SJC would stop receiving
    # CU measurements as soon as both carriers passed the generic RTT gate.
    if str(target_colo or "").upper() == "HKG":
        hkg_successes: dict[str, int] = {}
        for isp in required:
            latest_hkg_by_probe: dict[str, dict] = {}
            for row in sorted(rows, key=lambda x: str(x.get("at") or ""), reverse=True):
                if str(row.get("isp") or "") != isp:
                    continue
                if str(row.get("colo") or "").upper() != "HKG" or not row.get("ok"):
                    continue
                probe_key = str(row.get("probe_key") or "legacy-single-probe")
                latest_hkg_by_probe.setdefault(probe_key, row)
            hkg_successes[isp] = len(latest_hkg_by_probe)
        non_hkg_successes: dict[str, int] = {}
        for isp in required:
            latest_by_probe: dict[str, dict] = {}
            for row in sorted(rows, key=lambda x: str(x.get("at") or ""), reverse=True):
                if str(row.get("isp") or "") != isp or not row.get("ok"):
                    continue
                if not str(row.get("colo") or "").strip():
                    continue
                probe_key = str(row.get("probe_key") or "legacy-single-probe")
                latest_by_probe.setdefault(probe_key, row)
            non_hkg_successes[isp] = sum(
                1 for row in latest_by_probe.values()
                if str(row.get("colo") or "").upper() != "HKG"
            )
        missing_hkg = [
            isp for isp in required
            if hkg_successes[isp] < MIN_PROBES_PER_ISP
            and non_hkg_successes[isp] < HKG_NONMATCH_PROBE_LIMIT
        ]
        if missing_hkg:
            return min(
                missing_hkg,
                key=lambda isp: (
                    0 if isp == "CM" else 1,
                    hkg_successes[isp],
                    attempt_counts[isp],
                    int(run_counts.get(isp, 0)),
                    required.index(isp),
                ),
            )
    carrier_status = {
        isp: _carrier_status([row for row in rows if str(row.get("isp") or "") == isp])
        for isp in ("CU", "CM", "CT")
    }
    # A carrier is complete only when it has two distinct successful probes
    # AND its median RTT passes the subscription threshold. Counting successes
    # alone previously allowed CT bonus probes to consume credits while CU/CM
    # still failed the latency gate.
    incomplete = [isp for isp in required if not carrier_status[isp]["qualified"]]
    if incomplete:
        # Balance evidence across the two required ISPs. Finish the carrier
        # with less evidence first; never keep piling CU successes onto an IP
        # that has no CM evidence (or vice versa).
        return min(
            incomplete,
            key=lambda isp: (
                0 if isp == "CM" else 1,
                successes[isp],
                attempt_counts[isp],
                int(run_counts.get(isp, 0)),
                required.index(isp),
            ),
        )
    if not carrier_status["CT"]["qualified"]:
        return "CT"
    return min(
        required,
        key=lambda isp: (
            attempt_counts[isp],
            int(run_counts.get(isp, 0)),
            required.index(isp),
        ),
    )


def is_mobile_qualified(carrier_qualified: dict[str, bool] | None) -> bool:
    """Primary subscription gate: China Mobile must pass independently."""
    return bool((carrier_qualified or {}).get("CM"))


def is_unicom_qualified(carrier_qualified: dict[str, bool] | None) -> bool:
    """Unicom subscription gate: China Unicom must pass independently."""
    return bool((carrier_qualified or {}).get("CU"))


def is_mobile_unicom_qualified(carrier_qualified: dict[str, bool] | None) -> bool:
    """Dual-carrier gate: both China Unicom and China Mobile must pass."""
    carrier_qualified = carrier_qualified or {}
    return all(bool(carrier_qualified.get(isp)) for isp in REQUIRED_SUBSCRIPTION_CARRIERS)


def _probe_target_sort_key(item: dict, last_tested: dict, oldest: datetime) -> tuple:
    """Prefer the least recently tested address; use seeds/ranges only as tie-breakers."""
    ip = str(item.get("ip") or "")
    return (
        0 if item.get("priority_continue_verification") else 1,
        -int(item.get("china_probe_hkg_success_progress", item.get("china_probe_success_progress", 0)) or 0),
        0 if item.get("priority_local_benchmark") else 1,
        0 if item.get("priority_history") else 1,
        0 if item.get("priority_focus_region") and not (
            item.get("hkg_source_hint_disproved_by_mainland")
            and not (_source_colo_hints(item) - {"HKG"})
        ) else 1,
        0 if item.get("priority_edge_region") else 1,
        0 if item.get("priority_hkg_prefix_sample") else 1,
        last_tested.get(ip, oldest),
        0 if item.get("priority_seed") else 1,
        0 if item.get("priority_ipv4") else 1,
        -float(item.get("score") or 0),
    )


def _spread_local_benchmark_targets(local: list[dict], key, quota: int) -> list[dict]:
    """Interleave local benchmark candidates across distinct /64 or /24 neighborhoods.

    Candidate lists are otherwise IP-sorted, which can spend the entire local
    probe share on the numerically first prefix. Round-robin prefix queues so
    every user-measured neighborhood gets an opportunity before a prefix gets
    a second probe.
    """
    quota = max(0, int(quota))
    if quota <= 0 or not local:
        return []
    groups: dict[str, list[dict]] = {}
    for item in local:
        try:
            address = ipaddress.ip_address(str(item.get("ip") or ""))
        except ValueError:
            continue
        prefix_len = 64 if address.version == 6 else 24
        network = str(ipaddress.ip_network(f"{address}/{prefix_len}", strict=False))
        groups.setdefault(network, []).append(item)
    queues = []
    for network, items in groups.items():
        queue = sorted(items, key=key)
        queues.append((min(key(item) for item in queue), network, queue))
    queues.sort(key=lambda row: (row[0], row[1]))
    selected: list[dict] = []
    while len(selected) < quota:
        progressed = False
        for _, _, queue in queues:
            if queue and len(selected) < quota:
                selected.append(queue.pop(0))
                progressed = True
        if not progressed:
            break
    return selected


def select_probe_targets(
    candidates: list[dict], last_tested: dict, oldest: datetime, budget: int,
    region_cursor: int = 0,
) -> list[dict]:
    """Prioritize local benchmark neighborhoods while preserving regional and broad discovery."""
    budget = max(0, int(budget))
    if not budget:
        return []
    key = lambda item: _probe_target_sort_key(item, last_tested, oldest)

    # When at least six independent HKG candidates are available, expand the
    # Hong Kong validation lane. Keep two broad-discovery slots and preserve
    # at least one local sample from each of the 13 measured IPv6 /64s.
    eligible_hkg_count = sum(
        1 for item in candidates
        if item.get("priority_focus_region")
        and not item.get("priority_seed")
        and not item.get("priority_local_benchmark")
        and (_source_colo_hints(item) & {"HKG"})
        and not item.get("hkg_source_hint_disproved_by_mainland")
    )
    expanded_hkg_lane = budget >= 20 and eligible_hkg_count >= 6
    # Raise the HKG lane when the IPv6 probe budget is expanded; local /64
    # coverage and two broad-exploration slots remain protected.
    regional_focus_limit = 8 if expanded_hkg_lane else 4

    # Exact user/source seeds get a dedicated share; locally measured prefix
    # neighborhoods get the next share. Evidence still requires independent
    # carrier probes and the normal qualification gate.
    seeds = sorted((item for item in candidates if item.get("priority_seed")), key=key)
    seed_quota = min(len(seeds), max(1, (budget + 3) // 4))
    selected_seeds = seeds[:seed_quota]
    used_seed = {str(item.get("ip")) for item in selected_seeds}
    after_seeds = [item for item in candidates if str(item.get("ip")) not in used_seed]
    local = sorted(
        (item for item in after_seeds if item.get("priority_local_benchmark")),
        key=key,
    )
    remaining_after_seeds = budget - len(selected_seeds)
    # Keep local measurements as the majority lane. When a sufficiently
    # large HKG pool exists, target 60% local samples and reserve up to eight
    # regional slots for HKG plus two broad-discovery slots. Otherwise retain
    # the previous 75% local target. The 13-prefix floor protects local /64
    # coverage whenever the remaining budget can support it.
    nonlocal_floor = (
        min(2, max(1, remaining_after_seeds // 4))
        if remaining_after_seeds >= 3 else 0
    )
    local_share = 60 if expanded_hkg_lane else 75
    local_target_quota = max(
        13,
        (remaining_after_seeds * local_share + 99) // 100,
    )
    hkg_reserve = (
        min(
            regional_focus_limit,
            eligible_hkg_count,
            max(0, remaining_after_seeds - local_target_quota - nonlocal_floor),
        )
        if expanded_hkg_lane else 0
    )
    local_quota = min(
        len(local),
        max(0, remaining_after_seeds - hkg_reserve - nonlocal_floor),
        local_target_quota,
    )
    selected_local = _spread_local_benchmark_targets(local, key, local_quota)
    used_local = used_seed | {str(item.get("ip")) for item in selected_local}
    remaining = [item for item in candidates if str(item.get("ip")) not in used_local]
    remaining_budget = budget - len(selected_seeds) - len(selected_local)

    focus = sorted(
        (
            item for item in remaining
            if item.get("priority_focus_region")
            # A candidate whose only regional evidence was HKG must not
            # fall back into the generic focus queue after mainland probes
            # disproved that HKG hint. Keep it in the broad pool instead.
            and not (
                item.get("hkg_source_hint_disproved_by_mainland")
                and not (_source_colo_hints(item) - {"HKG"})
            )
        ),
        key=key,
    )
    # Keep two slots for non-regional/history exploration when possible; use
    # the reserved regional share for focus candidates, with HKG first below.
    focus_quota = min(
        len(focus), min(regional_focus_limit, max(1, remaining_budget - 2))
    ) if remaining_budget else 0
    remaining_budget -= focus_quota
    priority = sorted(
        (
            item for item in remaining
            if not item.get("priority_local_benchmark")
            and not item.get("priority_focus_region")
            and (item.get("priority_history") or item.get("priority_seed") or item.get("priority_ipv4"))
        ),
        key=key,
    )
    general = sorted(
        (
            item for item in remaining
            if not item.get("priority_local_benchmark")
            and not item.get("priority_focus_region")
            and not item.get("priority_history")
            and not item.get("priority_seed")
            and not item.get("priority_ipv4")
        ),
        key=key,
    )
    priority_quota = (remaining_budget + 1) // 2
    general_quota = remaining_budget - priority_quota

    # Hong Kong is the primary regional target for this project. When HKG
    # candidates are available, give them the entire regional focus quota first;
    # the local benchmark share and broad exploration floor remain intact.
    # This changes scheduling only; every selected address still needs the
    # normal independent mainland CU+CM evidence.
    selected_focus: list[dict] = []
    hk_focus = sorted(
        (
            item for item in focus
            if _source_colo_hints(item) & {"HKG"}
            and not item.get("hkg_source_hint_disproved_by_mainland")
        ),
        # Finish partially verified HKG candidates before opening fresh
        # addresses. Otherwise new learned-prefix samples can repeatedly take
        # the six HKG slots while existing candidates never accumulate the
        # second CU/CM probe required by the subscription gate. Among candidates
        # at the same verification stage, learned HKG-positive prefixes remain
        # ahead of generic/stale source hints.
        key=lambda item: (
            0 if item.get("priority_continue_verification") else 1,
            -int(item.get("china_probe_hkg_success_progress", item.get("china_probe_success_progress", 0)) or 0),
            0 if item.get("priority_hkg_prefix_sample") else 1,
            key(item),
        ),
    )
    hk_quota = min(len(hk_focus), focus_quota)
    selected_focus.extend(hk_focus[:hk_quota])
    selected_focus_ids = {str(item.get("ip")) for item in selected_focus}
    remaining_focus = [
        item for item in focus if str(item.get("ip")) not in selected_focus_ids
    ]
    groups = FOCUS_REGION_GROUPS
    offset = int(region_cursor) % len(groups)
    rotated_groups = groups[offset:] + groups[:offset]
    for region, region_colos in rotated_groups:
        if region == "hk":
            continue
        if len(selected_focus) >= focus_quota:
            break
        match = next(
            (item for item in remaining_focus if _source_colo_hints(item) & region_colos),
            None,
        )
        if match is not None:
            selected_focus.append(match)
            remaining_focus.remove(match)
    if len(selected_focus) < focus_quota:
        represented_colos = set().union(*(
            _source_colo_hints(item) for item in selected_focus
        )) if selected_focus else set()
        for item in list(remaining_focus):
            new_colos = _source_colo_hints(item) - represented_colos
            if new_colos and len(selected_focus) < focus_quota:
                selected_focus.append(item)
                represented_colos.update(_source_colo_hints(item))
                remaining_focus.remove(item)
    if len(selected_focus) < focus_quota:
        selected_focus.extend(remaining_focus[:focus_quota - len(selected_focus)])

    selected_priority = priority[:priority_quota]
    selected_general = general[:general_quota]
    if len(selected_priority) < priority_quota:
        selected_general.extend(general[general_quota:general_quota + priority_quota - len(selected_priority)])
    if len(selected_general) < general_quota:
        selected_priority.extend(priority[priority_quota:priority_quota + general_quota - len(selected_general)])

    selected = selected_seeds + selected_local + selected_focus + selected_priority + selected_general
    if len(selected) < budget:
        used = {str(item.get("ip")) for item in selected}
        remainder = sorted(
            (item for item in candidates
             if str(item.get("ip")) not in used
             and not (
                 item.get("priority_focus_region")
                 and (_source_colo_hints(item) & {"HKG"})
                 and not item.get("hkg_source_hint_disproved_by_mainland")
             )),
            key=lambda item: (
                # Do not silently bypass the regional quota during fallback.
                # Unselected HKG candidates remain eligible on later runs, but
                # other focus regions and broad exploration fill this run first.
                1 if item.get("priority_focus_region")
                and (_source_colo_hints(item) & {"HKG"})
                and not item.get("hkg_source_hint_disproved_by_mainland") else 0,
                1 if item.get("priority_local_benchmark") else 0,
                1 if (
                    item.get("hkg_source_hint_disproved_by_mainland")
                    and not (_source_colo_hints(item) - {"HKG"})
                ) else 0,
                key(item),
            ),
        )
        selected.extend(remainder[:budget - len(selected)])
    selected.sort(key=key)
    return selected[:budget]


def probe_and_rank(
    results: list[dict[str, Any]], history_path: Path, ip_version: int = 4
) -> list[dict[str, Any]]:
    """Probe a rotating subset, then rank using recent mainland carrier results."""
    if not results:
        return results
    history = _load_history(history_path)
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(hours=KEEP_HOURS)
    records = [
        row for row in history.get("records", [])
        if isinstance(row, dict)
        and isinstance(row.get("at"), str)
        and _parse_time(row["at"]) is not None
        and _parse_time(row["at"]) >= cutoff
    ]
    # Do not call Globalping when the public quota is exhausted.
    budget_name = "CHINA_IPV6_PROBE_BUDGET" if ip_version == 6 else "CHINA_PROBE_BUDGET"
    default_budget = 24 if ip_version == 6 else DEFAULT_BUDGET
    configured_budget = max(0, min(30, int(os.getenv(budget_name, default_budget))))
    # Dynamically reserve only affordable IPv6 checks. A fixed 36-credit
    # reservation starved IPv4 entirely when the shared balance fell to 13.
    reserve_credits = GLOBALPING_SAFETY_RESERVE_CREDITS
    budget = 0
    try:
        limits = _request(f"{API}/limits", timeout=8)
        remaining = int(limits.get("rateLimit", {}).get("measurements", {}).get("create", {}).get("remaining"))
        if ip_version == 4:
            ipv6_reserve = dynamic_ipv6_reserve(remaining)
            reserve_credits += ipv6_reserve
        else:
            ipv6_reserve = 0
        budget = calculate_probe_budget(remaining, configured_budget, reserve_credits)
        print(
            f"Globalping remaining credits={remaining}; reserved={reserve_credits}; "
            f"credits_per_ip={GLOBALPING_CREDITS_PER_IP}; IPv6_reserved={ipv6_reserve}; China probe budget={budget}"
        )
    except (OSError, ValueError, TypeError, HTTPError, URLError) as exc:
        budget = 0
        print(
            f"Globalping quota unavailable; skip fresh IPv{ip_version} probes "
            f"and rely only on unexpired verification history: {type(exc).__name__}: {exc}"
        )

    pool = []
    seen = set()
    for item in results:
        ip = str(item.get("ip") or "")
        try:
            if ipaddress.ip_address(ip).version != ip_version:
                continue
        except ValueError:
            continue
        if ip not in seen:
            seen.add(ip)
            pool.append(item)
    # Verify the full candidate pool. Prefer never-tested IPs, then the oldest
    # previous test, so overseas ranking cannot permanently hide China-friendly IPs.
    window = pool
    if budget and window:
        attempts = [
            row for row in history.get("attempts", [])
            if isinstance(row, dict)
            and isinstance(row.get("at"), str)
            and _parse_time(row["at"]) is not None
            and _parse_time(row["at"]) >= cutoff
        ]
        last_tested = {}
        for row in records:
            ip = str(row.get("ip") or "")
            tested_at = _parse_time(row.get("at", ""))
            if ip and tested_at and (ip not in last_tested or tested_at > last_tested[ip]):
                last_tested[ip] = tested_at
        oldest = datetime.min.replace(tzinfo=timezone.utc)
        # Promote addresses whose recent mainland probes actually reached
        # target Cloudflare edges. GeoIP labels are deliberately not used here.
        target_colos = TARGET_COLO_CODES
        focus_history_ips = {
            str(row.get("ip")) for row in records
            if row.get("ok") and str(row.get("colo") or "").upper() in FOCUS_COLO_CODES
        }
        regional_history_ips = {
            str(row.get("ip")) for row in records
            if row.get("ok") and str(row.get("colo") or "").upper() in target_colos
        }
        for candidate in window:
            ip = str(candidate.get("ip"))
            source_hints = _source_colo_hints(candidate)
            hkg_hint_disproved = (
                "HKG" in source_hints
                and _hkg_hint_disproved_by_mainland_probes(ip, records)
            )
            effective_source_hints = source_hints - ({"HKG"} if hkg_hint_disproved else set())
            candidate["hkg_source_hint_disproved_by_mainland"] = hkg_hint_disproved
            candidate["priority_edge_region"] = (
                ip in regional_history_ips or bool(effective_source_hints & target_colos)
            )
            candidate["priority_focus_region"] = (
                ip in focus_history_ips or bool(effective_source_hints & FOCUS_COLO_CODES)
            )
            sources = candidate.get("source") or []
            if isinstance(sources, str):
                sources = [sources]
            candidate["priority_local_benchmark"] = (
                candidate.get("priority_local_benchmark")
                or "local-benchmark-prefix-sample" in sources
            )
            # The primary continuation queue tracks China Mobile only.
            # CU evidence must never make an address outrank a fresh local CM
            # candidate or delay completion of the CM qualification gate.
            ip_records = [row for row in records if str(row.get("ip") or "") == ip]
            carrier_status = {
                isp: _carrier_status([row for row in ip_records if str(row.get("isp") or "") == isp])
                for isp in REQUIRED_SUBSCRIPTION_CARRIERS
            }
            mobile_progress = min(
                carrier_status["CM"]["success_probe_count"], MIN_PROBES_PER_ISP
            )
            candidate["china_probe_success_progress"] = mobile_progress
            candidate["china_probe_remaining_successes"] = (
                MIN_PROBES_PER_ISP - mobile_progress
            )
            candidate["china_probe_dual_success_progress"] = sum(
                min(carrier_status[isp]["success_probe_count"], MIN_PROBES_PER_ISP)
                for isp in REQUIRED_SUBSCRIPTION_CARRIERS
            )
            hkg_probe_counts = {
                isp: len({
                    str(row.get("probe_key") or "legacy-single-probe")
                    for row in ip_records
                    if str(row.get("isp") or "") == isp
                    and str(row.get("colo") or "").upper() == "HKG"
                    and row.get("ok")
                })
                for isp in REQUIRED_SUBSCRIPTION_CARRIERS
            }
            non_hkg_probe_counts = {
                isp: len({
                    str(row.get("probe_key") or "legacy-single-probe")
                    for row in ip_records
                    if str(row.get("isp") or "") == isp
                    and str(row.get("colo") or "").strip()
                    and str(row.get("colo") or "").upper() != "HKG"
                    and row.get("ok")
                })
                for isp in REQUIRED_SUBSCRIPTION_CARRIERS
            }
            # Stop HKG-only retries after three distinct successful non-HKG
            # observations for that carrier; ordinary qualification is untouched.
            hkg_verification_incomplete = _hkg_verification_incomplete(
                effective_source_hints, hkg_probe_counts, hkg_hint_disproved,
                non_hkg_probe_counts,
            )
            candidate["china_probe_hkg_success_progress"] = sum(
                min(hkg_probe_counts.get(isp, 0), MIN_PROBES_PER_ISP)
                for isp in REQUIRED_SUBSCRIPTION_CARRIERS
            )
            candidate["priority_continue_verification"] = (
                (
                    mobile_progress > 0
                    and not carrier_status["CM"]["qualified"]
                )
                or hkg_verification_incomplete
            ) and not hkg_hint_disproved
        region_cursor = int(history.get("region_cursor") or 0)
        targets = select_probe_targets(
            window, last_tested, oldest, budget, region_cursor=region_cursor
        )
        selected_ids = {str(item.get("ip")) for item in targets}
        for candidate in window:
            candidate["china_probe_selected_this_run"] = str(candidate.get("ip")) in selected_ids
            candidate["china_probe_carrier_selected_this_run"] = (
                _next_carrier_to_probe(
                    str(candidate.get("ip")), records,
                    target_colo=(
                        "HKG" if "HKG" in _source_colo_hints(candidate)
                        and not candidate.get("hkg_source_hint_disproved_by_mainland") else None
                    ),
                )
                if candidate["china_probe_selected_this_run"] else ""
            )
            candidate["china_probe_selection_reason"] = (
                "exact_seed" if candidate.get("priority_seed") and candidate["china_probe_selected_this_run"]
                else "local_benchmark" if candidate.get("priority_local_benchmark") and candidate["china_probe_selected_this_run"]
                else "hkg_prefix_sample" if candidate.get("priority_hkg_prefix_sample") and candidate["china_probe_selected_this_run"]
                else "focus_region" if candidate.get("priority_focus_region") and candidate["china_probe_selected_this_run"]
                else "regional_history" if candidate.get("priority_edge_region") and candidate["china_probe_selected_this_run"]
                else "history_refresh" if candidate.get("priority_history") and candidate["china_probe_selected_this_run"]
                else "general_exploration" if candidate["china_probe_selected_this_run"]
                else ""
            )
        cursor = int(history.get("cursor") or 0)
        fresh = []
        selected_carriers: dict[str, int] = {}
        for target in targets:
            ip = str(target["ip"])
            carrier = _next_carrier_to_probe(
                ip, records, attempts, selected_carriers,
                target_colo=(
                    "HKG" if "HKG" in _source_colo_hints(target)
                    and not target.get("hkg_source_hint_disproved_by_mainland") else None
                ),
            )
            # Publish the actual scheduled ISP, including cross-candidate run
            # balancing. The earlier per-candidate preview omitted both the
            # persisted attempt ledger and current-run counts.
            target["china_probe_carrier_selected_this_run"] = carrier
            attempt_entry = {
                "ip": ip, "isp": carrier,
                "at": now.isoformat(timespec="seconds"),
                "status": "started",
            }
            target_colo = (
                "HKG" if "HKG" in _source_colo_hints(target)
                and not target.get("hkg_source_hint_disproved_by_mainland") else ""
            )
            attempt_entry["target_colo"] = target_colo
            location = _location_for_attempt(
                carrier, ip, attempts, target_colo=target_colo
            )
            attempt_entry["requested_asn"] = int(location["asn"])
            attempt_entry["requested_location"] = (
                f"{location.get('country', 'CN')}/"
                f"{location.get('city') or 'any-city'}/AS{location['asn']}"
            )
            attempts.append(attempt_entry)
            selected_carriers[carrier] = selected_carriers.get(carrier, 0) + 1
            try:
                created = _create_measurement(ip, [location])
                measurement_id = created.get("id")
                if not measurement_id:
                    attempt_entry["status"] = "create_failed"
                    print(f"China probe create failed for {ip} ({carrier}): {created}")
                    continue
                measured = _wait_measurement(str(measurement_id))
                if not measured:
                    attempt_entry["status"] = "timeout"
                    print(f"China probe timed out for {ip} ({carrier})")
                    continue
                # Persist the measurement ID so later runs can deliberately
                # reuse this exact probe set for repeatability checks. A reused
                # measurement is NOT counted as new independent probe evidence.
                attempt_entry["measurement_id"] = str(measurement_id)
                parsed_count = 0
                for result_index, raw in enumerate(measured.get("results") or []):
                    parsed = _parse_probe_result(raw)
                    if parsed:
                        fresh.append({
                            "ip": ip, **parsed,
                            "measurement_id": str(measurement_id),
                            "measurement_result_index": result_index,
                            "requested_location": attempt_entry["requested_location"],
                            "target_colo": target_colo,
                            "at": now.isoformat(timespec="seconds")
                        })
                        parsed_count += 1
                attempt_entry["status"] = "completed" if parsed_count else "empty_result"
                print(f"China probe {ip}: requested={carrier}; parsed={parsed_count}")
            except (OSError, ValueError, TypeError, HTTPError, URLError) as exc:
                attempt_entry["status"] = "request_failed"
                print(f"China probe failed for {ip} ({carrier}): {type(exc).__name__}: {exc}")
                if isinstance(exc, HTTPError) and exc.code == 429:
                    break
        records = (fresh + records)[:6000]
        history["attempts"] = attempts[-6000:]
        history["cursor"] = cursor + len(targets)
        selected_focus_count = sum(1 for item in targets if item.get("priority_focus_region"))
        print(f"China probe carrier allocation: {json.dumps(selected_carriers, sort_keys=True)}")
        # Emit an auditable HKG-specific Unicom report: requested ASN/location
        # is kept separate from the probe's observed ASN/city and Cloudflare POP.
        current_hkg_cu_attempts = [
            row for row in attempts
            if row.get("at") == now.isoformat(timespec="seconds")
            and str(row.get("isp") or "") == "CU"
            and str(row.get("target_colo") or "").upper() == "HKG"
        ]
        current_hkg_cu_results = [
            row for row in fresh
            if str(row.get("isp") or "") == "CU"
            and str(row.get("target_colo") or "").upper() == "HKG"
        ]
        if current_hkg_cu_attempts:
            print("HKG Unicom requested attempts: " + json.dumps([
                {
                    "ip": row.get("ip"),
                    "requested_location": row.get("requested_location"),
                    "status": row.get("status"),
                    "measurement_id": row.get("measurement_id"),
                }
                for row in current_hkg_cu_attempts
            ], ensure_ascii=False, sort_keys=True))
            print("HKG Unicom observed routes: " + json.dumps([
                {
                    "ip": row.get("ip"),
                    "requested_location": row.get("requested_location"),
                    "probe_city": row.get("probe_city"),
                    "observed_asn": row.get("asn"),
                    "actual_colo": row.get("colo"),
                    "ok": row.get("ok"),
                    "rtt_ms": row.get("rtt_ms"),
                }
                for row in current_hkg_cu_results
            ], ensure_ascii=False, sort_keys=True))
        history["region_cursor"] = (
            region_cursor + max(1, selected_focus_count)
        ) % len(FOCUS_REGION_GROUPS)
        history["updated_at"] = now.isoformat(timespec="seconds")
        history["records"] = records
        _save_history(history_path, history)
    elif not history_path.exists():
        _save_history(history_path, {"cursor": 0, "records": records})

    by_ip: dict[str, list[dict]] = {}
    for row in records:
        by_ip.setdefault(str(row.get("ip")), []).append(row)

    for item in results:
        rows = by_ip.get(str(item.get("ip")), [])
        evidence_times = [
            parsed for row in rows
            if (parsed := _parse_time(row.get("at", ""))) is not None
        ]
        latest_evidence = max(evidence_times) if evidence_times else None
        evidence_age_hours = (
            max(0.0, (now - latest_evidence).total_seconds() / 3600.0)
            if latest_evidence else None
        )
        item["china_evidence_age_hours"] = (
            round(evidence_age_hours, 1) if evidence_age_hours is not None else None
        )
        item["china_evidence_freshness"] = (
            "fresh_0_48h" if evidence_age_hours is not None and evidence_age_hours <= 48
            else "aging_48_168h" if evidence_age_hours is not None and evidence_age_hours <= KEEP_HOURS
            else "unverified"
        )
        by_isp: dict[str, list[dict]] = {}
        for row in rows:
            by_isp.setdefault(str(row.get("isp")), []).append(row)
        metrics = {}
        carrier_qualified = {}
        successful_rtts = []
        for isp in ("CT", "CU", "CM"):
            status = _carrier_status(by_isp.get(isp, []))
            metrics[isp] = status["rtt_ms"]
            carrier_qualified[isp] = status["qualified"]
            if status["rtt_ms"] is not None:
                successful_rtts.append(status["rtt_ms"])
        tested_isps = sum(1 for isp in ("CT", "CU", "CM") if by_isp.get(isp))
        success_isps = sum(1 for isp in ("CT", "CU", "CM") if metrics[isp] is not None)
        qualified_isps = sum(1 for isp in ("CT", "CU", "CM") if carrier_qualified[isp])
        median_rtt = round(statistics.median(successful_rtts), 2) if successful_rtts else None
        # Count each distinct mainland probe only once; repeated runs from
        # the same probe must not manufacture regional confidence.
        latest_by_probe: dict[str, dict] = {}
        for row in sorted(rows, key=lambda x: str(x.get("at") or ""), reverse=True):
            probe_key = str(row.get("probe_key") or "legacy-single-probe")
            latest_by_probe.setdefault(probe_key, row)
        colo_counts: dict[str, int] = {}
        carrier_colo_counts: dict[str, dict[str, int]] = {}
        for row in latest_by_probe.values():
            colo = str(row.get("colo") or "").strip().upper()
            if row.get("ok") and colo:
                colo_counts[colo] = colo_counts.get(colo, 0) + 1
                carrier = str(row.get("isp") or "")
                if carrier:
                    counts_for_carrier = carrier_colo_counts.setdefault(carrier, {})
                    counts_for_carrier[colo] = counts_for_carrier.get(colo, 0) + 1
        hkg_dual_carrier_verified = all(
            int((carrier_colo_counts.get(isp) or {}).get("HKG") or 0) >= MIN_PROBES_PER_ISP
            for isp in REQUIRED_SUBSCRIPTION_CARRIERS
        )
        # Do not let aggregate HKG observations from one carrier label the
        # address as Hong Kong when the other carrier reaches a different POP.
        label_colo_counts = dict(colo_counts)
        if not hkg_dual_carrier_verified:
            label_colo_counts.pop("HKG", None)
        edge_region = _edge_region_from_colos(label_colo_counts)
        item["china_edge_region"] = edge_region
        item["china_probe"] = {
            "colo_counts": colo_counts,
            "carrier_colo_counts": carrier_colo_counts,
            "hkg_dual_carrier_verified": hkg_dual_carrier_verified,
            "edge_region": edge_region,
            "tested_isps": tested_isps,
            "success_isps": success_isps,
            "qualified_isps": qualified_isps,
            "ct_rtt_ms": metrics["CT"],
            "cu_rtt_ms": metrics["CU"],
            "cm_rtt_ms": metrics["CM"],
            "median_rtt_ms": median_rtt,
            "carrier_qualified": carrier_qualified,
        }
        item["china_tested_isps"] = tested_isps
        item["china_success_isps"] = success_isps
        item["china_qualified_isps"] = qualified_isps
        item["china_carrier_qualified"] = carrier_qualified
        item["china_three_carrier_qualified"] = qualified_isps == 3
        item["china_cm_qualified"] = is_mobile_qualified(carrier_qualified)
        item["china_cu_qualified"] = is_unicom_qualified(carrier_qualified)
        item["china_mobile_unicom_qualified"] = is_mobile_unicom_qualified(carrier_qualified)
        item["china_dual_carrier_qualified"] = item["china_mobile_unicom_qualified"]
        # Compatibility alias: china_qualified now means the primary CM gate.
        item["china_qualified"] = item["china_cm_qualified"]
        item["quality_status"] = (
            "domestic_three_carrier_verified" if item["china_three_carrier_qualified"]
            else "domestic_mobile_unicom_verified" if item["china_mobile_unicom_qualified"]
            else "domestic_mobile_verified" if item["china_cm_qualified"]
            else "not_subscription_qualified"
        )
        item["china_ct_rtt_ms"] = metrics["CT"]
        item["china_cu_rtt_ms"] = metrics["CU"]
        item["china_cm_rtt_ms"] = metrics["CM"]
        item["china_median_rtt_ms"] = median_rtt

    def rank_key(item: dict) -> tuple:
        china = item.get("china_probe") or {}
        successes = int(china.get("success_isps") or 0)
        tested = int(china.get("tested_isps") or 0)
        # Mobile+Unicom-qualified IPs rank first; three-carrier IPs receive a tie-break bonus.
        mobile_qualified = bool(item.get("china_cm_qualified", item.get("china_qualified")))
        dual_qualified = bool(item.get("china_mobile_unicom_qualified"))
        three_carrier = bool(item.get("china_three_carrier_qualified"))
        group = 0 if mobile_qualified else (1 if successes else (2 if tested else 3))
        freshness = str(item.get("china_evidence_freshness") or "unverified")
        freshness_rank = {"fresh_0_48h": 0, "aging_48_168h": 1, "unverified": 2}.get(freshness, 2)
        median = china.get("median_rtt_ms")
        return (
            group,
            freshness_rank,
            0 if dual_qualified else 1,
            0 if three_carrier else 1,
            -successes,
            float(median) if median is not None else 999999.0,
            -float(item.get("score") or 0),
            float(item.get("latency_ms") or 999999.0),
        )
    return sorted(results, key=rank_key)


def _parse_time(value: str) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None
