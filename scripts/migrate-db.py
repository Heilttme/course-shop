#!/usr/bin/env python3
"""Migrate the VPS database to Patroni, keeping the previous volume intact."""
from datetime import datetime, timezone
from pathlib import Path
import os
import re
import secrets
import subprocess
import time

ROOT = Path('/opt/quiet-desk')
COMPOSE = ['docker', 'compose']


def run(*args, **kwargs):
    return subprocess.run(COMPOSE + list(args), cwd=ROOT, check=True, **kwargs)


def output(*args):
    return subprocess.check_output(COMPOSE + list(args), cwd=ROOT, text=True).strip()


def wait_sql(service, timeout=180):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            result = subprocess.run(COMPOSE + ['exec','-T',service,'psql','-U','shop','-d','postgres','-At','-c','SELECT 1'],
                                    cwd=ROOT, capture_output=True, timeout=8)
            if result.returncode == 0 and result.stdout.strip() == b'1':
                return
        except subprocess.TimeoutExpired:
            pass
        time.sleep(2)
    raise RuntimeError(f'{service} did not become ready')


def ensure_credentials():
    path = ROOT / '.env'
    current = dict(line.split('=',1) for line in path.read_text().splitlines() if '=' in line)
    for key in ('API_DB_PASSWORD','WORKER_DB_PASSWORD','METRICS_DB_PASSWORD','PG_REPLICATION_PASSWORD'):
        current.setdefault(key, secrets.token_hex(24))
    path.write_text(''.join(f'{key}={value}\n' for key,value in current.items()))
    path.chmod(0o600)


def migrate():
    os.umask(0o077)
    os.chdir(ROOT)
    ensure_credentials()
    old = output('ps','-a','-q','postgres')
    if not old:
        raise RuntimeError('Existing PostgreSQL container missing')
    image = subprocess.check_output(['docker','inspect','-f','{{.Config.Image}}',old],text=True).strip()
    if image == 'quiet-desk-patroni:local':
        print('Patroni container already exists; inspect cluster before resuming')
        return
    if not image.startswith('postgres:16'):
        raise RuntimeError('Unexpected source database version')
    if subprocess.run(['docker','volume','inspect','quiet-desk_pgdata_patroni'],capture_output=True).returncode == 0:
        raise RuntimeError('Migration target already exists; preserve it and inspect before continuing')
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    backup = ROOT / 'backups' / f'before-patroni-{stamp}'
    backup.mkdir(mode=0o700,parents=True)
    run('stop','api','worker')
    wait_sql('postgres')
    assert output('exec','-T','postgres','psql','-U','shop','-d','postgres','-At','-c','SELECT pg_is_in_recovery()') == 'f'
    for filename,command in [('shop.dump',['pg_dump','-U','shop','-d','shop','-Fc']),('roles.sql',['pg_dumpall','-U','shop','--globals-only'])]:
        with (backup / filename).open('wb') as f:
            run('exec','-T','postgres',*command,stdout=f)
    count=output('exec','-T','postgres','psql','-U','shop','-d','shop','-At','-c','SELECT count(*) FROM orders')
    print(f'Backup saved in {backup}; {count} orders',flush=True)
    run('stop','postgres')
    run('up','-d','--wait','etcd')
    # Initialize the coordination store with the original member first.
    run('up','-d','--no-deps','postgres')
    wait_sql('postgres')
    roles=(backup/'roles.sql').read_text()
    roles=re.sub(r'^CREATE ROLE (?:shop|shop_repl);\s*$', '', roles, flags=re.MULTILINE)
    run('exec','-T','postgres','psql','-X','-v','ON_ERROR_STOP=1','-U','shop','-d','postgres','-q',input=roles,text=True,stdout=subprocess.DEVNULL)
    settings=dict(line.split('=',1) for line in (ROOT/'.env').read_text().splitlines() if '=' in line)
    password=settings['PG_REPLICATION_PASSWORD']
    assert re.fullmatch(r'[0-9a-f]+',password)
    run('exec','-T','postgres','psql','-X','-v','ON_ERROR_STOP=1','-U','shop','-d','postgres','-q',input=f"ALTER ROLE shop_repl PASSWORD '{password}';\n",text=True,stdout=subprocess.DEVNULL)
    if output('exec','-T','postgres','psql','-U','shop','-d','postgres','-At','-c',"SELECT 1 FROM pg_database WHERE datname='shop'")!='1':
        run('exec','-T','postgres','createdb','-U','shop','shop')
    with (backup/'shop.dump').open('rb') as f:
        run('exec','-T','postgres','pg_restore','-U','shop','-d','shop','--exit-on-error',stdin=f)
    assert output('exec','-T','postgres','psql','-U','shop','-d','shop','-At','-c','SELECT count(*) FROM orders')==count
    run('up','-d','--no-deps','standby')
    # Avoid a prolonged spread checkpoint under the VPS I/O cap.
    for _ in range(25):
        phase = output('exec','-T','postgres','psql','-U','shop','-d','postgres','-At','-c','SELECT phase FROM pg_stat_progress_basebackup LIMIT 1')
        if phase == 'waiting for checkpoint to finish':
            run('exec','-T','postgres','psql','-U','shop','-d','postgres','-c','CHECKPOINT')
            break
        if phase:
            break
        time.sleep(2)
    wait_sql('standby')
    run('up','-d','database-init')
    run('wait','database-init')
    print('Data restored to Patroni; original database volume preserved',flush=True)


if __name__ == '__main__':
    migrate()
