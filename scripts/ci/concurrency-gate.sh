#!/usr/bin/env bash
set -euo pipefail
# Stage 7b: 5,000 simultaneous bookings on 100 seats must yield exactly 100 confirmed bookings,
# 4,900 sold-out answers, zero 5xx and zero duplicate seats (plan §6.2). Fails the build otherwise.
# shellcheck source=lib/common.sh
. "$(dirname "$0")/lib/common.sh"
# shellcheck source=lib/compose.sh
. "$(dirname "$0")/lib/compose.sh"
# shellcheck source=lib/stack.sh
. "$(dirname "$0")/lib/stack.sh"
cd "$TG_ROOT"
mkdir -p reports
tg_stack_env
ulimit -n 65536 2>/dev/null || ulimit -n 8192 2>/dev/null || true

PROJECT="${TG_PROJECT:-tg-ci-e2e}"
trap 'tg_compose_down "$PROJECT"' EXIT
tg_compose_down "$PROJECT"
tg_compose_up "$PROJECT" deploy/compose/docker-compose.yml deploy/compose/docker-compose.gate.yml
uv run pytest -m concurrency tests/concurrency -s -p no:cacheprovider \
  --junitxml=reports/concurrency.xml "$@"
