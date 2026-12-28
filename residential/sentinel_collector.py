from __future__ import annotations

import argparse
import ipaddress
import json
import sys
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SENTNODES_API = "https://api.sentnodes.com/v2/nodes"
SENTINEL_LCD = "https://lcd.sentinel.co/sentinel/node/v3/nodes"
USER_AGENT = "cf-IP-residential-research/0.1"
MAX_PAGES = 20
MAX_PAGE_BYTES = 4 * 1024 * 1024
MAX_DETAIL_BYTES = 512 * 1024
MAX_DETAIL_WORKERS = 4


def _get_json(url: str, limit: int, timeout: int = 25) -> Any:
    request = urllib.request.Request(url, headers={
        "Accept": "application/json",
        "User-Agent": USER_AGENT,
    })
    with urllib.request.urlopen(request, timeout=timeout) as response:
        payload = response.read(limit + 1)
    if len(payload) > limit:
        raise ValueError(f"response exceeded size limit: {url}")
    return json.loads(payload.decode("utf-8"))


def fetch_residential_nodes() -> tuple[list[dict[str, Any]], dict[str, int]]:
    selected: list[dict[str, Any]] = []
    page = 1
    total_seen = 0
    last_page: int | None = None

    while page <= MAX_PAGES:
        payload = _get_json(f"{SENTNODES_API}?page={page}", MAX_PAGE_BYTES)
        if not isinstance(payload, dict) or payload.get("success") is not True:
            raise ValueError(f"SentNodes page {page} returned an invalid response")
        data = payload.get("data")
        data = data if isinstance(data, dict) else {}
        nodes = data.get("nodes")
        pagination = data.get("pagination")
        if not isinstance(nodes, list) or not isinstance(pagination, dict):
            raise ValueError(f"SentNodes page {page} missing nodes/pagination")
        total_seen += len(nodes)
        for node in nodes:
            if not isinstance(node, dict):
                continue
            if node.get("isResidential") is True and node.get("isActive") is True and node.get("isHealthy") is True and node.get("isDuplicate") is not True:
                address = node.get("address")
                if isinstance(address, str) and address.startswith("sentnode1"):
                    selected.append(node)

        try:
            last_page = int(pagination.get("lastPage"))
            current_page = int(pagination.get("currentPage"))
        except (TypeError, ValueError) as exc:
            raise ValueError("SentNodes pagination fields are invalid") from exc
        if current_page != page or last_page < page:
            raise ValueError("SentNodes pagination sequence is inconsistent")
        if page >= last_page or pagination.get("hasMorePages") is False:
            break
        page += 1
    else:
        raise ValueError(f"SentNodes pagination exceeded safety cap ({MAX_PAGES} pages)")

    if last_page is None or page < last_page:
        raise ValueError("SentNodes directory was not fully paginated")
    return selected, {
        "directory_nodes_seen": total_seen,
        "directory_pages_fetched": page,
        "directory_last_page": last_page,
        "residential_active_healthy_nodes": len(selected),
    }


def _extract_public_ip(endpoint: Any) -> tuple[str, int] | None:
    if not isinstance(endpoint, str) or not endpoint.strip():
        return None
    value = endpoint.strip()
    host: str | None = None
    try:
        if value.startswith("["):
            parsed = urllib.parse.urlsplit("//" + value)
            host = parsed.hostname
        else:
            try:
                address = ipaddress.ip_address(value)
                host = str(address)
            except ValueError:
                # Sentinel v3 remote_addrs commonly uses IPv4:port.
                if value.count(":") == 1:
                    host = value.rsplit(":", 1)[0]
                else:
                    return None
        address = ipaddress.ip_address(host or "")
    except ValueError:
        return None
    if not address.is_global:
        return None
    return str(address), address.version


def _fetch_node_remote_addrs(node_address: str) -> list[str]:
    quoted = urllib.parse.quote(node_address, safe="")
    payload = _get_json(f"{SENTINEL_LCD}/{quoted}", MAX_DETAIL_BYTES)
    if not isinstance(payload, dict):
        raise ValueError("Sentinel LCD node response is not an object")
    node = payload.get("node")
    if not isinstance(node, dict):
        # Some gateway builds return the node fields at the top level.
        node = payload
    remote_addrs = node.get("remote_addrs")
    if not isinstance(remote_addrs, list):
        raise ValueError("Sentinel LCD node response has no remote_addrs array")
    return [item for item in remote_addrs if isinstance(item, str)]


