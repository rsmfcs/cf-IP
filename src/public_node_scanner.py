"""Public VLESS/WebSocket endpoint discovery engine.

Only explicitly configured public subscription feeds are fetched. Endpoints are
resolved, then independently checked with TLS + a real WebSocket upgrade. This
engine does not use 776771 and does not modify carrier-qualified subscriptions.
"""
from __future__ import annotations
import base64, concurrent.futures, hashlib, ipaddress, json, os, re, socket, ssl, time
from collections import Counter
from datetime import datetime, timezone
from html import unescape
from http.client import HTTPSConnection
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit
from urllib.request import Request, urlopen
from urllib.error import HTTPError

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/"output"/"multiregion-nodes"
UA="CF-IP-Public-Node-Discovery/1.0"
FEEDS={
 "kamaji-HK":"https://raw.githubusercontent.com/shabane/kamaji/master/hub/HK.txt",
 "kamaji-TW":"https://raw.githubusercontent.com/shabane/kamaji/master/hub/TW.txt",
 "kamaji-JP":"https://raw.githubusercontent.com/shabane/kamaji/master/hub/JP.txt",
 "kamaji-KR":"https://raw.githubusercontent.com/shabane/kamaji/master/hub/KR.txt",
 "kamaji-SG":"https://raw.githubusercontent.com/shabane/kamaji/master/hub/SG.txt",
 "kamaji-US":"https://raw.githubusercontent.com/shabane/kamaji/master/hub/US.txt",
 "configforge-HK":"https://raw.githubusercontent.com/ShatakVPN/ConfigForge-V2Ray/main/configs/hk/all.txt",
 "configforge-JP":"https://raw.githubusercontent.com/ShatakVPN/ConfigForge-V2Ray/main/configs/jp/all.txt",
 "configforge-KR":"https://raw.githubusercontent.com/ShatakVPN/ConfigForge-V2Ray/main/configs/kr/all.txt",
 "configforge-SG":"https://raw.githubusercontent.com/ShatakVPN/ConfigForge-V2Ray/main/configs/sg/all.txt",
 "configforge-US":"https://raw.githubusercontent.com/ShatakVPN/ConfigForge-V2Ray/main/configs/us/all.txt",
}
MAX_NODES_PER_REGION=120
REGIONS=("HK","TW","JP","KR","SG","US")
REGION_PATTERNS={
 "HK":r"\b(HK|HKG|HONG\s*KONG)\b","TW":r"\b(TW|TPE|TAIWAN)\b",
 "JP":r"\b(JP|JPN|NRT|KIX|JAPAN)\b","KR":r"\b(KR|KOR|ICN|KOREA)\b",
 "SG":r"\b(SG|SIN|SINGAPORE)\b","US":r"\b(US|USA|LAX|SJC|SEA|NYC|ORD|DFW|IAD|MIA|ATL|UNITED\s*STATES)\b"
}
GEO_TO_REGION={x:x for x in REGIONS}
WS_GUID="258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
WS_KEY=base64.b64encode(b"0123456789abcdef").decode()
WS_ACCEPT=base64.b64encode(hashlib.sha1((WS_KEY+WS_GUID).encode()).digest()).decode()
GLOBALPING_API="https://api.globalping.io/v1"
CARRIER_ASNS={"CT":4134,"CU":4837,"CM":9808}

def fetch(url,timeout=20):
 req=Request(url,headers={"User-Agent":UA})
 with urlopen(req,timeout=timeout) as r: return r.read()

def decode_feed(raw):
 text=raw.decode("utf-8","replace").strip()
 if "://" in text: return text
 compact="".join(text.split())
 try:
  decoded=base64.b64decode(compact+"="*((-len(compact))%4)).decode("utf-8","replace")
  return decoded if "://" in decoded else text
 except Exception: return text

def remark_region(remark):
 value=unquote(remark or "").upper()
 for region,pattern in REGION_PATTERNS.items():
  if re.search(pattern,value): return region
 for region,terms in {"HK":("香港",),"TW":("台湾","台灣"),"JP":("日本",),"KR":("韩国","韓國"),"SG":("新加坡",),"US":("美国","美國")}.items():
  if any(term in value for term in terms): return region
 return ""

