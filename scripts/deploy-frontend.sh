#!/bin/bash
set -euo pipefail
source "$(dirname -- "$0")/deploy/common.sh"
preflight
# Validate the mounted configuration before replacing the running web container.
if (( DRY_RUN )); then
 compose exec -T web nginx -t
elif [[ -n "$(docker compose ps -q web)" ]]; then
 compose exec -T web nginx -t
else
 compose run --rm --no-deps --pull never web nginx -t
fi
compose up -d --no-deps --pull never --force-recreate web
run bash scripts/firewall.sh
wait_for curl -fsS --max-time 5 -o /dev/null http://127.0.0.1:18080/
wait_for curl -fsS --max-time 5 -o /dev/null http://127.0.0.1:18080/api/health
if (( EDGE )); then run python3 scripts/edge-shop.py; fi
wait_for curl -fsS --max-time 5 -o /dev/null https://15073.koara.live/shop/api/health
finished 'Frontend deployment verified'
