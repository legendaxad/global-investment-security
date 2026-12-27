#!/usr/bin/env bash
# The server half of scripts/deploy.sh: check .env.prod, pull the tag's images, migrate, restart.
# deploy.sh copies the tag's deploy files to the server and runs this there over SSH. By hand,
# as the deploy user in the deploy folder:
#
#   scripts/server_deploy.sh v1.1.0
#
# Each step is named in the log; if one fails, the script stops with
# "ERROR: deploy of vX.Y.Z failed at step <name>" and a hint, removes .env.tag.next, and leaves
# .env.tag (the running version) unchanged, so `scripts/dc.sh` keeps managing the old version.
#
# Every docker command reads its stdin from /dev/null. (Up to v1.0.0 this script was sent over
# ssh's stdin, and the migration container read the rest of it as its own input: the deploy
# stopped silently right after Alembic's "Will assume transactional DDL.")
# shellcheck source=scripts/lib.sh
source "$(dirname "$0")/lib.sh"

TAG="${1:-}"
[[ "$TAG" =~ ^v[0-9]+\.[0-9]+\.[0-9]+(-[0-9A-Za-z.-]+)?$ ]] || die "usage: $0 vX.Y.Z"
LIVE_TAG_FILE="$TAG_FILE"
NEXT_TAG_FILE="$TAG_FILE.next"
STEP="checks"
HINT=""
# Seconds each step waits for healthy containers. A small server (1 GB, swapping) can need
# several minutes to start the new version.
WAIT=600

on_exit() {
  local status=$?
  if (( status != 0 )); then
    rm -f "$NEXT_TAG_FILE"
    {
      log "ERROR: deploy of $TAG failed at step '$STEP' (exit $status)."
      [[ -n "$HINT" ]] && log "hint: $HINT"
      log "still deployed: $(cut -d= -f2 "$LIVE_TAG_FILE" 2>/dev/null || echo 'nothing yet') ($LIVE_TAG_FILE unchanged)"
    } >&2
  fi
}
trap on_exit EXIT

step() { STEP="$1"; HINT="${2:-}"; log "==> $1"; }

step "checks" "create $ROOT/$ENV_FILE from .env.prod.example (docs/DEPLOY.md section 4)"
[[ -f "$ENV_FILE" ]] || die "missing $ROOT/$ENV_FILE"
python3 scripts/check_env.py "$ENV_FILE"
command -v docker >/dev/null || die "docker is not installed"
# Owned by the deploy user (docker would create missing bind-mount folders as root).
mkdir -p "$STATE_DIR" certbot/conf certbot/www
log "compose files: $COMPOSE_FILE_PATH$([[ "$(env_value STACK_SIZE standard)" == small ]] && echo ' + docker-compose.small.yml')"

printf 'TAG=%s\n' "$TAG" > "$NEXT_TAG_FILE"
# Until the migration has passed, compose uses the new tag only through this variable.
next() { TAG_FILE="$NEXT_TAG_FILE" compose "$@" </dev/null; }

step "pull images" "is the release built (GitHub Actions -> Release)? Is the server logged in to ghcr.io (docker login ghcr.io)?"
next pull --quiet

step "start db + redis" "scripts/dc.sh logs --tail 50 db redis"
next up -d --wait --wait-timeout "$WAIT" db redis

step "migrations" "the output above is Alembic's; fix the cause, then deploy again (nothing was restarted)"
next run --rm -T migrate

# Deploying the same tag again (after a failed step) must keep the real previous version.
cmp -s "$NEXT_TAG_FILE" "$TAG_FILE" || cp -f "$TAG_FILE" "$TAG_FILE.previous" 2>/dev/null || true
mv -f "$NEXT_TAG_FILE" "$TAG_FILE"

step "restart backend + worker" "scripts/dc.sh logs --tail 100 backend worker"
compose up -d --no-deps --wait --wait-timeout "$WAIT" backend worker </dev/null
step "restart web + bot" "scripts/dc.sh logs --tail 100 web bot"
compose up -d --no-deps --wait --wait-timeout "$WAIT" web bot </dev/null

domain="$(env_value DOMAIN)"
step "nginx" "scripts/dc.sh logs --tail 50 nginx"
if cert_exists "$domain"; then
  compose up -d --wait --wait-timeout "$WAIT" --remove-orphans </dev/null
  # The config is bind-mounted: re-render the template and reload (no restart, no downtime).
  compose exec -T nginx sh -c '/docker-entrypoint.d/20-envsubst-on-templates.sh >/dev/null && nginx -t -q && nginx -s reload' </dev/null
  publish_cert_info "$domain"
else
  log "no certificate for $domain yet, so Nginx was not started. Next: cd $ROOT && scripts/init_letsencrypt.sh"
fi

STEP="cleanup"
docker image prune -f >/dev/null </dev/null || true
compose ps --format 'table {{.Service}}\t{{.Image}}\t{{.Status}}' </dev/null
log "==> $TAG is live (previous: $(cut -d= -f2 "$TAG_FILE.previous" 2>/dev/null || echo none))"
