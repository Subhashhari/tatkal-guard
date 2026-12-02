#!/usr/bin/env bash
set -euo pipefail
# Stage 2b: mypy --strict over the packages listed in pyproject.toml [tool.mypy].files.
# shellcheck source=lib/common.sh
. "$(dirname "$0")/lib/common.sh"
cd "$TG_ROOT"
uv run mypy
