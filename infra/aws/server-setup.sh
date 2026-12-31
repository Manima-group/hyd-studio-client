#!/usr/bin/env bash
# Prepares a new Ubuntu 24.04 server: Docker, swap for image builds, automatic security updates, and the timers for
# backups and updates (bootstrap.sh turns them on). Safe to run again. Usage: sudo infra/aws/server-setup.sh
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "Run with sudo" >&2; exit 1; }
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"

# On its first start Ubuntu may be checking for updates itself, which locks the package lists for a while.
for try in $(seq 60); do
  apt-get -o Acquire::Retries=5 update && break
  [ "$try" -lt 60 ] || exit 1
  sleep 5
done
DEBIAN_FRONTEND=noninteractive apt-get -o Acquire::Retries=5 -o DPkg::Lock::Timeout=300 install -y \
  docker.io docker-compose-v2 docker-buildx python3-boto3 git curl unattended-upgrades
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

unit() { cat > "/etc/systemd/system/$1"; }
unit hyd-backup.service <<UNIT
[Unit]
Description=HYD Studio database backup
Requires=docker.service
After=docker.service

[Service]
Type=oneshot
Environment=HOME=/root
ExecStart=$ROOT/infra/aws/backup.sh
UNIT
unit hyd-backup.timer <<UNIT
[Unit]
Description=Nightly HYD Studio database backup

[Timer]
OnCalendar=*-*-* 02:30:00 Asia/Kolkata
Persistent=true

[Install]
WantedBy=timers.target
UNIT
unit hyd-update.service <<UNIT
[Unit]
Description=HYD Studio update check
Requires=docker.service
After=docker.service network-online.target

[Service]
Type=oneshot
Environment=HOME=/root
ExecStart=$ROOT/infra/aws/update.sh
UNIT
unit hyd-update.timer <<UNIT
[Unit]
Description=Check for a new HYD Studio version or address every 3 minutes

[Timer]
OnBootSec=3min
OnUnitInactiveSec=3min

[Install]
WantedBy=timers.target
UNIT
systemctl daemon-reload
