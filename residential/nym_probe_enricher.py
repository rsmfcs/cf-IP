"""Enrich Nym exit candidates with public Node Status API probe results.

These fields describe Nym's own last successful functional probe. They do not
identify the public egress IP observed by an independent client and do not
prove that a node is physically hosted on a residential connection.
"""
from __future__ import annotations

import argparse
import json
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote
from typing import Any

API_URL = "https://mainnet-node-status-api.nymtech.cc/v2/gateways"
USER_AGENT = "cf-IP-residential-research/0.1"
TIMEOUT = 15
MAX_RESPONSE_BYTES = 2 * 1024 * 1024
WORKERS = 4
STALE_AFTER = timedelta(hours=6)


def fetch_gateway_status(identity_key: str, timeout: int = TIMEOUT) -> dict[str, Any]:
    url = f"{API_URL}/{quote(identity_key, safe='')}"
    request = urllib.request.Request(
        url, headers={"Accept": "application/json", "User-Agent": USER_AGENT}
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        payload = response.read(MAX_RESPONSE_BYTES + 1)
    if len(payload) > MAX_RESPONSE_BYTES:
        raise ValueError("Nym gateway status response exceeded size limit")
    value = json.loads(payload.decode("utf-8"))
    if not isinstance(value, dict):
        raise ValueError("Nym gateway status response is not an object")
    # Keep the complete response. A shallow unwrap can discard a sibling
    # last_probe field when identity metadata is nested separately.
    return value


def _bool_or_none(value: Any) -> bool | None:
    return value if isinstance(value, bool) else None


def _find_last_probe(value: Any, path: str = "$", depth: int = 0) -> tuple[dict[str, Any] | None, str | None]:
    """Find last_probe in documented API envelopes without assuming one wrapper depth."""
    if depth > 8:
        return None, None
    if isinstance(value, dict):
        probe = value.get("last_probe")
        if isinstance(probe, dict):
            return probe, f"{path}.last_probe"
        for key, nested in value.items():
            if isinstance(nested, (dict, list)):
                found, found_path = _find_last_probe(nested, f"{path}.{key}", depth + 1)
                if found is not None:
                    return found, found_path
    elif isinstance(value, list):
        for index, nested in enumerate(value[:100]):
            found, found_path = _find_last_probe(nested, f"{path}[{index}]", depth + 1)
            if found is not None:
                return found, found_path
    return None, None


def _object_paths(value: Any, path: str = "$", depth: int = 0) -> list[str]:
    """Return bounded structural hints for diagnosing API schema drift."""
    if depth > 3:
        return []
    paths: list[str] = []
    if isinstance(value, dict):
        paths.append(f"{path} keys={','.join(sorted(str(k) for k in value.keys())[:30])}")
        for key, nested in value.items():
            if isinstance(nested, (dict, list)):
                paths.extend(_object_paths(nested, f"{path}.{key}", depth + 1))
    elif isinstance(value, list) and value:
        paths.extend(_object_paths(value[0], f"{path}[0]", depth + 1))
    return paths[:20]


def _find_probe_sections(value: Any, path: str = "$", depth: int = 0) -> tuple[dict[str, Any], dict[str, Any], str | None]:
    """Find the documented exit and WireGuard probe sections in a result object."""
    if depth > 8:
        return {}, {}, None
    if isinstance(value, dict):
        outcome = value.get("outcome")
        if isinstance(outcome, dict):
            exit_data = outcome.get("as_exit")
            wg_data = outcome.get("wg")
            if isinstance(exit_data, dict) or isinstance(wg_data, dict):
                return (
                    exit_data if isinstance(exit_data, dict) else {},
                    wg_data if isinstance(wg_data, dict) else {},
                    f"{path}.outcome",
                )
        if isinstance(value.get("as_exit"), dict) or isinstance(value.get("wg"), dict):
            return (
                value.get("as_exit") if isinstance(value.get("as_exit"), dict) else {},
                value.get("wg") if isinstance(value.get("wg"), dict) else {},
                path,
            )
        for key, nested in value.items():
            if isinstance(nested, (dict, list)):
                exit_data, wg_data, found_path = _find_probe_sections(nested, f"{path}.{key}", depth + 1)
                if found_path is not None:
                    return exit_data, wg_data, found_path
    elif isinstance(value, list):
        for index, nested in enumerate(value[:100]):
            exit_data, wg_data, found_path = _find_probe_sections(nested, f"{path}[{index}]", depth + 1)
            if found_path is not None:
                return exit_data, wg_data, found_path
    return {}, {}, None


def normalize_probe_status(payload: dict[str, Any], now: datetime | None = None) -> dict[str, Any]:
    """Normalize the live Gateway schema: last_probe_result + root last_updated_utc.

    Older API examples used last_probe. Keep that as a compatibility fallback,
    but prefer the current documented Gateway fields.
    """
    probe_result = payload.get("last_probe_result")
    legacy_probe, legacy_path = _find_last_probe(payload)
    if not isinstance(probe_result, dict):
        probe_result = legacy_probe if isinstance(legacy_probe, dict) else None
        probe_path = legacy_path
    else:
        probe_path = "$.last_probe_result"

    if not isinstance(probe_result, dict):
        return {"status": "missing", "last_updated_utc": None, "is_stale": None,
                "exit": {}, "wireguard": {}, "response_shape": _object_paths(payload)}

    timestamp = (
        payload.get("last_updated_utc")
        or probe_result.get("last_updated_utc")
        or probe_result.get("timestamp")
    )
    parsed: datetime | None = None
    if isinstance(timestamp, str):
        try:
            parsed = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
        except ValueError:
            parsed = None
    current = now or datetime.now(timezone.utc)
    is_stale = (current - parsed > STALE_AFTER) if parsed else None

    exit_data, wg_data, outcome_path = _find_probe_sections(probe_result, probe_path or "$")
    exit_keys = (
        "can_connect", "can_route_ip_v4", "can_route_ip_external_v4",
        "can_route_ip_v6", "can_route_ip_external_v6",
    )
    wg_keys = (
        "can_register", "can_handshake", "can_handshake_v4", "can_handshake_v6",
        "can_resolve_dns", "can_resolve_dns_v4", "can_resolve_dns_v6",
        "can_query_metadata_v4",
    )
    exit_result = {key: _bool_or_none(exit_data.get(key)) for key in exit_keys}
    wg_result = {key: _bool_or_none(wg_data.get(key)) for key in wg_keys}
    for family in ("v4", "v6"):
        for metric in ("ping_hosts_performance", "ping_ips_performance"):
            value = wg_data.get(f"{metric}_{family}")
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                wg_result[f"{metric}_{family}"] = value
        for metric in ("download_duration_milliseconds", "downloaded_file_size_bytes"):
            value = wg_data.get(f"{metric}_{family}")
            if isinstance(value, int) and value >= 0:
                wg_result[f"{metric}_{family}"] = value

    has_probe_dimensions = bool(exit_data or wg_data)
    status = "available" if parsed and has_probe_dimensions else (
        "invalid_timestamp" if not parsed else "incomplete"
    )
    return {
        "status": status,
        "last_updated_utc": timestamp if isinstance(timestamp, str) else None,
        "probe_path": probe_path,
        "outcome_path": outcome_path,
        "is_stale": is_stale,
        "exit": exit_result,
        "wireguard": wg_result,
        "source": "Nym Node Status API last_probe_result",
        "semantics": (
            "Nym-operated functional probe through the gateway; not an independently "
            "observed client egress IP and not proof of residential hosting."
        ),
    }

def enrich_probe_status(candidates: list[dict[str, Any]], lookup=fetch_gateway_status,
                        now: datetime | None = None) -> dict[str, int]:
    counts = {"available": 0, "missing": 0, "lookup_error": 0, "invalid_timestamp": 0}
    identities = sorted({item.get("nym_identity_key") for item in candidates
                         if isinstance(item.get("nym_identity_key"), str)})
    results: dict[str, dict[str, Any] | Exception] = {}
    with ThreadPoolExecutor(max_workers=WORKERS) as executor:
        futures = {executor.submit(lookup, identity): identity for identity in identities}
        for future in as_completed(futures):
            identity = futures[future]
            try:
                results[identity] = future.result()
            except Exception as exc:
                results[identity] = exc
    for item in candidates:
        identity = item.get("nym_identity_key")
        result = results.get(identity)
        if isinstance(result, Exception):
            item["nym_probe"] = {"status": "lookup_error", "error": str(result)[:200],
                                 "source": "Nym Node Status API"}
            counts["lookup_error"] += 1
            continue
        if not isinstance(result, dict):
            item["nym_probe"] = {"status": "missing"}
            counts["missing"] += 1
            continue
        normalized = normalize_probe_status(result, now=now)
        item["nym_probe"] = normalized
        status = normalized["status"]
        counts[status] = counts.get(status, 0) + 1
    return counts


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Enrich Nym candidates with public last_probe status.")
    parser.add_argument("--input", type=Path, default=Path("residential/data/nym-exit-candidates.json"))
    parser.add_argument("--output", type=Path, default=None)
    args = parser.parse_args(argv)
    output = args.output or args.input
    try:
        inventory = json.loads(args.input.read_text(encoding="utf-8"))
        candidates = inventory.get("candidates")
        if not isinstance(candidates, list):
            raise ValueError("Nym inventory has no candidates array")
        counts = enrich_probe_status(candidates)
        inventory["probe_status_stats"] = counts
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(inventory, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"Nym public probe status: {counts}")
        return 0
    except Exception as exc:
        print(f"Nym probe enrichment unavailable; inventory retained: {exc}", file=sys.stderr)
        return 0


if __name__ == "__main__":
    sys.exit(main())
