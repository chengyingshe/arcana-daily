#!/usr/bin/env bash
# tarot-deploy.sh — invoked via forced-command SSH key from GitHub Actions.
# Builds while the old containers serve, then switches and health-checks.
set -euo pipefail

# The forced SSH command runs as root; use the shared lock owner's account.
# This also avoids fs.protected_regular rejecting root's O_CREAT in /tmp.
if [ "$(id -u)" = 0 ]; then
  exec sudo -u ubuntu "$0" "$@"
fi

# Serialize all machine deployments from checkout through health verification.
# Re-exec under the shared lock so timeout failure is explicit and non-zero.
if [ "${MAXIME_DEPLOY_LOCKED:-}" != 1 ]; then
  exec 9>/tmp/maxime-deploy.lock
  # 等锁心跳：静默等待会让部署 SSH 连接被中间链路断开（2026-12-04 homepage v1.3.0 实发），每 20 秒输出一行保活
  waited=0
  until flock -n 9; do
    echo "[tarot-deploy] waiting for deploy lock... ${waited}s"
    sleep 20
    waited=$((waited + 20))
    if [ "$waited" -ge 1800 ]; then echo "ERROR: could not acquire /tmp/maxime-deploy.lock within 1800 seconds" >&2; exit 1; fi
  done
  echo "[tarot-deploy] deploy lock acquired (waited ${waited}s)"
  MAXIME_DEPLOY_LOCKED=1
  export MAXIME_DEPLOY_LOCKED
fi

REPO=/home/ubuntu/tarot-release2102
COMPOSE=(docker compose -f "$REPO/docker-compose.yml" --env-file "$REPO/.env")
cd "$REPO"
git() { sudo -u ubuntu git -C "$REPO" "$@"; }
cleanup() { docker image prune -f >/dev/null || true; }
trap cleanup EXIT

wait_for_health() {
  local container
  container="$("${COMPOSE[@]}" ps -q tarot)"
  for i in $(seq 1 90); do
    if [ -n "$container" ] && docker exec "$container" python3 -c \
      "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8011/health', timeout=3)" \
      >/dev/null 2>&1; then
      echo "backend healthy"
      break
    fi
    if [ "$i" = 90 ]; then return 1; fi
    sleep 2
  done
  for i in $(seq 1 24); do
    if curl -fsS https://tarot.maxime-she.site/health >/dev/null 2>&1; then
      echo "public route healthy"
      return 0
    fi
    sleep 5
  done
  return 1
}

rollback() {
  echo "ERROR: health check failed; rolling back to $PREVIOUS_REF using :prev images" >&2
  git checkout -f "$PREVIOUS_REF"
  docker tag tarot-prod-tarot:prev tarot-prod-tarot:latest
  docker tag tarot-prod-tarot-mcp:prev tarot-prod-tarot-mcp:latest
  "${COMPOSE[@]}" up -d --no-build --force-recreate tarot tarot-mcp
  if wait_for_health; then
    echo "rollback healthy: $PREVIOUS_REF restored" >&2
  else
    echo "ERROR: rollback health check failed; manual intervention required" >&2
  fi
  exit 1
}

git fetch --tags --prune origin
TAG="$(git tag --list 'v*' --sort=-creatordate | head -n1)"
[ -n "$TAG" ] || { echo "no v* tag found" >&2; exit 1; }
PREVIOUS_REF="$(git describe --tags --exact-match HEAD 2>/dev/null || git rev-parse HEAD)"
echo "deploying $TAG (previous: $PREVIOUS_REF)"

# Preserve the exact images currently serving before the new build changes tags.
docker image inspect tarot-prod-tarot:latest >/dev/null
docker image inspect tarot-prod-tarot-mcp:latest >/dev/null
docker tag tarot-prod-tarot:latest tarot-prod-tarot:prev
docker tag tarot-prod-tarot-mcp:latest tarot-prod-tarot-mcp:prev

git checkout -f "$TAG"
# Building does not touch the running containers, so public traffic stays on the old release.
"${COMPOSE[@]}" build tarot tarot-mcp

SWITCH_STARTED=$(date +%s)
if ! "${COMPOSE[@]}" up -d --no-build tarot tarot-mcp; then
  rollback
fi

# Ensure every service actually started; compose can return with dependents
# stuck in Created when backend health is slow.
for i in $(seq 1 30); do
  created=$("${COMPOSE[@]}" ps -a --format '{{.Service}} {{.State}}' | awk '$2=="created"{print $1}')
  if [ -n "$created" ]; then
    echo "services still Created: $created — starting them"
    "${COMPOSE[@]}" up -d $created
  fi
  running=$("${COMPOSE[@]}" ps --format '{{.Service}}' | wc -l)
  total=$("${COMPOSE[@]}" ps -a --format '{{.Service}}' | wc -l)
  if [ "$running" -eq "$total" ]; then break; fi
  sleep 10
done
"${COMPOSE[@]}" ps
if ! wait_for_health; then
  rollback
fi
SWITCH_SECONDS=$(( $(date +%s) - SWITCH_STARTED ))
echo "public route ok: $TAG deployed; switch window ${SWITCH_SECONDS}s"
