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
        colima ssh -- sudo bash -s -- defense < scripts/firewall.sh
    else
        sudo bash scripts/firewall.sh defense
    fi
}

case "${1:-}" in
    up)
        docker compose build
        docker compose up -d
        ;;
    firewall)
        firewall
        ;;
    rotate-tls)
        bash api-gw-proxy/tls/cert.sh rotate
        docker compose exec -T waf openresty -c /etc/quiet-desk/nginx.conf -t
        docker compose exec -T waf openresty -c /etc/quiet-desk/nginx.conf -s reload
        ;;
    course|acceptance|database|broker|backup)
        case "$1" in
            course) python3 scripts/tests/course.py ;;
            acceptance) python3 scripts/tests/acceptance.py ;;
            database) python3 scripts/failover-db.py ;;
            broker) python3 scripts/failover-broker.py ;;
            backup) python3 scripts/backup.py ;;
        esac
        ;;
    compose)
        shift
        docker compose "$@"
        ;;
    *)
        printf '%s\n' 'Usage: bash scripts/defense.sh {up|firewall|rotate-tls|course|acceptance|database|broker|backup|compose ...}' >&2
        exit 2
        ;;
esac
