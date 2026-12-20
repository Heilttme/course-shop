"""Bounded security checks for this shop, using only disposable fixture data."""
import argparse
import hashlib
import http.cookiejar
import json
import os
from pathlib import Path
import secrets
import subprocess
import time
import urllib.error
import urllib.request
import uuid

ROOT = Path('/opt/quiet-desk')
BASE = 'https://15073.koara.live/shop'
ORIGIN = 'https://15073.koara.live'
UNITS = ['candy-replay-archive', 'nginx', 'openvpn-server@server', 'openvpn-relay85', 'openvpn-relay94']


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise RuntimeError('The security runner does not follow redirects')


class Client:
    def __init__(self):
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(NoRedirect(), urllib.request.HTTPCookieProcessor(self.jar))

    def call(self, method, path, body=None, *, expected=200, headers=None, csrf=True, raw=False):
        if not path.startswith('/') or '..' in path or '://' in path:
            raise ValueError('Path is outside the allowed shop scope')
        time.sleep(.45)
        request_headers = {'Content-Type': 'application/json', 'Origin': ORIGIN}
        if csrf:
            request_headers['X-Shop-Request'] = '1'
        request_headers.update(headers or {})
        data = body if isinstance(body, bytes) else json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(BASE + path, data=data, method=method, headers=request_headers)
        try:
            response = self.opener.open(req, timeout=12)
        except urllib.error.HTTPError as error:
            response = error
        payload = response.read(262144)
        allowed = expected if isinstance(expected, tuple) else (expected,)
        assert response.status in allowed, f'{method} {path}: expected {allowed}, received {response.status}'
        value = payload
        if not raw and 'application/json' in response.headers.get('Content-Type', ''):
            value = json.loads(payload)
        return value, response.headers, response.status

    def token(self):
        return next((c.value for c in self.jar if c.name == 'shop_session'), '')


def protected_state():
    return {unit: subprocess.check_output(['systemctl', 'show', unit, '-p', 'MainPID', '-p', 'NRestarts', '-p', 'ActiveState'], text=True) for unit in UNITS}


