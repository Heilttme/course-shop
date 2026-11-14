#!/bin/bash
set -euo pipefail
cd /opt/quiet-desk
python3 - <<'PY'
from pathlib import Path
memory = {l.split(':')[0]: int(l.split()[1]) for l in Path('/proc/meminfo').read_text().splitlines() if l.split()[1].isdigit()}
assert memory['MemAvailable'] >= 1400 * 1024, 'Not enough spare RAM for a release'
assert not Path('evidence/GUARD_TRIPPED.json').exists(), 'Resolve the resource guardian event first'
PY
previous="quiet-desk:before-$(date -u +%Y%m%dT%H%M%SZ)"
./docker tag quiet-desk:local "$previous"
mkdir -p build-src
cp Dockerfile requirements.txt build-src/
cp -a app build-src/
if ! DOCKER_BUILDKIT=0 ./docker build --network host --cgroup-parent course.slice --memory 384m --cpu-quota 40000 -t quiet-desk:local build-src; then
 exit 1
fi
./docker compose up -d --no-deps api worker
bash ops/firewall.sh
for attempt in $(seq 1 45); do
 if curl --fail --silent --max-time 3 http://127.0.0.1:18080/api/health; then
  echo
  echo 'Build and deployment verified; rollback image:' "$previous"
  exit 0
 fi
 sleep 1
done
./docker tag "$previous" quiet-desk:local
./docker compose up -d --no-deps api worker
bash ops/firewall.sh
echo 'Release failed; previous application image restored' >&2
exit 1
