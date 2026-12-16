"""Public VLESS/WebSocket endpoint discovery engine.

Only explicitly configured public subscription feeds are fetched. Endpoints are
resolved, then independently checked with TLS + a real WebSocket upgrade. This
engine does not use 776771 and does not modify carrier-qualified subscriptions.
"""
from __future__ import annotations
import base64, concurrent.futures, hashlib, ipaddress, json, re, socket, ssl, time
from collections import Counter
from datetime import datetime, timezone
from http.client import HTTPSConnection
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit
from urllib.request import Request, urlopen

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/"output"/"multiregion-nodes"
UA="CF-IP-Public-Node-Discovery/1.0"
FEEDS={
 "sosorg-google":"https://google.sosorg.nyc.mn/sub?uuid=00000000-0000-4000-8000-000000000000&host=example.com",
 "sosorg-baidu":"https://baidu.sosorg.nyc.mn/sub?uuid=00000000-0000-4000-8000-000000000000&host=example.com",
}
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

def parse_vless(text,source):
 rows=[]; seen=set()
 for line in text.splitlines():
  line=line.strip()
  if not line.lower().startswith("vless://"): continue
  try:
   parsed=urlsplit(line); host=parsed.hostname; port=parsed.port or 443
   q=parse_qs(parsed.query); security=(q.get("security",[""])[0] or "").lower()
   transport=(q.get("type",[""])[0] or "").lower()
   if not host or security!="tls" or transport!="ws": continue
   sni=(q.get("sni",[""])[0] or q.get("host",[host])[0] or host).strip()
   ws_host=(q.get("host",[sni])[0] or sni).strip()
   path=unquote(q.get("path",["/"])[0] or "/")
   if not path.startswith("/"): path="/"+path
   remark=unquote(parsed.fragment or "")
   key=(host.lower(),port,sni,ws_host,path)
   if key in seen: continue
   seen.add(key)
   rows.append({"host":host,"port":port,"sni":sni,"ws_host":ws_host,"path":path,
                "remark":remark,"remark_region":remark_region(remark),"source":source})
  except (ValueError,IndexError): continue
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
 out=[]
 for node in nodes:
  for ip in resolve_endpoint(node["host"]):
   row=dict(node); row["ip"]=ip; row["version"]=ipaddress.ip_address(ip).version
   out.append(row)
 return out

def websocket_probe(row,timeout=5):
 result=dict(row); family=socket.AF_INET6 if row["version"]==6 else socket.AF_INET
 raw=None; started=time.monotonic()
 try:
  raw=socket.socket(family,socket.SOCK_STREAM); raw.settimeout(timeout)
  raw.connect((row["ip"],row["port"]))
  with ssl.create_default_context().wrap_socket(raw,server_hostname=row["sni"]) as tls:
   req=(f"GET {row['path']} HTTP/1.1\r\nHost: {row['ws_host']}\r\n"
        f"Upgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Key: {WS_KEY}\r\n"
        f"Sec-WebSocket-Version: 13\r\nUser-Agent: {UA}\r\n\r\n").encode()
   tls.sendall(req); data=b""
   while b"\r\n\r\n" not in data and len(data)<16384:
    chunk=tls.recv(2048)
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
  if raw: raw.close()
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
   req=Request("http://ip-api.com/batch?fields=status,countryCode,query",
    data=json.dumps(batch).encode(),headers={"Content-Type":"application/json","User-Agent":UA},method="POST")
   with urlopen(req,timeout=20) as r: payload=json.loads(r.read().decode())
   for x in payload if isinstance(payload,list) else []:
    if x.get("status")=="success": found[x["query"]]=str(x.get("countryCode","")).upper()
  except Exception as e: print(f"GeoIP batch failed: {type(e).__name__}: {e}")
 return found

