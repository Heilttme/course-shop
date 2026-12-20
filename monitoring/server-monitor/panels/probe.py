"""Export technical health checks on the internal monitoring bridge."""
import json
import socket
import time
from http.client import HTTPException
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.request import urlopen


SLICE = Path('/sys/fs/cgroup/course.slice')


def probe(service):
    if service == 'logstash':
        with socket.create_connection(('127.0.0.1', 15044), timeout=0.6) as conn:
            # Docker's proxy may accept a connection and immediately close it.
            conn.settimeout(0.2)
            try:
                conn.recv(1, socket.MSG_PEEK)
            except socket.timeout:
                return True
            return False
    paths = {'kibana': '15601/shop/monitor/kibana/api/status',
             'elasticsearch': '19200/_cluster/health',
             'gateway': '18080/api/health'}
    with urlopen('http://127.0.0.1:' + paths[service], timeout=1 if service == 'gateway' else 2.8) as response:
        if service == 'gateway':
            return response.status == 200
        status = json.load(response)['status']
        if service == 'kibana':
            return status['overall']['level'] in ('available', 'degraded')
        return status in ('green', 'yellow')


def metrics():
    for service in ('gateway', 'kibana', 'elasticsearch', 'logstash'):
        start = time.monotonic()
        try:
            ok = probe(service)
        except (HTTPException, OSError, ValueError, KeyError, TypeError):
            ok = False
        yield f'quiet_service_up{{service="{service}"}} {int(ok)}'
        yield f'quiet_probe_duration_seconds{{service="{service}"}} {time.monotonic()-start:.5f}'
    for name in ('current', 'high', 'max'):
        limit = (SLICE / ('memory.' + name)).read_text().strip()
        if limit.isdigit():
            yield f'quiet_memory_{name}_bytes {limit}'
    for line in (SLICE / 'cpu.stat').read_text().splitlines():
        key, value = line.split()
        if key in ('usage_usec', 'throttled_usec'):
            yield f'quiet_cpu_{key[:-5]}_seconds_total {int(value)/1e6}'
    for line in Path('/proc/meminfo').read_text().splitlines():
        if line.startswith('MemAvailable:'):
            yield f'quiet_host_available_bytes {int(line.split()[1])*1024}'


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path != '/metrics' or not self.client_address[0].startswith('172.30.100.'):
            return self.send_error(404)
        body = ('\n'.join(metrics())+'\n').encode()
        self.send_response(200)
        self.send_header('Content-Type', 'text/plain; version=0.0.4; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


if __name__ == '__main__':
    HTTPServer(('172.30.100.1', 19108), Handler).serve_forever()
