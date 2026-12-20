#!/bin/bash
set -euo pipefail
source "$(dirname -- "$0")/deploy/common.sh"
preflight
compose up -d --no-deps --pull never postgres
wait_for docker compose exec -T postgres sh -c 'pg_isready -U "$POSTGRES_USER" -d "$POSTGRES_DB"'
if (( INIT_DB )); then run python3 scripts/db-init.py; fi
finished 'PostgreSQL deployment verified; existing volume retained'
