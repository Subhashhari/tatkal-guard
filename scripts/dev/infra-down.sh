#!/usr/bin/env bash
set -euo pipefail
# Stop Jenkins + Vault. Volumes (Jenkins home, Vault data) are kept; pass --volumes to delete them.
# shellcheck source=../ci/lib/common.sh
. "$(dirname "$0")/../ci/lib/common.sh"
cd "$TG_ROOT"
docker rm -f tg-ngrok >/dev/null 2>&1 || true   # the webhook tunnel (scripts/dev/tunnel.sh)
if [ "${1:-}" = "--volumes" ]; then
  docker compose -f infra/jenkins/docker-compose.yml --env-file deploy/versions.env down -v
else
  docker compose -f infra/jenkins/docker-compose.yml --env-file deploy/versions.env down
fi
