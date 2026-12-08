#!/usr/bin/env bash
set -euo pipefail
# ELK smoke (plan M11): full stack + ELK, Locust smoke traffic, then every dashboard panel must
# have data in Elasticsearch (observability/kibana/check_dashboard_data.py).
# shellcheck source=lib/common.sh
. "$(dirname "$0")/lib/common.sh"
# shellcheck source=lib/compose.sh
. "$(dirname "$0")/lib/compose.sh"
# shellcheck source=lib/stack.sh
. "$(dirname "$0")/lib/stack.sh"
cd "$TG_ROOT"
tg_stack_env
PROJECT="${TG_PROJECT:-tg-ci-elk}"
if [ "${TG_KEEP_STACK:-0}" != "1" ]; then
  trap 'tg_compose_down "$PROJECT"' EXIT
fi
tg_compose_down "$PROJECT"
tg_compose_up "$PROJECT" deploy/compose/docker-compose.yml deploy/compose/docker-compose.e2e.yml \
  deploy/compose/docker-compose.elk.yml
uv run python observability/setup_elk.py --es-url "$ES_URL" --kibana-url "$KIBANA_URL"

# Reuse the Locust smoke against the running stack (it must not start or stop its own stack).
TG_PROJECT="$PROJECT" TG_REUSE_STACK=1 bash scripts/ci/locust-smoke.sh
tg_log "elk: waiting 30 s for log ingestion"
sleep 30
uv run python observability/kibana/check_dashboard_data.py --es-url "$ES_URL" --minutes 30
