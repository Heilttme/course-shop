#!/usr/bin/env python3
"""Manually fail over the shop DB; retain the original database during failback."""
import json
import os
import pathlib
import secrets
import subprocess
import sys
import time
import uuid

ROOT=pathlib.Path(os.environ.get('QUIET_DESK_ROOT','/opt/quiet-desk'));os.chdir(ROOT)
PROJECT=os.environ.get('COMPOSE_PROJECT_NAME','quiet-desk')
DEFENSE=PROJECT=='quiet-desk-defense'
if DEFENSE:
 os.execv(sys.executable,[sys.executable,str(ROOT/'scripts/tests/defense-db-failover.py')])
DOCKER=os.environ.get('QUIET_DESK_DOCKER',str(ROOT/'docker'))
FILES=['-f','compose.yml','-f','compose.ha.yml']
if DEFENSE:
 FILES+=['-f','compose.defense.yml']
APPS=['api','api2','worker'] if DEFENSE else ['api','worker']
FIREWALL=['bash','scripts/defense.sh','firewall'] if DEFENSE else ['bash','scripts/firewall.sh']
EVIDENCE='defense-' if DEFENSE else ''
sys.path.insert(0,str(ROOT/'scripts/tests'))
from acceptance import Client
D=[DOCKER,'compose',*FILES,'--profile','ha']
checks={}

def run(*args,**kw):return subprocess.run(D+list(args),check=True,**kw)
def sql(service,query,db='shop'):
 return subprocess.check_output(D+['exec','-T',service,'psql','-U','shop','-d',db,'-At','-c',query],text=True).strip()
def wait_health():
 for _ in range(60):
  try:Client().call('GET','/health');return
  except Exception:time.sleep(1)
 raise AssertionError('API did not recover')
def start_apps():
 run('up','-d','--no-deps',*APPS)
 wait_health();subprocess.run(FIREWALL,check=True)

env_file=pathlib.Path(os.environ.get('QUIET_DESK_ENV_FILE',ROOT/'.env'))
original=env_file.read_text()
settings=dict(l.split('=',1) for l in original.splitlines() if '=' in l)
try:
 if '@standby:5432/' in original:
  raise RuntimeError('Finish recovery of the previous failover before resetting the spare replica')
 assert sql('postgres','SELECT pg_is_in_recovery()')=='f'
 run('rm','-s','-f','standby')
 volume=PROJECT+'_standbydata'
 exists=subprocess.run([DOCKER,'volume','inspect',volume],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
 if exists.returncode==0:
  subprocess.run([DOCKER,'volume','rm',volume],check=True,stdout=subprocess.DEVNULL)
 run('exec','-T','postgres','sh','-c',"grep -q '172.30.92.11/32' /var/lib/postgresql/data/pg_hba.conf || echo 'host replication shop 172.30.92.11/32 scram-sha-256' >> /var/lib/postgresql/data/pg_hba.conf")
 sql('postgres','SELECT pg_reload_conf()')
 if DEFENSE:run('stop','postgres-exporter')
 run('up','-d','standby')
 for _ in range(90):
  try:
   if sql('standby','SELECT pg_is_in_recovery()')=='t':break
  except subprocess.CalledProcessError:pass
  time.sleep(1)
 else:raise AssertionError('Standby unavailable')
 run('stop',*APPS)
 target=sql('postgres','SELECT pg_current_wal_lsn()')
 for _ in range(30):
  if sql('standby',f"SELECT pg_last_wal_replay_lsn()>='{target}'::pg_lsn")=='t':break
  time.sleep(1)
 else:raise AssertionError('Standby not caught up')
 checks['streaming_replication_caught_up']=True
 cid=subprocess.check_output(D+['ps','-q','postgres'],text=True).strip()
 subprocess.run([DOCKER,'update','--restart=no',cid],check=True,stdout=subprocess.DEVNULL)
 subprocess.run([DOCKER,'kill','--signal','KILL',cid],check=True,stdout=subprocess.DEVNULL)
 started=time.monotonic()
 run('exec','-T','--user','postgres','standby','pg_ctl','-D','/var/lib/postgresql/data','promote','-w')
 assert sql('standby','SELECT pg_is_in_recovery()')=='f'
 env_file.write_text(original.replace('@postgres:5432/','@standby:5432/'))
 start_apps()
 checks['manual_recovery_seconds']=round(time.monotonic()-started,2)
 c=Client()
 c.call('POST','/auth/register',{'email':'failover-'+secrets.token_hex(5)+'@example.test','name':'Проверка реплики','password':secrets.token_urlsafe(20)},201)
 product=c.call('GET','/products')[0][0]
 order=c.call('POST','/orders',{'recipient':'После переключения','contact':'qa@example.test','idempotency_key':str(uuid.uuid4()),'items':[{'product_id':product['id'],'quantity':1}]},201)[0]
 for _ in range(60):
  if c.call('GET','/orders/'+order['id'])[0]['status']=='document_ready':break
  time.sleep(1)
 else:raise AssertionError('PDF on promoted DB not completed')
 checks['new_order_and_pdf_on_promoted_standby']=True
 checks['promoted_order_id']=order['id']
 run('stop',*APPS)
 dump=ROOT/'backups'/f'{EVIDENCE}failover-promoted.dump'
 dump.parent.mkdir(exist_ok=True)
 with dump.open('wb') as f:run('exec','-T','standby','pg_dump','-U','shop','-d','shop','-Fc',stdout=f)
 dump.chmod(0o600)
 run('start','postgres')
 for _ in range(30):
  try:sql('postgres','SELECT 1');break
  except subprocess.CalledProcessError:time.sleep(1)
 archived='shop_before_failover_'+str(int(time.time()))
 sql('postgres',f'ALTER DATABASE shop RENAME TO {archived}',db='postgres')
 sql('postgres','CREATE DATABASE shop OWNER shop',db='postgres')
 with dump.open('rb') as f:run('exec','-T','postgres','pg_restore','-U','shop','-d','shop','--exit-on-error',stdin=f)
 assert sql('postgres',f"SELECT count(*) FROM orders WHERE id='{order['id']}'")=='1'
 env_file.write_text(original)
 start_apps()
 assert c.call('GET','/orders/'+order['id'])[0]['status']=='document_ready'
 run('stop','standby')
 subprocess.run([DOCKER,'update','--restart=unless-stopped',cid],check=True,stdout=subprocess.DEVNULL)
 checks['failback_preserves_post_failover_order']=True
 checks['original_database_retained']=archived
 (ROOT/'evidence'/(EVIDENCE+'database-failover.json')).write_text(json.dumps(checks,indent=2))
 print(json.dumps(checks,indent=2))
except Exception:
 (ROOT/'evidence'/(EVIDENCE+'database-failover-incomplete.json')).write_text(json.dumps(checks,indent=2))
 raise
finally:
 if DEFENSE:run('start','postgres-exporter')
