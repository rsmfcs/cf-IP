"""Independent six-region Cloudflare candidate discovery; discovery-only."""
from __future__ import annotations
import concurrent.futures, ipaddress, json, os, random, re, socket, ssl, time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import Request, urlopen

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/"output"/"multiregion"
CF_API="https://api.cloudflare.com/client/v4/ips"
CFNEW="https://raw.githubusercontent.com/byJoey/cfnew-panel/preferred-data/preferred-catalog.json"
WETEST="https://www.wetest.vip/page/cloudflare/address_v4.html"
REGIONS=("HK","TW","JP","KR","SG","US")
SNI="www.cloudflare.com"; TRACE="/cdn-cgi/trace"; PORT=443
UA="CF-IP-MultiRegion-Discovery/1.0"

def fetch(url, timeout=20):
    req=Request(url,headers={"User-Agent":UA})
    with urlopen(req,timeout=timeout) as r: return r.read()

def valid_ip(value):
    try: ip=ipaddress.ip_address(str(value).strip().strip("[](),;"))
    except ValueError: return None
    return ip.compressed if ip.is_global else None

def official_ranges():
    p=json.loads(fetch(CF_API).decode())
    if p.get("success") is not True: raise RuntimeError("Cloudflare IP API failed")
    return {v:[ipaddress.ip_network(x) for x in p["result"][k]]
            for v,k in ((4,"ipv4_cidrs"),(6,"ipv6_cidrs"))}

def parse_cfnew(payload):
    out=[]
    if not isinstance(payload,dict): return out
    for key in ("defaultIpv4","defaultIpv6"):
        for row in payload.get(key,[]) if isinstance(payload.get(key),list) else []:
            if isinstance(row,dict) and (ip:=valid_ip(row.get("ip"))):
                out.append({"ip":ip,"source":"CFnew"})
    return out

def parse_wetest_v4(page):
    out=[]
    for value in re.findall(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])",page):
        ip=valid_ip(value)
        if ip and ipaddress.ip_address(ip).version==4: out.append({"ip":ip,"source":"WeTest"})
    return out

def sample_ranges(networks,count,seed):
    rng=random.Random(seed); nets=[]; weights=[]
    for n in networks:
        usable=max(0,n.num_addresses-(2 if n.version==4 and n.prefixlen<31 else 0))
        if usable: nets.append(n); weights.append(usable)
    if not nets or count<=0: return []
    result=set(); tries=0
    while len(result)<count and tries<count*40:
        tries+=1; n=rng.choices(nets,weights=weights,k=1)[0]
        offset=rng.randint(1,n.num_addresses-2) if n.version==4 and n.prefixlen<31 else rng.randrange(n.num_addresses)
        result.add(str(n.network_address+offset))
    return sorted(result,key=lambda x:(ipaddress.ip_address(x).version,int(ipaddress.ip_address(x))))

def in_ranges(ip,ranges):
    a=ipaddress.ip_address(ip)
    return any(a in n for n in ranges[a.version])

def merge(rows,ranges):
    merged={}
    for row in rows:
        ip=valid_ip(row.get("ip"))
        if not ip or not in_ranges(ip,ranges): continue
        item=merged.setdefault(ip,{"ip":ip,"version":ipaddress.ip_address(ip).version,"port":PORT,"sources":[]})
        source=row.get("source","official-cidr-sample")
        if source not in item["sources"]: item["sources"].append(source)
    return list(merged.values())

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

def publish(rows,geo,meta):
    OUT.mkdir(parents=True,exist_ok=True); buckets=defaultdict(list)
    for row in rows:
        region=geo.get(row["ip"])
        if region in REGIONS: row["region"]=region; row["geo_country"]=region; buckets[region].append(row)
    meta["region_counts"]={}
    for region in REGIONS:
        meta["region_counts"][region]={}
        for version in (4,6):
            selected=sorted((x for x in buckets[region] if x["version"]==version),
                            key=lambda x:(x.get("latency_ms",1e9),x["ip"]))
            meta["region_counts"][region][f"ipv{version}"]=len(selected)
            (OUT/f"{region.lower()}-ipv{version}-candidates.txt").write_text(
                "".join(f"{x['ip']}:{PORT}#latency={x.get('latency_ms','NA')}ms\n" for x in selected),encoding="utf-8")
    (OUT/"all-candidates.json").write_text(json.dumps(rows,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    (OUT/"summary.json").write_text(json.dumps(meta,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")

def run():
    now=datetime.now(timezone.utc); ranges=official_ranges()
    count=int(os.getenv("MULTIREGION_SAMPLES_PER_FAMILY","2500")); rows=[]
    for version in (4,6):
        rows.extend({"ip":ip,"source":"official-cidr-sample"} for ip in
                     sample_ranges(ranges[version],count,int(now.strftime("%Y%m%d"))+version))
    errors={}
    try: rows.extend(parse_cfnew(json.loads(fetch(CFNEW).decode())))
    except Exception as e: errors["CFnew"]=f"{type(e).__name__}: {e}"
    try: rows.extend(parse_wetest_v4(fetch(WETEST).decode("utf-8","replace")))
    except Exception as e: errors["WeTest"]=f"{type(e).__name__}: {e}"
    candidates=merge(rows,ranges); print(f"CIDR-validated candidates: {len(candidates)}")
    checked=[]
    with concurrent.futures.ThreadPoolExecutor(max_workers=int(os.getenv("MULTIREGION_WORKERS","100"))) as pool:
        futures=[pool.submit(probe,x,float(os.getenv("MULTIREGION_TIMEOUT","3.5"))) for x in candidates]
        for f in concurrent.futures.as_completed(futures): checked.append(f.result())
    alive=[x for x in checked if x.get("ok")]; geo=geo_lookup(alive)
    source_counts={}
    for item in candidates:
        for source in item["sources"]: source_counts[source]=source_counts.get(source,0)+1
    meta={"generated_at":datetime.now(timezone.utc).isoformat(timespec="seconds"),
          "scanner":"independent-multiregion-v1","candidate_sources":["Cloudflare official IPv4/IPv6 CIDRs","CFnew preferred catalog","WeTest IPv4 page"],
          "source_errors":errors,"source_candidate_counts":source_counts,"sampled_per_family":count,"candidate_count":len(candidates),
          "reachable_count":len(alive),"failed_count":len(candidates)-len(alive),"geoip_count":len(geo),
          "region_method":"GeoIP countryCode; not actual Anycast colo proof",
          "qualification":"DISCOVERY_ONLY: candidates are not China-carrier-qualified subscriptions",
          "notes":["Only global IPs inside official Cloudflare CIDRs are accepted.",
                   "Probe requires TCP, certificate-verified TLS and HTTP 200 from /cdn-cgi/trace.",
                   "No 776771 endpoint or TXT file is queried.",
                   "Existing China Unicom/Mobile/Telecom probe rules remain mandatory before subscription use."]}
    publish(alive,geo,meta); print(json.dumps(meta,ensure_ascii=False,indent=2)); return 0

if __name__=="__main__": raise SystemExit(run())
