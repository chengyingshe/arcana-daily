#!/usr/bin/env bash
# tarot-deploy.sh — invoked via forced-command SSH key from GitHub Actions.
# Fetches the newest v* tag, checks it out, rebuilds containers, health-checks.
set -euo pipefail
cd /home/ubuntu/tarot
git() { sudo -u ubuntu git -C /home/ubuntu/tarot "$@"; }
git fetch --tags --prune origin
TAG="$(git tag --list 'v*' --sort=-creatordate | head -n1)"
if [ -z "$TAG" ]; then echo "no v* tag found" >&2; exit 1; fi
echo "deploying $TAG"
git checkout -f "$TAG"
docker compose -f /home/ubuntu/tarot/docker-compose.yml --env-file /home/ubuntu/.tarot-prod.env up -d --build tarot tarot-mcp
for i in $(seq 1 90); do
  if docker exec tarot-prod-tarot-1 python3 -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8011/health', timeout=3)" >/dev/null 2>&1; then
    echo "backend healthy"
    break
  fi
  if [ "$i" = "90" ]; then echo "backend health check failed" >&2; exit 1; fi
  sleep 2
done
# Public route check via Traefik (retry while routes re-register)
for i in $(seq 1 24); do
  if curl -fsS https://tarot.maxime-she.site/health >/dev/null 2>&1; then
    echo "public route ok: $TAG deployed"
    exit 0
  fi
  sleep 5
done
echo "public route check failed" >&2
exit 1
