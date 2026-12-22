"""Independent six-region Cloudflare candidate discovery; discovery-only."""
from __future__ import annotations
import concurrent.futures, ipaddress, json, os, random, re, socket, ssl, time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from src.bgp_discovery import discover_prefixes
from src.benchmark_learning import sample_benchmark_prefixes, benchmark_prefix_metadata

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/"output"/"multiregion"
REGIONS=("HK","TW","JP","KR","SG","US")
# Hong Kong is the primary IPv6 target. A 5:1 weight gives HK about half
# of regional candidate checks while retaining exploration in all other regions.
REGION_DISCOVERY_WEIGHTS={"HK":5,"TW":1,"JP":1,"KR":1,"SG":1,"US":1}
SNI="www.cloudflare.com"; TRACE="/cdn-cgi/trace"; PORT=443
UA="CF-IP-MultiRegion-Discovery/1.0"
BGP_PREFIX_META={}
POOL_SOURCE_MODEL="bgp-as13335-v4-local-benchmark-hkg-prefix-learning-v2"
CANDIDATE_POOL_MAX_AGE_SECONDS=6*3600  # Refresh BGP-derived samples on each six-hour discovery cycle.
HKG_PREFIX_SAMPLE_SHARE=0.20
HKG_PREFIX_MIN_DISTINCT_PROBES=2
HKG_PREFIX_SOURCE="hkg-positive-prefix-sample"

def candidate_pool_is_fresh(pool, now=None):
    """Accept only current-model candidate pools generated within one discovery cycle."""
    now=now or datetime.now(timezone.utc)
    if not isinstance(pool,dict) or pool.get("source_model")!=POOL_SOURCE_MODEL:
        return False
    try:
        generated=datetime.fromisoformat(pool.get("generated_at",""))
        if generated.tzinfo is None:
            generated=generated.replace(tzinfo=timezone.utc)
    except (TypeError,ValueError):
        return False
    age=(now-generated).total_seconds()
    return (0 <= age <= CANDIDATE_POOL_MAX_AGE_SECONDS
            and isinstance(pool.get("candidates"),list) and bool(pool["candidates"]))


def fetch(url, timeout=20):
    req=Request(url,headers={"User-Agent":UA})
    with urlopen(req,timeout=timeout) as r: return r.read()

def format_endpoint(ip,port):
    address=ipaddress.ip_address(str(ip))
    host=f"[{address.compressed}]" if address.version==6 else address.compressed
    return f"{host}:{int(port)}"

def valid_ip(value):
    try: ip=ipaddress.ip_address(str(value).strip().strip("[](),;"))
    except ValueError: return None
    return ip.compressed if ip.is_global else None

def official_ranges():
    """Compatibility name: ranges now come from observed AS13335 BGP routes."""
    global BGP_PREFIX_META
    ranges,BGP_PREFIX_META=discover_prefixes()
    return ranges

def in_ranges(value,ranges):
    ip=valid_ip(value)
    if not ip: return False
    address=ipaddress.ip_address(ip)
    return any(address in network for network in ranges.get(address.version,[]))

def sample_ranges(networks,count,seed):
    rng=random.Random(seed); nets=[]
    for n in networks:
        usable=max(0,n.num_addresses-(2 if n.version==4 and n.prefixlen<31 else 0))
        if usable: nets.append(n)
    if not nets or count<=0: return []
    # Spread samples across announced prefixes instead of letting huge aggregates
    # dominate the pool solely because they contain more addresses.
    first=rng.sample(nets,min(count,len(nets)))
    result=set()
    for n in first:
        offset=rng.randint(1,n.num_addresses-2) if n.version==4 and n.prefixlen<31 else rng.randrange(n.num_addresses)
        result.add(str(n.network_address+offset))
    tries=0
    while len(result)<count and tries<count*40:
        tries+=1; n=rng.choice(nets)
        offset=rng.randint(1,n.num_addresses-2) if n.version==4 and n.prefixlen<31 else rng.randrange(n.num_addresses)
        result.add(str(n.network_address+offset))
    return sorted(result,key=lambda x:(ipaddress.ip_address(x).version,int(ipaddress.ip_address(x))))

def merge(rows,ranges):
    merged={}
    for row in rows:
        ip=valid_ip(row.get("ip"))
        if not ip or not in_ranges(ip,ranges): continue
        item=merged.setdefault(ip,{"ip":ip,"version":ipaddress.ip_address(ip).version,"port":PORT,"sources":[]})
        source=row.get("source","official-cidr-sample")
        if source not in item["sources"]: item["sources"].append(source)
        prefix=row.get("bgp_prefix")
        if prefix:
            current=item.get("bgp_prefix")
            if not current or ipaddress.ip_network(prefix).prefixlen>ipaddress.ip_network(current).prefixlen:
                item["bgp_prefix"]=prefix
    return list(merged.values())

def confirmed_hkg_ipv6_prefixes(regional_cache,announced_v6):
    """Return BGP-covered IPv6 prefixes with two independent HK probes returning HKG."""
    routes=[network for network in (announced_v6 or []) if network.version==6]
    evidence={}
    for item in (regional_cache or {}).values():
        if not isinstance(item,dict):
            continue
        candidate=item.get("candidate") or {}
        if candidate.get("version")!=6:
            continue
        try:
            prefix=ipaddress.ip_network(str(candidate.get("bgp_prefix","")),strict=False)
            address=ipaddress.ip_address(str(candidate.get("ip","")))
        except ValueError:
            continue
        if prefix.version!=6 or address not in prefix or not any(prefix.subnet_of(route) for route in routes):
            continue
        independent=set()
        for record in item.get("regional_probes",[]):
            try:
                status_code=int(record.get("status_code") or 0)
            except (TypeError,ValueError):
                status_code=0
            if (record.get("region")!="HK" or record.get("colo")!="HKG"
                    or status_code!=200):
                continue
            asn=record.get("probe_asn")
            network=record.get("probe_network")
            if asn is not None and network:
                independent.add((str(asn),str(network)))
        if len(independent)>=HKG_PREFIX_MIN_DISTINCT_PROBES:
            key=str(prefix)
            evidence[key]=max(evidence.get(key,0),len(independent))
    return sorted((ipaddress.ip_network(value) for value in evidence),
                  key=lambda network:(network.prefixlen,int(network.network_address))), evidence


