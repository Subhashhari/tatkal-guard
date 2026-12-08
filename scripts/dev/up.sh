#!/usr/bin/env bash
set -euo pipefail
# Start the full app stack for local development at http://localhost:8080 (project tatkalguard-dev).
# Build images first with `make ml-train build`.
# shellcheck source=../ci/lib/common.sh
. "$(dirname "$0")/../ci/lib/common.sh"
# shellcheck source=../ci/lib/compose.sh
. "$(dirname "$0")/../ci/lib/compose.sh"
# shellcheck source=../ci/lib/stack.sh
. "$(dirname "$0")/../ci/lib/stack.sh"
cd "$TG_ROOT"
tg_stack_env
tg_compose_up tatkalguard-dev deploy/compose/docker-compose.yml deploy/compose/docker-compose.e2e.yml
echo "TatkalGuard is up: http://localhost:8080  (images $REGISTRY/*:$IMAGE_TAG, model $MODEL_TAG)"
