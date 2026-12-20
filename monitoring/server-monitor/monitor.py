"""Read the shop's Docker log streams without changing the running containers."""
import datetime as dt
import json
import os
from pathlib import Path
import re
import sqlite3
import ssl
import socket
import struct
from http.client import HTTPConnection, HTTPException
import time
from urllib.request import Request, urlopen

SOCKET = '/run/quiet-desk-docker.sock'
SERVICES = ('web', 'api', 'api2', 'worker', 'postgres', 'standby', 'etcd', 'redis', 'rabbit', 'haproxy')
DB = sqlite3.connect('journal.db', timeout=10)
DB.executescript('''
PRAGMA journal_mode=WAL;
PRAGMA synchronous=NORMAL;
CREATE TABLE IF NOT EXISTS events (
 id INTEGER PRIMARY KEY AUTOINCREMENT, component TEXT, stamp TEXT, message TEXT,
 status INTEGER, UNIQUE(component,stamp,message)
);
CREATE INDEX IF NOT EXISTS source_time ON events(component,stamp);
CREATE TABLE IF NOT EXISTS cursor (name TEXT PRIMARY KEY, last_id INTEGER);
CREATE TABLE IF NOT EXISTS states (name TEXT PRIMARY KEY, firing INTEGER);
''')
UTC = dt.timezone.utc


def stamp(seconds=0):
    return (dt.datetime.now(UTC) - dt.timedelta(seconds=seconds)).strftime('%Y-%m-%dT%H:%M:%S.%f000Z')


def record(service, when, line):
    status = None
    if service == 'web':
        match = re.search(r'"([A-Z]+) ([^ ?"]+)[^"]*" (\d{3}) ', line)
        if match:
            method, path, status = match.groups()
            line = f'{method} {path[:300]} HTTP {status}'
        else:
            line = 'nginx diagnostic (see private local log)'
    line = re.sub(r'\x1b\[[0-9;]*m', '', line)
    line = re.sub(r'(?i)\b(?:postgresql|amqp|redis)://\S+|\b(?:password|authorization|cookie|token|secret)\b.*',
                  '[redacted]', line)
    DB.execute('INSERT OR IGNORE INTO events(component,stamp,message,status) VALUES(?,?,?,?)',
               (service, when, line[:2048], status))


class DockerConnection(HTTPConnection):
    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(self.timeout)
        self.sock.connect(SOCKET)


def stream_logs(conn, service, last):
    query = 'stdout=1&stderr=1&timestamps=1'
    if last:
        seconds = int(dt.datetime.fromisoformat(last[:19]).replace(tzinfo=UTC).timestamp())
        query += f'&since={seconds}.{last[20:29]}'
    else:
        query += '&tail=100'
    conn.request('GET', f'/containers/quiet-desk-{service}-1/logs?{query}')
    with conn.getresponse() as response:
        if response.status != 200:
            raise OSError(f'Docker logs HTTP {response.status}')
        # Docker multiplexes stdout and stderr with an eight-byte frame header.
        while header := response.read(8):
            stream, size = struct.unpack('>BxxxI', header)
            if stream not in (1, 2) or size > 4 * 1024 * 1024:
                raise ValueError('Invalid Docker log frame')
            data = response.read(size)
            if len(data) != size:
                raise OSError('Incomplete Docker log frame')
            for line in data.decode(errors='replace').splitlines():
                when, _, message = line.rstrip().partition(' ')
                if when != last and re.fullmatch(r'\d{4}-\d\d-\d\dT[0-9:.]+Z', when):
                    yield when, message


def collect_all():
    missing = []
    conn = DockerConnection('localhost', timeout=4)
    try:
        for service in SERVICES:
            last = DB.execute('SELECT max(stamp) FROM events WHERE component=?', (service,)).fetchone()[0]
            try:
                for when, message in stream_logs(conn, service, last):
                    record(service, when, message)
            except (OSError, HTTPException, ValueError, struct.error):
                conn.close()
                missing.append(service)
    finally:
        conn.close()
    return missing


def notify(name, severity, active, detail):
    previous = DB.execute('SELECT firing FROM states WHERE name=?', (name,)).fetchone()
    if bool(previous and previous[0]) == active:
        return
    DB.execute('INSERT OR REPLACE INTO states VALUES(?,?)', (name, int(active)))
    body = json.dumps(dict(name=name, severity=severity, state='firing' if active else 'resolved', detail=detail))
    record('alerts', stamp(), body)
    print(('<2>' if active and severity == 'critical' else '<4>' if active else '<6>') + body, flush=True)


