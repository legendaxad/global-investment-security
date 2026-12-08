#!/usr/bin/env bash
# Deploy a released tag to the server over SSH.
#
#   DEPLOY_HOST=203.0.113.10 scripts/deploy.sh v1.2.0
#
# Settings (environment only; nothing about the server lives in the repo):
#   DEPLOY_HOST  required   server address or an alias from ~/.ssh/config
#   DEPLOY_USER  default deploy
#   DEPLOY_PORT  default 22
#   DEPLOY_PATH  default /opt/gis
#   SSH_KEY      optional   private key file (otherwise your ssh-agent / ~/.ssh/config)
#
# Steps:
#   1. Copy the deploy files OF THAT TAG (git archive: compose files, nginx/, scripts/) to the server.
#   2. On the server: check .env.prod, pull the tag's images, run migrations once in a
#      one-off container, then recreate the services in order and wait for their health
#      checks. Only changed containers restart; each is down for a few seconds.
#   3. The previous tag is kept in .env.tag.previous: `scripts/deploy.sh <previous tag>` rolls back
#      (migrations are not reversed automatically: see docs/DEPLOY.md "Rollback").
set -euo pipefail

TAG="${1:-}"
[[ "$TAG" =~ ^v[0-9]+\.[0-9]+\.[0-9]+(-[0-9A-Za-z.-]+)?$ ]] || { echo "usage: $0 vX.Y.Z" >&2; exit 2; }
: "${DEPLOY_HOST:?set DEPLOY_HOST}"
DEPLOY_USER="${DEPLOY_USER:-deploy}"
DEPLOY_PORT="${DEPLOY_PORT:-22}"
DEPLOY_PATH="${DEPLOY_PATH:-/opt/gis}"

cd "$(dirname "$0")/.."
git rev-parse -q --verify "refs/tags/$TAG" >/dev/null || { echo "tag $TAG not found (git fetch --tags?)" >&2; exit 1; }

ssh_opts=(-p "$DEPLOY_PORT" -o BatchMode=yes -o StrictHostKeyChecking=yes)
[[ -n "${SSH_KEY:-}" ]] && ssh_opts+=(-i "$SSH_KEY" -o IdentitiesOnly=yes)
target="$DEPLOY_USER@$DEPLOY_HOST"

echo "==> deploying $TAG to $target:$DEPLOY_PATH"

# 1. The deploy files exactly as they are in the tag (never uncommitted local edits).
bundle="$(mktemp -d)"
trap 'rm -rf "$bundle"' EXIT
git archive "$TAG" docker-compose.prod.yml docker-compose.small.yml .env.prod.example nginx scripts | tar -x -C "$bundle"
rm -rf "$bundle/scripts/tests"
ssh "${ssh_opts[@]}" "$target" "mkdir -p '$DEPLOY_PATH'"
tar -C "$bundle" -czf - . | ssh "${ssh_opts[@]}" "$target" "tar -xzf - -C '$DEPLOY_PATH'"

# 2. Pull, migrate, restart (runs on the server).
ssh "${ssh_opts[@]}" "$target" bash -s -- "$DEPLOY_PATH" "$TAG" <<'REMOTE'
set -euo pipefail
cd "$1"
tag="$2"
chmod +x scripts/*.sh
[[ -f .env.prod ]] || { echo "missing $1/.env.prod (copy .env.prod.example)" >&2; exit 1; }
python3 scripts/check_env.py .env.prod

# STACK_SIZE=small in .env.prod: add the low-memory profile (docker-compose.small.yml).
files=(-f docker-compose.prod.yml)
grep -qE '^STACK_SIZE=["]?small' .env.prod && files+=(-f docker-compose.small.yml)
echo "==> compose files: ${files[*]}"

printf 'TAG=%s\n' "$tag" > .env.tag.next
dc() { docker compose "${files[@]}" --env-file .env.prod --env-file .env.tag.next "$@"; }

echo "==> pulling images"
dc pull --quiet
echo "==> migrations (one-off container)"
dc run --rm migrate
[[ -f .env.tag ]] && cp .env.tag .env.tag.previous
mv .env.tag.next .env.tag
dc() { docker compose "${files[@]}" --env-file .env.prod --env-file .env.tag "$@"; }

echo "==> restarting: db + redis (normally unchanged), backend + worker, web + bot, then nginx"
dc up -d --wait --wait-timeout 180 db redis
dc up -d --no-deps --wait --wait-timeout 180 backend worker
dc up -d --no-deps --wait --wait-timeout 180 web bot
domain="$(grep -E '^DOMAIN=' .env.prod | tail -n 1 | cut -d= -f2-)"
if [[ -f "certbot/conf/live/$domain/fullchain.pem" ]]; then
  dc up -d --wait --wait-timeout 180 --remove-orphans
  # Nginx config is bind-mounted: re-render the template and reload (no restart, no downtime).
  dc exec -T nginx sh -c '/docker-entrypoint.d/20-envsubst-on-templates.sh >/dev/null && nginx -t -q && nginx -s reload'
else
  echo "==> no certificate for $domain yet: Nginx not started. Next: cd $PWD && scripts/init_letsencrypt.sh"
fi
docker image prune -f >/dev/null
dc ps --format 'table {{.Service}}\t{{.Image}}\t{{.Status}}'
echo "==> $tag is live (previous: $(cut -d= -f2 .env.tag.previous 2>/dev/null || echo none))"
REMOTE
