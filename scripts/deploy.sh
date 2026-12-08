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
#   2. On the server, scripts/server_deploy.sh: check .env.prod, pull the tag's images, run
#      migrations once in a one-off container, then recreate the services in order and wait
#      for their health checks. Only changed containers restart; each is down for a few seconds.
#      A failed step stops the deploy with its name and a hint; the old version keeps running.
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
ssh "${ssh_opts[@]}" "$target" "mkdir -p '$DEPLOY_PATH'" </dev/null
tar -C "$bundle" -czf - . | ssh "${ssh_opts[@]}" "$target" "tar -xzf - -C '$DEPLOY_PATH'"

# 2. Pull, migrate, restart: scripts/server_deploy.sh, run as a FILE on the server. (Sending a
#    script over ssh's stdin breaks: `docker compose run` reads stdin too and swallowed the
#    rest of it.) stdin is /dev/null, so nothing on the server can read from this terminal.
echo "==> running scripts/server_deploy.sh $TAG on the server"
if ! ssh "${ssh_opts[@]}" "$target" "cd '$DEPLOY_PATH' && bash scripts/server_deploy.sh '$TAG'" </dev/null; then
  echo "ERROR: the deploy failed on the server (its log above names the step). $TAG is NOT live." >&2
  exit 1
fi

# 3. Trust, but verify: the server must now name this tag as deployed.
live="$(ssh "${ssh_opts[@]}" "$target" "cut -d= -f2 '$DEPLOY_PATH/.env.tag'" </dev/null || true)"
if [[ "$live" != "$TAG" ]]; then
  echo "ERROR: the server reports '${live:-nothing}' as deployed, not $TAG. Check: ssh $target 'cd $DEPLOY_PATH && scripts/dc.sh ps'" >&2
  exit 1
fi
echo "==> done: $TAG is deployed on $DEPLOY_HOST"
