#!/usr/bin/env python3
"""Exercise quorum queue recovery and return to a single broker afterwards."""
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
result={};joined=[];members=[]
if DEFENSE:
 from defense.db import primary_service
 database_service=primary_service(D)
else:
 database_service='postgres'

def run(*args,**kw):return subprocess.run(D+list(args),check=True,timeout=180,**kw)
def ctl(service,tool,*args):
 return subprocess.check_output(D+['exec','-T','--user','rabbitmq','-e','RABBITMQ_CTL_ERL_ARGS=+S 1:1 +A 1 +SDcpu 1 +SDio 1',service,tool]+list(args),text=True,timeout=90)
def wait_node(service):
 for _ in range(35):
  try:
   ctl(service,'rabbitmq-diagnostics','-q','check_running');return
  except subprocess.CalledProcessError:time.sleep(2)
 raise AssertionError('Broker did not start: '+service)

def completed(client,order):
 for _ in range(80):
  row=client.call('GET','/orders/'+order['id'])[0]
  if row['status']=='document_ready':return
  time.sleep(1)
 raise AssertionError('Order not processed after broker failover')

cid=subprocess.check_output(D+['ps','-q','rabbit'],text=True).strip()
try:
 initial=ctl('rabbit','rabbitmq-queues','quorum_status','shop.documents')
 if 'rabbit@rabbit2' in initial or 'rabbit@rabbit3' in initial:
  raise RuntimeError('Complete recovery of the previous HA run before resetting spare nodes')
 for service in ['rabbit2','rabbit3']:
  run('rm','-s','-f',service)
  volume=PROJECT+'_'+service+'data'
  exists=subprocess.run([DOCKER,'volume','inspect',volume],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
  if exists.returncode==0:
   subprocess.run([DOCKER,'volume','rm',volume],check=True,stdout=subprocess.DEVNULL)
 for service in ['rabbit2','rabbit3']:
  run('up','-d','--no-deps',service)
  wait_node(service)
  print(ctl(service,'rabbitmqctl','join_cluster','rabbit@rabbit'),flush=True)
  joined.append(service)
  print(ctl('rabbit','rabbitmq-queues','add_member','shop.documents','rabbit@'+service),flush=True)
  members.append(service)
 result['three_queue_members']=ctl('rabbit','rabbitmq-queues','quorum_status','shop.documents')
 client=Client()
 client.call('POST','/auth/register',{'email':'broker-ha-'+secrets.token_hex(5)+'@example.test','name':'Проверка очереди','password':secrets.token_urlsafe(20)},201)
 p=client.call('GET','/products')[0][0]
 def order():return client.call('POST','/orders',{'recipient':'Проверка брокера','contact':'qa@example.test','idempotency_key':str(uuid.uuid4()),'items':[{'product_id':p['id'],'quantity':1}]},201)[0]
 # Keep a confirmed message in the queue while its original leader is killed.
 run('stop','worker')
 before=order()
 for _ in range(30):
  pending=subprocess.check_output(D+['exec','-T',database_service,'psql','-U','shop','-d','shop','-At','-c',"SELECT published_at IS NOT NULL FROM outbox WHERE order_id='"+before['id']+"'"],text=True).strip()
  if pending=='t':break
  time.sleep(1)
 else:raise AssertionError('Message not confirmed before leader failure')
 subprocess.run([DOCKER,'update','--restart=no',cid],check=True,stdout=subprocess.DEVNULL)
 started=time.monotonic()
 subprocess.run([DOCKER,'kill','--signal','KILL',cid],check=True,stdout=subprocess.DEVNULL)
 run('up','-d','--no-deps','worker')
 subprocess.run(FIREWALL,check=True)
 completed(client,before)
 assert subprocess.check_output([DOCKER,'inspect','-f','{{.State.Running}}',cid],text=True).strip()=='false'
 after=order();completed(client,after)
 assert subprocess.check_output([DOCKER,'inspect','-f','{{.State.Running}}',cid],text=True).strip()=='false'
 result['original_node_verified_down_during_processing']=True
 result.update({'confirmed_message_survived_leader_kill':True,'new_order_processed_with_original_node_down':True,'recovery_and_two_documents_seconds':round(time.monotonic()-started,2),'orders':[before['id'],after['id']]})
finally:
 run('start','rabbit');wait_node('rabbit')
 subprocess.run([DOCKER,'update','--restart=unless-stopped',cid],check=True,stdout=subprocess.DEVNULL)
 # Remove followers while a majority is still available, then stop spare nodes.
 for service in reversed(members):
  print(ctl('rabbit','rabbitmq-queues','delete_member','shop.documents','rabbit@'+service),flush=True)
 for service in reversed(joined):
  print(ctl(service,'rabbitmqctl','stop_app'),flush=True)
  print(ctl('rabbit','rabbitmqctl','forget_cluster_node','rabbit@'+service),flush=True)
  run('stop',service)
 run('up','-d','--no-deps','worker')
 subprocess.run(FIREWALL,check=True)
 result['final_single_node_queue']=ctl('rabbit','rabbitmq-queues','quorum_status','shop.documents')
 (ROOT/'evidence'/(EVIDENCE+'broker-failover.json')).write_text(json.dumps(result,indent=2))
print(json.dumps(result,indent=2))
