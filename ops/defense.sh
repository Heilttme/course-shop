#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
export QUIET_DESK_ROOT="$PWD"
export QUIET_DESK_ENV_FILE="$PWD/secrets/defense/shop.env"
export COMPOSE_ENV_FILES="$QUIET_DESK_ENV_FILE"
export COMPOSE_FILE=compose.yml:compose.ha.yml:compose.defense.yml
export COMPOSE_PROJECT_NAME=quiet-desk-defense
export QUIET_DESK_CGROUP_PARENT=
export QUIET_DESK_DOCKER=docker
export SHOP_BASE=https://localhost:18443/shop
export SHOP_CA="$PWD/secrets/defense/ca/root.crt"

firewall() {
    if [[ "$(uname -s)" == Darwin ]]; then
        colima ssh -- sudo bash -s -- defense < ops/firewall.sh
    else
        sudo bash ops/firewall.sh defense
    fi
}

case "${1:-}" in
    up)
        mkdir -p secrets/defense/tls
        python3 - <<'PY'
from ipaddress import ip_network
from os import environ
from pathlib import Path
from secrets import token_hex

path = Path(environ['QUIET_DESK_ENV_FILE'])
if not path.exists():
    settings = {name: token_hex(24) for name in (
        'API_DB_PASSWORD', 'WORKER_DB_PASSWORD', 'METRICS_DB_PASSWORD', 'POSTGRES_PASSWORD',
        'RABBITMQ_DEFAULT_PASS', 'RABBITMQ_ERLANG_COOKIE', 'ADMIN_PASSWORD', 'GRAFANA_PASSWORD'
    )}
    settings.update(ADMIN_EMAIL='admin@example.test', PUBLIC_ORIGIN='https://localhost:18443',
                    REDIS_URL='redis://redis:6379/0', AMQP_URL='amqp://shop:' + settings['RABBITMQ_DEFAULT_PASS'] + '@rabbit:5672/%2F')
    settings['AMQP_URLS'] = settings['AMQP_URL']
    settings['DATABASE_URL'] = f'postgresql://shop_api:{settings["API_DB_PASSWORD"]}@postgres:5432/shop'
    settings['WORKER_DATABASE_URL'] = f'postgresql://shop_worker:{settings["WORKER_DB_PASSWORD"]}@postgres:5432/shop'
    with path.open('x') as out:
        out.writelines(f'{key}={value}\n' for key, value in settings.items())
settings = dict(line.split('=', 1) for line in path.read_text().splitlines() if '=' in line)
if 'PG_REPLICATION_PASSWORD' not in settings:
    with path.open('a') as out:
        out.write(f'PG_REPLICATION_PASSWORD={token_hex(24)}\n')
acl = path.parent / 'tls/admin-cidrs.conf'
cidrs = environ.get('SHOP_ADMIN_CIDRS')
if cidrs is not None or not acl.exists():
    allowed = cidrs if cidrs is not None else '172.30.95.1/32,172.30.95.20/32,127.0.0.1/32'
    acl.write_text(''.join(f'{ip_network(cidr.strip(), strict=True)} 1;\n' for cidr in allowed.split(',') if cidr.strip()))
PY
        bash ops/defense/cert.sh
        docker build -t quiet-desk-defense:local .
        docker build -t quiet-desk-defense-web:local -f ops/defense/web/Dockerfile .
        docker build -t quiet-desk-patroni:local -f ops/defense/postgres/Dockerfile .
        docker compose up -d --wait elasticsearch
        docker compose exec -T elasticsearch curl -fsS -X PUT http://localhost:9200/_ilm/policy/quiet-desk-retention \
            -H 'Content-Type: application/json' --data-binary @- < ops/defense/elk/index-policy.json
        docker compose exec -T elasticsearch curl -fsS -X PUT http://localhost:9200/_index_template/quiet-desk-logs \
            -H 'Content-Type: application/json' --data-binary @- < ops/defense/elk/index-template.json
        printf '\n'
        docker compose up -d --wait logstash
        python3 ops/defense/migrate-db.py
        docker compose up -d --wait etcd
        if [[ -z "$(docker compose exec -T etcd etcdctl get /quiet-desk/quiet-desk-postgres/initialize --print-value-only)" ]]; then
            docker compose up -d --wait --wait-timeout 120 postgres
        fi
        docker compose up -d --wait --wait-timeout 180 etcd postgres standby
        python3 ops/db-init.py
        docker compose up -d --wait --wait-timeout 120
        docker compose exec -T waf openresty -c /etc/quiet-desk/nginx.conf -s reload
        firewall
        ;;
    firewall)
        firewall
        ;;
    rotate-tls)
        bash ops/defense/cert.sh rotate
        docker compose exec -T waf openresty -c /etc/quiet-desk/nginx.conf -t
        docker compose exec -T waf openresty -c /etc/quiet-desk/nginx.conf -s reload
        ;;
    course|acceptance|database|broker|backup)
        case "$1" in
            course) python3 tests/course.py ;;
            acceptance) python3 tests/acceptance.py ;;
            database) python3 ops/failover-db.py ;;
            broker) python3 ops/failover-broker.py ;;
            backup) python3 ops/backup.py ;;
        esac
        ;;
    compose)
        shift
        docker compose "$@"
        ;;
    *)
        printf '%s\n' 'Usage: bash ops/defense.sh {up|firewall|rotate-tls|course|acceptance|database|broker|backup|compose ...}' >&2
        exit 2
        ;;
esac
