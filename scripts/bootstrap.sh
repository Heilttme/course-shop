#!/bin/bash
set -euo pipefail
install -d -m 0750 /opt/quiet-desk /opt/quiet-desk/evidence /opt/quiet-desk/bin
python3 - <<'PY'
import subprocess,json,pathlib,hashlib,time
units=['candy-replay-archive','nginx','openvpn-server@server','openvpn-relay85','openvpn-relay94']
state={u:subprocess.check_output(['systemctl','show',u,'-p','MainPID','-p','NRestarts','-p','ActiveState','-p','ActiveEnterTimestampMonotonic'],text=True) for u in units}
state['firewall_sha256']=hashlib.sha256(subprocess.check_output(['iptables-save'])).hexdigest()
state['vpn_config_sha256']=hashlib.sha256(pathlib.Path('/etc/openvpn/server/server.conf').read_bytes()).hexdigest()
state['nginx_conf']=pathlib.Path('/etc/nginx/sites-enabled/candy-replay-archive.conf').read_text()
state['time']=time.time()
pathlib.Path('/opt/quiet-desk/evidence/baseline.json').write_text(json.dumps(state,indent=2))
PY
cat > /etc/systemd/system/course.slice <<'UNIT'
[Unit]
Description=Resource ceiling for the course shop
[Slice]
CPUAccounting=yes
MemoryAccounting=yes
CPUQuota=80%
CPUWeight=10
IOWeight=10
IOReadBandwidthMax=/dev/vda 8M
IOWriteBandwidthMax=/dev/vda 4M
MemoryHigh=1700M
MemoryMax=2100M
TasksMax=768
UNIT
if [ ! -x /opt/quiet-desk/bin/docker ]; then
 curl -fL --retry 2 --max-time 180 --limit-rate 6M https://download.docker.com/linux/static/stable/x86_64/docker-28.3.3.tgz -o /opt/quiet-desk/docker.tgz
 tar -xzf /opt/quiet-desk/docker.tgz --strip-components=1 -C /opt/quiet-desk/bin
 rm /opt/quiet-desk/docker.tgz
fi
cat > /opt/quiet-desk/daemon.json <<'JSON'
{
 "data-root":"/opt/quiet-desk/docker-data",
 "exec-root":"/run/quiet-desk-docker",
 "pidfile":"/run/quiet-desk-docker.pid",
 "hosts":["unix:///run/quiet-desk-docker.sock"],
 "iptables":false,"ip6tables":false,"ip-forward":false,"ip-masq":false,"bridge":"none",
 "userland-proxy":true,"cgroup-parent":"course.slice",
 "log-driver":"local","log-opts":{"max-size":"5m","max-file":"2"},
 "default-ulimits":{"nofile":{"Name":"nofile","Soft":4096,"Hard":8192}},
 "max-concurrent-downloads":1
}
JSON
cat > /etc/systemd/system/course-docker.service <<'UNIT'
[Unit]
Description=Isolated Docker for the course shop
After=network-online.target candy-replay-archive.service nginx.service openvpn-server@server.service openvpn-relay85.service openvpn-relay94.service
Wants=network-online.target
[Service]
Type=notify
Environment=PATH=/opt/quiet-desk/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
ExecStart=/opt/quiet-desk/bin/dockerd --config-file=/opt/quiet-desk/daemon.json
Slice=course.slice
Restart=on-failure
RestartSec=15
TimeoutStopSec=60
OOMScoreAdjust=700
Delegate=yes
LimitNOFILE=65536
[Install]
WantedBy=multi-user.target
UNIT
systemctl daemon-reload
systemctl enable --now course-docker
/opt/quiet-desk/bin/docker -H unix:///run/quiet-desk-docker.sock info --format '{{.ServerVersion}}'
