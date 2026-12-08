#!/usr/bin/env bash
set -euo pipefail
# Stage 7a: E2E tests against the full compose stack (project tg-ci-e2e).
# shellcheck source=lib/common.sh
. "$(dirname "$0")/lib/common.sh"
# shellcheck source=lib/compose.sh
. "$(dirname "$0")/lib/compose.sh"
# shellcheck source=lib/stack.sh
. "$(dirname "$0")/lib/stack.sh"
cd "$TG_ROOT"
mkdir -p reports
tg_stack_env

PROJECT="${TG_PROJECT:-tg-ci-e2e}"
trap 'tg_compose_down "$PROJECT"' EXIT
tg_compose_down "$PROJECT"
tg_compose_up "$PROJECT" deploy/compose/docker-compose.yml deploy/compose/docker-compose.e2e.yml
uv run pytest -m e2e tests/e2e -q -p no:cacheprovider --junitxml=reports/e2e.xml "$@"
