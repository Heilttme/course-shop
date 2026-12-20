"""Verify the isolated defense stack using real TLS, source addresses and logs."""
import datetime
import http.client
import json
from pathlib import Path
import secrets
import socket
import ssl
import subprocess
import sys
import time
from urllib.parse import urlencode
from urllib.request import urlopen


ROOT = Path(__file__).resolve().parents[2]
SECRETS = ROOT / 'secrets/defense'
CA = SECRETS / 'ca/root.crt'
ORIGIN = 'https://localhost:18443'
COMPOSE = ['bash', 'scripts/defense.sh', 'compose']
NETWORK = 'quiet-desk-defense_edge'


def tls_request(path, method='GET', payload=None, headers=None):
    context = ssl.create_default_context(cafile='/ca.crt')
    connection = http.client.HTTPSConnection('localhost', 8443, context=context, timeout=8)
    connection._create_connection = lambda _, *args: socket.create_connection(('172.30.95.10', 8443), *args)
    try:
        connection.request(method, '/shop' + path, payload, {
            'Host': 'localhost:18443', 'Origin': ORIGIN, 'X-Shop-Request': '1',
            'Content-Type': 'application/json', **(headers or {}),
        })
        result = connection.getresponse()
        return result.status, result.headers, result.read()
    finally:
        connection.close()


def probe(case):
    def expect(status, *args, **kwargs):
        result = tls_request(*args, **kwargs)
        assert result[0] == status, (args, status, result[0])
        return result

    if case == 'waf':
        replicas = [expect(200, '/api/hello')[1]['X-Shop-Instance'] for _ in range(10)]
        assert set(replicas) == {'api', 'api2'}, replicas
        rate = expect(429, '/api/hello', headers={'X-Forwarded-For': '192.0.2.10'})[1]
        assert 1 <= int(rate['Retry-After']) <= 60
        expect(405, '/api/hello', 'OPTIONS')
        expect(415, '/api/auth/login', 'POST', '{}', {'Content-Type': 'text/plain'})
        return {'replicas': replicas, 'allowed': len(replicas), 'next_status': 429,
                'retry_after': int(rate['Retry-After']), 'method': 405, 'media_type': 415}
    if case == 'acl':
        expect(200, '/api/hello')
        expect(403, '/api/admin/users', headers={'X-Real-IP': '172.30.95.20', 'X-Forwarded-For': '172.30.95.20'})
        return {'catalog_access': 200, 'admin_with_forwarded_ip': 403}
    if case == 'rbac':
        config = dict(line.split('=', 1) for line in Path('/shop.env').read_text().splitlines())
        admin = expect(200, '/api/auth/login', 'POST', json.dumps({
            'email': config['ADMIN_EMAIL'], 'password': config['ADMIN_PASSWORD'],
        }))
        admin_headers = {'Cookie': admin[1]['Set-Cookie'].split(';')[0]}
        admin_id = json.loads(admin[2])['id']
        user = expect(201, '/api/auth/register', 'POST', json.dumps({
            'email': f'qa-defense-{secrets.token_hex(8)}@example.test', 'name': 'Проверка ролей',
            'password': secrets.token_urlsafe(24),
        }))
        customer_headers = {'Cookie': user[1]['Set-Cookie'].split(';')[0]}
        customer_id = json.loads(user[2])['id']
        target = f'/api/admin/users/{customer_id}/role'
        expect(403, '/api/admin/users', headers=customer_headers)
        expect(200, '/api/admin/users', headers=admin_headers)
        expect(409, f'/api/admin/users/{admin_id}/role', 'PUT', '{"role":"customer"}', admin_headers)
        expect(200, target, 'PUT', '{"role":"admin"}', admin_headers)
        expect(200, '/api/admin/users', headers=customer_headers)
        expect(200, target, 'PUT', '{"role":"customer"}', admin_headers)
        expect(403, '/api/admin/users', headers=customer_headers)
        return {'allowlisted_admin': 200, 'customer': 403, 'last_admin': 409,
                'promoted_session': 200, 'demoted_session': 403}
    if case == 'failover':
        replicas = [expect(200, '/api/hello')[1]['X-Shop-Instance'] for _ in range(3)]
        assert replicas == ['api'] * 3, replicas
        return {'responses_with_api2_down': replicas}
    if case == 'failure':
        expect(503, '/api/hello')
        return {'both_apis_down': 503}
    raise ValueError(case)


def run(*arguments):
    return subprocess.check_output(arguments, cwd=ROOT, text=True)


def isolated(case, last_octet):
    settings = ['--mount', f'type=bind,src={SECRETS / "shop.env"},target=/shop.env,readonly'] if case == 'rbac' else []
    output = run('docker', 'run', '--rm', '--network', NETWORK, '--ip', f'172.30.95.{last_octet}',
                 '--mount', f'type=bind,src={CA},target=/ca.crt,readonly',
                 '--mount', f'type=bind,src={Path(__file__).resolve()},target=/tests/defense.py,readonly',
                 *settings, 'python:3.12-slim', 'python', '/tests/defense.py', case)
    return json.loads(output)


