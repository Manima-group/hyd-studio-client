#!/usr/bin/env bash
# Dumps the database and stores it in the backups bucket. Fails (and shows in systemctl) if either half fails.
# shellcheck source=infra/aws/common.sh
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"
dump="$(mktemp)"
trap 'rm -f "$dump"' EXIT
compose exec -T postgres pg_dump -U hyd -Fc hyd > "$dump"
compose exec -T api hyd backup-upload < "$dump"
