#!/usr/bin/env bash
# Shared by the scripts in this folder. Source it; do not run it.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
ENV_FILE="${HYD_ENV_FILE:-$ROOT/infra/aws/.env}"
[ -f "$ENV_FILE" ] || { echo "Missing $ENV_FILE (copy env.production.example)" >&2; exit 1; }
compose() { docker compose -f "$ROOT/infra/docker-compose.prod.yml" --env-file "$ENV_FILE" "$@"; }