def _node_row(host,port,security,transport,sni,ws_host,path,remark,source):
 if not host or not 1<=int(port)<=65535 or transport.lower()!="ws": return None
 security=(security or "").lower()
 if security not in ("tls","none",""): return None
 sni=(sni or ws_host or host).strip()
 ws_host=(ws_host or sni or host).strip()
 path=unquote(path or "/")
 if not path.startswith("/"): path="/"+path
 source_region=source.rsplit("-",1)[-1].upper() if source.rsplit("-",1)[-1].upper() in REGIONS else ""
 return {"host":str(host),"port":int(port),"sni":sni,"ws_host":ws_host,"path":path,
         "tls":security=="tls","remark":unquote(remark or ""),
         "remark_region":remark_region(remark),"source_region":source_region,"source":source}

def _decode_share_json(value):
 value=value.strip()
 if not value: return None
 candidates=[value]
 try:
  compact="".join(value.split())
  candidates.append(base64.urlsafe_b64decode(compact+"="*((-len(compact))%4)).decode("utf-8","replace"))
 except Exception: pass
 for candidate in candidates:
  try:
   obj=json.loads(candidate)
   if isinstance(obj,dict) and (obj.get("add") or obj.get("server")) and obj.get("port"):
    return obj
  except (ValueError,TypeError): pass
 return None

def parse_vless(text,source):
 """Parse VLESS and VMess-style WS endpoints from mixed public subscription feeds."""
 text=text.replace(chr(92)+"r"+chr(92)+"n","\n").replace(chr(92)+"n","\n")
 rows=[]; seen=set()
 for line in text.splitlines():
  line=unescape(line.strip())
  if not line: continue
  row=None
  try:
   if line.lower().startswith("vless://"):
    parsed=urlsplit(line); host=parsed.hostname; port=parsed.port or 443
    q=parse_qs(parsed.query)
    security=q.get("security",[""])[0]
    transport=q.get("type",[""])[0]
    sni=q.get("sni",[""])[0] or q.get("host",[host])[0]
    ws_host=q.get("host",[sni or host])[0]
    row=_node_row(host,port,security,transport,sni,ws_host,q.get("path",["/"])[0],
                  parsed.fragment or "",source)
   elif line.lower().startswith(("vmess://","ss://")):
    payload=line.split("://",1)[1].split("#",1)[0]
    obj=_decode_share_json(payload)
    if obj:
     host=obj.get("add") or obj.get("server")
     port=int(obj.get("port") or 443)
     security=obj.get("tls") or obj.get("security") or ""
     transport=obj.get("net") or obj.get("type") or ""
     sni=obj.get("sni") or obj.get("servername") or obj.get("host") or host
     ws_host=obj.get("host") or sni or host
     path=obj.get("path") or "/"
     remark=obj.get("ps") or unquote(line.split("#",1)[1]) if "#" in line else obj.get("ps","")
     row=_node_row(host,port,security,transport,sni,ws_host,path,remark,source)
  except (ValueError,IndexError,TypeError): continue
  if not row: continue
  key=(row["host"].lower(),row["port"],row["sni"],row["ws_host"],row["path"],row["tls"])
  if key in seen: continue
  seen.add(key); rows.append(row)
 return rows

def resolve_endpoint(host):
 try:
  address=ipaddress.ip_address(host)
  return [address.compressed] if address.is_global else []
 except ValueError: pass
 found=set()
 try:
  for item in socket.getaddrinfo(host,None,type=socket.SOCK_STREAM):
   ip=ipaddress.ip_address(item[4][0])
   if ip.is_global: found.add(ip.compressed)
 except OSError: pass
 return sorted(found)

def expand_ips(nodes):
 def expand_one(node):
  expanded=[]
  for ip in resolve_endpoint(node["host"]):
   row=dict(node); row["ip"]=ip; row["version"]=ipaddress.ip_address(ip).version
   expanded.append(row)
  return expanded
 out=[]
 with concurrent.futures.ThreadPoolExecutor(max_workers=40) as pool:
  for expanded in pool.map(expand_one,nodes): out.extend(expanded)
 return out

