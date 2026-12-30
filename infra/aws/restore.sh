#!/usr/bin/env bash
# Restores a backup into a separate database, hyd_restore, and shows row counts. The live database is not touched
# unless --replace is given: then the app stops, the restored copy becomes live, and the old one is kept.
# Usage: restore.sh [--key db/hyd-....dump] [--replace]
# shellcheck source=infra/aws/common.sh
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"
key=()
replace=""
while [ $# -gt 0 ]; do
  case "$1" in
    --key) key=(--key "$2"); shift 2 ;;
    --replace) replace=1; shift ;;
    *) echo "Unknown option: $1" >&2; exit 1 ;;
  esac
done
sql() { compose exec -T postgres psql -U hyd -v ON_ERROR_STOP=1 -qAt "$@"; }

dump="$(mktemp)"
trap 'rm -f "$dump"' EXIT
compose run --rm --no-deps -T api hyd backup-download "${key[@]}" > "$dump"
sql -d postgres -c "DROP DATABASE IF EXISTS hyd_restore" -c "CREATE DATABASE hyd_restore"
compose exec -T postgres pg_restore -U hyd -d hyd_restore --no-owner --exit-on-error < "$dump"
for t in projects quotation_versions audit_events users; do
  echo "$t: live $(sql -d hyd -c "SELECT count(*) FROM $t" 2>/dev/null || echo "?"), backup $(sql -d hyd_restore -c "SELECT count(*) FROM $t")"
done
if [ -z "$replace" ]; then
  echo "Backup is readable. It is in the hyd_restore database; the live database is unchanged."
  exit 0
fi
old="hyd_before_restore_$(date +%Y%m%d%H%M%S)"
compose stop caddy web api worker
sql -d postgres -c "ALTER DATABASE hyd RENAME TO $old" -c "ALTER DATABASE hyd_restore RENAME TO hyd"
compose up -d --no-build
echo "Restored. The previous database is kept as $old."
