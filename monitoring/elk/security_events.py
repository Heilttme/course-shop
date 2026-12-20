"""Export counts from indexed WAF events and receive Alertmanager notifications."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from urllib.request import Request, urlopen

ELASTIC = 'http://elasticsearch:9200'
INDEX = 'quiet-desk-logs-*'
COMPONENTS = {
    'elasticsearch': f'{ELASTIC}/_cluster/health',
    'logstash': 'http://logstash:9600/_node/stats/pipelines/main',
    'kibana': 'http://kibana:5601/api/status',
}


def indexed_events():
    query = {
        'size': 0,
        'query': {'range': {'@timestamp': {'gte': 'now-2m'}}},
        'aggs': {'events': {'filters': {'filters': {
            'denied': {'terms': {'shop_http.reason': ['rate_limit', 'ip_acl', 'method', 'media_type']}},
            'failed': {'range': {'shop_http.status': {'gte': 500}}},
        }}}},
    }
    request = Request(f'{ELASTIC}/{INDEX}/_search?allow_no_indices=true',
                      json.dumps(query).encode(), {'Content-Type': 'application/json'})
    with urlopen(request, timeout=3) as response:
        return json.load(response)['aggregations']['events']['buckets']


def stack_metrics():
    lines = ['# HELP shop_log_component_up Elastic Stack component responding to its health API.',
             '# TYPE shop_log_component_up gauge']
    for service, url in COMPONENTS.items():
        try:
            with urlopen(url, timeout=1) as response:
                status = json.load(response)
            if service == 'elasticsearch':
                healthy = status['status'] in ('green', 'yellow')
            elif service == 'logstash':
                healthy = 'main' in status['pipelines']
            else:
                healthy = status['status']['overall']['level'] == 'available'
        except (OSError, KeyError, ValueError):
            healthy = False
        lines.append(f'shop_log_component_up{{component="{service}"}} {int(healthy)}')
    return ('\n'.join(lines) + '\n').encode()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def send(self, status, body=b''):
        self.send_response(status)
        self.send_header('Content-Type', 'text/plain; version=0.0.4; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        if body:
            self.wfile.write(body)

    def do_GET(self):
        if self.path == '/stack-metrics':
            self.send(200, stack_metrics())
            return
        if self.path != '/metrics':
            self.send(404)
            return
        try:
            buckets = indexed_events()
        except (OSError, KeyError, ValueError):
            self.send(503)
            return
        output = ['# HELP shop_security_events_last_2m WAF events indexed in Elasticsearch in the past two minutes.',
                  '# TYPE shop_security_events_last_2m gauge']
        for event, result in sorted(buckets.items()):
            output.append(f'shop_security_events_last_2m{{event="{event}"}} {result["doc_count"]}')
        self.send(200, ('\n'.join(output) + '\n').encode())

    def do_POST(self):
        if self.path != '/alerts':
            self.send(404)
            return
        try:
            length = int(self.headers.get('Content-Length', 0))
            if not 0 < length <= 65536:
                self.send(413)
                return
            alerts = json.loads(self.rfile.read(length))['alerts']
            events = [{
                'name': alert['labels']['alertname'],
                'severity': alert['labels']['severity'],
                'state': alert['status'],
                'started_at': alert['startsAt'],
            } for alert in alerts]
        except (TypeError, KeyError, ValueError):
            self.send(400)
            return
        for event in events:
            print(json.dumps(event), flush=True)
        self.send(204)


if __name__ == '__main__':
    ThreadingHTTPServer(('', 9110), Handler).serve_forever()
