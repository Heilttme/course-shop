#!/bin/bash
set -euo pipefail
cd /opt/quiet-desk
install -d -m 0700 secrets
python3 - <<'PY'
import secrets,pathlib
p=pathlib.Path('.env')
env=dict(line.split('=',1) for line in p.read_text().splitlines() if '=' in line) if p.exists() else {}
for key in ('POSTGRES_PASSWORD','API_DB_PASSWORD','WORKER_DB_PASSWORD','METRICS_DB_PASSWORD','PG_REPLICATION_PASSWORD','RABBITMQ_DEFAULT_PASS','RABBITMQ_ERLANG_COOKIE','ADMIN_PASSWORD'):
    env.setdefault(key,secrets.token_hex(24))
env.setdefault('ADMIN_EMAIL','admin@quietdesk.local')
env.setdefault('PUBLIC_ORIGIN','https://15073.koara.live')
p.write_text(''.join(f'{k}={v}\n' for k,v in env.items()));p.chmod(0o600)

PY
install -d /opt/quiet-desk/cli-plugins
if [ ! -f cli-plugins/docker-compose ]; then
 curl -fL --retry 2 --limit-rate 4M https://github.com/docker/compose/releases/download/v2.39.4/docker-compose-linux-x86_64 -o cli-plugins/docker-compose
 chmod +x cli-plugins/docker-compose
fi
cat > /opt/quiet-desk/docker <<'WRAP'
#!/bin/sh
export DOCKER_HOST=unix:///run/quiet-desk-docker.sock
export DOCKER_CONFIG=/opt/quiet-desk
export DOCKER_BUILDKIT=${DOCKER_BUILDKIT:-0}
exec /opt/quiet-desk/bin/docker "$@"
WRAP
chmod +x docker
cat > /etc/systemd/system/course-guardian.service <<'UNIT'
[Unit]
Description=Protect existing Roblox and VPN services from course workload
After=network.target
[Service]
ExecStart=/usr/bin/python3 /opt/quiet-desk/scripts/guardian.py
Restart=on-failure
RestartSec=10
MemoryMax=48M
CPUQuota=5%
Nice=10
[Install]
WantedBy=multi-user.target
UNIT
systemctl daemon-reload
systemctl enable --now course-guardian
./docker compose version
for pair in front:91 data:92 cache:93 events:94; do
 name=${pair%%:*}
 subnet=${pair##*:}
 ./docker network inspect "quiet-desk_$name" >/dev/null 2>&1 || ./docker network create --subnet "172.30.$subnet.0/24" "quiet-desk_$name"
done
./docker network inspect quiet-desk_coordination >/dev/null 2>&1 || ./docker network create --internal quiet-desk_coordination
./docker volume create quiet-desk_documents
./docker run --rm --network none --memory 32m --pids-limit 24 --cgroup-parent course.slice -v quiet-desk_documents:/documents --entrypoint sh nginx:1.28-alpine -c 'chown 10001:10001 /documents; chmod 750 /documents'
