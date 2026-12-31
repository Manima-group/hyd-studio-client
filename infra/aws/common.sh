#!/usr/bin/env bash
# Shared by the scripts in this folder. Source it; do not run it.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
ENV_FILE="${HYD_ENV_FILE:-$ROOT/infra/aws/.env}"
# Images are tagged with the commit they were built from, so going back to an earlier one needs no build.
HYD_RELEASE="$(git -C "$ROOT" rev-parse --short=12 HEAD)"
export HYD_RELEASE
LIMIT=()
compose() {
  [ -f "$ENV_FILE" ] || { echo "Missing $ENV_FILE (run infra/aws/configure.py)" >&2; return 1; }
  "${LIMIT[@]}" docker compose -f "$ROOT/infra/docker-compose.prod.yml" --env-file "$ENV_FILE" "$@"
}
# Starts the current release and fails unless every part is up within 5 minutes. The health conditions in the compose file
# do the waiting: --wait also counts the finished migration as a failure in Ubuntu's Compose version.
start() {
  local LIMIT=(timeout 300)
  local up=(compose up -d --no-build --remove-orphans caddy worker)
  # A second try, because a port can be taken for a moment. The list shows what was holding it.
  "${up[@]}" || { ss -Hltnup 'sport = :80 or sport = :443' >&2 || true; sleep 10; "${up[@]}"; } || return 1
  sleep 3
  [ "$(compose ps -q --status running postgres redis api worker web caddy | wc -l)" = 6 ]
}