def run():
 errors={}; nodes=[]
 for name,url in FEEDS.items():
  try:
   parsed=parse_vless(decode_feed(fetch(url)),name); nodes.extend(parsed)
   print(f"{name}: parsed {len(parsed)} TLS/WebSocket VLESS endpoints")
  except Exception as e: errors[name]=f"{type(e).__name__}: {e}"
 endpoints=expand_ips(nodes); unique={}
 for row in endpoints: unique.setdefault((row["ip"],row["port"],row["sni"],row["path"]),row)
 endpoints=list(unique.values())
 print(f"Resolved public endpoints: {len(endpoints)}")
 checked=[]
 with concurrent.futures.ThreadPoolExecutor(max_workers=80) as pool:
  futures=[pool.submit(websocket_probe,row) for row in endpoints]
  for f in concurrent.futures.as_completed(futures): checked.append(f.result())
 alive=[x for x in checked if x.get("ok")]
 failures=Counter(x.get("error","unknown") for x in checked if not x.get("ok"))
 print(f"TLS/WebSocket verified: {len(alive)}")
 print("Probe failure reasons:",json.dumps(failures,ensure_ascii=False))
 print("Probe failure examples:",json.dumps([{"ip":x["ip"],"port":x["port"],"error":x.get("error")} for x in checked if not x.get("ok")][:12],ensure_ascii=False))
 geo=geo_lookup(alive)
 # Speed-test the 120 fastest handshake candidates; failures remain visible in JSON.
 shortlist=sorted(alive,key=lambda x:x["latency_ms"])[:120]
 sped=[]
 with concurrent.futures.ThreadPoolExecutor(max_workers=20) as pool:
  futures=[pool.submit(speed_probe,row) for row in shortlist]
  for f in concurrent.futures.as_completed(futures): sped.append(f.result())
 speed_by={(x["ip"],x["port"],x["sni"],x["path"]):x for x in sped}
 for row in alive:
  tested=speed_by.get((row["ip"],row["port"],row["sni"],row["path"]))
  if tested: row.update({k:v for k,v in tested.items() if k.startswith("speed_")})
  row["geo_country"]=geo.get(row["ip"],"")
  if row["geo_country"]:
   row["region"]=GEO_TO_REGION.get(row["geo_country"],"")
   row["region_basis"]="geoip" if row["region"] else "geoip-non-target"
  else:
   row["region"]=row["remark_region"]
   row["region_basis"]="remark-only" if row["region"] else "unknown"
 OUT.mkdir(parents=True,exist_ok=True)
 counts={}
 for region in REGIONS:
  selected=[x for x in alive if x["region"]==region]
  selected.sort(key=lambda x:(x.get("speed_mbps") is None,-x.get("speed_mbps",0),x["latency_ms"]))
  selected=list({(x["ip"],x["port"]):x for x in reversed(selected)}.values())
  selected.sort(key=lambda x:(x.get("speed_mbps") is None,-x.get("speed_mbps",0),x["latency_ms"]))
  counts[region]={"total":len(selected),"geoip":sum(x["region_basis"]=="geoip" for x in selected),
                  "remark_only":sum(x["region_basis"]=="remark-only" for x in selected),
                  "speed_tested":sum("speed_mbps" in x for x in selected)}
  (OUT/f"{region.lower()}.txt").write_text(
   "".join(f"{x['ip']}:{x['port']}#latency={x['latency_ms']}ms;region_basis={x['region_basis']};speed={x.get('speed_mbps','NA')}Mbps\n" for x in selected),
   encoding="utf-8")
 (OUT/"all.json").write_text(json.dumps(alive,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
 meta={"generated_at":datetime.now(timezone.utc).isoformat(timespec="seconds"),"sources":list(FEEDS),
       "source_errors":errors,"subscription_nodes_parsed":len(nodes),"public_endpoints_resolved":len(endpoints),
       "websocket_verified":len(alive),"speed_tested":len(sped),"probe_failure_reasons":dict(failures),"probe_failure_examples":[{"ip":x["ip"],"port":x["port"],"error":x.get("error")} for x in checked if not x.get("ok")][:30],"regions":counts,
       "region_method":"GeoIP first; subscription remark fallback is explicitly marked as low-confidence",
       "qualification":"DISCOVERY_ONLY: TLS/WebSocket and optional direct speed check are not China-carrier qualification",
       "note":"These feeds are independent public candidate sources discovered in community projects; they are not proven upstreams of 776771. No 776771 endpoint is queried."}
 (OUT/"summary.json").write_text(json.dumps(meta,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
 print(json.dumps(meta,ensure_ascii=False,indent=2)); return 0

if __name__=="__main__": raise SystemExit(run())
