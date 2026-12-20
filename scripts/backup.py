#!/usr/bin/env python3
"""Create a restricted backup and verify restoration without touching the live DB."""
import datetime
import hashlib
import json
import os
import pathlib
import subprocess

ROOT=pathlib.Path(os.environ.get('QUIET_DESK_ROOT','/opt/quiet-desk'))
DOCKER=os.environ.get('QUIET_DESK_DOCKER',str(ROOT/'docker'))
PROJECT=os.environ.get('COMPOSE_PROJECT_NAME','quiet-desk')
BACKUP_CGROUP=[] if PROJECT=='quiet-desk-defense' else ['--cgroup-parent','course.slice']
EVIDENCE='defense-' if PROJECT=='quiet-desk-defense' else ''
os.chdir(ROOT)
os.umask(0o077)
if PROJECT=='quiet-desk-defense':
 from defense.db import primary_service
 service=primary_service([DOCKER,'compose'])
else:
 service='postgres'
D=[DOCKER,'compose','exec','-T',service]

def sql(query,db='shop'):
 return subprocess.check_output(D+['psql','-U','shop','-d',db,'-At','-c',query],text=True).strip()

def run(verify=True):
 stamp=datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ')
 target=ROOT/'backups'/(EVIDENCE+stamp);target.mkdir(parents=True)
 with (target/'database.dump').open('wb') as f:
  subprocess.run(D+['pg_dump','-U','shop','-d','shop','-Fc'],stdout=f,check=True)
 with (target/'documents.tar.gz').open('wb') as f:
  subprocess.run([DOCKER,'run','--rm','--network','none','--memory','40m',*BACKUP_CGROUP,'-v',f'{PROJECT}_documents:/documents:ro','--entrypoint','tar','nginx:1.28-alpine','-czf','-','-C','/documents','.'],stdout=f,check=True)
 result={'created_at':stamp,'files':{p.name:{'bytes':p.stat().st_size,'sha256':hashlib.sha256(p.read_bytes()).hexdigest()} for p in target.iterdir()},'restore_verified':False}
 if verify:
  db='shop_restore_verify'
  subprocess.run(D+['dropdb','-U','shop','--if-exists',db],check=True,stdout=subprocess.DEVNULL)
  subprocess.run(D+['createdb','-U','shop',db],check=True)
  try:
   with (target/'database.dump').open('rb') as f:
    subprocess.run(D+['pg_restore','-U','shop','-d',db,'--exit-on-error'],stdin=f,check=True)
   tables=['users','sessions','products','orders','order_items','outbox','audit']
   result['restored_counts']={table:int(sql(f'SELECT count(*) FROM {table}',db)) for table in tables}
   live_order=sql('SELECT id FROM orders ORDER BY created_at DESC LIMIT 1')
   if live_order:
    assert sql("SELECT count(*) FROM orders WHERE id='"+live_order+"'",db)=='1'
    result['latest_order_restored']=True
   result['restore_verified']=True
  finally:
   subprocess.run(D+['dropdb','-U','shop',db],check=True)
 (target/'manifest.json').write_text(json.dumps(result,indent=2))
 (ROOT/'evidence'/(EVIDENCE+'backup-restore.json')).write_text(json.dumps(result,indent=2))
 print(json.dumps({'backup_directory':str(target),'restore_verified':result['restore_verified'],'bytes':sum(v['bytes'] for v in result['files'].values())}))
 return target

if __name__=='__main__':run()
