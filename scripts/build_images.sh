#!/usr/bin/env bash
# Build the three images locally with the names docker-compose.prod.yml expects, to run the
# production stack on this machine (CI builds the real ones: .github/workflows/release.yml).
#
#   scripts/build_images.sh [owner] [tag]      # default: local dev
set -euo pipefail
cd "$(dirname "$0")/.."
OWNER="${1:-local}"
TAG="${2:-dev}"
for svc in backend web bot; do
  docker build -t "ghcr.io/$OWNER/gis-$svc:$TAG" "./$svc"
done
echo "built ghcr.io/$OWNER/gis-{backend,web,bot}:$TAG"