def collect_inventory(
    nodes: list[dict[str, Any]],
    detail_fetcher=_fetch_node_remote_addrs,
    fetched_at: str | None = None,
) -> dict[str, Any]:
    candidates_by_ip: dict[str, dict[str, Any]] = {}
    errors: list[dict[str, str]] = []
    queried = 0
    successful = 0

    # Only query chain records for nodes already marked Residential, active,
    # healthy and non-duplicate by the SentNodes public directory.
    with ThreadPoolExecutor(max_workers=MAX_DETAIL_WORKERS) as pool:
        futures = {
            pool.submit(detail_fetcher, node["address"]): node
            for node in nodes
            if isinstance(node.get("address"), str) and node["address"].startswith("sentnode1")
            and node.get("isResidential") is True
            and node.get("isActive") is True
            and node.get("isHealthy") is True
            and node.get("isDuplicate") is not True
        }
        queried = len(futures)
        for future in as_completed(futures):
            source_node = futures[future]
            address = source_node["address"]
            try:
                remote_addrs = future.result()
                successful += 1
            except Exception as exc:
                errors.append({"node_address": address, "error": str(exc)[:200]})
                continue

            for remote in remote_addrs:
                parsed = _extract_public_ip(remote)
                if parsed is None:
                    continue
                ip, version = parsed
                item = candidates_by_ip.get(ip)
                if item is None:
                    item = {
                        "ip": ip,
                        "ip_version": version,
                        "country": source_node.get("country"),
                        "city": source_node.get("city"),
                        "asn": source_node.get("asn"),
                        "source": "SentNodes Residential filter + Sentinel on-chain remote_addrs",
                        "sentnodes_residential_flag": True,
                        "network_type_hint": "sentnodes_residential_label",
                        "network_type_evidence": "SentNodes isResidential=true; third-party network label only",
                        "sentnodes_active": True,
                        "sentnodes_healthy": True,
                        "sentnodes_duplicate": False,
                        "sentinel_node_addresses": [],
                        "advertised_remote_addrs": [],
                        "residential_status": "unverified",
                        "actual_exit_ip_status": "not_verified",
                        "validation_status": "candidate_only",
                    }
                    candidates_by_ip[ip] = item
                if address not in item["sentinel_node_addresses"]:
                    item["sentinel_node_addresses"].append(address)
                if remote not in item["advertised_remote_addrs"]:
                    item["advertised_remote_addrs"].append(remote)

    if queried and successful == 0:
        raise RuntimeError("all Sentinel LCD detail lookups failed; refusing to replace prior snapshot")

    candidates = sorted(candidates_by_ip.values(), key=lambda item: (item["country"] or "", item["ip_version"], item["ip"]))
    return {
        "schema_version": 1,
        "source": SENTNODES_API,
        "chain_source": SENTINEL_LCD,
        "fetched_at": fetched_at or datetime.now(timezone.utc).isoformat(),
        "candidate_count": len(candidates),
        "source_type": "public Sentinel dVPN node endpoints filtered by SentNodes Residential label",
        "warning": (
            "SentNodes is a third-party monitoring service. isResidential is an unverified network label, "
            "not proof of a physical home connection. Sentinel remote_addrs are operator-published connection "
            "addresses, not independently verified tunnel egress IPs."
        ),
        "collection_stats": {
            "residential_nodes_queried": queried,
            "successful_chain_lookups": successful,
            "failed_chain_lookups": len(errors),
            "unique_public_ip_candidates": len(candidates),
            "ipv4_candidates": sum(item["ip_version"] == 4 for item in candidates),
            "ipv6_candidates": sum(item["ip_version"] == 6 for item in candidates),
        },
        "lookup_errors": errors,
        "candidates": candidates,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Collect a small allowlisted set of Sentinel Residential node endpoints.")
    parser.add_argument("--output", type=Path, default=Path("residential/data/sentinel-residential-candidates.json"))
    args = parser.parse_args(argv)
    try:
        nodes, directory_stats = fetch_residential_nodes()
        inventory = collect_inventory(nodes)
        inventory["directory_stats"] = directory_stats
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(inventory, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        stats = inventory["collection_stats"]
        print(
            f"Sentinel Residential: {directory_stats['directory_nodes_seen']} directory nodes; "
            f"{directory_stats['residential_active_healthy_nodes']} selected; "
            f"{stats['unique_public_ip_candidates']} unique public IP candidates "
            f"(IPv4 {stats['ipv4_candidates']}, IPv6 {stats['ipv6_candidates']}); "
            f"{stats['failed_chain_lookups']} chain lookup errors"
        )
        return 0
    except Exception as exc:
        # Best effort: do not overwrite the last successful inventory on source/API failure.
        print(f"Sentinel collection unavailable; previous snapshot retained: {exc}", file=sys.stderr)
        return 0


if __name__ == "__main__":
    sys.exit(main())
