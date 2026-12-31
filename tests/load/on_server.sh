#!/usr/bin/env bash
# Load test on the server itself, without touching the live app:   sudo bash /opt/hyd-studio/tests/load/on_server.sh
#
# Starts a temporary copy of the app from the images that are already here, with its own database, Redis and files on a
# network of its own, fills it with made-up data, and raises the number of people in steps. Everything it made is removed at
# the end, also after Ctrl+C. The live containers, database and storage are only asked whether they still answer.
# People may notice that the live app is slower while it runs, so choose a quiet time. It takes about 15 minutes.
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "Run with sudo" >&2; exit 1; }
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
STEPS="${STEPS:-10:50,25:50,50:60,75:60,100:60}"   # people:seconds
SCALE="${SCALE:-1.0}"                              # 1.0 is about three years of data
ENV_FILE="${HYD_ENV_FILE:-$ROOT/infra/aws/.env}"
STATE="${HYD_STATE_DIR:-/etc/hyd}"
N=hyd-loadtest
WORK="$(mktemp -d)"
exec 3>&1   # the screen, also while a step that was interrupted had its output hidden

domain="$(sed -n 's/^HYD_DOMAIN=//p' "$ENV_FILE" | tr -d "\"'")"
live() { curl -fsS -m 3 -o /dev/null --connect-to "::127.0.0.1:" "${LIVE_URL:-https://$domain/api/v1/public/branding}" 2>/dev/null; }
live || { echo "The live app does not answer, so nothing was started." >&2; exit 1; }
api_image="$(docker inspect -f '{{.Image}}' hyd-prod-api-1)"
web_image="$(docker inspect -f '{{.Image}}' hyd-prod-web-1)"
free_mb="$(awk '/^MemAvailable/ {print int($2 / 1024)}' /proc/meminfo)"
disk_mb="$(df -Pm /var/lib/docker | awk 'NR == 2 {print $4}')"
[ "$free_mb" -ge 900 ] || { echo "Only $free_mb MB of memory is free; 900 are needed. Nothing was started." >&2; exit 1; }
[ "$disk_mb" -ge 4000 ] || { echo "Only $disk_mb MB of disk is free; 4000 are needed. Nothing was started." >&2; exit 1; }

# No update of the live app while this runs, and never two tests at once.
exec 9> "$STATE/update.lock"
flock -w 600 9 || { echo "An update is running. Try again later." >&2; exit 1; }

remove() {
  docker ps -aq --filter "label=$N" | xargs -r docker rm -fv
  docker volume rm -f $N-files $N-tools
  docker network rm $N
}
clean() {
  trap - EXIT ERR
  trap "" INT TERM
  set +e
  # shellcheck disable=SC2046
  kill $(jobs -p) 2>/dev/null
  for _ in 1 2 3 4 5; do # a part that is just ending cannot be removed at the same moment
    remove >/dev/null 2>&1
    [ -n "$(docker ps -aq --filter "label=$N")$(docker volume ls -q --filter "name=$N")$(docker network ls -q --filter "name=$N")" ] || break
    sleep 2
  done
  rm -rf "$WORK"
  if [ -z "$(docker ps -aq --filter "label=$N")$(docker volume ls -q --filter "name=$N")" ]; then echo "The temporary copy and its data are removed." >&3
  else echo "Some of the temporary copy is left. Run this script again, or: docker ps -a --filter label=$N" >&2; fi
}
if systemctl is-active -q hyd-backup.service 2>/dev/null; then echo "A backup is running. Try again in a few minutes." >&2; exit 1; fi
trap clean EXIT
trap 'echo "Stopped: a step failed (line $LINENO)." >&2' ERR
trap 'exit 130' INT TERM
remove >/dev/null 2>&1 || true   # left over from a test that was cut off

secret="$(openssl rand -hex 32)"
cat > "$WORK/env" <<ENV
HYD_ENVIRONMENT=test
HYD_SECRET_KEY=$secret
HYD_DEV_PASSWORD=Load-$(openssl rand -hex 12)-7
HYD_DATABASE_URL=postgresql+psycopg://hyd:$secret@$N-postgres:5432/hyd
HYD_REDIS_URL=redis://$N-redis:6379/0
HYD_COOKIE_SECURE=false
HYD_ALLOWED_ORIGINS=["http://$N-web:3000"]
HYD_STORAGE_BACKEND=local
HYD_LOCAL_STORAGE_DIR=/app/var/storage
HYD_API_ORIGIN=http://$N-api:8000
FORWARDED_ALLOW_IPS=*
WEB_CONCURRENCY=2
POSTGRES_USER=hyd
POSTGRES_DB=hyd
POSTGRES_PASSWORD=$secret
ENV
# If memory runs out, the test is ended first, not the live app.
box() { # name memory options...
  local name=$1 memory=$2; shift 2
  docker run --name "$N-$name" --label "$N" --network $N --env-file "$WORK/env" --memory "$memory" --memory-swap "$memory" \
    --oom-score-adj 800 --log-driver json-file --log-opt max-size=5m "$@"
}
wait_for() { # seconds command...
  local tries=$1; shift
  for _ in $(seq "$tries"); do "$@" >/dev/null 2>&1 && return; sleep 1; done
  echo "A part of the temporary copy did not start: $*" >&2; return 1
}

