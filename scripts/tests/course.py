"""Verify running components, CRUD, cache and consumed order events."""
import datetime
import json
import os
import secrets
import subprocess
import sys
import time
import uuid

from acceptance import Client, ENV_FILE, ROOT

D = [os.environ.get('QUIET_DESK_DOCKER', str(ROOT / 'docker')), 'compose']
EVIDENCE = 'defense-' if os.environ.get('COMPOSE_PROJECT_NAME') == 'quiet-desk-defense' else ''
if EVIDENCE:
    sys.path.insert(0, str(ROOT / 'scripts'))
    from defense.db import primary_service


def sql(query):
    service = primary_service(D) if EVIDENCE else 'postgres'
    return subprocess.check_output(D + ['exec', '-T', service, 'psql', '-U', 'shop', '-d', 'shop', '-At', '-c', query], cwd=ROOT, text=True).strip()


def run():
    result = {'checked_at': datetime.datetime.now(datetime.timezone.utc).isoformat(), 'checks': {}}
    checks = result['checks']
    c, admin = Client(), Client()
    cfg = dict(l.split('=', 1) for l in ENV_FILE.read_text().splitlines() if '=' in l)
    services = subprocess.check_output(D + ['ps', '--format', 'json'], cwd=ROOT, text=True)
    rows = [json.loads(line) for line in services.splitlines() if line.strip()]
    checks['2.1_hello_world'] = c.call('GET', '/hello')[0]['message'] == 'hello-world'
    checks['2.2_separate_services'] = all(any(r['Service'] == s and r['State'] == 'running' for r in rows) for s in ('web', 'api', 'worker', 'postgres', 'redis', 'rabbit'))
    checks['2.3_compose_file'] = (ROOT / 'compose.yml').is_file()
    checks['3.2_sql_schema'] = 'CREATE TABLE IF NOT EXISTS orders' in (ROOT / 'db/schema.sql').read_text()
    admin.call('POST', '/auth/login', {'email': cfg['ADMIN_EMAIL'], 'password': cfg['ADMIN_PASSWORD']})
    uid = pid = oid = None
    try:
        customer = c.call('POST', '/auth/register', {'email': 'qa-course-' + secrets.token_hex(6) + '@example.test', 'name': 'Проверка требований', 'password': secrets.token_urlsafe(24)}, 201)[0]
        uid = customer['id']
        product = {'name': 'QA сценарий CRUD', 'description': 'Временный товар для проверки цепочки данных', 'category': 'Бумага', 'price_cents': 12345, 'art': 'notebook', 'color': '#b4c6b5'}
        created = admin.call('POST', '/admin/products', product, 201)[0]
        pid = created['id']
        catalog = c.call('GET', '/products')[0]
        assert any(p['id'] == pid and p['price_cents'] == 12345 for p in catalog)
        _, hit = c.call('GET', '/products')
        assert hit['X-Catalog-Cache'] == 'HIT'
        product['price_cents'] = 23456
        admin.call('PUT', f'/admin/products/{pid}', product)
        catalog, miss = c.call('GET', '/products')
        assert miss['X-Catalog-Cache'] == 'MISS'
        assert next(p for p in catalog if p['id'] == pid)['price_cents'] == 23456
        _, hit = c.call('GET', '/products')
        checks['3.3_cache_read_write_and_invalidation'] = hit['X-Catalog-Cache'] == 'HIT'
        order = c.call('POST', '/orders', {'recipient': 'Проверка сценария', 'contact': 'qa@example.test', 'idempotency_key': str(uuid.uuid4()), 'items': [{'product_id': pid, 'quantity': 2}]}, 201)[0]
        oid = str(uuid.UUID(order['id']))
        deadline = time.monotonic() + 40
        while time.monotonic() < deadline:
            row = c.call('GET', '/orders/' + oid)[0]
            if row['status'] == 'document_ready':
                break
            time.sleep(1)
        else:
            raise AssertionError('Consumer did not complete order')
        pdf, _ = c.call('GET', f'/orders/{oid}/document')
        assert pdf.startswith(b'%PDF-')
        published = sql(f"SELECT published_at IS NOT NULL FROM outbox WHERE order_id='{oid}'") == 't'
        consumed = int(sql(f"SELECT count(*) FROM audit WHERE event='document_ready' AND detail='{oid}'")) >= 1
        checks['3.4_message_published_and_consumed'] = published and consumed
        checks['business_order_uses_server_price'] = row['total_cents'] == 46912
        result['trace'] = {'order_id': oid, 'outbox_confirmed': published, 'consumer_document_ready': consumed, 'pdf_downloaded': True, 'cache_after_product_update': 'MISS', 'next_catalog_read': 'HIT'}
        admin.call('DELETE', f'/admin/products/{pid}')
        checks['3.1_database_insert_select_update_delete'] = not any(p['id'] == pid for p in c.call('GET', '/products')[0])
        pid = None
        ops = admin.call('GET', '/admin/ops')[0]
        checks['admin_queue_diagnostics'] = ops['database']['status'] == 'ok' and ops['queue']['status'] == 'ok' and ops['queue']['consumers'] >= 1 and 'delayed' in ops['processing']
        assert all(checks.values()), checks
    finally:
        if pid is not None:
            admin.call('DELETE', f'/admin/products/{pid}')
        if uid is not None:
            assert int(uid) > 0
            sql(f"BEGIN; DELETE FROM outbox WHERE order_id IN (SELECT o.id FROM orders o JOIN users u ON u.id=o.user_id WHERE u.id={int(uid)} AND u.email LIKE 'qa-course-%@example.test'); DELETE FROM orders WHERE user_id IN (SELECT id FROM users WHERE id={int(uid)} AND email LIKE 'qa-course-%@example.test'); DELETE FROM users WHERE id={int(uid)} AND email LIKE 'qa-course-%@example.test' AND role='customer'; COMMIT;")
        if oid:
            subprocess.run(D + ['exec', '-T', 'worker', 'python', '-c', f"from pathlib import Path;Path('/documents/{oid}.pdf').unlink(missing_ok=True)"], cwd=ROOT, check=True)
        result['test_data_removed'] = True
        (ROOT / 'evidence' / (EVIDENCE + 'course-components.json')).write_text(json.dumps(result, ensure_ascii=False, indent=2))
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    run()
