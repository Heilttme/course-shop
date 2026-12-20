#!/bin/bash
set -euo pipefail
source "$(dirname -- "$0")/deploy/common.sh"
preflight
compose up -d --no-deps --pull never rabbit
rabbit_ctl_args="+S 1:1 +A 1 +SDcpu 1 +SDio 1"
wait_for docker compose exec -T --user rabbitmq -e "RABBITMQ_CTL_ERL_ARGS=$rabbit_ctl_args" rabbit rabbitmq-diagnostics -q check_running
wait_for docker compose exec -T --user rabbitmq -e "RABBITMQ_CTL_ERL_ARGS=$rabbit_ctl_args" rabbit rabbitmq-diagnostics -q check_port_connectivity
finished 'RabbitMQ deployment verified; existing volume retained'