guard() { # ends the test when the live app takes over 3 seconds three times in a row, or memory runs short
  local bad=0 why=""
  while sleep 5; do
    if live; then bad=0; else bad=$((bad + 1)); fi
    if [ "$bad" -ge 3 ]; then why="the live app became slow"; fi
    if [ "$(awk '/^MemAvailable/ {print int($2 / 1024)}' /proc/meminfo)" -lt 120 ]; then why="memory ran short"; fi
    if [ -n "$why" ]; then
      echo "Ended early: $why." | tee "$WORK/early" >&2
      docker rm -f $N-seed $N-install >/dev/null 2>&1 || true
      docker stop -t 15 $N-load >/dev/null 2>&1 || true
      return
    fi
  done
}

guard &
echo "1/4 Starting a temporary copy"
docker network create --label "$N" $N >/dev/null
box postgres 400m -d postgres:16-alpine postgres -c max_connections=200 -c shared_buffers=128MB >/dev/null
box redis 64m -d redis:7-alpine >/dev/null
wait_for 60 docker exec $N-postgres pg_isready -h 127.0.0.1 -U hyd -d hyd
box migrate 300m --rm "$api_image" hyd migrate >/dev/null

echo "2/4 Filling it with made-up data (a few minutes)"
box seed 500m --rm -v "$ROOT/tests/load:/load:ro" -v $N-files:/app/var "$api_image" python /load/seed_volume.py --scale "$SCALE" >/dev/null
box install 300m --rm -v $N-tools:/tools python:3.12-slim-bookworm \
  pip install -q --root-user-action=ignore --disable-pip-version-check --no-cache-dir --target /tools locust==2.49.0
box api 700m -d -v $N-files:/app/var "$api_image" >/dev/null
box web 300m -d "$web_image" >/dev/null
wait_for 120 docker exec $N-web node -e "fetch('http://$N-api:8000/ready').then(r=>process.exit(r.ok?0:1)).catch(()=>process.exit(1))"
wait_for 60 docker exec $N-web node -e "fetch('http://localhost:3000/login').then(r=>process.exit(r.ok?0:1)).catch(()=>process.exit(1))"

[ ! -f "$WORK/early" ] || exit 1
echo "3/4 Raising the load: $STEPS (people:seconds)"
cpu() { awk '/^cpu / {print $2+$3+$4+$5+$6+$7+$8+$9, $5+$6, $9}' /proc/stat; }
sample() { # second, busy %, taken by AWS %, free memory
  local begin=$SECONDS a b
  read -ra a < <(cpu)
  while sleep 2; do
    read -ra b < <(cpu)
    local all=$((b[0] - a[0])); [ "$all" -gt 0 ] || all=1
    echo "$((SECONDS - begin)) $((100 - 100 * (b[1] - a[1]) / all)) $((100 * (b[2] - a[2]) / all))" \
      "$(awk '/^MemAvailable/ {print int($2 / 1024)}' /proc/meminfo)" >> "$WORK/cpu"
    a=("${b[@]}")
  done
}
sample &
box load 300m --init -e PYTHONPATH=/tools -e STEPS="$STEPS" -e LOAD_ACCOUNTS=/app/var/accounts.json -e LOAD_OUT=/dev/null \
  -v $N-tools:/tools:ro -v $N-files:/app/var:ro -v "$ROOT/tests/load:/load:ro" python:3.12-slim-bookworm \
  python -m locust -f /load/locustfile.py --host http://$N-web:3000 --headless --only-summary > "$WORK/load" 2>&1 || true

echo "4/4 Result"
sed -n '/^people /,/^\[/p' "$WORK/load" | grep -v '^\[' || true
grep -q '^people ' "$WORK/load" || tail -20 "$WORK/load"
echo
echo "The load generator and the live app share these processors, so the real limit is somewhat higher."
echo "people  processor busy  taken by AWS  least free memory"
at=0
for step in ${STEPS//,/ }; do
  awk -v people="${step%:*}" -v from=$((at + ${step#*:} / 2)) -v to=$((at + ${step#*:})) '
    $1 > from && $1 <= to {n++; busy += $2; taken += $3; if (!least || $4 < least) least = $4}
    END {if (n) printf "%6d %13d%% %12d%% %15d MB\n", people, busy / n, taken / n, least}' "$WORK/cpu"
  at=$((at + ${step#*:}))
done
for part in postgres redis api web; do
  [ "$(docker inspect -f '{{.State.OOMKilled}}{{.State.Running}}' $N-$part)" = falsetrue ] || echo "Note: $part ran out of its memory limit"
done
if live; then echo "The live app answers."; else echo "THE LIVE APP DOES NOT ANSWER. Please report this." >&2; fi
