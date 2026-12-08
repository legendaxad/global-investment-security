# shellcheck shell=bash
# Shared helpers for the ops scripts. Source it; don't run it.
#
# Every script runs from the deploy folder (the repo root locally, e.g. /opt/gis on the
# server) and talks to the production compose project:
#   COMPOSE_FILE_PATH  default docker-compose.prod.yml
#   ENV_FILE           default .env.prod      (secrets, chmod 600)
#   TAG_FILE           default .env.tag       (TAG=<deployed image tag>, written by deploy)
# With STACK_SIZE=small in ENV_FILE, docker-compose.small.yml (the low-memory profile) is added.

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

COMPOSE_FILE_PATH="${COMPOSE_FILE_PATH:-docker-compose.prod.yml}"
ENV_FILE="${ENV_FILE:-.env.prod}"
TAG_FILE="${TAG_FILE:-.env.tag}"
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
