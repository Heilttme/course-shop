#!/usr/bin/env python3
"""Manage only the shop routes in the existing shared HTTPS virtual host."""
import os
from pathlib import Path
import re
import stat
import subprocess
import tempfile

TARGET = Path('/etc/nginx/sites-enabled/candy-replay-archive.conf').resolve()
ZONES = Path('/etc/nginx/conf.d/quiet-desk-limits.conf')
SHOP_ROUTES = '''    location = /shop { return 302 /shop/; }
    location ^~ /shop/api/ {
        limit_req zone=quiet_desk burst=12 nodelay;
        limit_req_status 429;
        limit_conn quiet_desk_connections 8;
        proxy_pass http://127.0.0.1:18080/api/;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-Proto https;
        proxy_set_header Connection "";
        proxy_connect_timeout 2s;
        proxy_read_timeout 15s;
        proxy_send_timeout 15s;
        client_max_body_size 16k;
    }
    location ^~ /shop/ {
        limit_req zone=quiet_desk_static burst=40 nodelay;
        limit_req_status 429;
        limit_conn quiet_desk_static_connections 24;
        proxy_pass http://127.0.0.1:18080/;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-Proto https;
        proxy_set_header Connection "";
        proxy_connect_timeout 2s;
        proxy_read_timeout 15s;
        proxy_send_timeout 15s;
        client_max_body_size 16k;
    }
'''
# Only this internal subrequest receives the shop session.
SHOP_ROUTES += '''    location = /shop/_monitor_auth {
        internal;
        proxy_pass http://127.0.0.1:18080/api/admin/users?after=2147483647;
        proxy_method GET;
        proxy_pass_request_body off;
        proxy_pass_request_headers off;
        proxy_set_header Content-Length "";
        proxy_set_header Host $host;
        proxy_set_header Cookie "shop_session=$cookie_shop_session";
        proxy_connect_timeout 2s;
        proxy_read_timeout 5s;
    }
'''
for panel, port in [('grafana', 13000), ('prometheus', 19090), ('alertmanager', 19093), ('kibana', 15601)]:
    path = f'/shop/monitor/{panel}/'
    upstream = '/' if panel == 'grafana' else path
    SHOP_ROUTES += '''    location ^~ PATH {
        auth_request /shop/_monitor_auth;
        error_page 401 =302 https://15073.koara.live/shop/;
        if ($http_origin !~ "^($|https://15073[.]koara[.]live$)") { return 403; }
        proxy_pass http://127.0.0.1:PORTUPSTREAM;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-Proto https;
        proxy_set_header X-Forwarded-Host $host;
        proxy_set_header X-Forwarded-For $remote_addr;
        proxy_set_header Cookie "";
        proxy_set_header Authorization "";
        proxy_set_header X-WEBAUTH-USER "";
        proxy_set_header Upgrade $quiet_monitor_upgrade;
        proxy_set_header Connection $quiet_monitor_connection;
        proxy_hide_header Set-Cookie;
        proxy_hide_header Cache-Control;
        add_header Cache-Control "private, no-store" always;
        add_header Strict-Transport-Security "max-age=86400" always;
        add_header X-Content-Type-Options nosniff always;
        add_header X-Frame-Options SAMEORIGIN always;
        add_header Referrer-Policy no-referrer always;
        proxy_connect_timeout 3s;
        proxy_read_timeout 60s;
        client_max_body_size 2m;
    }
'''.replace('PATH', path).replace('PORTUPSTREAM', str(port) + upstream)
ZONE_CONFIG = '''map $http_upgrade $quiet_monitor_upgrade {
    default "";
    ~*^websocket$ websocket;
}
map $quiet_monitor_upgrade $quiet_monitor_connection {
    default "";
    websocket upgrade;
}
limit_req_zone $binary_remote_addr zone=quiet_desk:1m rate=5r/s;
limit_conn_zone $binary_remote_addr zone=quiet_desk_connections:1m;
limit_req_zone $binary_remote_addr zone=quiet_desk_static:1m rate=20r/s;
limit_conn_zone $binary_remote_addr zone=quiet_desk_static_connections:1m;
'''


def without_shop_routes(source):
    ranges = []
    pattern = r'(?m)^    location (?:= /shop(?:/_monitor_auth)?|\^~ /shop(?:/api|/monitor/(?:grafana|prometheus|alertmanager|kibana))?/) \{'
    for match in re.finditer(pattern, source):
        depth = 0
        for position in range(source.index('{', match.start()), len(source)):
            if source[position] == '{':
                depth += 1
            elif source[position] == '}':
                depth -= 1
                if depth == 0:
                    end = position + 1
                    if end < len(source) and source[end] == '\n':
                        end += 1
                    ranges.append((match.start(), end))
                    break
        else:
            raise RuntimeError('Unbalanced shop location; no configuration was changed')
    for begin, end in reversed(ranges):
        source = source[:begin] + source[end:]
    return source


def configured_source(before):
    untouched = without_shop_routes(before)
    anchor = '    location / {\n        limit_req zone=candy_archive'
    if untouched.count(anchor) != 1:
        raise RuntimeError('Expected shared archive route was not found; no configuration was changed')
    after = untouched.replace(anchor, SHOP_ROUTES + anchor, 1)
    assert without_shop_routes(after) == untouched
    return after


def replace_file(path, value, mode):
    descriptor, temporary = tempfile.mkstemp(dir=path.parent, prefix='.quiet-desk-')
    try:
        with os.fdopen(descriptor, 'w') as output:
            output.write(value)
        os.chmod(temporary, mode)
        os.replace(temporary, path)
    finally:
        if Path(temporary).exists():
            Path(temporary).unlink()


def main():
    before = TARGET.read_text()
    previous_zones = ZONES.read_text() if ZONES.exists() else None
    mode = stat.S_IMODE(TARGET.stat().st_mode)
    after = configured_source(before)
    if after == before and previous_zones == ZONE_CONFIG:
        print('Shop API/static limits already configured')
        return
    release = Path('/opt/quiet-desk/releases')
    release.mkdir(exist_ok=True)
    backup = release / 'edge-before-monitoring.conf'
    if not backup.exists():
        backup.write_text(before)
        backup.chmod(0o600)
    if TARGET.read_text() != before:
        raise RuntimeError('The shared configuration changed concurrently; no configuration was changed')
    try:
        replace_file(TARGET, after, mode)
        replace_file(ZONES, ZONE_CONFIG, 0o644)
        checked = subprocess.run(['nginx', '-t'], capture_output=True, text=True)
        if checked.returncode:
            raise RuntimeError('Nginx configuration validation failed')
        subprocess.run(['systemctl', 'reload', 'nginx'], check=True)
    except Exception:
        replace_file(TARGET, before, mode)
        if previous_zones is not None:
            replace_file(ZONES, previous_zones, 0o644)
        elif ZONES.exists():
            ZONES.unlink()
        raise
    print('Shop API/static limits configured; all other routes preserved')


if __name__ == '__main__':
    main()
