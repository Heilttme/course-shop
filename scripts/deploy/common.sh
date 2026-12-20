#!/bin/bash
# Shared deployment functions; source from the component entrypoints.
set -euo pipefail
DEPLOY_ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)
cd "$DEPLOY_ROOT"
DRY_RUN=0
SKIP_BUILD=0
INIT_DB=0
EDGE=0
for argument in "$@"; do
 case "$argument" in
  --dry-run) DRY_RUN=1 ;;
  --skip-build) SKIP_BUILD=1 ;;
  --init-db) INIT_DB=1 ;;
  --edge) EDGE=1 ;;
  --help|-h)
   echo "Usage: bash ${0##*/} [--dry-run] [--skip-build] [--init-db] [--edge]"
   echo 'Full deployment: --skip-build reuses the local image; --init-db initializes schema/roles; --edge configures shared HTTPS routes.'
   exit 0 ;;
  *) echo "Unknown deployment option: $argument" >&2; exit 2 ;;
 esac
done
run() {
 if (( DRY_RUN )); then printf '[dry-run] '; printf '%q ' "$@"; printf '\n'; else "$@"; fi
}
compose() { run docker compose "$@"; }
preflight() {
 if (( DRY_RUN )); then echo '[dry-run] Check Docker, resource limits and protected services; acquire deployment lock'; return; fi
 command -v docker >/dev/null
 command -v flock >/dev/null
 command -v timeout >/dev/null
 test -f .env || { echo 'Missing .env; deployment requires an already prepared server' >&2; exit 1; }
 if [[ "${QUIET_DESK_DEPLOY_LOCK:-}" != "$DEPLOY_ROOT/releases/deploy.lock" ]] || [[ "$(readlink /proc/$$/fd/9 2>/dev/null || true)" != "$QUIET_DESK_DEPLOY_LOCK" ]]; then
  mkdir -p releases
  exec 9>releases/deploy.lock
  flock -n 9 || { echo 'Another deployment is running' >&2; exit 1; }
  export QUIET_DESK_DEPLOY_LOCK="$DEPLOY_ROOT/releases/deploy.lock"
 fi
 docker info >/dev/null
 docker compose version >/dev/null
 docker compose config --quiet
 systemctl is-active --quiet course.slice
 test ! -f evidence/GUARD_TRIPPED.json || { echo 'Resolve the resource guardian event first' >&2; exit 1; }
 python3 - <<'PY'
from pathlib import Path
import shutil
memory = next(int(line.split()[1]) for line in Path('/proc/meminfo').read_text().splitlines() if line.startswith('MemAvailable:'))
if memory < 1400 * 1024:
    raise SystemExit('Deployment requires at least 1400 MiB of available RAM')
if shutil.disk_usage('.').free < 5 * 1024**3:
    raise SystemExit('Deployment requires at least 5 GiB of free disk space')
PY
 systemctl is-active --quiet course-guardian.service
 for unit in candy-replay-archive nginx openvpn-server@server openvpn-relay85 openvpn-relay94; do
  systemctl is-active --quiet "$unit" || { echo "Protected service is not active: $unit" >&2; exit 1; }
 done
 PROTECTED_STATE=$(systemctl show candy-replay-archive nginx openvpn-server@server openvpn-relay85 openvpn-relay94 -p MainPID -p NRestarts -p ActiveState)
}
verify_protected() {
 if (( DRY_RUN )); then return; fi
 test ! -f evidence/GUARD_TRIPPED.json || { echo 'Resource guardian tripped during deployment' >&2; return 1; }
 local current
 current=$(systemctl show candy-replay-archive nginx openvpn-server@server openvpn-relay85 openvpn-relay94 -p MainPID -p NRestarts -p ActiveState)
 [[ "$current" == "$PROTECTED_STATE" ]] || { echo 'Protected service state changed during deployment; inspect before continuing' >&2; return 1; }
}
finished() {
 verify_protected
 if (( DRY_RUN )); then echo "[dry-run] Planned: $1"; else echo "$1"; fi
}
wait_for() {
 local attempt
 if (( DRY_RUN )); then run "$@"; return; fi
 for attempt in {1..20}; do
  if timeout 12 "$@"; then return; fi
  sleep 2
 done
 echo "Readiness check failed: $1" >&2
 return 1
}
build_app() {
 if (( SKIP_BUILD )); then
  run docker image inspect quiet-desk:local >/dev/null
  echo 'Reusing quiet-desk:local'
  return
 fi
 if (( DRY_RUN )); then
  echo '[dry-run] Copy backend/Dockerfile, backend/requirements.txt and backend/app/ to a temporary build context'
  run env DOCKER_BUILDKIT=0 docker build --network host --cgroup-parent course.slice --memory 384m --cpu-quota 40000 -t quiet-desk:local '<temporary-build-context>'
  return
 fi
 local context result=0
 context=$(mktemp -d /tmp/quiet-desk-build.XXXXXX)
 cp backend/Dockerfile backend/requirements.txt "$context/"
 cp -a backend/app "$context/"
 DOCKER_BUILDKIT=0 docker build --network host --cgroup-parent course.slice --memory 384m --cpu-quota 40000 -t quiet-desk:local "$context" || result=$?
 rm -rf -- "$context"
 if (( result == 0 )); then verify_protected || result=$?; fi
 return "$result"
}
prepare_documents() {
 if (( DRY_RUN )); then run docker volume create quiet-desk_documents; return; fi
 if ! docker volume inspect quiet-desk_documents >/dev/null 2>&1; then
  docker volume create quiet-desk_documents >/dev/null
  docker run --rm --network none --memory 32m --pids-limit 24 --cgroup-parent course.slice -v quiet-desk_documents:/documents --entrypoint sh nginx:1.28-alpine -c 'chown 10001:10001 /documents; chmod 750 /documents'
 fi
}
current_image() {
 local container
 container=$(docker compose ps -a -q "$1")
 if [[ -n "$container" ]]; then docker inspect -f '{{.Image}}' "$container"; fi
}
restore_image() {
 local service="$1" image="$2" override result=0
 [[ -n "$image" ]] || { echo "No previous image for $service; manual recovery required" >&2; return 1; }
 override=$(mktemp "$DEPLOY_ROOT/releases/rollback.XXXXXX.yml")
 printf 'services:\n  %s:\n    image: %s\n' "$service" "$image" >"$override"
 docker compose -f compose.yml -f "$override" up -d --no-deps --pull never --force-recreate "$service" || result=$?
 rm -f -- "$override"
 bash scripts/firewall.sh || result=$?
 return "$result"
}
check_component() {
 case "$1" in
  api) wait_for docker compose exec -T api python -c 'import urllib.request; urllib.request.urlopen("http://127.0.0.1:8000/api/health", timeout=3).read()' ;;
  worker) wait_for docker compose exec -T worker python -c 'from app.common import broker, QUEUE; c,ch=broker(); q=ch.queue_declare(queue=QUEUE, passive=True); assert q.method.consumer_count > 0, "Worker is not consuming"; c.close()' ;;
 esac
}
deploy_app() {
 local service="$1" previous=''
 if (( ! DRY_RUN )); then previous=$(current_image "$service"); fi
 build_app
 prepare_documents
 local result=0
 compose up -d --no-deps --pull never --force-recreate "$service" || result=$?
 run bash scripts/firewall.sh || result=$?
 if (( result == 0 )); then check_component "$service" || result=$?; fi
 if (( result != 0 )); then
  echo "$service deployment failed; restoring its previous image" >&2
  if restore_image "$service" "$previous"; then
   check_component "$service" || echo 'Previous image restored, but readiness still fails' >&2
  else
   echo 'Automatic rollback failed; manual recovery required' >&2
  fi
  return 1
 fi
 finished "$service deployment verified"
}
