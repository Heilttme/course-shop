#!/bin/bash
set -euo pipefail
source "$(dirname -- "$0")/deploy/common.sh"
preflight
previous_api=''
previous_worker=''
if (( ! DRY_RUN )); then
 previous_api=$(current_image api)
 previous_worker=$(current_image worker)
fi
application_started=0
rollback_applications() {
 local result=$?
 trap - EXIT
 if (( result != 0 && application_started )); then
  echo 'Full deployment failed; restoring previous API and worker images' >&2
  restore_image api "$previous_api" || true
  restore_image worker "$previous_worker" || true
 fi
 exit "$result"
}
trap rollback_applications EXIT
flags=()
if (( DRY_RUN )); then flags+=(--dry-run); fi
postgres_flags=("${flags[@]}")
if (( INIT_DB )); then postgres_flags+=(--init-db); fi
bash scripts/deploy-postgres.sh "${postgres_flags[@]}"
bash scripts/deploy-redis.sh "${flags[@]}"
bash scripts/deploy-rabbitmq.sh "${flags[@]}"
# Build once; component scripts reuse exactly this image in this deployment.
build_app
application_started=1
bash scripts/deploy-api.sh "${flags[@]}" --skip-build
bash scripts/deploy-worker.sh "${flags[@]}" --skip-build
frontend_flags=("${flags[@]}")
if (( EDGE )); then frontend_flags+=(--edge); fi
bash scripts/deploy-frontend.sh "${frontend_flags[@]}"
finished 'Full deployment verified'
