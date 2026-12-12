#!/usr/bin/env bash
set -euo pipefail
# Stop the local dev stack and delete its volumes.
# shellcheck source=../ci/lib/compose.sh
. "$(dirname "$0")/../ci/lib/compose.sh"
tg_compose_down tatkalguard-dev
