#!/usr/bin/env bash
# Builds and starts the version checked out on this server. Backs up first when the app is already running.
# shellcheck source=infra/aws/common.sh
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"
if grep -qE '^[A-Z_0-9]+=.*<.*>' "$ENV_FILE"; then
  echo "Replace the <placeholders> in $ENV_FILE first" >&2
  exit 1
fi
if [ -n "$(compose ps -q --status running api)" ]; then
  "$ROOT/infra/aws/backup.sh"
fi
# One image at a time, so a small server does not run out of memory.
compose build api
compose build web
compose up -d --no-build --remove-orphans --wait --wait-timeout 180 postgres redis api worker web caddy
docker image prune -f > /dev/null
compose ps
