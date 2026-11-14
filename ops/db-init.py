#!/usr/bin/env python3
import pathlib
import secrets
import subprocess

root=pathlib.Path('/opt/quiet-desk')
p=root/'.env'
env=dict(l.split('=',1) for l in p.read_text().splitlines() if '=' in l)
for k in ['API_DB_PASSWORD','WORKER_DB_PASSWORD','RABBITMQ_ERLANG_COOKIE']:
 env.setdefault(k,secrets.token_hex(24))
env['DATABASE_URL']=f"postgresql://shop_api:{env['API_DB_PASSWORD']}@postgres:5432/shop"
env['WORKER_DATABASE_URL']=f"postgresql://shop_worker:{env['WORKER_DB_PASSWORD']}@postgres:5432/shop"
env['AMQP_URLS']=','.join(f"amqp://shop:{env['RABBITMQ_DEFAULT_PASS']}@{host}:5672/%2F" for host in ['rabbit','rabbit2','rabbit3'])
p.write_text('\n'.join(f'{k}={v}' for k,v in env.items())+'\n')
p.chmod(0o600)
docker=str(root/'docker')
subprocess.run([docker,'compose','up','-d','postgres'],cwd=root,check=True)
import time
for _ in range(40):
 r=subprocess.run([docker,'compose','exec','-T','postgres','pg_isready','-U','shop'],cwd=root,stdout=subprocess.DEVNULL)
 if r.returncode==0:break
 time.sleep(1)
sql=(root/'app/schema.sql').read_text()
for role,key in [('shop_api','API_DB_PASSWORD'),('shop_worker','WORKER_DB_PASSWORD')]:
 assert all(c in '0123456789abcdef' for c in env[key])
 sql+=f"\nDO $$ BEGIN IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname='{role}') THEN CREATE ROLE {role} LOGIN; END IF; END $$;\nALTER ROLE {role} PASSWORD '{env[key]}';\nGRANT CONNECT ON DATABASE shop TO {role};\nGRANT USAGE ON SCHEMA public TO {role};\n"
sql+='''
GRANT SELECT,INSERT,UPDATE,DELETE ON ALL TABLES IN SCHEMA public TO shop_api;
GRANT USAGE,SELECT ON ALL SEQUENCES IN SCHEMA public TO shop_api;
GRANT SELECT ON orders,order_items TO shop_worker;
GRANT UPDATE(status,document_name) ON orders TO shop_worker;
GRANT INSERT ON audit TO shop_worker;
GRANT USAGE ON SEQUENCE audit_id_seq TO shop_worker;
'''
subprocess.run([docker,'compose','exec','-T','postgres','psql','-v','ON_ERROR_STOP=1','-U','shop','-d','shop'],cwd=root,input=sql,text=True,check=True,stdout=subprocess.DEVNULL)
print('Schema and least-privilege roles ready')
