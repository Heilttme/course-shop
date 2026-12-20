"""Exercise application recovery while the protected services remain monitored."""
import json
import pathlib
import secrets
import subprocess
import time
import uuid
from acceptance import Client

ROOT=pathlib.Path('/opt/quiet-desk')
D=[str(ROOT/'docker'),'compose']
checks=[]

def compose(*args):subprocess.run(D+list(args),cwd=ROOT,check=True,stdout=subprocess.DEVNULL)
def firewall():subprocess.run(['bash',str(ROOT/'scripts/firewall.sh')],check=True,stdout=subprocess.DEVNULL)
def ready():
 for _ in range(45):
  try:
   Client().call('GET','/health');return
  except Exception:time.sleep(1)
 raise AssertionError('API did not recover')

def run():
 cfg=dict(l.split('=',1) for l in (ROOT/'.env').read_text().splitlines() if '=' in l)
 a=Client();admin=Client()
 a.call('POST','/auth/register',{'email':'resilience-'+secrets.token_hex(5)+'@example.test','name':'Проверка восстановления','password':secrets.token_urlsafe(20)},201)
 admin.call('POST','/auth/login',{'email':cfg['ADMIN_EMAIL'],'password':cfg['ADMIN_PASSWORD']})
 product=a.call('GET','/products')[0][0]
 def order():return a.call('POST','/orders',{'recipient':'Тест восстановления','contact':'qa@example.test','idempotency_key':str(uuid.uuid4()),'items':[{'product_id':product['id'],'quantity':1}]},201)[0]
 def completed(o):
  for _ in range(70):
   row=a.call('GET','/orders/'+o['id'])[0]
   if row['status']=='document_ready':return
   time.sleep(1)
  raise AssertionError('Document not recovered')
 try:
  compose('stop','worker')
  o=order();time.sleep(3)
  assert a.call('GET','/orders/'+o['id'])[0]['status']=='accepted'
  compose('restart','api');ready();firewall()
  assert a.call('GET','/orders/'+o['id'])[0]['total_cents']==product['price_cents']
  compose('start','worker');firewall();completed(o)
  checks.append({'test':'worker_stop_and_api_restart','order_preserved':True,'document_recovered':True})
  compose('stop','redis')
  products,h=a.call('GET','/products');assert len(products)>=6 and h.get('X-Catalog-Cache')=='MISS'
  checks.append({'test':'redis_unavailable','catalog_available_from_db':True})
  compose('start','redis')
  compose('stop','rabbit')
  o=order();time.sleep(5)
  assert a.call('GET','/orders/'+o['id'])[0]['status']=='accepted'
  assert admin.call('GET','/admin/ops')[0]['pending_events']>=1
  compose('start','rabbit');completed(o)
  checks.append({'test':'broker_outage','outbox_preserved':True,'document_recovered':True})
 finally:
  compose('start','redis','rabbit','api','worker');ready();firewall()
 (ROOT/'evidence/resilience.json').write_text(json.dumps(checks,indent=2))
 print(json.dumps(checks,indent=2))

if __name__=='__main__':run()
