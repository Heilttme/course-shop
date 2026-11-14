#!/bin/bash
set -euo pipefail
cd /opt/quiet-desk
./docker volume create quiet-desk_documents >/dev/null
./docker run --rm --network none --memory 32m --pids-limit 24 --cgroup-parent course.slice -v quiet-desk_documents:/documents --entrypoint sh nginx:1.28-alpine -c 'chown 10001:10001 /documents; chmod 750 /documents'
python3 ops/db-init.py
./docker compose up -d
for i in $(seq 1 45); do
 if curl -fsS --max-time 3 http://127.0.0.1:18080/api/health; then break; fi
 sleep 2
done
curl -fsS --max-time 5 http://127.0.0.1:18080/api/health
bash ops/firewall.sh
python3 ops/edge-shop.py
for i in $(seq 1 15); do
 if curl -fsS --max-time 5 https://15073.koara.live/shop/api/health; then exit 0; fi
 sleep 1
done
exit 1
