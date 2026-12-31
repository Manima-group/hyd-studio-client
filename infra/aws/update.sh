#!/usr/bin/env bash
# Runs every few minutes. Applies a changed address, and deploys the newest commit of the server's branch once all its
# GitHub checks have passed. If the new version does not become healthy, the previous one is started again.
# shellcheck source=infra/aws/common.sh
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"
STATE="${HYD_STATE_DIR:-/etc/hyd}"
# shellcheck disable=SC1091
source "$STATE/launch.env"
exec 9> "$STATE/update.lock"
flock -n 9 || exit 0

changed="$("$ROOT/infra/aws/configure.py")"
if [ -n "$changed" ]; then
  echo "Settings changed; restarting with them"
  compose up -d --no-build --wait --wait-timeout 180 api worker web caddy
fi

git -C "$ROOT" fetch -q origin "$HYD_BRANCH"
old="$(git -C "$ROOT" rev-parse HEAD)"
new="$(git -C "$ROOT" rev-parse FETCH_HEAD)"
if [ "$old" = "$new" ] || [ "$(cat "$STATE/failed-release" 2>/dev/null)" = "$new" ]; then exit 0; fi

repo="${HYD_REPOSITORY#https://github.com/}"
checks="$(curl -fsS "${HYD_GITHUB_API:-https://api.github.com}/repos/${repo%.git}/commits/$new/check-runs?per_page=100")"
if ! python3 -c '
import json, sys
runs = json.load(sys.stdin)["check_runs"]
sys.exit(not runs or any(r["conclusion"] not in ("success", "skipped", "neutral") for r in runs))
' <<< "$checks"; then
  echo "Waiting: checks on $new have not all passed"
  exit 0
fi

echo "Updating $old -> $new"
git -C "$ROOT" checkout -q --detach "$new"
if "$ROOT/infra/aws/deploy.sh"; then
  rm -f "$STATE/failed-release"
  echo "Now running $new"
else
  echo "$new" > "$STATE/failed-release"
  echo "Update failed; going back to $old" >&2
  git -C "$ROOT" checkout -q --detach "$old"
  HYD_RELEASE="$(git -C "$ROOT" rev-parse --short=12 HEAD)" compose up -d --no-build --wait --wait-timeout 180 api worker web caddy
  exit 1
fi