def websocket_probe(row,timeout=5):
 result=dict(row); family=socket.AF_INET6 if row["version"]==6 else socket.AF_INET
 raw=None; conn=None; started=time.monotonic()
 try:
  raw=socket.socket(family,socket.SOCK_STREAM); raw.settimeout(timeout)
  raw.connect((row["ip"],row["port"]))
  conn=ssl.create_default_context().wrap_socket(raw,server_hostname=row["sni"]) if row.get("tls",True) else raw
  conn.settimeout(timeout)
  req=(f"GET {row['path']} HTTP/1.1\r\nHost: {row['ws_host']}\r\n"
       f"Upgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Key: {WS_KEY}\r\n"
       f"Sec-WebSocket-Version: 13\r\nUser-Agent: {UA}\r\n\r\n").encode()
  conn.sendall(req); data=b""
  while b"\r\n\r\n" not in data and len(data)<16384:
   chunk=conn.recv(2048)
   if not chunk: break
   data+=chunk
  header=data.split(b"\r\n\r\n",1)[0].decode("latin1","replace")
  lines=header.splitlines(); status=lines[0] if lines else ""
  headers={}
  for line in lines[1:]:
   if ":" in line:
    k,v=line.split(":",1); headers[k.strip().lower()]=v.strip()
  if " 101 " not in f" {status} " or headers.get("sec-websocket-accept")!=WS_ACCEPT:
   raise RuntimeError(f"WebSocket upgrade rejected: {status}")
  result.update(ok=True,latency_ms=round((time.monotonic()-started)*1000,2))
 except Exception as e:
  result.update(ok=False,error=f"{type(e).__name__}: {e}")
 finally:
  if conn:
   try: conn.close()
   except OSError: pass
  elif raw:
   try: raw.close()
   except OSError: pass
 return result

class _PinnedHTTPS(HTTPSConnection):
 def __init__(self,host,ip,port,timeout):
  super().__init__(host=host,port=port,timeout=timeout,context=ssl.create_default_context())
  self.target_ip=ip
 def connect(self):
  family=socket.AF_INET6 if ipaddress.ip_address(self.target_ip).version==6 else socket.AF_INET
  sock=socket.socket(family,socket.SOCK_STREAM); sock.settimeout(self.timeout)
  sock.connect((self.target_ip,self.port))
  self.sock=self._context.wrap_socket(sock,server_hostname=self.host)

def speed_probe(row,timeout=8):
 start=time.monotonic()
 try:
  conn=_PinnedHTTPS("speed.cloudflare.com",row["ip"],443,timeout)
  conn.request("GET","/__down?bytes=524288",headers={"User-Agent":UA})
  response=conn.getresponse()
  if response.status!=200: raise RuntimeError(f"speed endpoint HTTP {response.status}")
  data=response.read(524288)
  conn.close()
  if not data: raise RuntimeError("empty speed-test body")
  elapsed=max(time.monotonic()-start,0.001)
  return {**row,"speed_mbps":round(len(data)*8/elapsed/1_000_000,2)}
 except Exception as e: return {**row,"speed_error":f"{type(e).__name__}: {e}"}

def geo_lookup(rows):
 ips=list(dict.fromkeys(x["ip"] for x in rows)); found={}
 for offset in range(0,len(ips),100):
  if offset: time.sleep(4.1)
  batch=ips[offset:offset+100]
  try:
   req=Request("http://ip-api.com/batch?fields=status,countryCode,query,as",
    data=json.dumps(batch).encode(),headers={"Content-Type":"application/json","User-Agent":UA},method="POST")
   with urlopen(req,timeout=20) as r: payload=json.loads(r.read().decode())
   for x in payload if isinstance(payload,list) else []:
    if x.get("status")=="success": found[x["query"]]={"country":str(x.get("countryCode","")).upper(),"asn":str(x.get("as",""))}
  except Exception as e: print(f"GeoIP batch failed: {type(e).__name__}: {e}")
 return found


