#!/usr/bin/env bash
set -euo pipefail
# Jenkins Deploy stage (plan M13): run deploy.sh while zero_downtime_probe.sh hammers the app;
# the stage fails if the deploy fails or the probe saw any non-2xx answer.
# shellcheck source=lib/common.sh
. "$(dirname "$0")/lib/common.sh"
cd "$TG_ROOT"
mkdir -p reports
STOP_FILE="$(mktemp -u)"
export STOP_FILE
APP_URL="${APP_URL:-http://localhost:8088}" DURATION_S=1800 \
  bash scripts/demo/zero_downtime_probe.sh > reports/zero-downtime-probe.log 2>&1 &
PROBE_PID=$!
trap 'touch "$STOP_FILE"; kill "$PROBE_PID" 2>/dev/null || true' EXIT

deploy_rc=0
bash scripts/ci/deploy.sh || deploy_rc=$?
sleep 5   # let the probe see the settled release
touch "$STOP_FILE"
probe_rc=0
wait "$PROBE_PID" || probe_rc=$?
cat reports/zero-downtime-probe.log
rm -f "$STOP_FILE"
if [ "$deploy_rc" -ne 0 ]; then
  echo "deploy failed (exit $deploy_rc)" >&2
  exit "$deploy_rc"
fi
if [ "$probe_rc" -ne 0 ]; then
  echo "zero-downtime probe saw failed requests during the rollout" >&2
  exit 1
fi
