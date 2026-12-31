#!/usr/bin/env bash
# Shared by the scripts in this folder. Source it; do not run it.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
ENV_FILE="${HYD_ENV_FILE:-$ROOT/infra/aws/.env}"
# Images are tagged with the commit they were built from, so going back to an earlier one needs no build.
HYD_RELEASE="$(git -C "$ROOT" rev-parse --short=12 HEAD)"
export HYD_RELEASE
compose() {
  [ -f "$ENV_FILE" ] || { echo "Missing $ENV_FILE (run infra/aws/configure.py)" >&2; return 1; }
  docker compose -f "$ROOT/infra/docker-compose.prod.yml" --env-file "$ENV_FILE" "$@"
}