def check(url):
    try:
        with urlopen(url, timeout=3) as response:
            up = response.status == 200
    except OSError:
        up = False
    errors, denied = DB.execute('''SELECT count(*) FILTER(WHERE status>=500),
        count(*) FILTER(WHERE status IN (401,403,404,429)) FROM events
        WHERE component='web' AND stamp>=?''', (stamp(120),)).fetchone()
    notify('ShopGatewayServerErrors', 'critical', not up or errors > 0,
           {'probe_ok': up, '5xx': errors, 'test_probe': url.endswith(':1/')})
    notify('ShopPolicyBlocks', 'warning', denied >= 3, {'4xx_selected': denied})


def post(url, data, headers=None, context=None):
    req = Request(url, data, {'Content-Type': 'application/json', **(headers or {})})
    with urlopen(req, timeout=5, context=context) as response:
        return response.read()


def deliver(name, rows):
    events = [dict(record_id=i, component=c, observed_at=t, message=m, status=s) for i,c,t,m,s in rows]
    if name == 'splunk':
        payload = b'\n'.join(json.dumps(dict(event=e, source='quiet-desk', host=e['component'],
                                          sourcetype='_json')).encode() for e in events)
        ctx = ssl.create_default_context(cafile='splunk-ca.pem')
        ctx.check_hostname = False
        reply = post('https://127.0.0.1:18088/services/collector/event', payload,
                     {'Authorization': 'Splunk ' + os.environ['SPLUNK_HEC_TOKEN']}, ctx)
        if json.loads(reply)['code'] != 0:
            raise RuntimeError('HEC rejected batch')
    elif name == 'graylog':
        for e in events:
            payload = dict(version='1.1', host=e['component'], short_message=e['message'] or '(empty)',
                           _component=e['component'], _record_id=e['record_id'], _observed_at=e['observed_at'])
            post('http://127.0.0.1:12203/gelf', json.dumps(payload).encode())
    elif name == 'elk' and Path('elk.direct').exists():
        now = dt.datetime.now(UTC)
        lines = []
        for event in events:
            event['@timestamp'] = now.isoformat()
            if event['component'] == 'alerts':
                event['shop_alert'] = json.loads(event['message'])
            lines.extend([json.dumps({'index':{'_id':str(event['record_id'])}}), json.dumps(event)])
        url = 'http://127.0.0.1:19200/quiet-shop-' + now.strftime('%Y.%m.%d') + '/_bulk'
        reply = post(url, ('\n'.join(lines)+'\n').encode(), {'Content-Type':'application/x-ndjson'})
        if json.loads(reply)['errors']:
            raise RuntimeError('Elasticsearch rejected events')
    elif name == 'elk':
        post('http://127.0.0.1:15044/', json.dumps(events).encode())


def forward(name):
    row = DB.execute('SELECT last_id FROM cursor WHERE name=?', (name,)).fetchone()
    rows = DB.execute('SELECT * FROM events WHERE id>? ORDER BY id LIMIT 50', (row[0] if row else 0,)).fetchall()
    if rows:
        deliver(name, rows)
        with DB:
            DB.execute('INSERT OR REPLACE INTO cursor VALUES(?,?)', (name, rows[-1][0]))
    return len(rows)


def run():
    next_scan = 0
    failed = set()
    while True:
        if time.monotonic() >= next_scan:
            with DB:
                missing = collect_all()
                notify('ShopJournalUnavailable', 'warning', bool(missing), missing)
                check('http://127.0.0.1:18080/api/hello')
                if DB.execute('SELECT count(*) FROM events').fetchone()[0] > 101000:
                    DB.execute('DELETE FROM events WHERE id < (SELECT id FROM events ORDER BY id DESC LIMIT 1 OFFSET 99999)')
            next_scan = time.monotonic() + 10
        busy = False
        for name in ('splunk','graylog','elk'):
            if not Path(name + '.enabled').exists():
                continue
            try:
                busy |= forward(name) == 50
                failed.discard(name)
            except Exception as exc:
                if name not in failed:
                    print('<3>delivery failed', name, type(exc).__name__, getattr(exc,'code',''), flush=True)
                failed.add(name)
        time.sleep(min(0.1 if busy else 3, max(0, next_scan - time.monotonic())))


if __name__ == '__main__':
    run()
