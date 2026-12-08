# shellcheck shell=bash
# Shared helpers for the ops scripts. Source it; don't run it.
#
# Every script runs from the deploy folder (the repo root locally, e.g. /opt/gis on the
# server) and talks to the production compose project:
#   COMPOSE_FILE_PATH  default docker-compose.prod.yml
#   ENV_FILE           default .env.prod      (secrets, chmod 600)
#   TAG_FILE           default .env.tag       (TAG=<deployed image tag>, written by deploy)
#   STATE_DIR          default ./state        small status files the backend reads (read-only):
#                                             cert.pem (a public copy of the certificate, for its
#                                             expiry date) and backup.json (the last backup)
# With STACK_SIZE=small in ENV_FILE, docker-compose.small.yml (the low-memory profile) is added.

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

COMPOSE_FILE_PATH="${COMPOSE_FILE_PATH:-docker-compose.prod.yml}"
ENV_FILE="${ENV_FILE:-.env.prod}"
TAG_FILE="${TAG_FILE:-.env.tag}"
STATE_DIR="${STATE_DIR:-state}"
export ENV_FILE  # docker-compose.prod.yml's env_file follows it

log() { printf '%s %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$*"; }
die() { log "ERROR: $*" >&2; exit 1; }

compose() {
  local files=(-f "$COMPOSE_FILE_PATH")
  [[ "$(env_value STACK_SIZE standard)" == "small" ]] && files+=(-f docker-compose.small.yml)
  files+=(--env-file "$ENV_FILE")
  [[ -f "$TAG_FILE" ]] && files+=(--env-file "$TAG_FILE")
  docker compose "${files[@]}" "$@"
}

# The value of KEY in ENV_FILE, without sourcing it (values may contain spaces or "&").
env_value() {
  local key="$1" default="${2:-}" line value
  [[ -f "$ENV_FILE" ]] || { printf '%s' "$default"; return; }
  line="$(grep -E "^(export )?${key}=" "$ENV_FILE" | tail -n 1 || true)"
  if [[ -z "$line" ]]; then printf '%s' "$default"; return; fi
  value="${line#*=}"
  value="${value%\"}"; value="${value#\"}"; value="${value%\'}"; value="${value#\'}"
  printf '%s' "${value:-$default}"
}

# --- Certificates -------------------------------------------------------------------------
# certbot runs as root in its container, so everything under certbot/conf belongs to root and
# live/ and archive/ are mode 700: the deploy user can neither read nor delete them. Every
# look at or change to those files therefore happens inside the certbot container.

# Run a shell command in the certbot container (root, /etc/letsencrypt = certbot/conf).
certbot_sh() {
  compose run --rm --no-deps -T --entrypoint sh certbot -c "$1" </dev/null
}

# True if a certificate (Let's Encrypt or self-signed) is where Nginx expects it.
cert_exists() {
  certbot_sh "test -s /etc/letsencrypt/live/$1/fullchain.pem" >/dev/null 2>&1
}

# True if certbot manages a certificate for this name (it has a renewal config).
lineage_exists() {
  certbot_sh "test -s /etc/letsencrypt/renewal/$1.conf" >/dev/null 2>&1
}

# Copy the certificate (public data, no key) to $STATE_DIR/cert.pem, world-readable, so the
# backend's status page can show its expiry date without access to certbot/conf.
publish_cert_info() {
  mkdir -p "$STATE_DIR"
  certbot_sh "cp -L /etc/letsencrypt/live/$1/fullchain.pem /state/cert.pem && chmod 644 /state/cert.pem" \
    >/dev/null 2>&1 || log "WARNING: could not copy the certificate to $STATE_DIR/cert.pem (status page shows no expiry)"
}

# True if the service's container is running.
service_running() {
  [[ -n "$(compose ps --status running -q "$1" </dev/null 2>/dev/null)" ]]
}
