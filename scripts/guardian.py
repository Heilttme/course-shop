#!/usr/bin/env python3
import json
import os
import pathlib
import subprocess
import time
import urllib.request

ROOT=pathlib.Path('/opt/quiet-desk')
units=['candy-replay-archive','nginx','openvpn-server@server','openvpn-relay85','openvpn-relay94']
baseline=json.loads((ROOT/'evidence/baseline.json').read_text())
env=dict(line.split('=',1) for line in pathlib.Path('/etc/candy-replay-archive/archive.env').read_text().splitlines() if '=' in line)
url='http://127.0.0.1:17861/v1/universes/10774165539/status'
source=pathlib.Path('/opt/candy-replay-archive/archive_server.py')
if source.exists():
 import re
 match=re.search(r'^UNIVERSE\s*=\s*["\x27]([^"\x27]+)',source.read_text(),re.M)
 if match:
  url='http://127.0.0.1:17861/v1/universes/'+match.group(1)+'/status'
failures=0
unit_failures={u:0 for u in units}
last_pids=None
while True:
 try:
  mem={l.split(':')[0]:int(l.split()[1]) for l in pathlib.Path('/proc/meminfo').read_text().splitlines() if ':' in l and len(l.split())>=2 and l.split()[1].isdigit()}
  reasons=[]
  if mem['MemAvailable']<700*1024: reasons.append('available_memory_below_700MiB')
  free=os.statvfs('/')
  if free.f_bavail*free.f_frsize<5*1024**3: reasons.append('disk_below_5GiB')
  states={}
  for unit in units:
   state=subprocess.check_output(['systemctl','show',unit,'-p','MainPID','-p','NRestarts','-p','ActiveState','-p','ActiveEnterTimestampMonotonic'],text=True)
   states[unit]=state
   strict=not (ROOT/'.deployment-complete').exists()
   unit_failures[unit]=0 if 'ActiveState=active' in state else unit_failures[unit]+1
   if strict and state!=baseline[unit]:reasons.append('protected_service_changed:'+unit)
   if not strict and unit_failures[unit]>=3:reasons.append('protected_service_inactive:'+unit)
  start=time.monotonic()
  req=urllib.request.Request(url,headers={'Authorization':'Bearer '+env['CANDY_ARCHIVE_WRITE_TOKEN']})
  try:
   with urllib.request.urlopen(req,timeout=2) as r:
    ok=r.status==200
  except Exception:
   ok=False
  duration=time.monotonic()-start
  failures=0 if ok and duration<1 else failures+1
  if failures>=3:reasons.append('roblox_health_failed_or_slow')
  record={'time':time.time(),'available_mib':mem['MemAvailable']//1024,'roblox_ok':ok,'roblox_seconds':round(duration,4),'protected_units_unchanged':all(states[u]==baseline[u] for u in units),'protected_units_active':all('ActiveState=active' in states[u] for u in units),'reasons':reasons}
  logfile=ROOT/'evidence/resource-watch.jsonl'
  if logfile.exists() and logfile.stat().st_size>5*1024*1024:
   logfile.replace(ROOT/'evidence/resource-watch.previous.jsonl')
  with logfile.open('a') as f:f.write(json.dumps(record)+'\n')
  if reasons:
   (ROOT/'evidence/GUARD_TRIPPED.json').write_text(json.dumps(record,indent=2))
   subprocess.run(['systemctl','stop','course-docker'],check=False)
   break
  docker=str(ROOT/'docker')
  probe=subprocess.run([docker,'inspect','-f','{{.Name}} {{.State.Pid}}','quiet-desk-api-1','quiet-desk-api2-1','quiet-desk-worker-1','quiet-desk-web-1','quiet-desk-haproxy-1'],capture_output=True,text=True,timeout=8)
  if probe.returncode==0 and probe.stdout!=last_pids:
   subprocess.run(['bash',str(ROOT/'scripts/firewall.sh')],check=True,stdout=subprocess.DEVNULL,timeout=15)
   last_pids=probe.stdout
 except Exception as exc:
  print(type(exc).__name__,flush=True)
 time.sleep(10)
