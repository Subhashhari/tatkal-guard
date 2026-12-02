#!/usr/bin/env bash
set -euo pipefail
# Stage 4: train the bot model and run the quality gate (plan M5, §2.6).
# Exit codes propagate: 0 gate passed, 2 gate failed (Jenkins -> UNSTABLE), 1 error.
# shellcheck source=lib/common.sh
. "$(dirname "$0")/lib/common.sh"
cd "$TG_ROOT"
mkdir -p reports

SHA="$(tg_git_sha)"
NOISE="${ML_LABEL_NOISE:-0}"
tg_log "ml: training bot model for $SHA (label noise $NOISE)"
rc=0
uv run python -m tatkal_ml.pipeline --gates ml/gates.yaml --out ml/artifacts \
  --git-sha "$SHA" --label-noise "$NOISE" || rc=$?
case "$rc" in
  0) tg_log "ml: gate passed" ;;
  2) tg_log "ml: gate FAILED (see ml/artifacts/gate.json)" ;;
  *) tg_log "ml: pipeline error (exit $rc)" ;;
esac
exit "$rc"
