#!/bin/bash
set -euo pipefail
cd /opt/quiet-desk
install -d -m 0700 secrets
python3 - <<'PY'
import secrets,pathlib
p=pathlib.Path('.env')
if not p.exists():
 db=secrets.token_hex(20);mq=secrets.token_hex(20);admin=secrets.token_urlsafe(18)
 env={'POSTGRES_USER':'shop','POSTGRES_PASSWORD':db,'POSTGRES_DB':'shop','RABBITMQ_DEFAULT_USER':'shop','RABBITMQ_DEFAULT_PASS':mq,'DATABASE_URL':f'postgresql://shop:{db}@postgres:5432/shop','REDIS_URL':'redis://redis:6379/0','AMQP_URL':f'amqp://shop:{mq}@rabbit:5672/%2F','ADMIN_EMAIL':'admin@quietdesk.local','ADMIN_PASSWORD':admin,'PUBLIC_ORIGIN':'https://15073.koara.live'}
 p.write_text('\n'.join(f'{k}={v}' for k,v in env.items())+'\n');p.chmod(0o600)
 pathlib.Path('secrets/admin.txt').write_text('Email: '+env['ADMIN_EMAIL']+'\nPassword: '+admin+'\n')
 pathlib.Path('secrets/admin.txt').chmod(0o600)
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
for image in postgres:16-alpine redis:7-alpine rabbitmq:4.1-alpine nginx:1.28-alpine python:3.12-slim; do
 ./docker pull "$image"
done
mkdir -p build-src
cp backend/Dockerfile backend/requirements.txt build-src/
cp -a backend/app build-src/
DOCKER_BUILDKIT=0 ./docker build --network host --cgroup-parent course.slice --memory 384m --cpu-quota 40000 -t quiet-desk:local build-src
