#!/usr/bin/env bash
# One-time setup of a new Ubuntu 24.04 server: Docker, swap for image builds, automatic security updates,
# and the nightly backup timer. Safe to run again. Usage: sudo infra/aws/server-setup.sh
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "Run with sudo" >&2; exit 1; }
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"

apt-get update
DEBIAN_FRONTEND=noninteractive apt-get install -y docker.io docker-compose-v2 docker-buildx unattended-upgrades
systemctl enable --now docker unattended-upgrades

if [ ! -f /swapfile ]; then
  fallocate -l 2G /swapfile
  chmod 600 /swapfile
  mkswap /swapfile
  swapon /swapfile
  echo "/swapfile none swap sw 0 0" >> /etc/fstab
fi
echo "vm.swappiness=10" > /etc/sysctl.d/90-hyd.conf
sysctl -q --system

cat > /etc/systemd/system/hyd-backup.service <<UNIT
[Unit]
Description=HYD Studio database backup
Requires=docker.service
After=docker.service

[Service]
Type=oneshot
ExecStart=$ROOT/infra/aws/backup.sh
UNIT
cat > /etc/systemd/system/hyd-backup.timer <<UNIT
[Unit]
Description=Nightly HYD Studio database backup

[Timer]
OnCalendar=*-*-* 02:30:00 Asia/Kolkata
Persistent=true

[Install]
WantedBy=timers.target
UNIT
systemctl daemon-reload
systemctl enable --now hyd-backup.timer
echo "Server ready. Next: fill infra/aws/.env, then run sudo infra/aws/deploy.sh"
