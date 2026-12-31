#!/usr/bin/env bash
# Builds and starts the version checked out on this server. Backs up first when the app is already running.
# shellcheck source=infra/aws/common.sh
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"
if [ -n "$(compose ps -q --status running api)" ]; then
  "$ROOT/infra/aws/backup.sh"
fi
# One image at a time, so a small server does not run out of memory.
compose build api
compose build web
start
# Unused images from earlier versions, once they are a week old.
docker image prune -af --filter until=168h > /dev/null
compose ps
