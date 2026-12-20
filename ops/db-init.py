#!/usr/bin/env python3
import pathlib
import os
import secrets
import subprocess

root=pathlib.Path(os.environ.get('QUIET_DESK_ROOT', '/opt/quiet-desk'))
p=pathlib.Path(os.environ.get('QUIET_DESK_ENV_FILE', root/'.env'))
env=dict(l.split('=',1) for l in p.read_text().splitlines() if '=' in l)
for k in ['API_DB_PASSWORD','WORKER_DB_PASSWORD','RABBITMQ_ERLANG_COOKIE']:
 env.setdefault(k,secrets.token_hex(24))
env['DATABASE_URL']=f"postgresql://shop_api:{env['API_DB_PASSWORD']}@postgres:5432/shop"
env['WORKER_DATABASE_URL']=f"postgresql://shop_worker:{env['WORKER_DB_PASSWORD']}@postgres:5432/shop"
env['AMQP_URLS']=','.join(f"amqp://shop:{env['RABBITMQ_DEFAULT_PASS']}@{host}:5672/%2F" for host in ['rabbit','rabbit2','rabbit3'])
p.write_text('\n'.join(f'{k}={v}' for k,v in env.items())+'\n')
p.chmod(0o600)
docker='docker'
if os.environ.get('COMPOSE_PROJECT_NAME')=='quiet-desk-defense':
 from defense.db import primary_service
 service=primary_service([docker,'compose'])
 existing=subprocess.check_output([docker,'compose','exec','-T',service,'psql','-U','shop','-d','postgres','-At','-c',"SELECT 1 FROM pg_database WHERE datname='shop'"],text=True).strip()
 if existing!='1':
  subprocess.run([docker,'compose','exec','-T',service,'createdb','-U','shop','shop'],check=True)
else:
 service='postgres'
 subprocess.run([docker,'compose','up','-d',service],cwd=root,check=True)
 import time
 for _ in range(40):
  r=subprocess.run([docker,'compose','exec','-T',service,'pg_isready','-h','127.0.0.1','-U','shop'],cwd=root,stdout=subprocess.DEVNULL)
  if r.returncode==0:break
  time.sleep(1)
 else:
  raise RuntimeError('PostgreSQL did not reach TCP readiness')
sql=(root/'app/schema.sql').read_text()
for role,key in [('shop_api','API_DB_PASSWORD'),('shop_worker','WORKER_DB_PASSWORD')]:
 assert all(c in '0123456789abcdef' for c in env[key])
 sql+=f"\nDO $$ BEGIN IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname='{role}') THEN CREATE ROLE {role} LOGIN; END IF; END $$;\nALTER ROLE {role} PASSWORD '{env[key]}';\nGRANT CONNECT ON DATABASE shop TO {role};\nGRANT USAGE ON SCHEMA public TO {role};\n"
if 'METRICS_DB_PASSWORD' in env:
 password=env['METRICS_DB_PASSWORD']
 assert password and all(c in '0123456789abcdef' for c in password)
 sql+=f"\nDO $$ BEGIN IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname='shop_monitor') THEN CREATE ROLE shop_monitor LOGIN; END IF; END $$;\nALTER ROLE shop_monitor PASSWORD '{password}';\nGRANT pg_monitor TO shop_monitor;\n"
sql+='''
GRANT SELECT,INSERT,UPDATE,DELETE ON ALL TABLES IN SCHEMA public TO shop_api;
GRANT USAGE,SELECT ON ALL SEQUENCES IN SCHEMA public TO shop_api;
GRANT SELECT ON orders,order_items TO shop_worker;
GRANT UPDATE(status,document_name) ON orders TO shop_worker;
GRANT INSERT ON audit TO shop_worker;
GRANT USAGE ON SEQUENCE audit_id_seq TO shop_worker;
'''
subprocess.run([docker,'compose','exec','-T',service,'psql','-v','ON_ERROR_STOP=1','-U','shop','-d','shop'],cwd=root,input=sql,text=True,check=True,stdout=subprocess.DEVNULL)
print('Schema and least-privilege roles ready')
