"""Prepare the existing single PostgreSQL container for adoption by Patroni."""
from datetime import datetime, timezone
import os
from pathlib import Path
import subprocess
import time


ROOT = Path(os.environ['QUIET_DESK_ROOT'])
ENV = Path(os.environ['QUIET_DESK_ENV_FILE'])
DOCKER = [os.environ['QUIET_DESK_DOCKER']]
COMPOSE = [*DOCKER, 'compose']


def migrate():
    container = subprocess.check_output(COMPOSE + ['ps', '-a', '-q', 'postgres'], text=True).strip()
    if not container:
        return
    image = subprocess.check_output(DOCKER + ['inspect', '-f', '{{.Config.Image}}', container], text=True).strip()
    if image == 'quiet-desk-patroni:local':
        return
    if not image.startswith('postgres:16'):
        raise RuntimeError('Unexpected database image; check the existing data before migration')
    settings = dict(line.split('=', 1) for line in ENV.read_text().splitlines() if '=' in line)
    if '@standby:5432/' in settings.get('DATABASE_URL', ''):
        raise RuntimeError('Restore the legacy primary before migrating its data to Patroni')

    subprocess.run(COMPOSE + ['stop', 'api', 'api2', 'worker'], check=True)
    if subprocess.check_output(DOCKER + ['inspect', '-f', '{{.State.Running}}', container],
                               text=True).strip() != 'true':
        subprocess.run(DOCKER + ['start', container], check=True)
    for _ in range(40):
        readiness = subprocess.run(DOCKER + ['exec', container, 'pg_isready', '-h', '127.0.0.1',
                                             '-U', 'shop'], capture_output=True)
        if readiness.returncode == 0:
            break
        time.sleep(1)
    else:
        raise RuntimeError('Legacy PostgreSQL did not reach readiness')
    if subprocess.check_output(DOCKER + ['exec', container, 'psql', '-U', 'shop', '-d', 'postgres',
                                         '-At', '-c', 'SELECT pg_is_in_recovery()'],
                               text=True).strip() != 'f':
        raise RuntimeError('Legacy PostgreSQL is not writable')
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    destination = ROOT / 'backups' / f'before-patroni-{stamp}'
    destination.mkdir(parents=True, mode=0o700)
    for filename, command in (
        ('shop.dump', ['pg_dump', '-U', 'shop', '-d', 'shop', '-Fc']),
        ('roles.sql', ['pg_dumpall', '-U', 'shop', '--globals-only']),
    ):
        with (destination / filename).open('wb') as output:
            subprocess.run(DOCKER + ['exec', container, *command], stdout=output, check=True)

    password = settings['PG_REPLICATION_PASSWORD']
    if not password or any(character not in '0123456789abcdef' for character in password):
        raise RuntimeError('Invalid generated replication password')
    sql = f"""
DO $$ BEGIN
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname='shop_repl') THEN
    CREATE ROLE shop_repl LOGIN REPLICATION;
  END IF;
END $$;
ALTER ROLE shop_repl PASSWORD '{password}';
"""
    subprocess.run(DOCKER + ['exec', '-i', container, 'psql', '-U', 'shop', '-d', 'postgres',
                             '-v', 'ON_ERROR_STOP=1'], input=sql, text=True, check=True)
    print(f'Existing shop preserved in {destination}')


if __name__ == '__main__':
    os.umask(0o077)
    migrate()