def sample_hkg_positive_prefixes(announced_v6,regional_cache,count,seed=0):
    """Generate fresh IPv6 addresses inside prefixes independently observed at HKG."""
    if count<=0:
        return [],{"confirmed_prefixes":0,"sampled_candidates":0,"prefixes":[]}
    prefixes,evidence=confirmed_hkg_ipv6_prefixes(regional_cache,announced_v6)
    if not prefixes:
        return [],{"confirmed_prefixes":0,"sampled_candidates":0,"prefixes":[]}
    rng=random.Random(seed)
    rng.shuffle(prefixes)
    known_ips=set()
    for item in (regional_cache or {}).values():
        candidate=item.get("candidate") if isinstance(item,dict) else None
        if isinstance(candidate,dict) and candidate.get("ip"):
            known_ips.add(str(candidate["ip"]))
    sampled=[]
    used=set(known_ips)
    # Give every confirmed prefix one chance before taking second samples.
    for network in prefixes:
        if len(sampled)>=count:
            break
        if network.num_addresses<=2:
            continue
        for _ in range(12):
            address=str(network.network_address+rng.randrange(1,network.num_addresses-1))
            if address not in used and ipaddress.ip_address(address).is_global:
                used.add(address)
                sampled.append({"ip":address,"source":HKG_PREFIX_SOURCE,"bgp_prefix":str(network)})
                break
    attempts=0
    while len(sampled)<count and attempts<count*30:
        attempts+=1
        network=rng.choice(prefixes)
        if network.num_addresses<=2:
            continue
        address=str(network.network_address+rng.randrange(1,network.num_addresses-1))
        if address in used or not ipaddress.ip_address(address).is_global:
            continue
        used.add(address)
        sampled.append({"ip":address,"source":HKG_PREFIX_SOURCE,"bgp_prefix":str(network)})
    return sampled,{"confirmed_prefixes":len(prefixes),"sampled_candidates":len(sampled),
                    "minimum_distinct_hk_probes":HKG_PREFIX_MIN_DISTINCT_PROBES,
                    "prefixes":[str(network) for network in prefixes],
                    "evidence_probe_counts":{key:evidence[key] for key in sorted(evidence)}}


def probe(row,timeout=3.5):
    result=dict(row); family=socket.AF_INET6 if row["version"]==6 else socket.AF_INET
    start=time.monotonic(); raw=None
    try:
        raw=socket.socket(family,socket.SOCK_STREAM); raw.settimeout(timeout)
        raw.connect((row["ip"],PORT))
        with ssl.create_default_context().wrap_socket(raw,server_hostname=SNI) as tls:
            req=f"GET {TRACE} HTTP/1.1\r\nHost: {SNI}\r\nUser-Agent: {UA}\r\nConnection: close\r\n\r\n".encode()
            tls.sendall(req); data=b""
            while len(data)<8192:
                chunk=tls.recv(2048)
                if not chunk: break
                data+=chunk
        header,_,body=data.partition(b"\r\n\r\n")
        status=header.splitlines()[0].decode("latin1","replace") if header else ""
        if not status.startswith("HTTP/1.1 200") and not status.startswith("HTTP/2 200"):
            raise RuntimeError("HTTP status "+status)
        m=re.search(rb"(?m)^colo=([A-Z]{3})$",body)
        result.update(ok=True,latency_ms=round((time.monotonic()-start)*1000,2),
                      colo=m.group(1).decode() if m else "",http_status=status)
    except Exception as e:
        result.update(ok=False,error=f"{type(e).__name__}: {e}")
        if raw: raw.close()
    return result

def geo_lookup(rows):
    ips=list(dict.fromkeys(x["ip"] for x in rows)); found={}
    for offset in range(0,len(ips),100):
        batch=ips[offset:offset+100]
        if offset:
            time.sleep(4.1)  # Stay below the public GeoIP batch API rate limit.
        try:
            req=Request("http://ip-api.com/batch?fields=status,countryCode,query",
                data=json.dumps(batch).encode(),headers={"Content-Type":"application/json","User-Agent":UA},method="POST")
            with urlopen(req,timeout=20) as r: payload=json.loads(r.read().decode())
            for x in payload if isinstance(payload,list) else []:
                if x.get("status")=="success": found[x["query"]]=str(x.get("countryCode","")).upper()
        except Exception as e: print(f"GeoIP batch failed: {type(e).__name__}: {e}")
    return found

GLOBALPING_API="https://api.globalping.io/v1"
REGION_COUNTRIES=("HK","TW","JP","KR","SG","US")
PROBES_PER_REGION=2

COLO_TO_REGION={
    "HKG":"HK",
    "TPE":"TW","KHH":"TW",
    "NRT":"JP","KIX":"JP",
    "ICN":"KR",
    "SIN":"SG",
    "ATL":"US","AUS":"US","BNA":"US","BOS":"US","BUF":"US","BWI":"US",
    "CHS":"US","CLE":"US","CLT":"US","CMH":"US","CVG":"US","DAL":"US",
    "DEN":"US","DFW":"US","DTW":"US","EWR":"US","FLL":"US","HNL":"US",
    "HOU":"US","IAD":"US","IAH":"US","IND":"US","JAX":"US","JFK":"US",
    "LAS":"US","LAX":"US","MCI":"US","MCO":"US","MIA":"US","MKE":"US",
    "MSP":"US","MSY":"US","NYC":"US","OAK":"US","OKC":"US","OMA":"US",
    "ONT":"US","ORD":"US","ORF":"US","PDX":"US","PHL":"US","PHX":"US",
    "PIT":"US","RDU":"US","RIC":"US","SAN":"US","SAT":"US","SDF":"US",
    "SEA":"US","SFO":"US","SJC":"US","SLC":"US","SMF":"US","STL":"US",
    "TPA":"US"
}
GLOBALPING_MAIN_SCAN_RESERVE=48  # Primary scan budget is capped at 36 measurements; keep 12 credits of headroom.
GLOBALPING_ANONYMOUS_BUDGET_CAP=8  # Anonymous quota is shared; keep discovery deliberately bounded.
PROBE_VERSION="https-trace-v4"

def normalize_globalping_token(token):
    value=str(token or "").strip()
    if value.lower().startswith("bearer "):
        value=value[7:].strip()
    return value


def globalping_request(url,token,method="GET",body=None,timeout=20):
    token=normalize_globalping_token(token)
    headers={"User-Agent":UA}
    if token: headers["Authorization"]="Bearer "+token
    data=None
    if body is not None:
        headers["Content-Type"]="application/json"
        data=json.dumps(body).encode()
    req=Request(url,data=data,headers=headers,method=method)
    for attempt in range(2):
        try:
            with urlopen(req,timeout=timeout) as response:
                return json.loads(response.read().decode())
        except HTTPError as exc:
            if exc.code!=429 or attempt: raise
            try: delay=min(20,max(2,int(exc.headers.get("Retry-After","5"))))
            except (TypeError,ValueError): delay=5
            print("Globalping rate-limited; retrying once after "+str(delay)+"s")
            time.sleep(delay)
    raise RuntimeError("Globalping request failed after retry")

def globalping_remaining(token):
    payload=globalping_request(GLOBALPING_API+"/limits",token)
    return int(payload.get("rateLimit",{}).get("measurements",{}).get("create",{}).get("remaining",0))


