#!/usr/bin/env bash
set -euo pipefail
# Jenkins post step: tear down every CI compose project, even after a failed or aborted build.
# shellcheck source=lib/compose.sh
. "$(dirname "$0")/lib/compose.sh"
for project in tg-ci-int tg-ci-e2e tg-ci-sim; do
  tg_compose_down "$project"
done
