#!/usr/bin/env bash
# `docker compose` for the production project, with the right files: docker-compose.prod.yml
# (+ docker-compose.small.yml when STACK_SIZE=small), .env.prod and .env.tag.
#
#   scripts/dc.sh ps
#   scripts/dc.sh logs -f --since 10m backend
#   scripts/dc.sh exec db psql -U gis -d gis
#
# Use this instead of `source scripts/lib.sh` in an interactive shell: lib.sh turns on
# `set -e`, which would close your SSH session at the first failing command.
# shellcheck source=scripts/lib.sh
source "$(dirname "$0")/lib.sh"
compose "$@"
