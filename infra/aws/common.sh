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
# Starts the current release and fails unless every part is up within 5 minutes and the site can be reached. The health
# conditions in the compose file do the waiting: --wait also counts the finished migration as a failure in Ubuntu's Compose.
start() {
  local LIMIT=(timeout 300)
  if start_once; then return 0; fi
  # Try again only when Caddy alone is missing, for example because another program held its port for a moment.
  # It has to be made anew: after a failed start Docker brings the same container up without its ports.
  [ "$(compose ps --format '{{.Health}}' web)" = healthy ] || return 1
  ss -Hltnup 'sport = :80 or sport = :443' >&2 || true
  compose rm -sf caddy
  sleep 10
  start_once
}
start_once() {
  compose up -d --no-build --remove-orphans caddy worker || return 1
  sleep 3
  [ "$(compose ps -q --status running postgres redis api worker web caddy | wc -l)" = 6 ] || return 1
  local port
  for port in 80 443; do
    timeout 5 bash -c ": < /dev/tcp/127.0.0.1/$port" || { echo "Nothing answers on port $port" >&2; return 1; }
  done
}
