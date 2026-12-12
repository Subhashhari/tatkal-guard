#!/usr/bin/env bash
set -euo pipefail
# Stage 2d: fail on any committed secret.
# shellcheck source=lib/common.sh
. "$(dirname "$0")/lib/common.sh"
cd "$TG_ROOT"
gitleaks git --redact --exit-code 1 --config .gitleaks.toml .
