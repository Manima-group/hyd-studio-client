#!/usr/bin/env bash
# Starts a development copy of the app with sample data, on this computer or in GitHub Codespaces. Needs Docker and curl.
# Safe to run again: it keeps the data. To start over: docker compose -f infra/docker-compose.yml --env-file .env down -v
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."

random() { head -c 48 /dev/urandom | base64 | tr -dc 'A-Za-z0-9' | head -c "$1"; }
if [ ! -f .env ]; then
  (umask 077; cat > .env <<ENV
HYD_ENVIRONMENT=development
HYD_SECRET_KEY=$(random 48)
POSTGRES_PASSWORD=$(random 24)
HYD_DEV_PASSWORD=Dev-$(random 12)-1
HYD_COOKIE_SECURE=false
ENV
  )
fi
password="$(sed -n 's/^HYD_DEV_PASSWORD=//p' .env)"
[ -n "$password" ] || { echo "Add HYD_DEV_PASSWORD=<a password for the sample logins> to .env" >&2; exit 1; }

port="$(sed -n 's/^WEB_PORT=\([0-9]*\).*/\1/p' .env)"
port="${port:-3000}"
address="http://localhost:$port"
if [ -n "${CODESPACE_NAME:-}" ]; then
  address="https://$CODESPACE_NAME-$port.${GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN:-app.github.dev}"
fi
export HYD_ALLOWED_ORIGINS="[\"$address\"]" HYD_PORTAL_BASE_URL="$address/p"

compose() { docker compose -f infra/docker-compose.yml --env-file .env "$@"; }
echo "Building and starting. The first time takes several minutes."
compose up -d --build --remove-orphans web worker
curl -fsS -o /dev/null --retry 60 --retry-delay 1 --retry-all-errors "http://localhost:$port/login" 2> /dev/null

if [ "$(compose exec -T postgres psql -U hyd -d hyd -Atc 'select count(*) from users')" = 0 ]; then
  echo "Adding the sample data"
  compose exec -T -e HYD_DEV_PASSWORD="$password" api hyd dev-fixtures > /dev/null
  docker run --rm --network host -v "$PWD/scripts:/scripts:ro" -e HYD_DEV_PASSWORD="$password" python:3.12-slim-bookworm \
    sh -c "pip install -q --root-user-action=ignore httpx pillow && python /scripts/sample_data.py http://localhost:$port"
fi

cat <<DONE

Ready: $address
Password for every sample login: $password
Logins: owner@example.com, admin@example.com, manager@example.com, designer@example.com, supervisor@example.com,
        worker@example.com, accounts@example.com, procurement@example.com
Sample data only. This copy never touches the live app.
DONE
