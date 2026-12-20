#!/bin/bash
set -euo pipefail
cd /opt/quiet-desk
cat > /etc/systemd/system/course-shop-backup.service <<'UNIT'
[Unit]
Description=Back up the course shop and verify restoration
After=course-docker.service
[Service]
Type=oneshot
WorkingDirectory=/opt/quiet-desk
ExecStart=/usr/bin/nice -n 15 /usr/bin/ionice -c 3 /usr/bin/python3 /opt/quiet-desk/scripts/backup.py
Slice=course.slice
CPUQuota=15%
MemoryMax=96M
IOWeight=10
UMask=0077
UNIT
cat > /etc/systemd/system/course-shop-backup.timer <<'UNIT'
[Unit]
Description=Daily course shop backup
[Timer]
OnCalendar=*-*-* 04:30:00
RandomizedDelaySec=15m
Persistent=true
[Install]
WantedBy=timers.target
UNIT
systemctl set-property course.slice "IOReadBandwidthMax=/dev/vda 8M" "IOWriteBandwidthMax=/dev/vda 4M"
systemctl daemon-reload
systemctl enable --now course-shop-backup.timer
systemctl restart course-guardian
bash scripts/firewall.sh
