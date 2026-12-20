"""Check VPS gateway policies, including the ten-request rolling window."""
import json
from urllib.error import HTTPError
from urllib.request import Request, urlopen

BASE = 'http://127.0.0.1:18080/api'


def http(path, method='GET', data=None, headers=None):
    try:
        return urlopen(Request(BASE + path, data=data, method=method, headers={'X-Real-IP':'192.0.2.181', **(headers or {})}), timeout=10).status
    except HTTPError as exc:
        return exc.code


def metrics_acl():
    url = 'http://127.0.0.1:18080/metrics'
    with urlopen(url, timeout=10) as response:
        allowed = response.status == 200
    try:
        urlopen(Request(url, headers={'X-Real-IP': '192.0.2.123'}), timeout=10)
    except HTTPError as exc:
        return allowed and exc.code == 403
    return False


checks = {
    'forbidden_method': http('/hello', 'PATCH') == 405,
    'invalid_media': http('/auth/login', 'POST', b'x', {'Content-Type': 'text/plain'}) == 415,
    'metrics_ip_acl': metrics_acl(),
}
statuses = [http('/hello') for _ in range(11)]
checks['rate_limit'] = statuses[:10] == [200] * 10 and statuses[-1] == 429
print(json.dumps(checks, indent=2))
assert all(checks.values()), checks
