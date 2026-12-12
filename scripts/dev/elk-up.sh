#!/usr/bin/env bash
set -euo pipefail
# Dev stack + log pipeline (plan M11): app on :8080, Kibana on :5601, Elasticsearch on :9200.
# Loads the index template and imports the "TatkalGuard — Surge Control" dashboard.
# shellcheck source=../ci/lib/common.sh
. "$(dirname "$0")/../ci/lib/common.sh"
# shellcheck source=../ci/lib/compose.sh
. "$(dirname "$0")/../ci/lib/compose.sh"
# shellcheck source=../ci/lib/stack.sh
. "$(dirname "$0")/../ci/lib/stack.sh"
cd "$TG_ROOT"
tg_stack_env
PROJECT="${TG_PROJECT:-tatkalguard-dev}"
tg_compose_up "$PROJECT" deploy/compose/docker-compose.yml deploy/compose/docker-compose.e2e.yml \
  deploy/compose/docker-compose.elk.yml
uv run python observability/setup_elk.py --es-url "$ES_URL" --kibana-url "$KIBANA_URL"
echo "Kibana: $KIBANA_URL/app/dashboards#/view/tatkalguard-surge-control"