class Suite:
    def __init__(self):
        self.run_id = secrets.token_hex(6)
        self.prefix = 'qa-sec-' + self.run_id
        self.rows = []
        self.users = []
        self.clients = []
        self.order_ids = []
        self.admin = Client()
        self.before = protected_state()
        self.config = dict(line.split('=', 1) for line in (ROOT / '.env').read_text().splitlines() if '=' in line)
        self.admin.call('POST', '/api/auth/login', {'email': self.config['ADMIN_EMAIL'], 'password': self.config['ADMIN_PASSWORD']})
        for suffix in ('a', 'b'):
            client = Client()
            body = {'name': 'Проверка безопасности', 'email': self.prefix + '-' + suffix + '@example.test', 'password': secrets.token_urlsafe(24)}
            user, _, _ = client.call('POST', '/api/auth/register', body, expected=201)
            self.users.append({**body, 'id': user['id']})
            self.clients.append(client)
        self.a, self.b = self.clients
        self.product = self.a.call('GET', '/api/products')[0][0]

    def order_body(self):
        return {'recipient': 'Тест безопасности', 'contact': self.users[0]['email'], 'note': 'Синтетический заказ проверки',
                'idempotency_key': str(uuid.uuid4()), 'items': [{'product_id': self.product['id'], 'quantity': 1}]}

    def make_order(self, body=None):
        order = self.a.call('POST', '/api/orders', body or self.order_body(), expected=201)[0]
        self.order_ids.append(order['id'])
        return order

    def complete(self, oid):
        for _ in range(35):
            value = self.a.call('GET', '/api/orders/' + oid)[0]
            if value['status'] == 'document_ready':
                return value
            time.sleep(.5)
        raise AssertionError('The fixture PDF did not finish in time')

    def check(self, code, name, fn):
        start = time.monotonic()
        try:
            evidence = fn() or {}
            row = {'id': code, 'scenario': name, 'status': 'passed', 'evidence': evidence}
        except Exception as error:
            row = {'id': code, 'scenario': name, 'status': 'failed', 'error': str(error)[:300]}
        row['seconds'] = round(time.monotonic() - start, 2)
        self.rows.append(row)
        print(f"{row['status'].upper():6} {code} {name}", flush=True)

    def auth_boundary(self):
        anon = Client()
        for path in ['/api/me', '/api/orders', '/api/admin/orders', '/api/admin/ops']:
            anon.call('GET', path, expected=401)
        for path in ['/api/admin/orders', '/api/admin/ops']:
            self.a.call('GET', path, expected=403)
        access = '/api/monitor/access'
        anon.call('GET', access, expected=401)
        self.admin.call('GET', access, expected=403)
        self.a.call('GET', access, expected=403)
        role = f"/api/admin/users/{self.users[0]['id']}/role"
        self.admin.call('PUT', role, {'role': 'monitor'})
        try:
            self.a.call('GET', access, expected=204)
            for path in ['/api/admin/users', '/api/admin/orders', '/api/orders']:
                self.a.call('GET', path, expected=403)
            self.a.call('POST', '/api/orders', self.order_body(), expected=403)
            self.a.call('PUT', role, {'role': 'admin'}, expected=403)
        finally:
            self.admin.call('PUT', role, {'role': 'customer'})
        self.a.call('GET', access, expected=403)
        return {'anonymous': 401, 'customer_admin_access': 403, 'monitor_access': 204, 'revoked': 403}

    def admin_mutation(self):
        product = {'name': self.prefix + ' fixture', 'description': 'Временный товар проверки прав', 'category': 'Бумага',
                   'price_cents': 12345, 'art': 'notebook', 'color': '#b4c6b5'}
        self.a.call('POST', '/api/admin/products', product, expected=403)
        created = self.admin.call('POST', '/api/admin/products', product, expected=201)[0]
        try:
            path = '/api/admin/products/' + str(created['id'])
            self.a.call('PUT', path, {**product, 'price_cents': 1}, expected=403)
            self.a.call('DELETE', path, expected=403)
            found = next(p for p in self.a.call('GET', '/api/products')[0] if p['id'] == created['id'])
            assert found['price_cents'] == product['price_cents']
        finally:
            self.admin.call('DELETE', '/api/admin/products/' + str(created['id']))
        return {'create_update_delete_denied': True, 'fixture_unchanged': True}

    def idor(self):
        order = self.make_order()
        self.complete(order['id'])
        for suffix in ['', '/document']:
            self.b.call('GET', '/api/orders/' + order['id'] + suffix, expected=404)
            Client().call('GET', '/api/orders/' + order['id'] + suffix, expected=401)
        other_orders = self.b.call('GET', '/api/orders')[0]
        assert not any(o['id'] == order['id'] for o in other_orders)
        data, _, _ = self.a.call('GET', '/api/orders/' + order['id'] + '/document', raw=True)
        assert data.startswith(b'%PDF-')
        return {'owner_pdf': 200, 'other_customer': 404, 'anonymous': 401}

    def csrf(self):
        body = self.order_body()
        self.a.call('POST', '/api/orders', body, csrf=False, expected=403)
        self.a.call('POST', '/api/orders', body, headers={'Origin': 'https://attacker.example'}, expected=403)
        return {'missing_custom_header': 403, 'foreign_origin': 403}

    def server_price(self):
        body = self.order_body()
        body.update({'total_cents': 1, 'user_id': self.users[1]['id'], 'status': 'document_ready', 'document_name': '/etc/passwd'})
        body['items'][0]['price_cents'] = 1
        order = self.make_order(body)
        assert order['total_cents'] == self.product['price_cents']
        assert order['user_id'] == self.users[0]['id']
        self.b.call('GET', '/api/orders/' + order['id'], expected=404)
        return {'price_and_owner_are_server_controlled': True}

    def replay(self):
        body = self.order_body()
        first = self.make_order(body)
        again = self.a.call('POST', '/api/orders', body, expected=201)[0]
        assert first['id'] == again['id']
        assert sum(o['id'] == first['id'] for o in self.a.call('GET', '/api/orders')[0]) == 1
        return {'same_order_returned': True, 'duplicate_not_created': True}

    def mass_assignment(self):
        body = {'name': 'Проверка роли', 'email': self.prefix + '-role@example.test', 'password': secrets.token_urlsafe(24), 'role': 'admin', 'id': 1}
        client = Client()
        user = client.call('POST', '/api/auth/register', body, expected=201)[0]
        self.users.append({**body, 'id': user['id']})
        self.clients.append(client)
        assert user['role'] == 'customer' and user['id'] != 1
        client.call('GET', '/api/admin/ops', expected=403)
        return {'role': 'customer', 'admin_access': 403}

    def injection(self):
        before = [p['id'] for p in self.a.call('GET', '/api/products')[0]]
        Client().call('POST', '/api/auth/login', {'email': "x'OR'1'='1@example.test", 'password': 'not-a-valid-password'}, expected=401)
        body = self.order_body()
        body['items'][0]['product_id'] = '1 OR 1=1'
        self.a.call('POST', '/api/orders', body, expected=422)
        assert before == [p['id'] for p in self.a.call('GET', '/api/products')[0]]
        return {'login_not_bypassed': True, 'typed_product_id': 422, 'catalog_unchanged': True}

    def invalid_input(self):
        for quantity in [0, -1, 51]:
            body = self.order_body()
            body['items'][0]['quantity'] = quantity
            self.a.call('POST', '/api/orders', body, expected=422)
        body = self.order_body()
        body['items'] *= 2
        self.a.call('POST', '/api/orders', body, expected=422)
        self.a.call('GET', '/api/orders/not-a-uuid/document', expected=422)
        return {'invalid_quantities_duplicates_uuid_rejected': True}

    def blank_values(self):
        body = self.order_body()
        body['recipient'] = '   '
        self.a.call('POST', '/api/orders', body, expected=422)
        return {'blank_recipient': 422}

    def session_rotation(self):
        client = Client()
        who = self.users[1]
        data, headers, _ = client.call('POST', '/api/auth/login', {'email': who['email'], 'password': who['password']})
        cookie = headers.get('Set-Cookie', '')
        for value in ['HttpOnly', 'Secure', 'SameSite=strict', 'Path=/shop']:
            assert value in cookie
        first = client.token()
        client.call('POST', '/api/auth/login', {'email': who['email'], 'password': who['password']})
        assert first != client.token()
        token = client.token()
        client.call('POST', '/api/auth/logout')
        client.call('GET', '/api/me', expected=401)
        Client().call('GET', '/api/me', headers={'Cookie': 'shop_session=' + token}, expected=401)
        assert 'password_hash' not in json.dumps(data)
        return {'secure_cookie_flags': True, 'login_rotates_token': True, 'logout_revokes_token': True}

    def rate_limit(self):
        who = self.users[0]
        blocked = False
        attempts = 0
        for _ in range(13):
            value, _, status = Client().call('POST', '/api/auth/login', {'email': who['email'], 'password': 'deliberately-wrong-password'}, expected=(401, 429))
            attempts += 1
            if status == 429:
                assert isinstance(value, dict) and '5 минут' in value['detail']
                blocked = True
                break
        assert blocked
        self.a.call('GET', '/api/me')
        return {'bounded_attempts': attempts, 'application_limit': 429, 'existing_session_works': True}

    def headers_and_files(self):
        _, headers, _ = Client().call('GET', '/', raw=True)
        for part in ["default-src 'self'", "object-src 'none'", "frame-ancestors 'none'"]:
            assert part in headers.get('Content-Security-Policy', '')
        assert headers.get('X-Frame-Options') == 'DENY'
        assert headers.get('X-Content-Type-Options') == 'nosniff'
        assert 'max-age=' in headers.get('Strict-Transport-Security', '')
        for path in ['/.env', '/nginx.conf']:
            Client().call('GET', path, expected=(403, 404), raw=True)
        _, me_headers, _ = self.a.call('GET', '/api/me')
        assert 'no-store' in me_headers.get('Cache-Control', '')
        return {'csp_frame_nosniff_hsts': True, 'secret_files_not_served': True, 'private_api_no_store': True}

    def body_limit(self):
        self.a.call('POST', '/api/orders', b'x' * 17000, expected=413, raw=True)
        return {'bytes': 17000, 'response': 413}

    def cleanup(self):
        ids = ','.join(str(int(u['id'])) for u in self.users)
        if not ids:
            return
        owned = f"SELECT id FROM users WHERE id IN ({ids}) AND email LIKE '{self.prefix}-%@example.test'"
        docker = [str(ROOT / 'docker'), 'compose', 'exec', '-T', 'postgres', 'psql', '-U', 'shop', '-d', 'shop', '-v', 'ON_ERROR_STOP=1', '-At']
        order_query = f'SELECT id FROM orders WHERE user_id IN ({owned});'
        order_ids = subprocess.check_output(docker, cwd=ROOT, input=order_query, text=True).splitlines()
        sql = f'DELETE FROM outbox WHERE order_id IN (SELECT id FROM orders WHERE user_id IN ({owned})); DELETE FROM orders WHERE user_id IN ({owned}); DELETE FROM users WHERE id IN ({owned});'
        subprocess.run(docker, cwd=ROOT, input=sql, text=True, check=True, stdout=subprocess.DEVNULL)
        mount = subprocess.check_output([str(ROOT / 'docker'), 'volume', 'inspect', '-f', '{{.Mountpoint}}', 'quiet-desk_documents'], text=True).strip()
        for value in order_ids:
            oid = str(uuid.UUID(value))
            (Path(mount) / (oid + '.pdf')).unlink(missing_ok=True)
        self.admin.call('POST', '/api/auth/logout')

    def run(self, report_path):
        cases = [
            ('SEC-01', 'Authentication and administrator boundaries', self.auth_boundary),
            ('SEC-02', 'Customer cannot create, edit or delete products', self.admin_mutation),
            ('SEC-03', 'Other customers cannot read order or PDF', self.idor),
            ('SEC-04', 'Cross-site requests and missing protection header', self.csrf),
            ('SEC-05', 'Server controls price and order ownership', self.server_price),
            ('SEC-06', 'Repeated submission does not duplicate order', self.replay),
            ('SEC-07', 'Registration cannot grant administrator role', self.mass_assignment),
            ('SEC-08', 'SQL payload does not bypass login or typed input', self.injection),
            ('SEC-09', 'Invalid quantities, duplicates and document identifiers', self.invalid_input),
            ('SEC-10', 'Whitespace-only recipient is rejected', self.blank_values),
            ('SEC-11', 'Cookie flags, token rotation and logout revocation', self.session_rotation),
            ('SEC-12', 'Bounded failed-login attempts are limited', self.rate_limit),
            ('SEC-13', 'Browser headers, private files and private response caching', self.headers_and_files),
            ('SEC-14', 'Oversized request body is rejected', self.body_limit),
        ]
        cleanup_ok = False
        try:
            for code, name, fn in cases:
                self.check(code, name, fn)
            for oid in set(self.order_ids):
                self.complete(oid)
        finally:
            self.cleanup()
            cleanup_ok = True
            after = protected_state()
            result = {'run_id': self.run_id, 'target': BASE, 'created_at_utc': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
                      'request_spacing_seconds': .45, 'cases': self.rows, 'test_data_cleaned': cleanup_ok,
                      'protected_services_unchanged': {unit: after[unit] == self.before[unit] for unit in UNITS}}
            report_path.parent.mkdir(parents=True, exist_ok=True)
            report_path.write_text(json.dumps(result, ensure_ascii=False, indent=2))
        return all(row['status'] == 'passed' for row in self.rows) and all(result['protected_services_unchanged'].values())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--report', type=Path, default=ROOT / 'evidence/security.json')
    parser.add_argument('--cleanup-browser-user', type=int)
    args = parser.parse_args()
    os.chdir(ROOT)
    if args.cleanup_browser_user is not None:
        uid = int(args.cleanup_browser_user)
        query = f"DELETE FROM users WHERE id={uid} AND role='customer' AND email LIKE 'qa-xss-%@example.test' AND NOT EXISTS (SELECT 1 FROM orders WHERE user_id={uid}) RETURNING id;"
        command = [str(ROOT / 'docker'), 'compose', 'exec', '-T', 'postgres', 'psql', '-U', 'shop', '-d', 'shop', '-At']
        result = subprocess.check_output(command, cwd=ROOT, input=query, text=True)
        assert str(uid) in result.splitlines(), 'The browser fixture was not eligible for cleanup'
        print('Browser security fixture removed')
        return
    available = next(int(line.split()[1]) for line in Path('/proc/meminfo').read_text().splitlines() if line.startswith('MemAvailable:'))
    if available < 1200 * 1024:
        raise SystemExit('At least 1200 MiB of available RAM is required before running checks')
    suite = Suite()
    ok = suite.run(args.report)
    print('Report:', args.report)
    raise SystemExit(0 if ok else 1)


if __name__ == '__main__':
    main()