def globalping_request(url,token,method="GET",body=None,timeout=18):
 headers={"User-Agent":UA}
 if token: headers["Authorization"]=f"Bearer {token}"
 data=None
 if body is not None:
  headers["Content-Type"]="application/json"; data=json.dumps(body).encode()
 req=Request(url,data=data,headers=headers,method=method)
 for attempt in range(2):
  try:
   with urlopen(req,timeout=timeout) as r: return json.loads(r.read().decode())
  except HTTPError as e:
   if e.code!=429 or attempt: raise
   try: wait=min(30,max(3,int(e.headers.get("Retry-After","5"))))
   except (TypeError,ValueError): wait=5
   print(f"Globalping rate-limited; retrying after {wait}s")
   time.sleep(wait)
 raise RuntimeError("Globalping request failed after retry")

def globalping_wait(measurement_id,token,timeout_seconds=30):
 deadline=time.monotonic()+timeout_seconds
 while time.monotonic()<deadline:
  time.sleep(1.2)
  try: result=globalping_request(f"{GLOBALPING_API}/measurements/{measurement_id}",token,timeout=12)
  except Exception: continue
  if result.get("status") and result.get("status")!="in-progress": return result
 return None

def select_globalping_candidates(rows,limit=36):
 groups={region:[] for region in REGIONS}
 for row in rows:
  region=row.get("remark_region") or row.get("source_region","")
  if region in groups: groups[region].append(row)
 for values in groups.values(): values.sort(key=lambda x:(x["ip"],x["port"]))
 selected=[]; index=0
 while len(selected)<limit:
  added=False
  for region in REGIONS:
   if index<len(groups[region]):
    selected.append(groups[region][index]); added=True
    if len(selected)>=limit: break
  if not added: break
  index+=1
 if len(selected)<limit:
  seen={(x["ip"],x["port"],x["sni"],x["path"]) for x in selected}
  for row in rows:
   key=(row["ip"],row["port"],row["sni"],row["path"])
   if key not in seen:
    selected.append(row); seen.add(key)
    if len(selected)>=limit: break
 return selected

def globalping_ws_probe(row,token):
 if row.get("tls",True) and row["sni"].lower()!=row["ws_host"].lower():
  return {"ip":row["ip"],"port":row["port"],"ok":False,"error":"SNI and WebSocket Host differ; remote probe skipped"}
 locations=[{"country":"CN","asn":asn,"tags":["eyeball-network"],"limit":1} for asn in CARRIER_ASNS.values()]
 body={"type":"http","target":row["ip"],"locations":locations,
       "measurementOptions":{"protocol":"HTTPS" if row.get("tls",True) else "HTTP","port":row["port"],
        "request":{"host":row["ws_host"],"path":row["path"],"method":"GET",
         "headers":{"Upgrade":"websocket","Connection":"Upgrade",
                    "Sec-WebSocket-Key":WS_KEY,"Sec-WebSocket-Version":"13"}}}}
 try:
  created=globalping_request(f"{GLOBALPING_API}/measurements",token,"POST",body,20)
  mid=created.get("id")
  if not mid: raise RuntimeError("Globalping returned no measurement id")
  result=globalping_wait(str(mid),token,timeout_seconds=12)
  if not result: raise TimeoutError("Globalping measurement timed out")
  carriers=[]; details=[]
  for item in result.get("results",[]):
   probe=item.get("probe") or {}; response=item.get("result") or {}
   status=response.get("statusCode")
   try: status=int(status)
   except (TypeError,ValueError): status=0
   asn=int(probe.get("asn") or 0)
   carrier=next((name for name,value in CARRIER_ASNS.items() if value==asn),"")
   details.append({"carrier":carrier,"status":status,"asn":asn})
   if status==101 and carrier: carriers.append(carrier)
  return {"ip":row["ip"],"port":row["port"],"ok":bool(carriers),
          "china_carriers":sorted(set(carriers)),"details":details,"measurement_id":str(mid)}
 except Exception as e:
  return {"ip":row["ip"],"port":row["port"],"ok":False,"error":f"{type(e).__name__}: {e}"}

