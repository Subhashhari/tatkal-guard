#!/usr/bin/env bash
set -euo pipefail
# Stage 2a: ruff lint + format check.
# shellcheck source=lib/common.sh
. "$(dirname "$0")/lib/common.sh"
cd "$TG_ROOT"
uv run ruff check .
uv run ruff format --check .
