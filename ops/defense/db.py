"""Find the writable PostgreSQL member in the local Patroni cluster."""
import subprocess
import time


DB_SERVICES = ('postgres', 'standby')


def primary_service(compose, timeout=60):
    deadline = time.monotonic() + timeout
    while True:
        primaries = []
        for service in DB_SERVICES:
            try:
                result = subprocess.run(
                    [*compose, 'exec', '-T', service, 'psql', '-U', 'shop', '-d', 'postgres',
                     '-At', '-c', 'SELECT pg_is_in_recovery()'],
                    capture_output=True, text=True, timeout=5,
                )
                if result.returncode == 0 and result.stdout.strip() == 'f':
                    primaries.append(service)
            except subprocess.TimeoutExpired:
                continue
        if len(primaries) > 1:
            raise RuntimeError('More than one writable PostgreSQL instance')
        if primaries:
            return primaries[0]
        if time.monotonic() >= deadline:
            raise RuntimeError('PostgreSQL primary unavailable')
        time.sleep(1)
