#!/bin/bash
set -euo pipefail
source "$(dirname -- "$0")/deploy/common.sh"
preflight
compose up -d --no-deps --pull never redis
wait_for docker compose exec -T redis sh -c 'test "$(redis-cli ping)" = PONG'
finished 'Redis deployment verified'
