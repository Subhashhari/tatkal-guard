#!/usr/bin/env bash
set -euo pipefail
# Stage 6: integration tests against real Postgres + Redis (compose project tg-ci-int).
# shellcheck source=lib/common.sh
. "$(dirname "$0")/lib/common.sh"
# shellcheck source=lib/compose.sh
. "$(dirname "$0")/lib/compose.sh"
cd "$TG_ROOT"
mkdir -p reports

PROJECT="${TG_PROJECT:-tg-ci-int}"
trap 'tg_compose_down "$PROJECT"' EXIT
rm -f .coverage .coverage.*
tg_compose_up "$PROJECT" deploy/compose/docker-compose.test.yml

status=0
for d in libs/* services/* ml simulator tools/ops; do
  if [ -d "$d/tests/integration" ]; then
    name="$(printf '%s' "$d" | tr '/' '-')"
    tg_log "integration: $d"
    uv run pytest -m integration "$d/tests/integration" -q -p no:cacheprovider \
      --cov --cov-append --cov-report= \
      --junitxml="reports/integration-$name.xml" "$@" || status=1
  fi
done
if [ -f .coverage ]; then
  tg_log "integration coverage of the PostgreSQL / Redis adapters (report only)"
  uv run coverage report --include="*/adapters/*" || true
fi
exit "$status"