def wait_for(get, seconds=100):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            result = get()
            if result:
                return result
        except (OSError, KeyError, subprocess.CalledProcessError):
            pass
        time.sleep(2)
    raise RuntimeError(f'Timed out waiting for {get.__name__}')


def prometheus():
    response = urlopen('http://127.0.0.1:19090/api/v1/targets', timeout=4)
    targets = json.load(response)['data']['activeTargets']
    required = {'api', 'postgres', 'redis', 'rabbitmq', 'linux', 'haproxy', 'nginx', 'worker', 'security-events',
                'grafana', 'prometheus', 'alertmanager', 'elastic-stack', 'patroni', 'etcd'}
    healthy = sorted(target['labels']['instance'] for target in targets if target['health'] == 'up')
    if required <= {target['labels']['job'] for target in targets} and len(healthy) == len(targets):
        return healthy
    return None


def functional_metrics():
    queries = {
        'api': 'sum by (instance) (shop_http_requests_total{route="/api/hello",status="200"})',
        'latency': 'shop_http_request_duration_seconds_count{route="/api/hello"}',
        'postgres': 'pg_up',
        'postgres_primary': 'patroni_primary',
        'redis': 'redis_up',
        'rabbitmq': 'rabbitmq_identity_info',
        'nginx': 'nginx_up',
        'haproxy': 'haproxy_server_status{proxy="shop_api",state="UP"}',
        'linux': 'node_memory_MemAvailable_bytes',
        'elastic_stack': 'shop_log_component_up',
    }
    samples = {}
    for key, query in queries.items():
        samples[key] = [row['metric'].get('instance') for row in positive_samples(query)]
    return samples if (all(samples.values()) and len(samples['api']) == 2
                       and len(samples['haproxy']) == 2 and len(samples['elastic_stack']) == 3
                       and len(samples['postgres']) == 2 and len(samples['postgres_primary']) == 1) else None


def positive_samples(query):
    url = 'http://127.0.0.1:19090/api/v1/query?' + urlencode({'query': query})
    with urlopen(url, timeout=4) as response:
        return [row for row in json.load(response)['data']['result'] if float(row['value'][1]) > 0]


def active_replicas():
    return {row['metric']['server'] for row in positive_samples('haproxy_server_status{proxy="shop_api",state="UP"}')}


def notifications(started_at):
    query = {'size': 30, 'query': {'bool': {
        'filter': [{'exists': {'field': 'shop_alert.name'}}, {'range': {'@timestamp': {'gte': started_at}}}],
    }}}
    output = subprocess.run(COMPOSE + ['exec', '-T', 'elasticsearch', 'curl', '-fsS',
                         'http://localhost:9200/quiet-desk-logs-*/_search', '-H', 'Content-Type: application/json',
                         '--data-binary', '@-'], check=True, input=json.dumps(query), text=True, capture_output=True)
    records = [hit['_source']['shop_alert'] for hit in json.loads(output.stdout)['hits']['hits']]
    expected = {('ShopPolicyBlocks', 'warning'), ('ShopGatewayServerErrors', 'critical')}
    fired = {(event['name'], event['severity']) for event in records if event['state'] == 'firing'}
    return sorted(expected) if expected <= fired else None


def run_all():
    report = {'started_at': datetime.datetime.now(datetime.timezone.utc).isoformat()}
    report['scrape_targets_up'] = wait_for(prometheus)
    report['waf'] = isolated('waf', 22)
    report['acl'] = isolated('acl', 21)
    report['rbac'] = isolated('rbac', 20)
    report['metrics'] = wait_for(functional_metrics)
    run(*COMPOSE, 'stop', 'api2')
    try:
        wait_for(lambda: active_replicas() == {'api'})
        report['failover'] = isolated('failover', 23)
    finally:
        run(*COMPOSE, 'start', 'api2')
        run('bash', 'scripts/defense.sh', 'firewall')
    run(*COMPOSE, 'stop', 'api', 'api2')
    try:
        wait_for(lambda: not active_replicas())
        report['incident'] = isolated('failure', 24)
    finally:
        run(*COMPOSE, 'start', 'api', 'api2')
        run('bash', 'scripts/defense.sh', 'firewall')
    report['delivered_notifications'] = wait_for(lambda: notifications(report['started_at']))
    report['recovered_targets'] = wait_for(prometheus)
    report['completed_at'] = datetime.datetime.now(datetime.timezone.utc).isoformat()
    (ROOT / 'evidence/defense.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    if len(sys.argv) > 1:
        print(json.dumps(probe(sys.argv[1])))
    else:
        run_all()
