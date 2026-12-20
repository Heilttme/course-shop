"""Set up inputs and query indexed events on the loopback-only dashboards."""
import base64
import json
from pathlib import Path
import sqlite3
import ssl
import sys
import time
from urllib.parse import urlencode
from urllib.request import Request, urlopen

ENV = dict(line.split('=', 1) for line in Path('monitor.env').read_text().splitlines() if '=' in line)
REQUIRED = {'api','api2','web','worker','rabbit','redis','postgres','standby','etcd','haproxy','alerts'}


def api(name, path, payload=None, method=None):
    ctx = None
    headers = {'Accept':'application/json','Content-Type':'application/json','X-Requested-By':'course-journal'}
    base = {'graylog':'http://127.0.0.1:19000/api', 'splunk':'https://127.0.0.1:18089',
            'elk':'http://127.0.0.1:19200', 'kibana':'http://127.0.0.1:15601/shop/monitor/kibana'}[name]
    if name in ('graylog','splunk'):
        secret = 'admin:' + ENV[name.upper() + '_PASSWORD']
        headers['Authorization'] = 'Basic ' + base64.b64encode(secret.encode()).decode()
    if name == 'splunk':
        ctx = ssl.create_default_context(cafile='splunk-ca.pem')
        ctx.check_hostname = False
        headers['Content-Type'] = 'application/x-www-form-urlencoded'
        data = urlencode(payload).encode() if payload else None
    else:
        data = json.dumps(payload).encode() if payload else None
    if name == 'kibana':
        headers['kbn-xsrf'] = 'true'
    with urlopen(Request(base + path, data, headers, method=method), context=ctx, timeout=30) as resp:
        body = resp.read()
        if name == 'splunk' and payload:
            return [json.loads(line)['result'] for line in body.splitlines() if 'result' in json.loads(line)]
        return json.loads(body) if body else {}


def setup(name):
    if name == 'graylog':
        inputs = api(name, '/system/inputs')['inputs']
        if not any(item['title']=='Quiet Desk' for item in inputs):
            api(name, '/system/inputs', {'title':'Quiet Desk','type':'org.graylog2.inputs.gelf.http.GELFHttpInput',
                'global':True,'configuration':{'bind_address':'0.0.0.0','port':12203,
                'recv_buffer_size':1048576,'number_worker_threads':1,'tls_enable':False,
                'enable_cors':False,'max_chunk_size':65536,'decompress_size_limit':8388608}})
    elif name == 'splunk':
        api(name, '/services/server/info?output_mode=json')
    elif name == 'elk':
        assert api(name,'/_cluster/health')['status'] in ['green','yellow']
        api(name,'/_ilm/policy/quiet-shop',{'policy':{'phases':{'delete':{'min_age':'14d','actions':{'delete':{}}}}}},'PUT')
        api(name,'/_index_template/quiet-shop',{'index_patterns':['quiet-shop-*'],'template':{'settings':{'number_of_replicas':0,'index.lifecycle.name':'quiet-shop'}}},'PUT')
    elif name == 'kibana':
        assert api(name,'/api/status')['status']['overall']['level']=='available'
        if not any(v['title']=='quiet-shop-*' for v in api(name,'/api/data_views')['data_view']):
            api(name,'/api/data_views/data_view',{'data_view':{'title':'quiet-shop-*','timeFieldName':'@timestamp'}})
        return
    else:
        raise ValueError(name)
    Path(name+'.enabled').touch()


def results(name):
    if name=='splunk':
        rows = api(name,'/services/search/jobs/export',{'search':'search index=main source="quiet-desk" | stats count by host',
                 'earliest_time':'-7d','output_mode':'json'})
        return {r['host']:int(r['count']) for r in rows}
    if name=='graylog':
        query = urlencode({'query':'component:*','range':604800,'limit':5000,'fields':'component'})
        rows = api(name, '/search/universal/relative?' + query)['messages']
        counts = {}
        for r in rows:
            k = r['message']['component']
            counts[k] = counts.get(k,0)+1
        return counts
    data = api('elk','/quiet-shop-*/_search',{'size':0,'aggs':{'sources':{'terms':{'field':'component.keyword','size':32}}}})
    return {x['key']:x['doc_count'] for x in data['aggregations']['sources']['buckets']}


if __name__ == '__main__':
    action, name = sys.argv[1:]
    if action=='setup':
        setup(name)
        print(name, 'ready')
    elif action=='verify':
        with sqlite3.connect('journal.db') as db:
            cursor = db.execute('SELECT last_id FROM cursor WHERE name=?', (name,)).fetchone()
            if not cursor or cursor[0] < db.execute("SELECT max(id) FROM events WHERE component='alerts'").fetchone()[0]:
                raise SystemExit('Waiting for event delivery')
        counts = results(name)
        print(name,counts)
        assert REQUIRED <= set(counts) and min(counts.values()) > 0
        Path(name+'.proof.json').write_text(json.dumps({'checked':time.time(),'counts':counts},indent=2))