def calculate_globalping_candidate_budget(remaining,authenticated):
 if remaining is None: return 0
 reserve_for_main=216  # Keep the existing main scanner's six-probe budget intact.
 cap=12 if authenticated else 6
 return min(cap,max(0,(max(0,int(remaining))-reserve_for_main)//3))

def globalping_verify(rows):
 token=os.getenv("GLOBALPING_TOKEN","").strip()
 if not rows:
  return {},{"enabled":True,"auth_mode":"token" if token else "anonymous","tested":0,"verified":0,"reason":"no candidates"}
 try:
  limits=globalping_request(f"{GLOBALPING_API}/limits",token,timeout=15)
  remaining=int(limits.get("rateLimit",{}).get("measurements",{}).get("create",{}).get("remaining"))
 except Exception as e:
  return {},{"enabled":False,"reason":f"could not read Globalping quota: {type(e).__name__}: {e}","tested":0,"verified":0}
 limit=calculate_globalping_candidate_budget(remaining,bool(token))
 if limit<=0:
  return {},{"enabled":False,"reason":"reserved quota protects the existing China carrier scanner","rate_limit_remaining":remaining,"tested":0,"verified":0}
 selected=select_globalping_candidates(rows,limit=limit)
 results=[]
 for row in selected:
  results.append(globalping_ws_probe(row,token))
  time.sleep(1.25)
 verified={(x["ip"],x["port"]):x for x in results if x.get("ok")}
 meta={"enabled":True,"auth_mode":"token" if token else "anonymous","candidate_limit":limit,"tests_per_candidate":3,"rate_limit_remaining":remaining,"reserved_for_main_scan":216,"tested":len(results),"verified":len(verified),
       "carrier_success_counts":{carrier:sum(carrier in x.get("china_carriers",[]) for x in results) for carrier in CARRIER_ASNS},
       "failures":dict(Counter(x.get("error","HTTP upgrade rejected or no China probe succeeded") for x in results if not x.get("ok")))}
 return verified,meta


def format_endpoint(ip,port):
    address=ipaddress.ip_address(str(ip))
    return f"[{address.compressed}]:{int(port)}" if address.version==6 else f"{address.compressed}:{int(port)}"

def classify_region(geo_country,geo_asn,remark,source):
 # Cloudflare anycast GeoIP is often pinned to one country; use the regional
 # node feed/remark hint for AS13335 instead of treating that GeoIP as physical.
 if "AS13335" in str(geo_asn).upper():
  region=remark or source
  if region in REGIONS: return region,"cloudflare-anycast-hint"
 if geo_country in GEO_TO_REGION: return geo_country,"geoip"
 if remark in REGIONS: return remark,"remark-conflict" if geo_country else "remark-only"
 if source in REGIONS: return source,"source-conflict" if geo_country else "source-hint"
 return "", "geoip-non-target" if geo_country else "unknown"

def run():
 errors={}; nodes=[]
 for name,url in FEEDS.items():
  try:
   parsed=parse_vless(decode_feed(fetch(url)),name)[:MAX_NODES_PER_REGION]; nodes.extend(parsed)
   print(f"{name}: parsed {len(parsed)} TLS/WebSocket VLESS endpoints (cap {MAX_NODES_PER_REGION})")
  except Exception as e: errors[name]=f"{type(e).__name__}: {e}"
 endpoints=expand_ips(nodes); unique={}
 for row in endpoints: unique.setdefault((row["ip"],row["port"],row["sni"],row["path"]),row)
 endpoints=list(unique.values())
 print(f"Resolved public endpoints: {len(endpoints)}")
 checked=[]
 with concurrent.futures.ThreadPoolExecutor(max_workers=80) as pool:
  futures=[pool.submit(websocket_probe,row) for row in endpoints]
  for f in concurrent.futures.as_completed(futures): checked.append(f.result())
 local_alive=[x for x in checked if x.get("ok")]
 if os.getenv("PUBLIC_NODE_GLOBALPING","0")=="1":
  globalping_verified,globalping_meta=globalping_verify(endpoints)
 else:
  globalping_verified={}
  globalping_meta={"enabled":False,"reason":"quota reserved for regional Cloudflare candidate probes","tested":0,"verified":0}
 alive=list(local_alive)
 for row in endpoints:
  remote=globalping_verified.get((row["ip"],row["port"]))
  if remote:
   row["china_carriers"]=remote.get("china_carriers",[])
   row["china_globalping_verified"]=True
   if not any(x["ip"]==row["ip"] and x["port"]==row["port"] for x in alive):
    row["latency_ms"]=None
    alive.append(row)
 failures=Counter(x.get("error","unknown") for x in checked if not x.get("ok"))
 print(f"TLS/WebSocket verified: {len(alive)}")
 print("Probe failure reasons:",json.dumps(failures,ensure_ascii=False))
 print("Probe failure examples:",json.dumps([{"ip":x["ip"],"port":x["port"],"sni":x.get("sni"),"ws_host":x.get("ws_host"),"path":x.get("path"),"source_region":x.get("source_region"),"error":x.get("error")} for x in checked if not x.get("ok")][:12],ensure_ascii=False))
 geo=geo_lookup(alive)
 # Only runner-local verified sockets are speed-tested; remote-only checks have no local RTT.
 shortlist=sorted((x for x in local_alive if x.get("tls",True) and x["port"]==443),key=lambda x:x["latency_ms"])[:120]
 sped=[]
 with concurrent.futures.ThreadPoolExecutor(max_workers=20) as pool:
  futures=[pool.submit(speed_probe,row) for row in shortlist]
  for f in concurrent.futures.as_completed(futures): sped.append(f.result())
 speed_by={(x["ip"],x["port"],x["sni"],x["path"]):x for x in sped}
 for row in alive:
  tested=speed_by.get((row["ip"],row["port"],row["sni"],row["path"]))
  if tested: row.update({k:v for k,v in tested.items() if k.startswith("speed_")})
  geo_record=geo.get(row["ip"],{})
  row["geo_country"]=geo_record.get("country","")
  row["geo_asn"]=geo_record.get("asn","")
  row["region"],row["region_basis"]=classify_region(row["geo_country"],row["geo_asn"],row["remark_region"],row.get("source_region",""))
 OUT.mkdir(parents=True,exist_ok=True)
 counts={}
 for region in REGIONS:
  selected=[x for x in alive if x["region"]==region]
  selected.sort(key=lambda x:(x.get("speed_mbps") is None,-x.get("speed_mbps",0),x["latency_ms"]))
  selected=list({(x["ip"],x["port"]):x for x in reversed(selected)}.values())
  selected.sort(key=lambda x:(x.get("speed_mbps") is None,-x.get("speed_mbps",0),x["latency_ms"]))
  counts[region]={"total":len(selected),"geoip":sum(x["region_basis"]=="geoip" for x in selected),
                  "remark_only":sum(x["region_basis"] in ("remark-only","remark-conflict") for x in selected),
                  "source_hint":sum(x["region_basis"] in ("source-hint","source-conflict") for x in selected),
                  "cloudflare_anycast_hint":sum(x["region_basis"]=="cloudflare-anycast-hint" for x in selected),
                  "speed_tested":sum("speed_mbps" in x for x in selected)}
  (OUT/f"{region.lower()}.txt").write_text(
   "".join(f"{format_endpoint(x['ip'],x['port'])}#latency={x['latency_ms']}ms;region_basis={x['region_basis']};speed={x.get('speed_mbps','NA')}Mbps\n" for x in selected),
   encoding="utf-8")
 (OUT/"all.json").write_text(json.dumps(alive,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
 meta={"generated_at":datetime.now(timezone.utc).isoformat(timespec="seconds"),"sources":list(FEEDS),
       "source_errors":errors,"subscription_nodes_parsed":len(nodes),"public_endpoints_resolved":len(endpoints),
       "websocket_verified":len(alive),"local_websocket_verified":len(local_alive),"globalping":globalping_meta,"speed_tested":len(sped),"probe_failure_reasons":dict(failures),"probe_failure_examples":[{"ip":x["ip"],"port":x["port"],"error":x.get("error")} for x in checked if not x.get("ok")][:30],"regions":counts,
       "region_method":"GeoIP for ordinary networks; for Cloudflare AS13335 Anycast, use node remark/source region hint because GeoIP country is not the edge location; hints are explicitly marked",
       "qualification":"DISCOVERY_ONLY: TLS/WebSocket and optional direct speed check are not China-carrier qualification",
       "note":"These feeds are independent public candidate sources discovered in community projects; they are not proven upstreams of 776771. No 776771 endpoint is queried."}
 (OUT/"summary.json").write_text(json.dumps(meta,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
 print(json.dumps(meta,ensure_ascii=False,indent=2)); return 0

if __name__=="__main__": raise SystemExit(run())
