#!/usr/bin/env bash
set -euo pipefail
# Stage 3: unit tests + coverage gates (plan §6.4).
# Each package runs in its own pytest process so that per-package helper modules
# (tests/unit/fakes.py, conftest.py) never collide; coverage is appended across runs.
# shellcheck source=lib/common.sh
. "$(dirname "$0")/lib/common.sh"
cd "$TG_ROOT"
mkdir -p reports
rm -f .coverage .coverage.*

pkgs=""
for d in libs/* services/* ml simulator tools/ops observability; do
  if [ -d "$d/tests/unit" ]; then pkgs="$pkgs $d"; fi
done
if [ -z "$pkgs" ]; then
  tg_log "unit: no unit test suites exist yet"
  exit 0
fi

for d in $pkgs; do
  name="$(printf '%s' "$d" | tr '/' '-')"
  tg_log "unit: $d"
  uv run pytest -m unit "$d/tests/unit" -q -p no:cacheprovider \
    --cov --cov-append --cov-report= --junitxml="reports/unit-$name.xml"
done

uv run coverage xml -o reports/coverage.xml --omit="*/adapters/pg_*"
tg_log "coverage: overall (>= 85%)"
uv run coverage report --fail-under=85 --skip-covered --omit="*/adapters/pg_*"
DOMAIN="*/domain/*,libs/botfeatures/src/*,ml/src/tatkal_ml/gate.py"
tg_log "coverage: domain modules (>= 95%, lines + branches)"
uv run coverage report --include="$DOMAIN" --fail-under=95
