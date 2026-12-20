"""Exercise the failure rules without stopping the live storefront."""
import json
import time
from urllib.error import HTTPError
from urllib.request import urlopen
import monitor

before = monitor.stamp()
for i in range(3):
    try:
        urlopen(f'http://127.0.0.1:18080/check-monitor-missing-{i}', timeout=5).close()
    except HTTPError as error:
        assert error.code == 404, error.code
    else:
        raise RuntimeError('Expected a 404 response')
for _ in range(60):
    if monitor.DB.execute("SELECT count(*) FROM events WHERE component='web' AND stamp>=? AND status=404", (before,)).fetchone()[0] >= 3:
        break
    time.sleep(2)
else:
    raise RuntimeError('Missing fresh nginx events')
assert urlopen('http://127.0.0.1:18080/api/hello', timeout=5).status == 200
with monitor.DB:
    monitor.check('http://127.0.0.1:1/')
    monitor.check('http://127.0.0.1:18080/api/hello')
rows = monitor.DB.execute("SELECT message FROM events WHERE stamp>=? AND component='alerts'", (before,))
alerts = [json.loads(row[0]) for row in rows]
print(alerts)
assert {'warning', 'critical'} <= {a['severity'] for a in alerts if a['state'] == 'firing'}
assert any(a['state']=='resolved' and a['severity']=='critical' for a in alerts)
