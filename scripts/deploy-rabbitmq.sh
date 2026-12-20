#!/bin/bash
set -euo pipefail
source "$(dirname -- "$0")/deploy/common.sh"
preflight
compose up -d --no-deps --pull never rabbit
wait_for docker compose exec -T rabbit rabbitmq-diagnostics -q check_running
wait_for docker compose exec -T rabbit rabbitmq-diagnostics -q check_port_connectivity
finished 'RabbitMQ deployment verified; existing volume retained'
