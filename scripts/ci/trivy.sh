#!/usr/bin/env bash
set -euo pipefail
# Stage 8: fail on CRITICAL vulnerabilities that have a fix (plan M12). Uses the trivy binary
# when installed (Jenkins image), else the pinned aquasec/trivy container.
# shellcheck source=lib/common.sh
. "$(dirname "$0")/lib/common.sh"
cd "$TG_ROOT"
tg_load_versions
mkdir -p reports
SHA="$(tg_git_sha)"
REGISTRY="${REGISTRY:-local}"
IMAGES="booking-api queue-service bot-detector payment-mock web simulator ops"
if [ "${MODEL_STATUS:-candidate}" = "candidate" ]; then IMAGES="$IMAGES bot-model"; fi

scan() {
  if command -v trivy >/dev/null 2>&1; then
    trivy image "$@"
  else
    docker run --rm -v /var/run/docker.sock:/var/run/docker.sock -v tg-trivy-cache:/root/.cache \
      "aquasec/trivy:${TRIVY_VERSION#v}" image "$@"
  fi
}

status=0
for img in $IMAGES; do
  ref="$REGISTRY/tatkalguard-$img:$SHA"
  tg_log "trivy: $ref"
  scan --quiet --scanners vuln --severity CRITICAL --ignore-unfixed --exit-code 1 "$ref" || status=1
done
exit "$status"
