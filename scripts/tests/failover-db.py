"""Prove automatic PostgreSQL failover and rejoining on the VPS."""
import datetime
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import time
import uuid
from urllib.parse import urlencode
from urllib.request import urlopen

from acceptance import Client, ROOT

sys.path.insert(0, str(ROOT / 'scripts'))
from db import DB_SERVICES, primary_service

DOCKER = [os.environ.get('QUIET_DESK_DOCKER','docker')]
COMPOSE = [*DOCKER, 'compose']
API_SERVICES = ('api', 'api2')
APPS = (*API_SERVICES, 'worker')


def output(*args):
    return subprocess.check_output(args, text=True, timeout=15).strip()


def sql(service, query):
    return output(*COMPOSE, 'exec', '-T', service, 'psql', '-U', 'shop', '-d', 'shop', '-At', '-c', query)


def wait(check, timeout=90):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            if check():
                return
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired, RuntimeError, OSError):
            pass
        time.sleep(1)
    raise RuntimeError(f'Timed out waiting for {check.__name__}')


def synchronous_replica(primary, replica):
    return sql(primary, f"SELECT count(*) FROM pg_stat_replication WHERE application_name='{replica}' "
               "AND state='streaming' AND sync_state IN ('sync','quorum')") == '1'


def snapshot_apps():
    containers = output(*COMPOSE, 'ps', '-q', *APPS).splitlines()
    assert len(containers) == len(APPS)
    return sorted(output(*DOCKER, 'inspect', '-f', '{{.Id}} {{.State.StartedAt}}', cid)
                  for cid in containers)


def api_ready():
    for service in API_SERVICES:
        subprocess.check_call(
            [*COMPOSE, 'exec', '-T', service, 'python', '-c',
             "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health',timeout=3).close()"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=7,
        )
    return True


def gateway_ready():
    with urlopen('http://127.0.0.1:18080/api/health',timeout=5) as response:
        return response.status==200


def run():
    report = {'started_at': datetime.datetime.now(datetime.timezone.utc).isoformat()}
    primary = primary_service(COMPOSE)
    replica = next(service for service in DB_SERVICES if service != primary)
    wait(lambda: synchronous_replica(primary, replica))
    apps = snapshot_apps()
    client = Client()
    email = 'qa-ha-' + secrets.token_hex(8) + '@example.test'
    user, _ = client.call('POST', '/auth/register', {
        'email': email,
        'name': 'Проверка автоматического переключения',
        'password': secrets.token_urlsafe(24),
    }, 201)
    product = client.call('GET', '/products')[0][0]

    def order():
        row, _ = client.call('POST', '/orders', {
            'recipient': 'Проверка PostgreSQL',
            'contact': 'qa@example.test',
            'idempotency_key': str(uuid.uuid4()),
            'items': [{'product_id': product['id'], 'quantity': 1}],
        }, 201)
        return str(uuid.UUID(row['id']))

    before = order()
    wait(lambda: sql(replica, f"SELECT count(*) FROM orders WHERE id='{before}'") == '1')
    report.update(initial_primary=primary, synchronous_replication_verified=True)
    cid = output(*COMPOSE, 'ps', '-q', primary)
    subprocess.check_call([*DOCKER, 'update', '--restart=no', cid], stdout=subprocess.DEVNULL)
    try:
        started = time.monotonic()
        subprocess.check_call([*DOCKER, 'kill', '--signal', 'KILL', cid], stdout=subprocess.DEVNULL)
        wait(lambda: primary_service(COMPOSE, timeout=1) == replica)
        report['promoted_automatically_seconds'] = round(time.monotonic() - started, 2)
        wait(api_ready)
        wait(gateway_ready)
        assert client.call('GET', '/health')[0]['status'] == 'ok'
        report['api_recovery_seconds'] = round(time.monotonic() - started, 2)
        assert sql(replica, f"SELECT count(*) FROM orders WHERE id='{before}'") == '1'
        assert primary_service(COMPOSE) == replica
        after = order()
        wait(lambda: sql(replica, f"SELECT status FROM orders WHERE id='{after}'") == 'document_ready')
        pdf, _ = client.call('GET', f'/orders/{after}/document')
        assert pdf.startswith(b'%PDF-')
        assert output(*DOCKER, 'inspect', '-f', '{{.State.Running}}', cid) == 'false'
        assert snapshot_apps() == apps
        report.update(new_primary=replica, old_primary_down=True, previous_order_preserved=True,
                      new_order_and_pdf_on_promoted_standby=True, application_not_restarted=True)
    finally:
        subprocess.check_call([*DOCKER, 'start', cid], stdout=subprocess.DEVNULL)
        subprocess.check_call([*DOCKER, 'update', '--restart=unless-stopped', cid], stdout=subprocess.DEVNULL)

    wait(lambda: synchronous_replica(replica, primary))
    assert primary_service(COMPOSE) == replica
    assert sql(primary, 'SELECT pg_is_in_recovery()') == 't'
    wait(lambda: sql(primary, f"SELECT count(*) FROM orders WHERE id='{after}'") == '1')
    report.update(test_order_ids=[before, after], former_primary_rejoined_as_standby=True, post_failover_order_replicated=True,
                  completed_at=datetime.datetime.now(datetime.timezone.utc).isoformat())
    uid = int(user['id'])
    sql(replica, f"BEGIN; DELETE FROM outbox WHERE order_id IN (SELECT id FROM orders WHERE user_id={uid}); DELETE FROM orders WHERE user_id={uid}; DELETE FROM users WHERE id={uid} AND email='{email}'; COMMIT;")
    subprocess.check_call([*COMPOSE,'exec','-T','worker','python','-c',f"from pathlib import Path; Path('/documents/{before}.pdf').unlink(missing_ok=True); Path('/documents/{after}.pdf').unlink(missing_ok=True)"])
    report['test_data_removed'] = True
    (ROOT / 'evidence/database-auto-failover.json').write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    run()
