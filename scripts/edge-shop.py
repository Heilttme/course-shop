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
ZONE_CONFIG = '''limit_req_zone $binary_remote_addr zone=quiet_desk:1m rate=5r/s;
limit_conn_zone $binary_remote_addr zone=quiet_desk_connections:1m;
limit_req_zone $binary_remote_addr zone=quiet_desk_static:1m rate=20r/s;
limit_conn_zone $binary_remote_addr zone=quiet_desk_static_connections:1m;
'''


def without_shop_routes(source):
    ranges = []
    pattern = r'(?m)^    location (?:= /shop|\^~ /shop(?:/api)?/) \{'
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
    backup = release / 'edge-before-static-split.conf'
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