def regional_candidate_budget(remaining, auth_mode):
    """Budget region-targeted candidates while protecting the primary China scan.

    Each candidate is tested from one selected region with two independent probes.
    Regions rotate across candidates/runs, reducing the quota cost from 12 to 2
    measurements per candidate without weakening the two-probe regional check.
    """
    remaining=max(0,int(remaining))
    measurements_per_candidate=PROBES_PER_REGION
    if auth_mode == "token":
        spendable=max(0,remaining-GLOBALPING_MAIN_SCAN_RESERVE)
        return min(20,spendable//measurements_per_candidate)
    return min(GLOBALPING_ANONYMOUS_BUDGET_CAP,remaining//measurements_per_candidate)

def globalping_wait(measurement_id,token,timeout_seconds=35):
    deadline=time.monotonic()+timeout_seconds
    while time.monotonic()<deadline:
        time.sleep(1.1)
        try:
            result=globalping_request(GLOBALPING_API+"/measurements/"+measurement_id,token,timeout=15)
        except Exception:
            continue
        if result.get("status") and result.get("status")!="in-progress":
            return result
    return None

def select_regional_candidates(candidates,local_alive,limit,tried_state,now=None,reserved_by_family=None):
    now=now or time.time()
    fresh=[]
    for row in candidates:
        last=float(tried_state.get(row["ip"],0) or 0)
        if now-last>14*86400: fresh.append(row)
    if limit<=0 or not fresh: return []
    alive_by_ip={x["ip"]:x for x in local_alive}
    rng=random.Random(int(now))
    groups={4:[],6:[]}
    for row in fresh:
        groups[row["version"]].append(row)
    selected=[]
    reserved={4:0,6:0}
    for version,value in (reserved_by_family or {}).items():
        if int(version) in reserved:
            reserved[int(version)]=max(0,int(value))
    total_limit=limit+sum(reserved.values())
    # Keep the original family split based on the full batch, including
    # already-reserved HKG IPv6 candidates selected by the caller.
    if total_limit >= 2 and (groups[4] or reserved[4]) and (groups[6] or reserved[6]):
        v6_target=min(max(1,(total_limit*2)//3),total_limit-1,len(groups[6])+reserved[6])
    else:
        v6_target=min((total_limit*2+2)//3,len(groups[6])+reserved[6])
    targets={6:v6_target,4:min(total_limit-v6_target,len(groups[4])+reserved[4])}
    remaining=total_limit-sum(targets.values())
    if remaining:
        for version in (4,6):
            already_selected=max(0,targets[version]-reserved[version])
            available=max(0,len(groups[version])-already_selected)
            extra=min(remaining,available)
            targets[version]+=extra; remaining-=extra
            if not remaining: break
    for version in (4,6):
        targets[version]=max(0,targets[version]-reserved[version])
        pool=groups[version]
        # Locally benchmark-informed neighborhoods are scarce evidence. Give
        # them first refusal within each family, while keeping random BGP
        # exploration behind them so discovery does not collapse to known ranges.
        def benchmark_hint(row):
            return "local-benchmark-prefix-sample" in row.get("sources", [])
        alive=sorted((x for x in pool if x["ip"] in alive_by_ip),
                     key=lambda x:(not benchmark_hint(x),
                                   alive_by_ip[x["ip"]].get("latency_ms",1e9),x["ip"]))
        alive_ips={x["ip"] for x in alive}
        other=[x for x in pool if x["ip"] not in alive_ips]
        rng.shuffle(other)
        # Keep the exploration share independent, but retain a bounded
        # allocation for the user's measured neighborhoods. This matters for
        # IPv6 because the GitHub runner may not have working IPv6 egress even
        # when the user's own local benchmark reached those prefixes.
        hint_other=[x for x in other if benchmark_hint(x)]
        broad_other=[x for x in other if not benchmark_hint(x)]
        target=targets[version]
        # Keep one third of each family for regional exploration: an IP that
        # fails from the GitHub runner may still be reachable from another POP.
        local_target=min(len(alive),(target*2)//3)
        chosen=[]
        used_ips=set()
        used_prefixes=set()

        def take_diverse(rows, count):
            if count<=0:
                return []
            taken=[]
            for row in rows:
                ip=row["ip"]
                prefix=row.get("bgp_prefix") or f"ip:{ip}"
                if ip in used_ips or prefix in used_prefixes:
                    continue
                taken.append(row)
                used_ips.add(ip)
                used_prefixes.add(prefix)
                if len(taken)>=count:
                    break
            return taken

        # Use fast local successes first, then devote at most one third of
        # the remaining exploration slots to unverified benchmark hints.
        # Broad BGP samples receive the rest so hints cannot crowd them out.
        chosen.extend(take_diverse(alive,local_target))
        exploration_count=target-len(chosen)
        hint_target=min(len(hint_other),exploration_count//3)
        chosen.extend(take_diverse(hint_other,hint_target))
        chosen.extend(take_diverse(broad_other,target-len(chosen)))

        # If prefix diversity alone cannot fill the budget, use remaining
        # benchmark hints, then additional locally alive candidates.
        if len(chosen)<target:
            fallback_rows=hint_other+alive+other
            for row in fallback_rows:
                if row["ip"] in used_ips:
                    continue
                chosen.append(row)
                used_ips.add(row["ip"])
                if len(chosen)>=target:
                    break
        selected.extend(chosen)
    return selected[:limit]

def is_bgp_discovery_candidate(row):
    """True for locally sampled addresses whose containing prefix was BGP-validated."""
    sources=set((row or {}).get("sources",[]))
    return bool(sources & {"bgp-as13335","local-benchmark-prefix-sample",HKG_PREFIX_SOURCE})


def select_regional_candidate_pairs(candidates,local_alive,limit,tried_state,regional_cache=None,now=None):
    """Select diverse candidates and assign one not-recently-tested region to each."""
    now=now or time.time()
    cutoff=14*86400
    history=tried_state or {}
    eligible=[]
    for row in candidates:
        ip=row["ip"]
        legacy_stamp=float(history.get(ip,0) or 0)
        region_keys={region:f"{ip}|{region}" for region in REGIONS}
        has_region_history=any(key in history for key in region_keys.values())
        if has_region_history:
            # Once region-specific history exists, a test in one region must
            # not impose a global cooldown on the other five regions.
            regions=[region for region,key in region_keys.items()
                     if now-float(history.get(key,0) or 0)>cutoff]
        else:
            # Legacy state only recorded an IP, not its probe region. Until it
            # ages out, conservatively treat that old attempt as global.
            regions=REGIONS if now-legacy_stamp>cutoff else []
        if regions:
            item=dict(row)
            item["_eligible_regions"]=list(regions)
            eligible.append(item)
    hkg_hints=[row for row in eligible
               if HKG_PREFIX_SOURCE in row.get("sources",[]) and "HK" in row.get("_eligible_regions",[])]
    hkg_target=min(len(hkg_hints),min(8,max(1,((limit*2)//3)//2))) if limit>0 and hkg_hints else 0
    selected_hkg=select_regional_candidates(hkg_hints,local_alive,hkg_target,{},now=now) if hkg_target else []
    selected_hkg_ips={row["ip"] for row in selected_hkg}
    # HKG-derived samples are tested from Hong Kong only. They are never
    # silently reassigned to another region when the HK cooldown is active.
    general=[row for row in eligible
             if row["ip"] not in selected_hkg_ips and HKG_PREFIX_SOURCE not in row.get("sources",[])]
    selected_general=select_regional_candidates(
        general,local_alive,max(0,limit-len(selected_hkg)),{},now=now,
        reserved_by_family={6:len(selected_hkg)})
    selected=selected_hkg+selected_general
    attempts={region:0 for region in REGIONS}
    for key,stamp in (tried_state or {}).items():
        if "|" not in str(key): continue
        _,region=str(key).rsplit("|",1)
        if region in attempts and now-float(stamp or 0)<=cutoff:
            attempts[region]+=1
    successes={region:0 for region in REGIONS}
    batch_attempts={region:0 for region in REGIONS}
    for item in (regional_cache or {}).values():
        for probe_record in item.get("regional_probes",[]) if isinstance(item,dict) else []:
            region=probe_record.get("region")
            if region in successes: successes[region]+=1
    assigned=[]
    for row in selected:
        options=row.get("_eligible_regions",list(REGIONS))
        if HKG_PREFIX_SOURCE in row.get("sources",[]):
            if "HK" not in options:
                continue
            region="HK"
        else:
            region=min(options,key=lambda value:(
                batch_attempts[value]/REGION_DISCOVERY_WEIGHTS.get(value,1),
                attempts[value]/REGION_DISCOVERY_WEIGHTS.get(value,1),
                successes[value]/REGION_DISCOVERY_WEIGHTS.get(value,1),
                REGIONS.index(value),
            ))
        batch_attempts[region]+=1
        attempts[region]+=1
        item={key:value for key,value in row.items() if key!="_eligible_regions"}
        item["target_region"]=region
        assigned.append(item)
    return assigned

def update_regional_cache(cache,tested_ips,regional,candidates_by_ip,geo,candidate_diagnostics,now=None):
    now=now or time.time()
    for tested_key in tested_ips:
        ip,_,tested_region=str(tested_key).partition("|")
        previous=cache.get(ip) if isinstance(cache.get(ip),dict) else {}
        old_probes=previous.get("regional_probes",[])
        new_probes=regional.get(ip,[])
        diagnostics=(candidate_diagnostics or {}).get(ip,{})
        restricted=bool(diagnostics.get("cloudflare_error_codes",{}).get("1034",0))
        if restricted:
            merged=[]
        else:
            by_probe={}
            for probe_record in old_probes+new_probes:
                if not probe_record.get("region"): continue
                key=(probe_record.get("region"),probe_record.get("colo"),
                     probe_record.get("probe_asn"),probe_record.get("probe_network"))
                by_probe[key]=probe_record
            merged=list(by_probe.values())
        candidate=(candidates_by_ip or {}).get(ip) or previous.get("candidate")
        geo_country=(geo or {}).get(ip) or previous.get("geo_country","")
        cache[ip]={
            "candidate":candidate,
            "regional_probes":merged,
            "geo_country":geo_country,
            "probe_version":PROBE_VERSION,
            "tested_at":now,
            "last_attempt_at":now,
            "last_attempt_status":"edge_ip_restricted" if restricted else ("success" if new_probes else "no_new_success"),
            "last_success_at":now if new_probes else previous.get("last_success_at"),
        }
    return cache


def _globalping_error_diagnostic(exc):
    """Return safe error metadata without exposing request headers or credentials."""
    if isinstance(exc, HTTPError):
        return {"type":"HTTPError","http_status":int(exc.code)}
    reason=getattr(exc,"reason",None)
    if reason is not None:
        return {"type":type(exc).__name__,"reason_type":type(reason).__name__}
    return {"type":type(exc).__name__}


def globalping_regional_scan(candidates,local_alive,tried_state,token,regional_cache=None):
    active_token=normalize_globalping_token(token)
    metadata={"enabled":False,"tested":0,"reachable_by_region":{r:0 for r in REGIONS},
              "http_reachable_by_probe_region":{r:0 for r in REGIONS},
              "colo_region_matches_by_probe_region":{r:0 for r in REGIONS},
              "colo_mismatches":{},
              "auth_mode":"token" if active_token else "anonymous",
              "token_present":bool(active_token),"token_quota_check":"not_attempted",
              "failures":{}}
    try:
        remaining=globalping_remaining(active_token)
        metadata["token_quota_check"]="success" if active_token else "anonymous_only"
        if active_token:
            metadata["token_rate_limit_remaining"]=remaining
        else:
            metadata["anonymous_rate_limit_remaining"]=remaining
    except Exception as exc:
        diagnostic=_globalping_error_diagnostic(exc)
        metadata["token_quota_check"]="failed"
        metadata["token_quota_error"]=diagnostic
        if active_token:
            try:
                anonymous_remaining=globalping_remaining("")
                metadata["anonymous_fallback_quota_check"]="success"
                metadata["anonymous_rate_limit_remaining"]=anonymous_remaining
                if anonymous_remaining>=PROBES_PER_REGION:
                    active_token=""; remaining=anonymous_remaining
                    metadata["auth_mode"]="anonymous-fallback"
                    metadata["fallback_reason"]="token_quota_lookup_failed"
                else:
                    metadata["reason"]="token quota lookup failed and anonymous quota is insufficient"
                    return {},metadata,[]
            except Exception as anonymous_exc:
                metadata["anonymous_fallback_quota_check"]="failed"
                metadata["anonymous_fallback_error"]=_globalping_error_diagnostic(anonymous_exc)
                metadata["reason"]="token quota lookup and anonymous fallback failed"
                return {},metadata,[]
        else:
            metadata["reason"]="anonymous quota lookup failed"
            return {},metadata,[]
    token_budget_before_fallback=regional_candidate_budget(remaining,"token") if active_token else None
    reserve=GLOBALPING_MAIN_SCAN_RESERVE if active_token else 0
    budget=regional_candidate_budget(remaining,"token" if active_token else "anonymous")
    if budget<=0 and active_token:
        try:
            anonymous_remaining=globalping_remaining("")
            metadata["anonymous_rate_limit_remaining"]=anonymous_remaining
            if anonymous_remaining>=PROBES_PER_REGION:
                active_token=""; remaining=anonymous_remaining
                reserve=0
                budget=regional_candidate_budget(remaining,"anonymous")
                metadata["auth_mode"]="anonymous-fallback"
                metadata["fallback_reason"]="token_quota_below_primary_scan_reserve"
        except Exception as exc:
            metadata["anonymous_fallback_quota_check"]="failed"
            metadata["anonymous_fallback_error"]=_globalping_error_diagnostic(exc)
    metadata.update({"rate_limit_remaining":remaining,"reserved_for_main_scan":reserve,
                     "candidate_budget":budget,"probes_per_candidate":PROBES_PER_REGION,
                     "token_budget_before_fallback":token_budget_before_fallback,
                     "budget_policy":"one target region per candidate, two probes per region; token quota protects 224 credits for the primary China-carrier scan"})
    if budget<=0:
        metadata["reason"]="no safe Globalping quota available"
        return {},metadata,[]

    selected=select_regional_candidate_pairs(candidates,local_alive,budget,tried_state,regional_cache)
    selected_by_family={4:sum(x.get("version")==4 for x in selected),
                        6:sum(x.get("version")==6 for x in selected)}
    selected_prefix_count_by_family={
        version:len({x.get("bgp_prefix") or f"ip:{x['ip']}" for x in selected if x.get("version")==version})
        for version in (4,6)
    }
    pending=[]; failures={}
    family_stats={version:{"results":0,"http_200":0,"http_other":0,"with_colo":0,
                            "http_200_with_colo":0,"colo_region_match":0,
                           "status_codes":{},"probe_regions":{},"errors":{},"cloudflare_error_codes":{},"samples_by_status":{}}
                  for version in (4,6)}
    candidate_stats={row["ip"]:{"results":0,"http_200":0,"status_codes":{},"cloudflare_error_codes":{}}
                     for row in selected}
    for row in selected:
        region=row["target_region"]
        body={"type":"http","target":row["ip"],
              "locations":[{"country":region,"limit":PROBES_PER_REGION}],
              "measurementOptions":{"protocol":"HTTPS","port":PORT,
                "request":{"host":"www.cloudflare.com","path":"/cdn-cgi/trace","method":"GET"}}}
        try:
            created=globalping_request(GLOBALPING_API+"/measurements",active_token,"POST",body,20)
            measurement_id=str(created.get("id") or "")
            if not measurement_id: raise RuntimeError("no measurement id returned")
            pending.append((row,measurement_id))
        except Exception as exc:
            failures[row["ip"]]=type(exc).__name__+": "+str(exc)
        time.sleep(1.1)

    regional={}; tested=[]
    def wait_one(item):
        row,measurement_id=item
        return row,globalping_wait(measurement_id,active_token,timeout_seconds=20)
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        futures=[pool.submit(wait_one,item) for item in pending]
        for future in concurrent.futures.as_completed(futures):
            row,result=future.result()
            if result is None:
                failures[row["ip"]]="TimeoutError: measurement timed out"
                continue
            result_items=result.get("results",[])
            if not result_items:
                failures[row["ip"]]="measurement completed without regional probe results"
                continue
            region=row["target_region"]
            tested.append(f"{row['ip']}|{region}")
            regional[row["ip"]]=[]
            for item in result_items:
                probe=item.get("probe") or {}
                test=item.get("result") or {}
                country=str(probe.get("country") or "").upper()
                stats=family_stats[row["version"]]
                target_stats=candidate_stats[row["ip"]]
                stats["results"]+=1
                target_stats["results"]+=1
                try: status_code=int(test.get("statusCode") or 0)
                except (TypeError,ValueError): status_code=0
                code_key=str(status_code)
                stats["status_codes"][code_key]=stats["status_codes"].get(code_key,0)+1
                target_stats["status_codes"][code_key]=target_stats["status_codes"].get(code_key,0)+1
                error_text=str(test.get("error") or item.get("error") or "")
                if error_text: stats["errors"][error_text]=stats["errors"].get(error_text,0)+1
                if status_code==200:
                    stats["http_200"]+=1
                    target_stats["http_200"]+=1
                else: stats["http_other"]+=1
                if country in REGION_COUNTRIES:
                    stats["probe_regions"][country]=stats["probe_regions"].get(country,0)+1
                raw_body=str(test.get("rawBody") or test.get("body") or "")
                error_match=re.search(r"error code:\s*(\d+)",raw_body,re.I)
                if error_match:
                    error_code=error_match.group(1)
                    stats["cloudflare_error_codes"][error_code]=stats["cloudflare_error_codes"].get(error_code,0)+1
                    target_stats["cloudflare_error_codes"][error_code]=target_stats["cloudflare_error_codes"].get(error_code,0)+1
                samples=stats["samples_by_status"].setdefault(code_key,[])
                if len(samples)<4:
                    samples.append({"country":country,"probe_asn":probe.get("asn"),
                                    "probe_network":probe.get("network"),"status_code":status_code,
                                    "error":error_text,"body_excerpt":raw_body[:180]})
                colo_match=re.search(r"(?m)^colo=([A-Z]{3})\s*$",raw_body)
                if colo_match: stats["with_colo"]+=1
                if status_code!=200 or not colo_match or country!=region: continue
                timings=test.get("timings") or {}
                response_time=timings.get("total")
                try: response_time=float(response_time) if response_time is not None else None
                except (TypeError,ValueError): response_time=None
                colo=colo_match.group(1)
                colo_region=COLO_TO_REGION.get(colo)
                stats["http_200_with_colo"]+=1
                metadata["http_reachable_by_probe_region"][country]+=1
                if colo_region!=country:
                    mismatch_key=country+"->"+colo
                    metadata["colo_mismatches"][mismatch_key]=metadata["colo_mismatches"].get(mismatch_key,0)+1
                    continue
                stats["colo_region_match"]+=1
                metadata["colo_region_matches_by_probe_region"][country]+=1
                entry={"region":country,"colo":colo,"colo_region":colo_region,
                       "probe_asn":probe.get("asn"),"probe_network":probe.get("network"),
                       "latency_ms":response_time,"status_code":status_code}
                regional[row["ip"]].append(entry)
                metadata["reachable_by_region"][country]+=1
            if not regional[row["ip"]]:
                failures[row["ip"]]="no regional HTTPS trace with a matching Cloudflare colo"
    verified_by_family={4:0,6:0}
    for row in selected:
        if regional.get(row["ip"]): verified_by_family[row["version"]]+=1
    prefix_diagnostics={}
    for row in selected:
        prefix=row.get("bgp_prefix","unknown")
        diag=prefix_diagnostics.setdefault(prefix,{"candidate_ips":[],"error_1034_ips":[],
                                                   "results":0,"http_200":0,"error_1034_results":0,
                                                   "verified_ips":0})
        diag["candidate_ips"].append(row["ip"])
        diag["results"]+=candidate_stats[row["ip"]]["results"]
        diag["http_200"]+=candidate_stats[row["ip"]]["http_200"]
        diag["error_1034_results"]+=candidate_stats[row["ip"]]["cloudflare_error_codes"].get("1034",0)
        if candidate_stats[row["ip"]]["cloudflare_error_codes"].get("1034",0):
            diag["error_1034_ips"].append(row["ip"])
        if regional.get(row["ip"]): diag["verified_ips"]+=1
    for diag in prefix_diagnostics.values():
        diag["candidate_ips"]=sorted(set(diag["candidate_ips"]))
        diag["error_1034_ips"]=sorted(set(diag["error_1034_ips"]))
    selected_source_counts_by_family={}
    for version in (4,6):
        counts={}
        for row in selected:
            if row["version"]!=version:
                continue
            for source in row.get("sources",[]):
                counts[source]=counts.get(source,0)+1
        selected_source_counts_by_family[str(version)]=counts
    metadata.update({"enabled":True,"created":len(pending),"tested":len(tested),
                     "selected":len(selected),"selected_by_family":selected_by_family,
                     "selected_prefix_count_by_family":selected_prefix_count_by_family,
                     "selected_source_counts_by_family":selected_source_counts_by_family,
                     "selected_non_benchmark_count":sum(
                         "local-benchmark-prefix-sample" not in x.get("sources",[]) for x in selected),
                     "selected_ips_by_family":{str(v):[x["ip"] for x in selected if x["version"]==v] for v in (4,6)},
                     "selected_regions_by_ip":{x["ip"]:x["target_region"] for x in selected},
                     "selected_by_region":{r:sum(x["target_region"]==r for x in selected) for r in REGIONS},
                     "selected_benchmark_hint_count":sum(
                         "local-benchmark-prefix-sample" in x.get("sources",[]) for x in selected),
                     "selected_hkg_positive_prefix_count":sum(
                         HKG_PREFIX_SOURCE in x.get("sources",[]) for x in selected),
                     "selected_hkg_positive_prefix_ips":[
                         x["ip"] for x in selected if HKG_PREFIX_SOURCE in x.get("sources",[])],
                     "verified_ips":sum(bool(v) for v in regional.values()),
                     "verified_by_family":verified_by_family,
                     "family_diagnostics":family_stats,
                     "prefix_diagnostics":prefix_diagnostics,
                     "candidate_diagnostics":candidate_stats,
                     "failures":dict(list(failures.items())[:30])})
    return regional,metadata,tested

def regional_candidate_line(row,region):
    matches=[item for item in row.get("regional_probes",[]) if item["region"]==region]
    probe=min(matches,key=lambda item:item.get("latency_ms") if item.get("latency_ms") is not None else 1e9) if matches else {}
    latency=probe.get("latency_ms")
    latency_text=f"{latency:.2f}" if isinstance(latency,(int,float)) else "NA"
    colo=probe.get("colo") or "NA"
    colo_region=probe.get("colo_region") or "NA"
    status=probe.get("status_code") or "NA"
    sources=",".join(row.get("sources",[]))
    prefix=row.get("bgp_prefix","unknown")
    return (f"{format_endpoint(row['ip'],PORT)}#probe={region};colo={colo};colo_region={colo_region};https_ms={latency_text};"
            f"status={status};local_tls={int(row.get('local_probe_ok',False))};bgp_prefix={prefix};sources={sources}")

def publish(candidates,geo,meta,regional,local_by_ip):
    OUT.mkdir(parents=True,exist_ok=True)
    geo_dir=OUT/"geoip"
    geo_dir.mkdir(parents=True,exist_ok=True)
    rows=[]
    for candidate in candidates:
        row=dict(candidate)
        local=local_by_ip.get(row["ip"],{})
        row["local_probe_ok"]=bool(local.get("ok"))
        if local.get("latency_ms") is not None: row["local_latency_ms"]=local["latency_ms"]
        if local.get("colo"): row["local_colo"]=local["colo"]
        row["geo_country"]=geo.get(row["ip"],"")
        row["regional_probes"]=regional.get(row["ip"],[])
        row["regions_reachable"]=sorted({x["region"] for x in row["regional_probes"]})
        rows.append(row)
    meta["region_counts"]={}
    meta["geoip_region_counts"]={}
    for region in REGIONS:
        selected=[x for x in rows if region in x["regions_reachable"]]
        meta["region_counts"][region]={"total":len(selected)}
        combined=sorted(selected,key=lambda x:(
            min((p["latency_ms"] for p in x["regional_probes"]
                 if p["region"]==region and p["latency_ms"] is not None),default=1e9),
            x["ip"]))
        (OUT/f"{region.lower()}.txt").write_text(
            "".join(f"{format_endpoint(x['ip'],PORT)}\n" for x in combined),encoding="utf-8")
        for version in (4,6):
            bucket=[x for x in selected if x["version"]==version]
            meta["region_counts"][region][f"ipv{version}"]=len(bucket)
            bucket.sort(key=lambda x:(
                min((p["latency_ms"] for p in x["regional_probes"] if p["region"]==region and p["latency_ms"] is not None),default=1e9),
                x["ip"]))
            (OUT/f"{region.lower()}-ipv{version}-candidates.txt").write_text(
                "".join(regional_candidate_line(x,region)+"\n" for x in bucket),encoding="utf-8")
        geo_bucket=[x for x in rows if x["geo_country"]==region]
        meta["geoip_region_counts"][region]={
            "ipv4":sum(x["version"]==4 for x in geo_bucket),
            "ipv6":sum(x["version"]==6 for x in geo_bucket)}
        for version in (4,6):
            geo_version=[x for x in geo_bucket if x["version"]==version]
            (geo_dir/f"{region.lower()}-ipv{version}-geolocation.txt").write_text(
                "".join(f"{format_endpoint(x['ip'],PORT)}\n" for x in geo_version),encoding="utf-8")
    details={}
    for region in REGIONS:
        details[region]=[]
        for row in rows:
            matches=[item for item in row.get("regional_probes",[]) if item["region"]==region]
            if matches:
                probe=min(matches,key=lambda item:item.get("latency_ms") if item.get("latency_ms") is not None else 1e9)
                details[region].append({"ip":row["ip"],"port":PORT,"version":row["version"],
                    "latency_ms":probe.get("latency_ms"),"colo":probe.get("colo"),
                    "colo_region":probe.get("colo_region"),"status_code":probe.get("status_code"),
                    "probe_count":len(matches),"probe_asn":probe.get("probe_asn"),
                    "probe_network":probe.get("probe_network"),"bgp_prefix":row.get("bgp_prefix"),
                    "local_tls_http_ok":row.get("local_probe_ok",False),"sources":row.get("sources",[])})
    prefix_stats={}
    for row in rows:
        prefix=row.get("bgp_prefix","unknown")
        stat=prefix_stats.setdefault(prefix,{"candidate_count":0,"ipv4":0,"ipv6":0,
                                             "local_tls_http_verified":0,"regional_verified":0,
                                             "regions":{}})
        stat["candidate_count"]+=1
        stat[f"ipv{row['version']}"]+=1
        stat["local_tls_http_verified"]+=int(bool(row.get("local_probe_ok")))
        stat["regional_verified"]+=int(bool(row.get("regional_probes")))
        for region in row.get("regions_reachable",[]):
            stat["regions"][region]=stat["regions"].get(region,0)+1
    meta["prefix_coverage"]={"prefixes_sampled":len(prefix_stats),
                             "prefixes_with_local_success":sum(v["local_tls_http_verified"]>0 for v in prefix_stats.values()),
                             "prefixes_with_regional_success":sum(v["regional_verified"]>0 for v in prefix_stats.values())}
    (OUT/"prefix-stats.json").write_text(json.dumps(prefix_stats,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    atlas=meta.get("ripe_atlas_ipv6_tls",{})
    atlas_results=atlas.get("results",[]) if isinstance(atlas,dict) else []
    (OUT/"ripe-atlas-ipv6-tls.json").write_text(
        json.dumps(atlas,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    verified_by_region=atlas.get("verified_ips_by_region",{}) if isinstance(atlas,dict) else {}
    for region in REGIONS:
        ips=verified_by_region.get(region,[]) if isinstance(verified_by_region,dict) else []
        (OUT/f"{region.lower()}-ipv6-tls-only.txt").write_text(
            "".join(f"{ip}:443\n" for ip in ips),encoding="utf-8")
    (OUT/"regional-details.json").write_text(json.dumps(details,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    (OUT/"all-candidates.json").write_text(json.dumps(rows,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    (OUT/"summary.json").write_text(json.dumps(meta,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")

def run():
    global BGP_PREFIX_META
    now=datetime.now(timezone.utc)
    OUT.mkdir(parents=True,exist_ok=True)
    prefix_health_path=OUT/"prefix-health.json"
    try:
        prefix_health=json.loads(prefix_health_path.read_text(encoding="utf-8"))
        if not isinstance(prefix_health,dict): prefix_health={}
    except (OSError,ValueError):
        prefix_health={}
    excluded_restricted_prefixes={prefix for prefix,item in prefix_health.items()
                                  if isinstance(item,dict) and item.get("restricted")}
    pool_path=OUT/"candidate-pool.json"
    count=int(os.getenv("MULTIREGION_SAMPLES_PER_FAMILY","1000"))
    errors={}; candidates=None; source_counts={}; pool_reused=False
    pool_generated_at=""
    try:
        pool=json.loads(pool_path.read_text(encoding="utf-8"))
        if candidate_pool_is_fresh(pool,now):
            candidates=pool["candidates"]
            count=int(pool.get("sampled_per_family",count))
            errors=pool.get("source_errors",{})
            source_counts=pool.get("source_candidate_counts",{})
            BGP_PREFIX_META=pool.get("bgp_discovery",{})
            pool_generated_at=pool.get("generated_at","")
            pool_reused=True
    except (OSError,ValueError,TypeError):
        pass
    if candidates is None:
        ranges=official_ranges(); rows=[]
        for version in (4,6):
            ranges[version]=[network for network in ranges[version]
                             if str(network) not in excluded_restricted_prefixes]
        BGP_PREFIX_META["prefix_health_filter"]={"excluded_restricted_prefixes":len(excluded_restricted_prefixes)}
        benchmark_meta={}
        benchmark_sample_count={}
        hkg_prefix_learning={"confirmed_prefixes":0,"sampled_candidates":0,"prefixes":[]}
        # Load the prior validated regional cache before candidate generation.
        # Only two independent HK probes returning HKG can teach a prefix.
        learning_cache_path=OUT/"regional-probe-cache.json"
        try:
            learning_cache=json.loads(learning_cache_path.read_text(encoding="utf-8"))
            if not isinstance(learning_cache,dict): learning_cache={}
            learning_cache={ip:item for ip,item in learning_cache.items()
                            if isinstance(item,dict) and item.get("probe_version")==PROBE_VERSION
                            and isinstance(item.get("candidate"),dict)
                            and is_bgp_discovery_candidate(item["candidate"])}
        except (OSError,ValueError):
            learning_cache={}
        for version in (4,6):
            # Reserve 15% of each address-family budget for locally observed
            # high-quality neighborhoods; the remaining 85% stays broad BGP
            # exploration. No sample is admitted unless covered by live AS13335 BGP.
            family_seed=int(now.strftime("%Y%m%d"))*4+(now.hour//6)+version
            benchmark_limit=max(1,int(count*0.15)) if count>0 else 0
            benchmark_ips=sample_benchmark_prefixes(ranges[version],benchmark_limit,family_seed)
            benchmark_meta[str(version)]=benchmark_prefix_metadata(ranges[version])
            benchmark_sample_count[str(version)]=len(benchmark_ips)
            for ip in benchmark_ips:
                address=ipaddress.ip_address(ip)
                matched=max((n for n in ranges[version] if address in n),key=lambda n:n.prefixlen)
                rows.append({"ip":ip,"source":"local-benchmark-prefix-sample",
                             "benchmark_sample":True,"bgp_prefix":str(matched)})
            hkg_ips=[]
            if version==6:
                hkg_limit=max(0,int(count*HKG_PREFIX_SAMPLE_SHARE))
                hkg_ips,hkg_prefix_learning=sample_hkg_positive_prefixes(
                    ranges[6],learning_cache,hkg_limit,family_seed+20000)
                rows.extend(hkg_ips)
            remaining=max(0,count-len(benchmark_ips)-len(hkg_ips))
            for ip in sample_ranges(ranges[version],remaining,family_seed+10000):
                address=ipaddress.ip_address(ip)
                matched=max((n for n in ranges[version] if address in n),key=lambda n:n.prefixlen)
                rows.append({"ip":ip,"source":"bgp-as13335","bgp_prefix":str(matched)})
        candidates=merge(rows,ranges)
        BGP_PREFIX_META["local_benchmark_learning"]={
            "strategy":"15-percent-per-family-budget-from-user-observed-/24-and-/64-neighborhoods",
            "prefix_coverage":benchmark_meta,
            "sampled_candidates_by_family":benchmark_sample_count,
            "qualification":"sampling hint only; all candidates still require local and regional verification",
        }
        BGP_PREFIX_META["hkg_prefix_learning"]={
            "strategy":"20-percent-of-ipv6-pool-sampled-inside-bgp-covered-prefixes-with-two-independent-hk-hkg-probes",
            **hkg_prefix_learning,
            "qualification":"prefix evidence prioritizes discovery only; every new IP is re-probed from HK and must independently pass China CU+CM qualification before subscription",
        }
        for item in candidates:
            for source in item["sources"]: source_counts[source]=source_counts.get(source,0)+1
        pool_generated_at=now.isoformat(timespec="seconds")
        pool_path.write_text(json.dumps({"generated_at":pool_generated_at,
                                         "source_model":POOL_SOURCE_MODEL,
                                         "sampled_per_family":count,
                                         "max_age_seconds":CANDIDATE_POOL_MAX_AGE_SECONDS,
                                         "source_errors":errors,
                                         "source_candidate_counts":source_counts,
                                         "bgp_discovery":BGP_PREFIX_META,
                                         "candidates":candidates},
                                        ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(f"CIDR-validated candidates: {len(candidates)}; pool reused={pool_reused}")
    checked=[]
    with concurrent.futures.ThreadPoolExecutor(max_workers=int(os.getenv("MULTIREGION_WORKERS","100"))) as pool:
        futures=[pool.submit(probe,x,float(os.getenv("MULTIREGION_TIMEOUT","3.5"))) for x in candidates]
        for future in concurrent.futures.as_completed(futures): checked.append(future.result())
    alive=[x for x in checked if x.get("ok")]
    local_by_ip={x["ip"]:x for x in checked}
    geo=geo_lookup(alive)
    source_counts={}
    for item in candidates:
        for source in item["sources"]: source_counts[source]=source_counts.get(source,0)+1

    OUT.mkdir(parents=True,exist_ok=True)
    state_path=OUT/"regional-probe-state.json"
    try:
        state_doc=json.loads(state_path.read_text(encoding="utf-8"))
        tried_state=(state_doc.get("tested",{}) if isinstance(state_doc,dict) and
                     state_doc.get("version")==PROBE_VERSION else {})
        if not isinstance(tried_state,dict): tried_state={}
    except (OSError,ValueError):
        tried_state={}

    # Load the persistent cache, and migrate regional successes produced by
    # earlier versions that did not yet write regional-probe-cache.json.
    cache_path=OUT/"regional-probe-cache.json"
    try:
        regional_cache=json.loads(cache_path.read_text(encoding="utf-8"))
        if not isinstance(regional_cache,dict): regional_cache={}
        regional_cache={ip:item for ip,item in regional_cache.items()
                        if isinstance(item,dict) and item.get("probe_version")==PROBE_VERSION
                        and isinstance(item.get("candidate"),dict)
                        and is_bgp_discovery_candidate(item["candidate"])}
        for item in regional_cache.values():
            matching=[]
            for probe_record in item.get("regional_probes",[]):
                probe_record["colo_region"]=COLO_TO_REGION.get(probe_record.get("colo",""))
                if probe_record["colo_region"]==probe_record.get("region"): matching.append(probe_record)
            item["regional_probes"]=matching
    except (OSError,ValueError):
        regional_cache={}
    legacy_path=OUT/"all-candidates.json"
    legacy_time=time.time()
    try:
        old_summary=json.loads((OUT/"summary.json").read_text(encoding="utf-8"))
        legacy_dt=datetime.fromisoformat(old_summary.get("generated_at",""))
        if legacy_dt.tzinfo is None: legacy_dt=legacy_dt.replace(tzinfo=timezone.utc)
        legacy_time=legacy_dt.timestamp()
    except (OSError,ValueError,TypeError):
        pass
    try:
        legacy_rows=json.loads(legacy_path.read_text(encoding="utf-8"))
        for old_row in legacy_rows if isinstance(legacy_rows,list) else []:
            old_probes=old_row.get("regional_probes") or []
            ip=old_row.get("ip")
            if (old_row.get("probe_version")!=PROBE_VERSION or not ip or not old_probes
                    or not is_bgp_discovery_candidate(old_row)): continue
            old_probes=[dict(p,colo_region=COLO_TO_REGION.get(p.get("colo","")))
                        for p in old_probes
                        if COLO_TO_REGION.get(p.get("colo",""))==p.get("region")]
            if not old_probes: continue
            existing=regional_cache.get(ip) or {}
            if len(old_probes)>len(existing.get("regional_probes",[])):
                candidate={key:old_row[key] for key in ("ip","version","port","sources") if key in old_row}
                regional_cache[ip]={"candidate":candidate,"regional_probes":old_probes,
                                    "geo_country":old_row.get("geo_country",""),
                                    "tested_at":legacy_time}
    except (OSError,ValueError,TypeError):
        pass
    for ip,item in regional_cache.items():
        if isinstance(item,dict) and item.get("tested_at"):
            stamp=float(item["tested_at"])
            tried_state.setdefault(ip,stamp)
            # Older cache entries stored successes by region but did not
            # persist their timestamps in regional-probe-state.json.
            # Seed per-region cooldowns so those successes do not become a
            # global IP cooldown that blocks every other region.
            for probe_record in item.get("regional_probes",[]):
                region=probe_record.get("region")
                if region in REGIONS:
                    tried_state.setdefault(f"{ip}|{region}",stamp)

    regional,regional_meta,tested_pairs=globalping_regional_scan(
        candidates,alive,tried_state,os.getenv("GLOBALPING_TOKEN","").strip(),regional_cache)
    from .ripe_atlas_tls import run_ipv6_tls_scan,select_atlas_candidates
    selected_v6=set(regional_meta.get("selected_ips_by_family",{}).get("6",[]))
    candidate_diagnostics=regional_meta.get("candidate_diagnostics",{})
    atlas_candidates=select_atlas_candidates(
        candidates,selected_v6,candidate_diagnostics,excluded_restricted_prefixes,
        tried_state,max_candidates=6,seed=int(now.strftime("%Y%m%d")))
    ripe_atlas_meta=run_ipv6_tls_scan(
        atlas_candidates,os.getenv("RIPE_ATLAS_API_KEY","").strip(),max_candidates=6)
    for prefix,diag in regional_meta.get("prefix_diagnostics",{}).items():
        health=prefix_health.setdefault(prefix,{"candidate_ips":[],"error_1034_ips":[],
                                                "error_1034_results":0,"restricted":False})
        health["candidate_ips"]=sorted(set(health.get("candidate_ips",[]))|set(diag.get("candidate_ips",[])))
        health["error_1034_ips"]=sorted(set(health.get("error_1034_ips",[]))|set(diag.get("error_1034_ips",[])))
        health["error_1034_results"]=int(health.get("error_1034_results",0))+int(diag.get("error_1034_results",0))
        health["restricted"]=len(health["error_1034_ips"])>=2
        health["last_checked"]=datetime.now(timezone.utc).isoformat(timespec="seconds")
    prefix_health_path.write_text(json.dumps(prefix_health,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    for pair in tested_pairs: tried_state[pair]=time.time()
    state_path.write_text(json.dumps({"version":PROBE_VERSION,"tested":tried_state},indent=2)+"\n",encoding="utf-8")

    candidate_by_ip={x["ip"]:x for x in candidates}
    regional_cache=update_regional_cache(
        regional_cache,tested_pairs,regional,candidate_by_ip,geo,
        regional_meta.get("candidate_diagnostics",{}),now=time.time())
    cutoff=time.time()-14*86400
    regional_cache={ip:item for ip,item in regional_cache.items()
                    if isinstance(item,dict) and float(item.get("tested_at",0) or 0)>=cutoff}
    combined_candidates=dict(candidate_by_ip)
    combined_regional={}
    combined_geo=dict(geo)
    for ip,item in regional_cache.items():
        candidate=item.get("candidate")
        if isinstance(candidate,dict): combined_candidates.setdefault(ip,candidate)
        combined_regional[ip]=item.get("regional_probes",[])
        if item.get("geo_country"): combined_geo.setdefault(ip,item["geo_country"])
    cache_path.write_text(json.dumps(regional_cache,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")

    meta={"generated_at":datetime.now(timezone.utc).isoformat(timespec="seconds"),
          "scanner":"independent-multiregion-bgp-v1","regional_probe_version":PROBE_VERSION,"candidate_sources":["BGP-origin prefixes for AS13335 observed by RouteViews and RIPE RIS; individual IPs sampled locally"],
          "bgp_discovery":BGP_PREFIX_META,
          "source_errors":errors,"source_candidate_counts":source_counts,"sampled_per_family":count,"candidate_pool_generated_at":pool_generated_at,
          "candidate_pool_reused":pool_reused,"candidate_pool_max_age_seconds":CANDIDATE_POOL_MAX_AGE_SECONDS,
          "candidate_count":len(candidates),"local_tls_http_verified":len(alive),
          "local_probe_failed":len(candidates)-len(alive),"geoip_count":len(geo),
          "regional_probe":regional_meta,
          "ripe_atlas_ipv6_tls":ripe_atlas_meta,
          "prefix_health":{"tracked_prefixes":len(prefix_health),
                           "restricted_prefixes":sum(bool(v.get("restricted")) for v in prefix_health.values() if isinstance(v,dict)),
                           "excluded_prefixes_next_pool":len(excluded_restricted_prefixes)},
          "regional_probe_cache":{"entries":len(regional_cache),
                                  "with_region_success":sum(bool(x.get("regional_probes")) for x in regional_cache.values()),
                                  "preserved_success_after_empty_recheck":sum(x.get("last_attempt_status")=="no_new_success" and bool(x.get("regional_probes")) for x in regional_cache.values()),
                                  "edge_restricted_last_attempts":sum(x.get("last_attempt_status")=="edge_ip_restricted" for x in regional_cache.values()),
                                  "retention_days":14},
          "region_method":"Globalping probes in HK/TW/JP/KR/SG/US must receive HTTP 200 from Cloudflare trace; a candidate is listed only when its actual Cloudflare colo maps back to the probe region.",
          "qualification":"REGIONAL_HTTPS_TRACE_DISCOVERY_ONLY: remote HTTPS/trace success is not a proxy WebSocket test or China-carrier qualification.",
          "notes":["Candidate prefixes are derived from globally observed BGP routes originated by Cloudflare AS13335; no third-party optimized-IP catalog or subscription list is used.",
                   "Individual candidate IP addresses are generated locally by deterministic sampling inside the observed BGP prefixes.",
                   "If both BGP observation sources fail, discovery stops rather than falling back to curated IP lists.",
                   "Local runner additionally requires certificate-verified TLS and HTTP 200 from /cdn-cgi/trace.",
                   "Regional lists contain only candidates that returned HTTP 200 from Cloudflare trace through a probe in that region; the actual Cloudflare colo is recorded.",
                   "GeoIP files are kept separately and are not used as a substitute for regional probes.",
                   "No 776771 endpoint or TXT file is queried.",
                   "Existing China Unicom/Mobile/Telecom probe rules remain mandatory before subscription use."]}
    publish(list(combined_candidates.values()),combined_geo,meta,combined_regional,local_by_ip)
    print(json.dumps(meta,ensure_ascii=False,indent=2)); return 0

if __name__=="__main__": raise SystemExit(run())
