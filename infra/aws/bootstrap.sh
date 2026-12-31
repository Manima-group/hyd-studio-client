#!/usr/bin/env bash
# First start of a new server; run by the launch stack. Leaves the owner's sign-up link in /etc/hyd/owner-link.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"
./server-setup.sh
./configure.py
./deploy.sh
# shellcheck source=infra/aws/common.sh
source ./common.sh
# shellcheck disable=SC1091
source /etc/hyd/launch.env
compose exec -T api hyd seed-config
(umask 077; compose exec -T api hyd invite-admin --email "$HYD_OWNER_EMAIL" --name "$HYD_OWNER_NAME" > /etc/hyd/owner-link)
systemctl enable --now hyd-backup.timer hyd-update.timer
