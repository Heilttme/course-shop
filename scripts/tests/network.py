"""Verify namespace firewall boundaries and break a necessary connection."""
import json
import pathlib
import subprocess
import sys

ROOT=pathlib.Path('/opt/quiet-desk')
D=[str(ROOT/'docker')]
sys.path.insert(0,str(ROOT/'scripts'))
from db import primary_service
primary_ip='172.30.92.10' if primary_service([*D,'compose'])=='postgres' else '172.30.92.11'

def pid(service):return subprocess.check_output(D+['inspect','-f','{{.State.Pid}}','quiet-desk-'+service+'-1'],text=True).strip()
def tcp(service,host,port):
 script='import socket; s=socket.create_connection(("'+host+'",'+str(port)+'),timeout=1);s.close()'
 r=subprocess.run(['nsenter','-t',pid(service),'-n','--','python3','-c',script],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
 return r.returncode==0

checks=[]
rules=[]
for service in ['web','haproxy','api','api2','worker']:
 rules.append('### '+service+'\n'+subprocess.check_output(['nsenter','-t',pid(service),'-n','--','iptables','-S'],text=True))
(ROOT/'evidence/firewall-rules.txt').write_text('\n'.join(rules))
try:
 assert tcp('web','172.30.91.11',8080)
 assert tcp('haproxy','172.30.91.20',8000)
 assert tcp('haproxy','172.30.91.21',8000)
 checks.append({'case':'frontend_to_api','allowed':True})
 assert not tcp('web','172.30.92.10',5432)
 checks.append({'case':'frontend_to_database','blocked':True})
 assert not tcp('worker','172.30.93.10',6379)
 checks.append({'case':'worker_to_cache','blocked':True})
 assert tcp('api',primary_ip,5432)
 subprocess.run(['nsenter','-t',pid('api'),'-n','--','iptables','-I','OUTPUT','1','-p','tcp','-d',primary_ip,'--dport','5432','-j','REJECT'],check=True)
 assert not tcp('api',primary_ip,5432)
 probe=subprocess.run(['nsenter','-t',pid('api'),'-n','--','python3','-c',f'import socket; socket.create_connection(("{primary_ip}",5432),timeout=1)'],capture_output=True,text=True)
 assert probe.returncode!=0
 checks.append({'case':'necessary_api_to_database_rule_removed','connection_fails':True,'actual_error':probe.stderr.strip().splitlines()[-1]})
finally:
 subprocess.run(['bash',str(ROOT/'scripts/firewall.sh')],check=True)
assert tcp('api',primary_ip,5432)
checks.append({'case':'necessary_rule_restored','connection_recovers':True})
(ROOT/'evidence/network.json').write_text(json.dumps(checks,indent=2))
print(json.dumps(checks,indent=2))
